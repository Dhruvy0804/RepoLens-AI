"""Memory integration checks use a real isolated SQLite DB and controlled model responses."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from config.settings import settings
from core.memory import repository_key
from core.models import (BugExplanation, RootCause, ProposedFix, LocalizationResult,
                         LocalizationApproach, PredictedLocation, VerificationResult, VerificationStatus)
from core.telemetry import record_llm_call
from main import app
from storage.database import Base, Database, get_db, AnalysisRow


class RepositoryMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "cart.py").write_text("def total(price):\n    return price / 5\n", encoding="utf-8")
        self.engine = create_engine("sqlite:///" + (self.root / "memory.db").as_posix(),
                                    connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine)
        self.addCleanup(self.engine.dispose)
        def database():
            with self.sessions() as db:
                yield db
        app.dependency_overrides[get_db] = database
        self.addCleanup(app.dependency_overrides.clear)
        self.enterContext(patch("main.init_db"))
        self.client = self.enterContext(TestClient(app))
        self.enterContext(patch("api.streaming.SessionLocal", self.sessions))
        self.clone = self.enterContext(patch("pipeline.clone_repository", return_value=(str(self.source), "a" * 40)))
        store = self.enterContext(patch("pipeline.CodeVectorStore")).return_value
        store.build.return_value = None
        store.size = 1
        store.cache_stats = {"embedded_chunks": 1, "reused_chunks": 0}
        self.calls = []
        self.prompts = []
        for class_name, name in [("KeywordSearchLocalizer", "keyword"), ("StructuralAnalysisLocalizer", "structural"),
                                 ("LLMOnlyLocalizer", "llm_only"), ("RAGLLMLocalizer", "rag_llm")]:
            def localize(name=name, **kwargs):
                if name in ("llm_only", "rag_llm"):
                    self.calls.append(name)
                    self.prompts.append(kwargs["issue_text"])
                    record_llm_call("fixture", "fixture", 1, {"total_tokens": 13})
                unit = kwargs["functions"][0]
                prediction = PredictedLocation(rank=1, file=unit.file_path, function=unit.function_name,
                                               line_start=unit.start_line, line_end=unit.end_line,
                                               source_code=unit.source_code, reason="Controlled fixture")
                return LocalizationResult(approach=LocalizationApproach(name), issue_id=kwargs["issue_id"],
                                          repository=kwargs["repo_url"], commit_hash="a"*40, predictions=[prediction],
                                          token_usage={"total_tokens": 13 if name in ("llm_only", "rag_llm") else 0})
            self.enterContext(patch("pipeline." + class_name + ".localize", side_effect=localize))
        explanation = BugExplanation(what_is_wrong="Incorrect discount total", why_is_it_wrong="Wrong arithmetic",
                                     what_should_happen="Return remaining amount", what_actually_happens="Returns discount",
                                     downstream_impact="Checkout total", root_cause=RootCause(
                                         file="cart.py", function="total", line_start=1, line_end=2, explanation="Wrong arithmetic"))
        fix = ProposedFix(file="cart.py", function="total", current_code="def total(price):\n    return price / 5",
                          proposed_code="def total(price):\n    return price * .8", diff="",
                          minimal_change_description="Arithmetic", why_this_fixes="Returns remainder",
                          why_safe="Fixture only", potential_side_effects="")
        def explain(**kwargs):
            self.calls.append("explanation")
            record_llm_call("fixture", "fixture", 1, {"total_tokens": 7})
            return explanation
        def generate(**kwargs):
            self.calls.append("fix")
            record_llm_call("fixture", "fixture", 1, {"total_tokens": 7})
            return fix.model_copy(deep=True)
        self.enterContext(patch("pipeline.BugExplainer.explain", side_effect=explain))
        self.enterContext(patch("pipeline.FixGenerator.generate", side_effect=generate))
        self.verify = self.enterContext(patch("pipeline.VerificationSandbox.verify",
                                              return_value=VerificationResult(status=VerificationStatus.VERIFIED)))
        self.payload = {"repo_url": "https://github.com/owner/cart", "issue_description": "Discount total incorrect during checkout"}

    def analyze(self, **overrides):
        response = self.client.post("/api/repositories/analyze", json={**self.payload, **overrides})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["status"], "completed", result)
        return result

    def test_repeat_one_week_later_reuses_without_model_calls_and_retests_on_request(self):
        first = self.analyze(run_verification=True)
        self.assertFalse(first["memory"]["reused"])
        self.assertEqual(first["telemetry"]["total_llm_tokens"], 40)
        with self.sessions() as db:
            row = db.get(AnalysisRow, first["analysis_id"])
            saved = json.loads(row.result_json)
            saved["timestamp"] = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
            row.timestamp = datetime.now(timezone.utc) - timedelta(days=7)
            row.result_json = json.dumps(saved)
            db.commit()
        self.calls.clear()
        second = self.analyze()
        self.assertTrue(second["memory"]["reused"])
        self.assertEqual(self.calls, [])
        self.assertEqual(second["telemetry"]["total_llm_tokens"], 0)
        self.assertIsNone(second["verification"])  # Never pretend old tests ran now.
        self.assertEqual(second["memory"]["matches"][0]["verification_status"], "VERIFIED")
        self.assertNotEqual(second["analysis_id"], first["analysis_id"])
        self.assertEqual(self.clone.call_count, 2)
        third = self.analyze(run_verification=True)
        self.assertTrue(third["memory"]["reused"])
        self.assertEqual(self.verify.call_count, 2)
        observation = self.client.get("/api/evaluation/memory").json()
        self.assertEqual(observation["matched_pairs"], 2)
        self.assertEqual(observation["localization_tokens"]["reduction_percent"], 100)
        self.assertIn("not a controlled benchmark", observation["note"])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.client.get("/api/analysis/" + second["analysis_id"]).json()["memory"], second["memory"])

    def test_changed_code_and_similar_bug_trigger_fresh_analysis_with_context(self):
        self.analyze()
        (self.source / "cart.py").write_text("def total(price):\n    return price / 4\n", encoding="utf-8")
        self.calls.clear()
        second = self.analyze(issue_description="Checkout discount total incorrect with coupon")
        self.assertFalse(second["memory"]["reused"])
        self.assertIn("Source code changed", second['memory']['matches'][0]['reuse_reasons'])
        self.assertEqual(second["memory"]["matches"][0]["locations"][0]["code_status"], "changed")
        self.assertEqual(len(self.calls), 4)
        self.assertIn("Previous investigations", self.prompts[-1])
        self.assertIn("revalidate against current code", self.prompts[-1])

    def test_report_logs_commit_and_model_changes_prevent_exact_reuse(self):
        self.analyze()
        changed_logs = self.analyze(failure_logs="AssertionError: checkout total")
        self.assertFalse(changed_logs["memory"]["reused"])
        with patch.object(settings, "llm_model", "another-model"):
            changed_model = self.analyze()
        self.assertFalse(changed_model["memory"]["reused"])
        original_model = self.analyze()
        self.assertTrue(original_model["memory"]["reused"])
        self.clone.return_value = (str(self.source), "b"*40)
        changed_commit = self.analyze()
        self.assertFalse(changed_commit["memory"]["reused"])

    def test_other_repository_and_disabled_memory_are_isolated(self):
        self.analyze()
        other = self.analyze(repo_url="https://github.com/another-owner/cart")
        self.assertEqual(other["memory"]["matches"], [])
        fresh = self.analyze(use_memory=False)
        self.assertFalse(fresh["memory"]["enabled"])
        self.assertFalse(fresh["memory"]["reused"])
        self.assertEqual(fresh["memory"]["matches"], [])
        self.assertEqual(repository_key("https://github.com/OWNER/Cart.git/"), "https://github.com/owner/cart")

    def test_deleted_function_unrelated_bug_and_failed_history_do_not_reuse(self):
        first = self.analyze()
        unrelated = self.analyze(issue_description="Authentication password reset email unavailable")
        self.assertEqual(unrelated["memory"]["matches"], [])
        (self.source / "cart.py").write_text("def checkout(price):\n    return price\n", encoding="utf-8")
        changed = self.analyze()
        self.assertFalse(changed["memory"]["reused"])
        self.assertEqual(changed["memory"]["matches"][0]["locations"][0]["code_status"], "missing")
        with self.sessions() as db:
            row = db.get(AnalysisRow, first["analysis_id"])
            row.status = "failed"
            db.commit()
            memories = Database(db).memory_candidates("https://github.com/owner/cart", 100)
            self.assertNotIn(first["analysis_id"], [m["analysis_id"] for m in memories])

    def test_sse_repeat_uses_same_memory_path(self):
        self.analyze()
        self.calls.clear()
        response = self.client.post("/api/repositories/analyze/stream", json=self.payload)
        completed = next(frame for frame in response.text.split("\n\n") if frame.startswith("event: completed"))
        result = json.loads(completed.split("data: ", 1)[1])["result"]
        self.assertTrue(result["memory"]["reused"])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.client.get("/api/analysis/" + result["analysis_id"]).status_code, 200)

    def test_partial_investigation_is_recalled_with_reason_but_not_reused(self):
        failed = LocalizationResult(approach=LocalizationApproach.LLM_ONLY, issue_id='fixture', repository=self.payload['repo_url'],
                                    commit_hash='a'*40, status='EMPTY_RESPONSE', predictions=[])
        with patch('pipeline.LLMOnlyLocalizer.localize', return_value=failed):
            response = self.client.post('/api/repositories/analyze', json=self.payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'partial')
        self.assertIn('llm_only: EMPTY_RESPONSE', response.json()['warnings'])
        second = self.analyze()
        self.assertFalse(second['memory']['reused'])
        reasons = second['memory']['matches'][0]['reuse_reasons']
        self.assertTrue(any('llm_only' in reason for reason in reasons))

    def test_memory_database_failure_falls_back_to_fresh_analysis(self):
        with patch("storage.database.Database.memory_candidates", side_effect=RuntimeError("storage unavailable")):
            result = self.analyze()
        self.assertFalse(result["memory"]["enabled"])
        self.assertIn("unavailable", result["memory"]["note"])
        self.assertEqual(len(self.calls), 4)


if __name__ == "__main__":
    unittest.main()
