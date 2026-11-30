"""
Evaluation metrics for bug localization research.

Computes:
  - Top-1, Top-3, Top-5 Accuracy
  - MRR (Mean Reciprocal Rank)
  - Precision, Recall
  - File-level and function-level accuracy
  - Retrieval Recall@K

CRITICAL: Ground truth is only accessed HERE, AFTER predictions are generated.
The localization models never see ground truth during prediction.
"""
from __future__ import annotations
import logging
import math
from collections import Counter
from statistics import NormalDist, median
from typing import List, Dict, Any, Optional

from core.models import (
    LocalizationApproach,
    LocalizationResult,
    PredictedLocation,
    RetrievedChunkDetail,
    EvaluationRecord,
    EvaluationSummary,
)

logger = logging.getLogger(__name__)


def _normalize_path(path: str) -> str:
    """Normalize file path for comparison."""
    return path.replace("\\", "/").removeprefix("./").strip("/")


def _paths_match(path_a: str, path_b: str) -> bool:
    normalized_a = _normalize_path(path_a)
    normalized_b = _normalize_path(path_b)
    return normalized_a == normalized_b


def _location_matches(pred: PredictedLocation, gt_file: str, gt_function: str) -> bool:
    """Check if a prediction matches ground truth at function level."""
    return _paths_match(pred.file, gt_file) and gt_function in (pred.function, f"{pred.class_name}.{pred.function}" if pred.class_name else pred.function)


def _file_matches(pred: PredictedLocation, gt_file: str) -> bool:
    """Check if a prediction matches ground truth at file level."""
    return _paths_match(pred.file, gt_file)


def _chunk_matches(chunk: RetrievedChunkDetail, gt_file: str, gt_function: str) -> bool:
    names = {chunk.function, f"{chunk.class_name}.{chunk.function}" if chunk.class_name else chunk.function}
    return _paths_match(chunk.file, gt_file) and gt_function in names


def ranked_predictions(predictions, top_k=None):
    """Score unique production locations in the same rank order shown in exports."""
    unique, seen = [], set()
    for prediction in sorted(predictions, key=lambda p: p.rank):
        name = f"{prediction.class_name}.{prediction.function}" if prediction.class_name else prediction.function
        key = (_normalize_path(prediction.file), name)
        if prediction.is_test_file or key in seen:
            continue
        seen.add(key)
        unique.append(prediction.model_copy(update={"rank": len(unique) + 1}))
    return unique[:top_k] if top_k is not None else unique


def wilson_interval(successes, total):
    """95% Wilson score interval for a binomial proportion (NIST prc241)."""
    if not total:
        return None
    z = NormalDist().inv_cdf(.975)
    proportion = successes / total
    denominator = 1 + z*z / total
    center = (proportion + z*z / (2*total)) / denominator
    radius = z * math.sqrt(proportion*(1-proportion)/total + z*z/(4*total*total)) / denominator
    return [round(max(0, center-radius), 4), round(min(1, center+radius), 4)]


def percentile(values, fraction):
    """Linear interpolation over measured values; one value has no interpolation."""
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered)-1) * fraction
    lower, upper = math.floor(index), math.ceil(index)
    return round(ordered[lower] + (ordered[upper]-ordered[lower]) * (index-lower), 4)


def _compute_reciprocal_rank(
    predictions: List[PredictedLocation],
    gt_file: str,
    gt_function: str,
) -> float:
    for rank, pred in enumerate(predictions, 1):
        if _location_matches(pred, gt_file, gt_function):
            return 1.0 / rank
    return 0.0


