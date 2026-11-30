"""
FastAPI route definitions — Phase 2.
"""
from __future__ import annotations
import json
import logging
import uuid
import secrets
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Header, Query
from sqlalchemy.orm import Session

from api.schemas import (
    AnalyzeRequest,
    PRReviewRequest,
    AnalysisResponse,
    ApproachResultSummary,
    ApproachResultDetail,
    RepoStatsResponse,
    RetrievedChunkResponse,
    HealthResponse,
    HistoryItem,
    EvaluationSummaryResponse,
    EvaluationPreviewResponse,
    RunExperimentRequest,
    GenerateFixRequest,
    ExperimentStatusResponse,
)
from config.settings import settings
from core.models import AnalysisResult, LocalizationResult
from pipeline import BugLocalizerPipeline
from storage.database import Database, get_db

logger = logging.getLogger(__name__)
router = APIRouter()

_pipeline = BugLocalizerPipeline()


@router.post("/pull-requests/review")
def review_pr(request: PRReviewRequest):
    from core.pr_review import review_pull_request, ReviewOutputError
    from pydantic import ValidationError
    try:
        return review_pull_request(request.pr_url, request.instructions)
    except ReviewOutputError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=502, detail="The model returned an invalid review. Please retry.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Pull request review failed")
        raise HTTPException(status_code=502, detail="PR review failed. Check GitHub access, Git connectivity and the configured model, then retry.") from exc


def _loc_to_detail(approach_str: str, loc: LocalizationResult | None) -> ApproachResultDetail:
    """Build a full ApproachResultDetail from a LocalizationResult."""
    if not loc:
        return ApproachResultDetail(
            approach=approach_str,
            status="EMPTY_RESPONSE",
            error="Not run",
        )
    top = loc.predictions[0] if loc.predictions else None
    # Primary (source file) predictions only for top-5 display
    primary_preds = [p for p in loc.predictions if not p.is_test_file]
    top5 = [p.model_dump() for p in primary_preds[:5]]

    chunk_details = [
        RetrievedChunkResponse(
            chunk_id=c.chunk_id,
            file=c.file,
            function=c.function,
            class_name=c.class_name,
            line_start=c.line_start,
            line_end=c.line_end,
            similarity_score=c.similarity_score,
            code_preview=c.code_preview,
        )
        for c in loc.retrieved_chunk_details
    ]

    return ApproachResultDetail(
        approach=approach_str,
        status=loc.status,
        latency_ms=loc.latency_ms,
        top_prediction_file=top.file if top and not top.is_test_file else None,
        top_prediction_function=top.function if top and not top.is_test_file else None,
        top_prediction_rank=top.rank if top and not top.is_test_file else None,
        evidence_strength=top.evidence_strength.value if top and not top.is_test_file else None,
        top5_predictions=top5,
        retrieved_chunk_details=chunk_details,
        pipeline_stages=loc.pipeline_stages,
        context_size_chars=loc.context_size_chars, context_coverage=loc.context_coverage,
        token_usage=loc.token_usage,
        model=loc.model,
        embedding_model=loc.embedding_model,
        num_source_predictions=len(primary_preds),
        num_test_predictions=sum(p.is_test_file for p in loc.predictions),
        error=loc.error,
        resource_usage=loc.resource_usage,
        rejected_predictions=loc.rejected_predictions,
    )


