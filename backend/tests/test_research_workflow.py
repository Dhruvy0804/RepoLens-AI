import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from config.settings import settings
from core.context import clean_context
from core.ingestion import scan_source_files, clone_repository
from core.models import FunctionUnit, LocalizationResult, LocalizationApproach, ProposedFix, VerificationStatus
from core.parser import MultiFileParser
from evaluation.experiment_runner import ExperimentRunner, load_bug_dataset, dataset_metadata
from localization.llm_only import _parse_and_validate_predictions, LLMOnlyLocalizer
from storage.database import Base, Database
from verification.sandbox import _apply_patch, _parse_pytest_output, VerificationSandbox
from pipeline import BugLocalizerPipeline


class ResearchWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "service.py").write_text('def total(price):\n    """BUG: use the right answer"""\n    # return price instead\n    return "https://host/path", price / 5\n')
        (self.root / "page.jsx").write_text('export function Page() {\n  // BUG: answer\n  return "https://host/path";\n}\n')
        (self.root / "test_service.py").write_text('def test_total():\n    pass\n')
        self.dataset = self.root / "cases.json"
        self.dataset.write_text(json.dumps([{
            "bug_id": "one", "repo_path": ".", "issue_description": "Incorrect price total",
            "ground_truth_file": "service.py", "ground_truth_function": "total"
        }]))

    def functions(self):
        return MultiFileParser("mixed").parse_repository(scan_source_files(str(self.root), "mixed"), self.root)

    def test_mixed_language_parsing_and_annotation_masking(self):
        functions = self.functions()
        self.assertTrue({"Page", "total"}.issubset({f.function_name for f in functions}))
        for unit in functions:
            cleaned = clean_context(unit)
            self.assertNotIn("BUG:", cleaned.source_code)
            self.assertNotIn("return price instead", cleaned.source_code)
            self.assertEqual(cleaned.source_code.count("\n"), unit.source_code.count("\n"))
            if unit.function_name in ("Page", "total"):
                self.assertIn("https://host/path", cleaned.source_code)

    def test_analysis_uses_the_entered_repository_and_both_languages(self):
        seen = []
        def localize(**kwargs):
            self.assertEqual(kwargs["repo_url"], "https://github.com/example/unrelated")
            self.assertEqual(kwargs["top_k"], 2)
            self.assertTrue({"Page", "total"}.issubset({u.function_name for u in kwargs["functions"]}))
            self.assertTrue(all("BUG:" not in u.source_code for u in kwargs["functions"]))
            return LocalizationResult(approach=LocalizationApproach.LLM_ONLY, issue_id=kwargs["issue_id"],
                                      repository=kwargs["repo_url"], commit_hash="snapshot", predictions=[])
        with patch("pipeline.clone_repository", return_value=(str(self.root), "snapshot")) as clone, \
                patch("pipeline.CodeVectorStore") as store, \
                patch("pipeline.LLMOnlyLocalizer.localize", side_effect=localize), \
                patch("pipeline.BugExplainer.explain", return_value=None), \
                patch("pipeline.FixGenerator.generate", return_value=None):
            store.return_value.size = 0
            store.return_value.build.return_value = None
            result = BugLocalizerPipeline().analyze(
                "https://github.com/example/unrelated", "price total incorrect", top_k=2,
                run_verification=False, on_progress=seen.append,
            )
        clone.assert_called_once_with("https://github.com/example/unrelated")
        self.assertEqual(result.status.value, "partial")
        self.assertTrue(result.warnings)
        self.assertTrue(result.primary_predictions)
        self.assertEqual(result.repo_stats.languages, {".jsx": 1, ".py": 2})
        self.assertIn("parsing", {e["stage"] for e in seen})

    def test_exact_prediction_validation_rejects_fuzzy_and_duplicates(self):
        functions = self.functions()
        predictions, rejected = _parse_and_validate_predictions({"predictions": [
            {"file": "invented/service.py", "function": "total"},
            {"file": "service.py", "function": "tot"},
            {"file": "service.py", "function": "total", "rank": -1},
            {"file": "service.py", "function": "total"},
        ]}, functions)
        self.assertEqual(len(predictions), 1)
        self.assertEqual(predictions[0].rank, 1)
        self.assertEqual(len(rejected), 3)

    def test_failures_remain_in_paired_denominators_and_outputs_persist(self):
        def localize(approach, bug, functions, commit, rag):
            self.assertTrue(all("BUG:" not in f.source_code for f in functions))
            self.assertTrue(all(not f.file_path.startswith("test_") for f in functions))
            if approach == "structural":
                raise TimeoutError("model unavailable")
            return LocalizationResult(approach=LocalizationApproach(approach), issue_id=bug.bug_id,
                                      repository=bug.repo_path, commit_hash=commit, predictions=[],
                                      status="EMPTY_RESPONSE")
        runner = ExperimentRunner()
        with patch.object(runner, "_run_approach", side_effect=localize):
            result = runner.run(str(self.dataset), ["keyword", "structural"])
        self.assertEqual(result["total_runs"], 2)
        self.assertEqual(len(result["failures"]), 2)
        self.assertTrue(all(s["total_bugs"] == 1 for s in result["summaries"]))
        self.assertTrue(result["repositories"][0]["source_sha256"])
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        sessions = sessionmaker(bind=engine)
        with sessions() as db:
            Database(db).save_experiment_run(result)
        with sessions() as db:
            self.assertEqual(Database(db).get_experiment_run(result["experiment_id"]), result)
            self.assertEqual(Database(db).get_experiment_run(), result)

    def test_dataset_target_missing_is_recorded_for_every_method(self):
        raw = json.loads(self.dataset.read_text())
        raw[0]["ground_truth_function"] = "does_not_exist"
        self.dataset.write_text(json.dumps(raw))
        result = ExperimentRunner().run(str(self.dataset), ["keyword", "structural"])
        self.assertEqual(result["status"], "failed")
        self.assertTrue(all(r["status"] == "PREPARATION_ERROR" for r in result["runs"]))
        self.assertTrue(all(s["top1_accuracy"] == 0 for s in result["summaries"]))

    def test_duplicate_inputs_and_ambiguous_ground_truth_are_reported(self):
        raw = json.loads(self.dataset.read_text())
        self.dataset.write_text(json.dumps(raw + [{**raw[0], "bug_id": "duplicate"}]))
        result = ExperimentRunner().run(str(self.dataset), ["keyword"])
        self.assertEqual(result["dataset_quality"]["duplicate_input_cases"], 1)
        self.assertTrue(any("not independent" in text for text in result["interpretation"]))
        (self.root / "ambiguous.py").write_text("class A:\\n    def total(self):\\n        return 1\\nclass B:\\n    def total(self):\\n        return 2\\n".replace("\\n", "\n"))
        self.dataset.write_text(json.dumps([{**raw[0], "ground_truth_file": "ambiguous.py"}]))
        ambiguous = ExperimentRunner().run(str(self.dataset), ["keyword"])
        self.assertEqual(ambiguous["runs"][0]["status"], "PREPARATION_ERROR")
        self.assertIn("exactly one", ambiguous["runs"][0]["error"])

    def test_source_hash_pin_is_enforced(self):
        raw = json.loads(self.dataset.read_text())
        raw[0]["source_sha256"] = "wrong"
        self.dataset.write_text(json.dumps(raw))
        result = ExperimentRunner().run(str(self.dataset), ["keyword"])
        self.assertIn("SHA256", result["runs"][0]["error"])

    def test_all_rejected_llm_answers_preserve_evidence(self):
        raw = json.dumps({"predictions": [{"file": "invented.py", "function": "invented"}]})
        with patch("localization.llm_only.get_llm_client") as client:
            client.return_value.complete.return_value = (raw, {"total_tokens": 10})
            result = LLMOnlyLocalizer().localize("one", "price incorrect", self.functions(), "local", "")
        self.assertEqual(result.status, "EMPTY_RESPONSE")
        self.assertEqual(len(result.rejected_predictions), 1)
        self.assertEqual(result.raw_response, raw)
        self.assertEqual(len(result.prompt_sha256), 64)

    def test_ambiguous_methods_require_qualified_name(self):
        first = FunctionUnit(file_path="cart.py", class_name="One", function_name="total",
                             start_line=1, end_line=2, source_code="")
        second = first.model_copy(update={"class_name": "Two", "start_line": 4})
        valid, rejected = _parse_and_validate_predictions({"predictions": [
            {"file": "cart.py", "function": "total"},
            {"file": "cart.py", "function": "Two.total"},
        ]}, [first, second])
        self.assertEqual(len(rejected), 1)
        self.assertEqual(valid[0].class_name, "Two")

    def test_copy_as_path_quotes_work_and_analysis_exports_are_rejected_clearly(self):
        quoted = '"' + str(self.dataset) + '"'
        self.assertEqual(load_bug_dataset(quoted), load_bug_dataset(str(self.dataset)))
        metadata = dataset_metadata(quoted)
        self.assertEqual(metadata["total"], 1)
        self.assertEqual(metadata["name"], self.dataset.stem)
        run = ExperimentRunner().run(quoted, ["keyword"])
        self.assertEqual(run["total_bugs"], 1)
        self.dataset.write_text(json.dumps({"analysis_id": "saved", "primary_predictions": []}))
        with self.assertRaisesRegex(ValueError, "exported analysis, not an evaluation dataset"):
            load_bug_dataset(quoted)

    def test_duplicate_cases_and_unknown_methods_are_rejected(self):
        raw = json.loads(self.dataset.read_text())
        self.dataset.write_text(json.dumps(raw + raw))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            load_bug_dataset(str(self.dataset))
        with self.assertRaises(ValueError):
            ExperimentRunner().run(str(self.dataset), ["invented"])

    def test_remote_revision_is_fetched_and_checked_out(self):
        self.enterContext(patch.object(settings, "enable_repository_cache", False))
        commit = "a" * 40
        with patch("core.ingestion.run_git") as command, patch("core.ingestion.Repo") as repo:
            repo.return_value.__enter__.return_value.head.commit.hexsha = "b" * 40
            clone_repository("https://github.com/example/project", commit)
            self.assertEqual(command.call_args_list[1].args, ("fetch", "--depth=1", "origin", commit))
            self.assertEqual(command.call_args_list[2].args, ("checkout", "--detach", commit))

    def test_verification_requires_executed_tests(self):
        self.assertEqual(VerificationSandbox._determine_status(2, 2, 0, 0, 0, 0), VerificationStatus.UNAVAILABLE)
        self.assertEqual(VerificationSandbox._determine_status(1, 0, 0, 1, 1, 0), VerificationStatus.VERIFIED)
        self.assertEqual(_parse_pytest_output("tests/test_a.py::test_a PASSED [100%]")[0].name,
                         "tests/test_a.py::test_a")

    def test_patch_preserves_method_indentation_and_rejects_escape(self):
        source = "class Cart:\n    def total(self):\n        return 1\n"
        (self.root / "cart.py").write_text(source)
        fix = ProposedFix(file="cart.py", function="total", current_code="    def total(self):\n        return 1",
                          proposed_code="def total(self):\n    return 2", diff="",
                          minimal_change_description="", why_this_fixes="", why_safe="", potential_side_effects="")
        self.assertTrue(_apply_patch(str(self.root), fix)[0])
        self.assertIn("        return 2", (self.root / "cart.py").read_text())
        fix.file = "../outside.py"
        self.assertFalse(_apply_patch(str(self.root), fix)[0])


if __name__ == "__main__":
    unittest.main()
