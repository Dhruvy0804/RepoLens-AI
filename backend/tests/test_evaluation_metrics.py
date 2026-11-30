import json
import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.models import (
    LocalizationApproach,
    LocalizationResult,
    PredictedLocation,
    RetrievedChunkDetail,
)
from evaluation.metrics import EvaluationEngine, wilson_interval
from evaluation.memory_metrics import summarize_memory_usage
from pipeline import _rank_primary_predictions
from storage.database import Base, Database


def prediction(file: str, function: str, rank: int) -> PredictedLocation:
    return PredictedLocation(
        rank=rank,
        file=file,
        function=function,
        line_start=1,
        line_end=2,
        reason="test prediction",
    )


def chunk(file: str, function: str) -> RetrievedChunkDetail:
    return RetrievedChunkDetail(
        chunk_id=f"{file}:{function}",
        file=file,
        function=function,
        line_start=1,
        line_end=2,
        similarity_score=0.9,
        code_preview="",
    )


class EvaluationMetricsTests(unittest.TestCase):
    def test_experiment_survives_database_session_reopen(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        sessions = sessionmaker(bind=engine)
        result = {"experiment_id": "persisted-run", "summaries": [], "status": "completed"}
        try:
            with sessions() as db:
                Database(db).save_experiment_run(result)
            with sessions() as db:
                self.assertEqual(Database(db).get_experiment_run("persisted-run"), result)
        finally:
            engine.dispose()

    def test_primary_ranking_prefers_cross_approach_consensus(self):
        def result(approach, predictions):
            return LocalizationResult(
                approach=approach,
                issue_id="B1",
                repository="https://github.com/example/repo",
                commit_hash="abc",
                predictions=predictions,
            )

        conventional = prediction("app/services/checkout_service.py", "checkout", 1)
        unrelated_rag = prediction("app/main.py", "lifespan", 1)
        ranked = _rank_primary_predictions([
            result(LocalizationApproach.KEYWORD, [conventional]),
            result(LocalizationApproach.STRUCTURAL, [conventional]),
            result(LocalizationApproach.LLM_ONLY, [
                prediction("app/routes/checkout.py", "checkout", 1),
            ]),
            result(LocalizationApproach.RAG_LLM, [unrelated_rag]),
        ])

        self.assertEqual(ranked[0].file, "app/services/checkout_service.py")
        self.assertEqual(ranked[0].rank, 1)
        self.assertEqual(
            [item.rank for item in ranked],
            list(range(1, len(ranked) + 1)),
        )

    def test_summarize_computes_prediction_retrieval_and_resource_metrics(self):
        engine = EvaluationEngine()
        first = engine.evaluate_single(
            bug_id="B1",
            approach=LocalizationApproach.RAG_LLM,
            predictions=[
                prediction("src/a.py", "target", 1),
                prediction("src/b.py", "other", 2),
            ],
            ground_truth_file="src/a.py",
            ground_truth_function="target",
            retrieved_chunks=[chunk("src/a.py", "target")],
            rejected_prediction_count=1,
            latency_ms=100,
            token_count=100,
            cpu_avg_percent=10,
            memory_peak_mb=30,
            test_passed=True,
        )
        second = engine.evaluate_single(
            bug_id="B2",
            approach=LocalizationApproach.RAG_LLM,
            predictions=[prediction("src/c.py", "other", 1)],
            ground_truth_file="src/a.py",
            ground_truth_function="target",
            retrieved_chunks=[chunk("src/z.py", "missing")],
            latency_ms=300,
            token_count=200,
            cpu_avg_percent=20,
            memory_peak_mb=40,
            test_passed=False,
        )

        summary = engine.summarize(LocalizationApproach.RAG_LLM, [first, second])

        self.assertEqual(summary.precision, 0.3333)
        self.assertEqual(summary.recall, 0.5)
        self.assertEqual(summary.f1_score, 0.4)
        self.assertEqual(summary.retrieval_recall_at_k, 0.5)
        self.assertEqual(summary.hallucination_rate, 0.25)
        self.assertEqual(summary.avg_latency_ms, 200)
        self.assertEqual(summary.avg_tokens, 150)
        self.assertEqual(summary.avg_cpu_percent, 15)
        self.assertEqual(summary.peak_memory_mb, 40)
        self.assertEqual(summary.test_pass_rate, 0.5)

    def test_unavailable_metrics_remain_none_without_measurements(self):
        summary = EvaluationEngine().summarize(LocalizationApproach.KEYWORD, [])

        self.assertIsNone(summary.precision)
        self.assertIsNone(summary.recall)
        self.assertIsNone(summary.retrieval_recall_at_k)
        self.assertIsNone(summary.hallucination_rate)
        self.assertIsNone(summary.avg_latency_ms)
        self.assertIsNone(summary.avg_tokens)
        self.assertIsNone(summary.avg_cpu_percent)
        self.assertIsNone(summary.peak_memory_mb)
        self.assertIsNone(summary.test_pass_rate)

    def test_unique_rank_order_and_reciprocal_rank_use_scored_positions(self):
        test = prediction("tests/test_total.py", "test_total", 1).model_copy(update={"is_test_file": True})
        record = EvaluationEngine().evaluate_single(
            "ranked", LocalizationApproach.RAG_LLM,
            [prediction("src/target.py", "total", 8), test,
             prediction("src/other.py", "other", 3), prediction("./src/target.py", "total", 9)],
            "src/target.py", "total", top_k=5,
        )
        self.assertEqual([p.rank for p in record.predictions], [1, 2])
        self.assertEqual(len(record.predictions), 2)
        self.assertFalse(record.top1_correct)
        self.assertTrue(record.top3_correct)
        self.assertEqual(record.reciprocal_rank, .5)
        summary = EvaluationEngine().summarize(LocalizationApproach.RAG_LLM, [record])
        self.assertEqual(summary.precision, .5)
        self.assertEqual(summary.recall, 1)

    def test_failed_calls_are_misses_and_missing_usage_is_not_zero(self):
        engine = EvaluationEngine()
        success = engine.evaluate_single("success", LocalizationApproach.LLM_ONLY,
                                        [prediction("a.py", "total", 1)], "a.py", "total",
                                        latency_ms=100, token_count=100, top_k=1)
        failure = engine.evaluate_single("timeout", LocalizationApproach.LLM_ONLY,
                                        [prediction("a.py", "total", 1)], "a.py", "total",
                                        run_status="TIMEOUT", latency_ms=300, top_k=1)
        summary = engine.summarize(LocalizationApproach.LLM_ONLY, [success, failure])
        self.assertFalse(failure.top1_correct)
        self.assertEqual(failure.predictions, [])
        self.assertEqual(summary.top1_accuracy, .5)
        self.assertEqual(summary.failure_rate, .5)
        self.assertEqual(summary.prediction_coverage, .5)
        self.assertEqual(summary.status_counts, {"SUCCESS": 1, "TIMEOUT": 1})
        self.assertEqual(summary.median_latency_ms, 200)
        self.assertEqual(summary.p95_latency_ms, 290)
        self.assertEqual(summary.avg_tokens, 100)
        self.assertEqual(summary.total_tokens, 100)
        self.assertEqual(summary.token_sample_count, 1)
        self.assertEqual(summary.latency_sample_count, 2)
        self.assertEqual(summary.evaluation_k, 1)
        self.assertTrue(summary.warnings)

    def test_wilson_interval_empty_extreme_and_balanced_cases(self):
        self.assertIsNone(wilson_interval(0, 0))
        self.assertEqual(wilson_interval(50, 100), [.4038, .5962])
        self.assertEqual(wilson_interval(0, 1), [0, .7935])
        self.assertEqual(wilson_interval(1, 1), [.2065, 1])

    def test_paired_comparison_matches_ids_not_record_order(self):
        engine = EvaluationEngine()
        def record(bug, approach, correct):
            return engine.evaluate_single(bug, approach,
                [prediction("a.py" if correct else "b.py", "total", 1)], "a.py", "total")
        baseline = engine.summarize(LocalizationApproach.LLM_ONLY, [
            record("one", LocalizationApproach.LLM_ONLY, True),
            record("two", LocalizationApproach.LLM_ONLY, False)])
        candidate = engine.summarize(LocalizationApproach.RAG_LLM, [
            record("two", LocalizationApproach.RAG_LLM, True),
            record("one", LocalizationApproach.RAG_LLM, False),
            record("extra", LocalizationApproach.RAG_LLM, True)])
        paired = engine.compare_approaches([baseline, candidate])["paired"][0]
        self.assertEqual(paired["paired_cases"], 2)
        self.assertEqual((paired["wins"], paired["losses"]), (1, 1))
        self.assertEqual(paired["top1_difference_pp"], 0)

    def test_retrieval_matches_qualified_methods_and_reports_denominator(self):
        retrieved = chunk("a.py", "total").model_copy(update={"class_name": "Cart"})
        record = EvaluationEngine().evaluate_single("one", LocalizationApproach.RAG_LLM, [],
                                                    "a.py", "Cart.total", retrieved_chunks=[retrieved])
        summary = EvaluationEngine().summarize(LocalizationApproach.RAG_LLM, [record])
        self.assertEqual(summary.retrieval_recall_at_k, 1)
        self.assertEqual(summary.retrieval_sample_count, 1)
        self.assertEqual(summary.prediction_coverage, 0)

    def test_observed_memory_costs_require_comparable_source_and_complete_measurements(self):
        snapshot = {"source_hash": "source", "context_hash": "context",
                    "settings_hash": "settings", "commit_hash": "commit"}
        baseline = {"analysis_id": "first", "repo_url": "https://github.com/owner/repo", "status": "completed",
                    "memory": {"enabled": True, "snapshot": snapshot},
                    "telemetry": {"duration_ms": 120, "localization_tokens": 20}}
        reused = {"analysis_id": "repeat", "repo_url": baseline["repo_url"], "status": "completed",
                  "memory": {"enabled": True, "reused": True, "source_analysis_id": "first", "snapshot": snapshot},
                  "telemetry": {"duration_ms": 30, "localization_tokens": 0}}
        result = summarize_memory_usage([baseline, reused], lambda key: baseline)
        self.assertEqual(result["reuse_rate"], .5)
        self.assertEqual(result["matched_pairs"], 1)
        self.assertEqual(result["localization_tokens"]["reduction_percent"], 100)
        self.assertEqual(result["end_to_end_latency"]["reduction_percent"], 75)
        reused["memory"]["snapshot"] = {**snapshot, "source_hash": "changed"}
        invalid = summarize_memory_usage([reused], lambda key: baseline)
        self.assertEqual(invalid["matched_pairs"], 0)
        self.assertIsNone(invalid["localization_tokens"]["reduction_percent"])
        self.assertEqual(invalid["unmatched_reused_runs"], 1)

    def test_memory_zero_baseline_and_missing_measurements_remain_unavailable(self):
        empty = summarize_memory_usage([], lambda key: None)
        self.assertIsNone(empty["reuse_rate"])
        self.assertIsNone(empty["end_to_end_latency"]["reduction_percent"])
        snapshot = {key: "same" for key in ("source_hash", "context_hash", "settings_hash", "commit_hash")}
        baseline = {"status": "completed", "repo_url": "https://github.com/o/r",
                    "memory": {"snapshot": snapshot}, "telemetry": {"duration_ms": 0}}
        repeat = {"analysis_id": "repeat", "status": "completed", "repo_url": baseline["repo_url"],
                  "memory": {"enabled": True, "reused": True, "source_analysis_id": "first", "snapshot": snapshot},
                  "telemetry": {"duration_ms": 10}}
        result = summarize_memory_usage([repeat], lambda key: baseline)
        self.assertIsNone(result["end_to_end_latency"]["reduction_percent"])
        self.assertEqual(result["localization_tokens"]["pairs"], 0)


if __name__ == "__main__":
    unittest.main()