def _result_to_response(result: AnalysisResult) -> AnalysisResponse:
    """Convert internal AnalysisResult to API response schema."""

    def _pred_list(loc_result):
        if not loc_result:
            return []
        return [p.model_dump() for p in loc_result.predictions]

    def _summary(approach_str, loc_result) -> ApproachResultSummary:
        if not loc_result:
            return ApproachResultSummary(approach=approach_str, error="Not run")
        top = next((p for p in loc_result.predictions if not p.is_test_file), None)
        return ApproachResultSummary(
            approach=approach_str,
            top_prediction_file=top.file if top else None,
            top_prediction_function=top.function if top else None,
            top_prediction_rank=top.rank if top else None,
            evidence_strength=top.evidence_strength.value if top else None,
            latency_ms=loc_result.latency_ms,
            error=loc_result.error,
        )

    # RepoStats
    repo_stats_resp: RepoStatsResponse | None = None
    if result.repo_stats:
        rs = result.repo_stats
        repo_stats_resp = RepoStatsResponse(
            repo_url=rs.repo_url,
            commit_hash=rs.commit_hash,
            detected_language=rs.detected_language,
            total_files=rs.total_files,
            source_files=rs.source_files,
            test_files=rs.test_files,
            total_functions=rs.total_functions,
            total_classes=rs.total_classes,
            total_dependencies=rs.total_dependencies,
            code_chunks=rs.code_chunks,
            indexed_chunks=rs.indexed_chunks,
            languages=rs.languages,
        )

    # RAG retrieved chunks
    rag_chunks: list[RetrievedChunkResponse] = []
    if result.rag_llm_result:
        rag_chunks = [
            RetrievedChunkResponse(
                chunk_id=c.chunk_id,
                file=c.file,
                function=c.function,
                class_name=c.class_name,
                line_start=c.line_start,
                line_end=c.line_end,
                similarity_score=c.similarity_score,
                code_preview=c.code_preview,
            )
            for c in result.rag_llm_result.retrieved_chunk_details
        ]

    return AnalysisResponse(
        analysis_id=result.analysis_id,
        status=result.status.value,
        repo_url=result.repo_url,
        commit_hash=result.commit_hash,
        detected_language=result.detected_language,
        issue_description=result.issue_description,
        timestamp=result.timestamp,
        repo_stats=repo_stats_resp,
        approach_summaries=[
            _summary("keyword",    result.keyword_result),
            _summary("structural", result.structural_result),
            _summary("llm_only",   result.llm_only_result),
            _summary("rag_llm",    result.rag_llm_result),
        ],
        approach_details=[
            _loc_to_detail("keyword",    result.keyword_result),
            _loc_to_detail("structural", result.structural_result),
            _loc_to_detail("llm_only",   result.llm_only_result),
            _loc_to_detail("rag_llm",    result.rag_llm_result),
        ],
        primary_predictions=[p.model_dump() for p in result.primary_predictions],
        keyword_predictions=_pred_list(result.keyword_result),
        structural_predictions=_pred_list(result.structural_result),
        llm_only_predictions=_pred_list(result.llm_only_result),
        rag_llm_predictions=_pred_list(result.rag_llm_result),
        rag_retrieved_chunks=rag_chunks,
        bug_explanation=result.bug_explanation.model_dump() if result.bug_explanation else None,
        proposed_fix=result.proposed_fix.model_dump() if result.proposed_fix else None,
        verification=result.verification.model_dump() if result.verification else None,
        error=result.error,
        failure_evidence=result.failure_evidence, revision=result.revision,
        regression_test=result.regression_test, telemetry=result.telemetry, memory=result.memory, warnings=result.warnings,
    )


@router.get("/health", response_model=HealthResponse)
def health():
    return HealthResponse(
        llm_provider=settings.llm_provider,
        embedding_model=settings.embedding_model,
    )


def _analysis_kwargs(request: AnalyzeRequest) -> dict:
    values = request.model_dump(exclude={"issue_description", "rag_top_k"})
    return {**values, "issue_text": request.issue_description, "top_k": request.rag_top_k}


@router.post("/ci/analyze", response_model=AnalysisResponse)
def analyze_ci(request: AnalyzeRequest, authorization: str | None = Header(default=None),
               db: Session = Depends(get_db)):
    if not settings.ci_api_token:
        raise HTTPException(status_code=503, detail="CI integration is disabled until CI_API_TOKEN is configured.")
    expected = "Bearer " + settings.ci_api_token
    if not authorization or not secrets.compare_digest(authorization, expected):
        raise HTTPException(status_code=401, detail="Invalid CI API token.")
    return analyze_repository(request, db)


@router.get("/observability")
def observability(limit: int = Query(default=50, ge=1, le=500), db: Session = Depends(get_db)):
    return Database(db).observability(limit)


@router.post("/repositories/analyze", response_model=AnalysisResponse)
def analyze_repository(
    request: AnalyzeRequest,
    db: Session = Depends(get_db),
):
    """
    Full analysis pipeline:
    Clone → Parse → Localize (4 approaches) → Explain → Fix → Verify
    """
    result = _pipeline.analyze(**_analysis_kwargs(request), memory_store=Database(db))

    try:
        database = Database(db)
        database.save_analysis(result.analysis_id, result.model_dump())
    except Exception as exc:
        logger.error("Failed to save analysis: %s", exc)

    return _result_to_response(result)


@router.get("/analysis/{analysis_id}", response_model=AnalysisResponse)
def get_analysis(analysis_id: str, db: Session = Depends(get_db)):
    database = Database(db)
    data = database.get_analysis(analysis_id)
    if not data:
        raise HTTPException(status_code=404, detail=f"Analysis {analysis_id!r} not found.")
    result = AnalysisResult(**data)
    return _result_to_response(result)