class EvaluationEngine:
    """
    Computes evaluation metrics by comparing localization predictions
    against ground truth from the bug dataset.

    Ground truth is ONLY accessed here, AFTER all predictions are generated.
    """

    def evaluate_single(
        self,
        bug_id: str,
        approach: LocalizationApproach,
        predictions: List[PredictedLocation],
        ground_truth_file: str,
        ground_truth_function: str,
        category: str = "",
        difficulty: str = "",
        issue_quality: str = "",
        scope: str = "",
        issue_type: str = "",
        retrieved_chunks: Optional[List[RetrievedChunkDetail]] = None,
        rejected_prediction_count: int = 0,
        latency_ms: Optional[float] = None,
        token_count: Optional[int] = None,
        cpu_avg_percent: Optional[float] = None,
        memory_peak_mb: Optional[float] = None,
        test_passed: Optional[bool] = None,
        run_status: str = "SUCCESS", top_k: Optional[int] = None,
    ) -> EvaluationRecord:
        """Evaluate one approach's predictions for one bug."""
        predictions = ranked_predictions(predictions, top_k) if run_status == "SUCCESS" else []
        top1 = any(
            _location_matches(p, ground_truth_file, ground_truth_function)
            for p in predictions[:1]
        )
        top3 = any(
            _location_matches(p, ground_truth_file, ground_truth_function)
            for p in predictions[:3]
        )
        top5 = any(
            _location_matches(p, ground_truth_file, ground_truth_function)
            for p in predictions[:5]
        )
        rr = _compute_reciprocal_rank(predictions, ground_truth_file, ground_truth_function)
        file_top1 = any(
            _file_matches(p, ground_truth_file)
            for p in predictions[:1]
        )
        retrieval_hit = None
        if approach == LocalizationApproach.RAG_LLM and retrieved_chunks is not None:
            retrieval_hit = any(
                _chunk_matches(chunk, ground_truth_file, ground_truth_function)
                for chunk in retrieved_chunks
            )

        return EvaluationRecord(
            bug_id=bug_id,
            ground_truth_file=ground_truth_file,
            ground_truth_function=ground_truth_function,
            approach=approach,
            predictions=predictions,
            category=category,
            difficulty=difficulty,
            issue_quality=issue_quality,
            scope=scope,
            issue_type=issue_type,
            top1_correct=top1,
            top3_correct=top3,
            top5_correct=top5,
            reciprocal_rank=rr,
            file_level_top1=file_top1,
            retrieval_hit=retrieval_hit,
            rejected_prediction_count=rejected_prediction_count,
            latency_ms=latency_ms,
            token_count=token_count,
            cpu_avg_percent=cpu_avg_percent,
            memory_peak_mb=memory_peak_mb,
            test_passed=test_passed, run_status=run_status, evaluation_k=top_k,
        )

    def summarize(
        self,
        approach: LocalizationApproach,
        records: List[EvaluationRecord],
    ) -> EvaluationSummary:
        """Aggregate evaluation records into a summary."""
        n = len(records)
        if n == 0:
            return EvaluationSummary(
                approach=approach,
                total_bugs=0,
                top1_accuracy=0.0,
                top3_accuracy=0.0,
                top5_accuracy=0.0,
                mrr=0.0,
                file_level_top1=0.0,
                precision=None,
                recall=None,
                f1_score=None,
                retrieval_recall_at_k=None,
                hallucination_rate=None,
                avg_latency_ms=None,
                avg_tokens=None,
                avg_cpu_percent=None,
                peak_memory_mb=None,
                test_pass_rate=None,
                records=[],
            )

        top1 = sum(r.top1_correct for r in records) / n
        top3 = sum(r.top3_correct for r in records) / n
        top5 = sum(r.top5_correct for r in records) / n
        mrr = sum(r.reciprocal_rank for r in records) / n
        file_top1 = sum(r.file_level_top1 for r in records) / n
        prediction_count = sum(len(r.predictions) for r in records)
        correct_prediction_count = sum(
            _location_matches(prediction, r.ground_truth_file, r.ground_truth_function)
            for r in records
            for prediction in r.predictions
        )
        precision = correct_prediction_count / prediction_count if prediction_count else None
        recall = sum(
            any(
                _location_matches(prediction, r.ground_truth_file, r.ground_truth_function)
                for prediction in r.predictions
            )
            for r in records
        ) / n
        f1_score = (
            2 * precision * recall / (precision + recall)
            if precision is not None and precision + recall
            else 0.0 if precision is not None else None
        )
        retrieval_records = [r for r in records if r.retrieval_hit is not None]
        retrieval_recall = (
            sum(r.retrieval_hit is True for r in retrieval_records) / len(retrieval_records)
            if retrieval_records
            else None
        )
        total_rejected = sum(r.rejected_prediction_count for r in records)
        total_candidates = prediction_count + total_rejected
        hallucination_rate = (total_rejected / total_candidates if total_candidates else None) if approach in (LocalizationApproach.LLM_ONLY, LocalizationApproach.RAG_LLM) else None

        def average_available(values: List[Optional[float]]) -> Optional[float]:
            available = [value for value in values if value is not None]
            return round(sum(available) / len(available), 4) if available else None

        token_average = average_available([
            float(r.token_count) if r.token_count is not None else None for r in records
        ])
        test_records = [r.test_passed for r in records if r.test_passed is not None]

        latencies = [r.latency_ms for r in records if r.latency_ms is not None]
        statuses = Counter(r.run_status or "UNKNOWN" for r in records)
        known_statuses = sum(r.run_status is not None for r in records)
        successful = statuses.get("SUCCESS", 0)
        warnings = []
        if len(latencies) < n:
            warnings.append("Latency is measured for only some requested cases.")
        if sum(r.token_count is not None for r in records) < n:
            warnings.append("Missing token counts are excluded, not treated as zero.")
        cutoffs = {r.evaluation_k for r in records}
        if len(cutoffs) == 1 and next(iter(cutoffs)) is not None and next(iter(cutoffs)) < 5:
            warnings.append("Requested Top-K is below 5; Top-3/Top-5 use only the returned candidate budget.")
        if not known_statuses:
            warnings.append("Run statuses are unavailable in these older records.")
        return EvaluationSummary(
            approach=approach,
            total_bugs=n,
            evaluation_k=next(iter(cutoffs)) if len(cutoffs) == 1 else None,
            top1_ci95=wilson_interval(sum(r.top1_correct for r in records), n),
            successful_runs=successful, failed_runs=known_statuses-successful,
            success_rate=round(successful/known_statuses, 4) if known_statuses else None,
            failure_rate=round((known_statuses-successful)/known_statuses, 4) if known_statuses else None,
            prediction_coverage=round(sum(bool(r.predictions) for r in records)/n, 4),
            empty_prediction_rate=round(sum(not r.predictions for r in records)/n, 4),
            status_counts=dict(statuses),
            median_latency_ms=round(median(latencies), 4) if latencies else None,
            p95_latency_ms=percentile(latencies, .95), latency_sample_count=len(latencies),
            token_sample_count=sum(r.token_count is not None for r in records),
            total_tokens=sum(r.token_count for r in records if r.token_count is not None)
                         if any(r.token_count is not None for r in records) else None,
            retrieval_sample_count=len(retrieval_records),
            rejected_prediction_rate=round(hallucination_rate, 4) if hallucination_rate is not None else None,
            warnings=warnings,
            top1_accuracy=round(top1, 4),
            top3_accuracy=round(top3, 4),
            top5_accuracy=round(top5, 4),
            mrr=round(mrr, 4),
            file_level_top1=round(file_top1, 4),
            precision=round(precision, 4) if precision is not None else None,
            recall=round(recall, 4),
            f1_score=round(f1_score, 4) if f1_score is not None else None,
            retrieval_recall_at_k=round(retrieval_recall, 4) if retrieval_recall is not None else None,
            hallucination_rate=round(hallucination_rate, 4) if hallucination_rate is not None else None,
            avg_latency_ms=average_available([r.latency_ms for r in records]),
            avg_tokens=token_average,
            avg_cpu_percent=average_available([r.cpu_avg_percent for r in records]),
            peak_memory_mb=max(
                (r.memory_peak_mb for r in records if r.memory_peak_mb is not None),
                default=None,
            ),
            test_pass_rate=(
                round(sum(test_records) / len(test_records), 4)
                if test_records
                else None
            ),
            records=records,
        )

    def compare_approaches(
        self,
        summaries: List[EvaluationSummary],
    ) -> Dict[str, Any]:
        """
        Compare all approaches and return a structured comparison.
        Rankings are based on Top-1 Accuracy, with MRR as tiebreaker.
        """
        ranked = sorted(
            (summary for summary in summaries if summary.total_bugs > 0),
            key=lambda s: (s.top1_accuracy, s.mrr),
            reverse=True,
        )
        baseline = next((s for s in summaries if s.approach == LocalizationApproach.LLM_ONLY), None)
        paired = []
        if baseline:
            base = {r.bug_id: r for r in baseline.records}
            for candidate in summaries:
                if candidate is baseline:
                    continue
                current = {r.bug_id: r for r in candidate.records}
                pairs = [(base[key], current[key]) for key in sorted(base.keys() & current.keys())]
                if not pairs:
                    continue
                wins = sum(r.top1_correct and not l.top1_correct for l, r in pairs)
                losses = sum(l.top1_correct and not r.top1_correct for l, r in pairs)
                paired.append({
                    "baseline": baseline.approach.value, "candidate": candidate.approach.value,
                    "paired_cases": len(pairs), "wins": wins, "losses": losses,
                    "both_correct": sum(l.top1_correct and r.top1_correct for l, r in pairs),
                    "both_wrong": sum(not l.top1_correct and not r.top1_correct for l, r in pairs),
                    "top1_difference_pp": round(100*(wins-losses)/len(pairs), 4),
                    "mrr_difference": round(sum(r.reciprocal_rank-l.reciprocal_rank for l, r in pairs)/len(pairs), 4),
                })
        return {
            "paired": paired,
            "ranked": [
                {
                    "rank": i + 1,
                    "approach": s.approach.value,
                    "top1_accuracy": s.top1_accuracy,
                    "top3_accuracy": s.top3_accuracy,
                    "top5_accuracy": s.top5_accuracy,
                    "mrr": s.mrr,
                    "file_level_top1": s.file_level_top1,
                    "total_bugs": s.total_bugs,
                }
                for i, s in enumerate(ranked)
            ]
        }
