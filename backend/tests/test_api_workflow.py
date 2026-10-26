import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from main import app
from storage.database import Base, get_db


class APIWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.engine = create_engine("sqlite:///" + (self.root / "api.db").as_posix(),
                                    connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine)
        self.addCleanup(self.engine.dispose)
        def database():
            with self.sessions() as db:
                yield db
        app.dependency_overrides[get_db] = database
        self.addCleanup(app.dependency_overrides.clear)
        self.init_patch = patch("main.init_db", lambda: None)
        self.init_patch.start()
        self.addCleanup(self.init_patch.stop)
        self.client = self.enterContext(TestClient(app))
        (self.root / "service.py").write_text("def price():\n    return 1\n")
        self.dataset = self.root / "cases.json"
        self.dataset.write_text(json.dumps([{
            "bug_id": "one", "repo_path": ".", "issue_description": "price incorrect",
            "ground_truth_file": "service.py", "ground_truth_function": "price"
        }]))

    def test_real_results_restore_after_request_and_summary_is_measured(self):
        before = self.client.get("/api/experiments/latest")
        self.assertEqual(before.status_code, 404)
        response = self.client.post("/api/experiments/run", json={
            "bug_dataset_path": str(self.dataset), "approaches": ["keyword"], "top_k": 5
        })
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertEqual(value["results"]["summaries"][0]["top1_accuracy"], 1)
        self.assertEqual(self.client.get("/api/experiments/latest").json(), value)
        self.assertEqual(self.client.get("/api/experiments/" + value["experiment_id"]).json(), value)
        self.assertEqual(self.client.get("/api/evaluation/summary").json()[0]["total_bugs"], 1)

    def test_empty_results_configuration_privacy_and_validation(self):
        self.assertEqual(self.client.get("/api/evaluation/preview").json()["summaries"], [])
        config = self.client.get("/api/configuration").json()
        self.assertNotIn("llm_api_key", config)
        for payload in [
            {"bug_dataset_path": str(self.dataset), "approaches": []},
            {"bug_dataset_path": str(self.dataset), "approaches": ["unknown"]},
            {"bug_dataset_path": str(self.dataset), "top_k": 0},
        ]:
            self.assertEqual(self.client.post("/api/experiments/run", json=payload).status_code, 422)
        metadata = self.client.post("/api/datasets/inspect", json={"bug_dataset_path": str(self.dataset)}).json()
        self.assertEqual(metadata["total"], 1)
        self.assertNotIn("ground_truth_file", json.dumps(metadata))

    def test_stream_uses_shared_pipeline_and_saves_internal_result(self):
        with patch("api.streaming.SessionLocal", self.sessions):
            response = self.client.post("/api/repositories/analyze/stream", json={
                "repo_url": "https://invalid.example/repo", "issue_description": "price incorrect"
            })
        self.assertEqual(response.status_code, 200)
        frames = response.text.split("\n\n")
        completed = next(frame for frame in frames if frame.startswith("event: completed"))
        result = json.loads(completed.split("data: ", 1)[1])["result"]
        self.assertEqual(result["status"], "failed")
        saved = self.client.get("/api/analysis/" + result["analysis_id"])
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["error"], result["error"])

    def test_ci_endpoint_requires_configured_token_and_observability_reads_saved_traces(self):
        from config.settings import settings
        payload = {"repo_url": "https://invalid.example/repo", "issue_description": "failure"}
        with patch.object(settings, "ci_api_token", ""):
            self.assertEqual(self.client.post("/api/ci/analyze", json=payload).status_code, 503)
        with patch.object(settings, "ci_api_token", "isolated-test-token"):
            self.assertEqual(self.client.post("/api/ci/analyze", json=payload).status_code, 401)
            result = self.client.post("/api/ci/analyze", json=payload,
                                      headers={"Authorization": "Bearer isolated-test-token"})
            self.assertEqual(result.status_code, 200)
            self.assertTrue(result.json()["telemetry"]["stages"])
        trace = self.client.get("/api/observability").json()
        self.assertEqual(trace["analyses"], 1)
        self.assertEqual(trace["failed_analyses"], 1)
        self.assertGreaterEqual(trace["stages"][0]["average_duration_ms"], 0)
        self.assertNotIn("ci_api_token", self.client.get("/api/configuration").json())

    def test_analysis_wires_logs_generated_test_verification_and_traces(self):
        from core.models import LocalizationResult, LocalizationApproach, ProposedFix, VerificationResult, VerificationStatus
        def localize(**kwargs):
            self.assertIn("AssertionError", kwargs["issue_text"])
            return LocalizationResult(approach=LocalizationApproach.LLM_ONLY, issue_id=kwargs["issue_id"],
                                      repository=kwargs["repo_url"], commit_hash="snapshot", predictions=[])
        generated = {"status": "SUCCESS", "file": "test_buglocalizer_fixture.py", "language": "python",
                     "code": "def test_price():\n    assert price() == 2\n"}
        fix = ProposedFix(file="service.py", function="price", current_code="def price():\n    return 1",
                          proposed_code="def price():\n    return 2", diff="", minimal_change_description="",
                          why_this_fixes="", why_safe="", potential_side_effects="")
        with patch("pipeline.clone_repository", return_value=(str(self.root), "snapshot")), \
                patch("pipeline.CodeVectorStore") as store, \
                patch("pipeline.LLMOnlyLocalizer.localize", side_effect=localize), \
                patch("pipeline.BugExplainer.explain", return_value=None), \
                patch("pipeline.FixGenerator.generate", return_value=fix), \
                patch("verification.regression.generate_regression_test", return_value=generated), \
                patch("pipeline.VerificationSandbox.verify", return_value=VerificationResult(
                    status=VerificationStatus.PARTIALLY_VERIFIED, notes="Controlled test fixture")) as verify:
            store.return_value.size = 0
            store.return_value.build.return_value = None
            store.return_value.cache_stats = {"reused_chunks": 0, "embedded_chunks": 0}
            response = self.client.post("/api/repositories/analyze", json={
                "repo_url": "https://github.com/owner/arbitrary", "issue_description": "price incorrect",
                "failure_logs": 'File "/checkout/service.py", line 2\nAssertionError: wrong price',
                "generate_regression_test": True, "run_verification": True,
                "test_command": "python -m pytest -v",
            })
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertEqual(value["status"], "completed")
        self.assertEqual(value["failure_evidence"]["matched_frames"][0]["function"], "price")
        self.assertEqual(value["regression_test"]["code"], generated["code"])
        self.assertIn("verification", {s["stage"] for s in value["telemetry"]["stages"]})
        self.assertEqual(verify.call_args.kwargs["test_command"], "python -m pytest -v")
        self.assertEqual(self.client.get("/api/observability").json()["analyses"], 1)


if __name__ == "__main__":
    unittest.main()