@router.get("/history", response_model=List[HistoryItem])
def list_history(limit: int = 50, db: Session = Depends(get_db)):
    database = Database(db)
    rows = database.list_analyses(limit=limit)
    return [HistoryItem(**row) for row in rows]


@router.delete("/history")
def clear_history(db: Session = Depends(get_db)):
    try:
        return Database(db).clear_history()
    except Exception:
        logger.exception("Failed to clear analysis history")
        raise HTTPException(status_code=500, detail="History could not be cleared. Please try again.")


@router.get("/evaluation/summary", response_model=List[EvaluationSummaryResponse])
def evaluation_summary(db: Session = Depends(get_db)):
    """Returns real evaluation summaries from completed experiments."""
    latest = Database(db).get_experiment_run()
    return latest.get("summaries", []) if latest else []


@router.get("/evaluation/memory")
def memory_evaluation(limit: int = Query(default=200, ge=1, le=2000), db: Session = Depends(get_db)):
    return Database(db).memory_evaluation(limit)


@router.get("/evaluation/preview", response_model=EvaluationPreviewResponse)
def evaluation_preview(db: Session = Depends(get_db)):
    """Return the persisted illustrative metrics used before a real experiment."""
    return {"summaries": [], "breakdowns": {}}


@router.get("/configuration")
def configuration():
    from evaluation.experiment_runner import dataset_metadata
    from localization.prompts import PROMPT_VERSION
    import platform
    data = {
        "llm_provider": settings.llm_provider, "llm_model": settings.llm_model,
        "embedding_model": settings.embedding_model, "rag_top_k": settings.rag_top_k,
        "default_dataset_path": settings.default_dataset_path,
        "default_repo_url": settings.default_repo_url,
        "prompt_version": PROMPT_VERSION, "python": platform.python_version(),
        "platform": platform.platform(), "verification_enabled": settings.enable_docker_verification,
        "index_cache_enabled": settings.enable_index_cache,
        "repository_memory_enabled": settings.enable_repository_memory,
        "ci_enabled": bool(settings.ci_api_token), "failure_log_max_chars": settings.failure_log_max_chars,
    }
    if settings.default_dataset_path:
        try:
            data["dataset"] = dataset_metadata(settings.default_dataset_path, settings.default_repo_url)
        except (ValueError, OSError) as exc:
            data["dataset_error"] = str(exc)
    return data


@router.post("/datasets/inspect")
def inspect_dataset(request: RunExperimentRequest):
    from evaluation.experiment_runner import dataset_metadata
    try:
        return dataset_metadata(request.bug_dataset_path, request.repo_url)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _experiment_response(result):
    return ExperimentStatusResponse(
        experiment_id=result["experiment_id"], status=result["status"],
        total_bugs=result["total_bugs"], completed_bugs=result.get("evaluated_bugs", 0), results=result,
    )


@router.get("/experiments/latest", response_model=ExperimentStatusResponse)
def latest_experiment(db: Session = Depends(get_db)):
    result = Database(db).get_experiment_run()
    if not result:
        raise HTTPException(status_code=404, detail="No saved experiments.")
    return _experiment_response(result)


@router.post("/experiments/run", response_model=ExperimentStatusResponse)
def run_experiment(request: RunExperimentRequest, db: Session = Depends(get_db)):
    """
    Run evaluation experiment synchronously.
    Ground truth accessed ONLY here, after predictions are generated.
    """
    from pathlib import Path
    from evaluation.experiment_runner import ExperimentRunner

    dataset_path = Path(request.bug_dataset_path)
    if not dataset_path.exists():
        raise HTTPException(status_code=400, detail=f"Dataset file not found: {dataset_path}")

    try:
        runner = ExperimentRunner(top_k=request.top_k)
        results = runner.run(
            dataset_path=str(dataset_path),
            approaches=request.approaches,
            default_repo_url=request.repo_url, use_failure_logs=request.use_failure_logs,
        )
        Database(db).save_experiment_run(results)
        return _experiment_response(results)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Experiment failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"Experiment failed: {exc}")


@router.get("/experiments/{experiment_id}", response_model=ExperimentStatusResponse)
def get_experiment(experiment_id: str, db: Session = Depends(get_db)):
    result = Database(db).get_experiment_run(experiment_id)
    if not result:
        raise HTTPException(status_code=404, detail="Experiment not found.")
    return _experiment_response(result)
