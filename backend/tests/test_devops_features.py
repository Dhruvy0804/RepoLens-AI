import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import numpy as np

from core.evidence import failure_evidence, issue_context
from core.models import FunctionUnit, PredictedLocation, ProposedFix, VerificationStatus
from core.revisions import resolve_revision, inspect_changes
from core.telemetry import AnalysisTrace, record_llm_call
from config.settings import settings
from localization.embeddings import CodeVectorStore
from verification.regression import generate_regression_test
from verification.sandbox import VerificationSandbox, _test_counts, _test_results, _apply_patch


class FakeStore(CodeVectorStore):
    def __init__(self):
        super().__init__("test-embed")
        self.calls = []

    def _embed(self, texts):
        self.calls.extend(texts)
        self.backend_used = "sentence-transformers/" + self.model_name
        values = np.array([[len(t) + 1, sum(t.encode()) % 127 + 1] for t in texts], dtype=np.float32)
        return values / np.linalg.norm(values, axis=1, keepdims=True)


class DevOpsFeatureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.unit = FunctionUnit(file_path="src/price.py", function_name="total", start_line=2, end_line=4,
                                 source_code="def total(price):\n    return price / 5")
        self.prediction = PredictedLocation(rank=1, file="src/price.py", function="total", line_start=2,
                                           line_end=4, source_code=self.unit.source_code, reason="test")

    def test_logs_match_real_stack_frames_and_context_is_bounded(self):
        logs = 'Traceback:\n  File "/checkout/src/price.py", line 3, in total\nAssertionError: incorrect amount'
        evidence = failure_evidence(logs, [self.unit])
        self.assertEqual(evidence["matched_frames"][0]["function"], "total")
        self.assertEqual(failure_evidence('File "/missing.py", line 3', [self.unit])["matched_frames"], [])
        with patch.object(settings, "failure_log_max_chars", 10):
            self.assertTrue(failure_evidence(logs, [self.unit])["truncated"])
        self.assertIn("AssertionError", issue_context("Incorrect total", evidence, {}))

    def test_pr_url_resolves_a_snapshot_and_rejects_disagreement(self):
        head, base = "a" * 40, "b" * 40
        response = httpx.Response(200, json={"head": {"sha": head}, "base": {"sha": base}, "title": "Fix price"},
                                  request=httpx.Request("GET", "https://api.github.com"))
        with patch("core.revisions.httpx.get", return_value=response):
            value = resolve_revision("https://github.com/owner/repo/pull/17")
            self.assertEqual(value["requested_commit"], head)
            self.assertEqual(value["base_commit"], base)
            with self.assertRaises(ValueError):
                resolve_revision("https://github.com/owner/repo/pull/17", commit_sha="c" * 40)
        with self.assertRaises(ValueError):
            resolve_revision("https://github.com/owner/repo/pull/17", pr_number=18)

    def test_changed_files_and_callers_are_reported_from_git_diff(self):
        caller = self.unit.model_copy(update={"file_path": "checkout.py", "function_name": "checkout",
                                             "calls": ["total"], "start_line": 5})
        with patch("core.revisions.Repo") as factory:
            repo = factory.return_value
            repo.head.commit.hexsha = "a" * 40
            repo.git.diff.side_effect = ["src/price.py", "+ changed"]
            value = inspect_changes(str(self.root), {"requested_commit": "a" * 40, "base_commit": "b" * 40},
                                    [self.unit, caller])
        self.assertEqual(value["changed_files"], ["src/price.py"])
        self.assertEqual(value["affected_callers"][0]["function"], "checkout")

    def test_index_reuses_only_unchanged_chunks_and_invalidates_model_revision(self):
        other = self.unit.model_copy(update={"file_path": "other.py", "function_name": "other"})
        with patch.object(settings, "index_cache_dir", str(self.root / "cache")), \
                patch.object(settings, "enable_index_cache", True):
            first = FakeStore()
            first.build([self.unit, other])
            self.assertEqual(first.cache_stats["embedded_chunks"], 2)
            second = FakeStore()
            second.build([self.unit, other])
            self.assertEqual(second.cache_stats["reused_chunks"], 2)
            self.assertFalse(second.calls)
            changed = self.unit.model_copy(update={"source_code": "def total(price):\n    return price"})
            third = FakeStore()
            third.build([changed, other])
            self.assertEqual(third.cache_stats["reused_chunks"], 1)
            self.assertEqual(len(third.calls), 1)
            deleted = FakeStore()
            deleted.build([other])
            self.assertEqual(deleted.size, 1)
            self.assertEqual(deleted.cache_stats["reused_chunks"], 1)
            with patch.object(settings, "embedding_revision", "new-weights"):
                fresh = FakeStore()
                fresh.build([other])
                self.assertEqual(fresh.cache_stats["embedded_chunks"], 1)

    def test_regression_generator_uses_issue_without_proposed_patch(self):
        raw = json.dumps({"code": "def test_total():\n    assert total(1000) == 800",
                          "explanation": "Checks expected behavior."})
        with patch("verification.regression.get_llm_client") as client:
            client.return_value.complete.return_value = (raw, {"total_tokens": 30})
            result = generate_regression_test("Incorrect total", self.prediction, [self.unit], str(self.root), "abc")
            prompt = client.return_value.complete.call_args.kwargs["user_prompt"]
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(result["file"], "test_buglocalizer_abc.py")
        self.assertNotIn("proposed_code", prompt)

    def test_regression_generator_rejects_invalid_test(self):
        with patch("verification.regression.get_llm_client") as client:
            client.return_value.complete.return_value = ('{"code":"print(1)"}', {})
            result = generate_regression_test("Incorrect total", self.prediction, [self.unit], str(self.root), "abc")
        self.assertEqual(result["status"], "ERROR")

    def test_single_fenced_test_is_extracted_without_inventing_code(self):
        fence = chr(96) * 3
        code = "def test_total():\n    assert total(1000) == 800\n"
        with patch("verification.regression.get_llm_client") as client:
            client.return_value.complete.return_value = ("Test:\n" + fence + "python\n" + code + fence, {})
            result = generate_regression_test("Incorrect total", self.prediction, [self.unit], str(self.root), "abc")
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(result["code"], code)
        self.assertEqual(result["response_format"], "code_fence")

    def test_context_keeps_all_evidence_sections_within_budget(self):
        with patch.object(settings, "context_max_chars", 1000):
            context = issue_context("issue " * 1000, {"logs": "logs " * 1000}, {"diff": "diff " * 1000})
        self.assertLessEqual(len(context), 1000)
        self.assertIn("Runtime failure evidence", context)
        self.assertIn("Revision changes", context)

    def test_selected_commit_diff_works_on_a_real_git_snapshot(self):
        from git import Repo, Actor
        repo = Repo.init(self.root)
        self.addCleanup(repo.close)
        path = self.root / "src/price.py"
        path.parent.mkdir()
        path.write_text("def total(price):\n    return price / 5\n")
        repo.index.add(["src/price.py"])
        actor = Actor("Fixture", "fixture@example.invalid")
        base = repo.index.commit("before", author=actor, committer=actor)
        path.write_text("def total(price):\n    return price\n")
        repo.index.add(["src/price.py"])
        head = repo.index.commit("after", author=actor, committer=actor)
        value = inspect_changes(str(self.root), {"requested_commit": head.hexsha, "base_commit": base.hexsha}, [self.unit])
        self.assertEqual(value["head_commit"], head.hexsha)
        self.assertEqual(value["changed_files"], ["src/price.py"])
        self.assertIn("+    return price", value["diff"])

    def fix(self):
        (self.root / "src").mkdir(exist_ok=True)
        (self.root / "src/price.py").write_text(self.unit.source_code)
        return ProposedFix(file="src/price.py", function="total", current_code=self.unit.source_code,
                           proposed_code="def total(price):\n    return price", diff="",
                           minimal_change_description="", why_this_fixes="", why_safe="", potential_side_effects="")

    def test_sandbox_runs_reproduction_before_and_after_without_mutating_source(self):
        fix = self.fix()
        generated = {"status": "SUCCESS", "file": "test_buglocalizer_abc.py", "language": "python",
                     "code": "def test_total():\n    assert True\n"}
        outputs = [
            ("tests/test_existing.py::test_existing PASSED [100%]\n1 passed", 0),
            ("test_buglocalizer_abc.py::test_total FAILED [100%]\n1 failed", 1),
            ("test_buglocalizer_abc.py::test_total PASSED [100%]\n1 passed", 0),
            ("tests/test_existing.py::test_existing PASSED [100%]\n1 passed", 0),
        ]
        with patch.object(settings, "enable_docker_verification", True), \
                patch.object(settings, "docker_image", "prepared-test-image"), \
                patch("verification.sandbox._docker_available", return_value=True), \
                patch.object(VerificationSandbox, "_run_tests_in_docker", side_effect=outputs) as run:
            result = VerificationSandbox().verify(str(self.root), fix, regression_test=generated,
                                                   test_command="python -m pytest -v")
        self.assertEqual(result.status, VerificationStatus.VERIFIED)
        self.assertTrue(result.regression_reproduced)
        self.assertTrue(result.regression_fixed)
        self.assertFalse(result.regressions_detected)
        self.assertEqual(run.call_count, 4)
        self.assertEqual((self.root / "src/price.py").read_text(), self.unit.source_code)
        self.assertFalse((self.root / generated["file"]).exists())

    def test_failing_original_test_blocks_verified_label(self):
        fix = self.fix()
        generated = {"status": "SUCCESS", "file": "test_buglocalizer_abc.py", "language": "python",
                     "code": "def test_total():\n    assert True\n"}
        outputs = [
            ("tests/test_existing.py::test_existing PASSED [100%]\n1 passed", 0),
            ("test_buglocalizer_abc.py::test_total FAILED [100%]\n1 failed", 1),
            ("test_buglocalizer_abc.py::test_total PASSED [100%]\n1 passed", 0),
            ("tests/test_existing.py::test_existing FAILED [100%]\n1 failed", 1),
        ]
        with patch.object(settings, "enable_docker_verification", True), \
                patch.object(settings, "docker_image", "prepared-test-image"), \
                patch("verification.sandbox._docker_available", return_value=True), \
                patch.object(VerificationSandbox, "_run_tests_in_docker", side_effect=outputs):
            result = VerificationSandbox().verify(str(self.root), fix, regression_test=generated,
                                                   test_command="python -m pytest -v")
        self.assertEqual(result.status, VerificationStatus.NOT_VERIFIED)
        self.assertTrue(result.regressions_detected)

    def test_counts_without_test_identities_cannot_claim_no_regressions(self):
        fix = self.fix()
        generated = {"status": "SUCCESS", "file": "test_buglocalizer_abc.py", "language": "python",
                     "code": "def test_total():\n    assert True\n"}
        outputs = [("1 passed", 0), ("1 failed", 1), ("1 passed", 0), ("1 passed", 0)]
        with patch.object(settings, "enable_docker_verification", True), \
                patch.object(settings, "docker_image", "prepared-test-image"), \
                patch("verification.sandbox._docker_available", return_value=True), \
                patch.object(VerificationSandbox, "_run_tests_in_docker", side_effect=outputs):
            result = VerificationSandbox().verify(str(self.root), fix, regression_test=generated,
                                                   test_command="python -m pytest -v")
        self.assertEqual(result.status, VerificationStatus.PARTIALLY_VERIFIED)
        self.assertIsNone(result.regressions_detected)

    def test_ambiguous_patch_does_not_guess_a_function_occurrence(self):
        fix = self.fix()
        path = self.root / "src/price.py"
        original = self.unit.source_code + "\n\n" + self.unit.source_code
        path.write_text(original)
        success, error = _apply_patch(str(self.root), fix)
        self.assertFalse(success)
        self.assertIn("ambiguous", error)
        self.assertEqual(path.read_text(), original)

    def test_stage_trace_records_errors_and_real_model_usage(self):
        trace = AnalysisTrace("trace")
        self.assertEqual(trace.run("parse", lambda: 3), 3)
        with self.assertRaises(ValueError):
            trace.run("failure", lambda: (_ for _ in ()).throw(ValueError("bad source")))
        record_llm_call("test", "model", 3, {"total_tokens": 12})
        result = trace.finish([])
        self.assertEqual(result["total_llm_tokens"], 12)
        self.assertEqual(result["stages"][1]["status"], "error")
        self.assertGreaterEqual(result["stages"][0]["duration_ms"], 0)

    def test_node_tap_output_retains_counts_and_test_identities(self):
        output = "ok 1 - existing test\nnot ok 2 - reproduces bug\n# pass 1\n# fail 1\n"
        self.assertEqual(_test_counts(output), (1, 1))
        self.assertEqual([(t.name, t.status) for t in _test_results(output)],
                         [("existing test", "PASSED"), ("reproduces bug", "FAILED")])

    def test_ci_payload_uses_run_sha_and_redacts_integration_credentials(self):
        script = Path(__file__).resolve().parents[2] / ".github/scripts/diagnose.py"
        spec = importlib.util.spec_from_file_location("ci_client", script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        event = {"workflow_run": {"repository": {"html_url": "https://github.com/owner/repo"},
                                  "head_sha": "a" * 40, "name": "Tests"}}
        with patch.dict("os.environ", {"GITHUB_TOKEN": "private-token", "INPUT_REPO_URL": "",
                                       "INPUT_ISSUE": "", "INPUT_COMMIT_SHA": ""}):
            payload = module.build_payload(event, "failure private-token")
        self.assertEqual(payload["commit_sha"], "a" * 40)
        self.assertNotIn("private-token", payload["failure_logs"])
        self.assertFalse(payload["run_verification"])

    def test_ci_network_failure_writes_an_explicit_error_artifact(self):
        script = Path(__file__).resolve().parents[2] / ".github/scripts/diagnose.py"
        spec = importlib.util.spec_from_file_location("ci_client_failure", script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with patch.dict("os.environ", {"CI_REPORT_DIR": str(self.root / "report")}), \
                patch.object(module, "main", side_effect=RuntimeError("API unreachable")):
            self.assertEqual(module.run(), 1)
        value = json.loads((self.root / "report/analysis.json").read_text())
        self.assertEqual(value["status"], "integration_error")
        self.assertEqual(value["error"], "API unreachable")


if __name__ == "__main__":
    unittest.main()
