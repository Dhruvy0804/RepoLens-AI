"""
Main analysis pipeline orchestrator.

Execution order (important for Ollama single-threaded model):
  2A: Clone + parse  → collect RepoStats
  2B-non-LLM: Keyword + Structural (instant, no Ollama)
  2B-embed:   Build FAISS index with nomic-embed-text FIRST
  2B-llm:     LLM-Only localization (Ollama, one call)
  2B-rag:     RAG+LLM localization (Ollama, one call)
  2C:         Explanation (Ollama, one call)
  2D:         Fix generation (Ollama, one call)
  2E:         Verification (Docker, optional)

Running embed before any LLM call prevents Ollama deadlock when using
a single-threaded local model server.

DESIGN INVARIANTS:
  - Localization predictions recorded BEFORE explanation/fix.
  - Ground truth NEVER accessed here.
  - Original repository NEVER modified.
  - Repository code NEVER executed on host.
  - Test files are NEVER ranked as primary root cause.
"""
from __future__ import annotations
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Callable

from core.models import AnalysisResult, AnalysisStatus, LocalizationResult, PredictedLocation, RepoStats
from core.ingestion import clone_repository, scan_source_files, _detect_language
from core.parser import MultiFileParser
from localization import (
    KeywordSearchLocalizer,
    StructuralAnalysisLocalizer,
    LLMOnlyLocalizer,
    RAGLLMLocalizer,
)
from localization.embeddings import CodeVectorStore
from localization.file_classifier import is_test_file, is_source_file
from explanation import BugExplainer
from fix import FixGenerator
from verification import VerificationSandbox
from config.settings import settings
from core.context import clean_context
from localization.resource_monitor import run_with_resources

logger = logging.getLogger(__name__)


def _rank_primary_predictions(
    approach_results: list[Optional[LocalizationResult]],
) -> list[PredictedLocation]:
    """Rank source locations by reciprocal-rank consensus across approaches."""
    candidates: dict[tuple[str, str], dict] = {}
    for approach_index, localization in enumerate(approach_results):
        if not localization:
            continue
        for prediction in localization.predictions:
            if prediction.is_test_file:
                continue
            file_path = prediction.file.replace("\\", "/").strip("/").lower()
            key = (file_path, f"{prediction.class_name or ''}::{prediction.function}".lower())
            entry = candidates.setdefault(key, {
                "prediction": prediction,
                "score": 0.0,
                "support": 0,
                "best_rank": prediction.rank,
                "first_approach": approach_index,
            })
            entry["score"] += 1 / max(prediction.rank, 1)
            entry["support"] += 1
            if prediction.rank < entry["best_rank"]:
                entry["prediction"] = prediction
                entry["best_rank"] = prediction.rank

    ranked = sorted(
        candidates.values(),
        key=lambda entry: (
            -entry["score"],
            -entry["support"],
            entry["best_rank"],
            entry["first_approach"],
        ),
    )
    return [
        entry["prediction"].model_copy(update={"rank": rank})
        for rank, entry in enumerate(ranked, start=1)
    ]


def _build_repo_stats(
    repo_url: str,
    commit_hash: str,
    language: str,
    source_files: list,
    functions: list,
    indexed_chunks: int,
    repo_root: Path,
) -> RepoStats:
    """Collect repository statistics from scanned files and parsed functions."""
    source_count = sum(1 for f in source_files if is_source_file(str(f)))
    test_count   = sum(1 for f in source_files if is_test_file(str(f)))

    fn_files = {u.file_path for u in functions}
    class_names = {u.class_name for u in functions if u.class_name}
    all_deps: set = set()
    for u in functions:
        all_deps.update(u.calls)

    # Count languages by file extension
    lang_counts: dict[str, int] = {}
    for f in source_files:
        ext = Path(str(f)).suffix.lower()
        lang_counts[ext] = lang_counts.get(ext, 0) + 1

    return RepoStats(
        repo_url=repo_url,
        commit_hash=commit_hash,
        detected_language=language,
        total_files=len(source_files),
        source_files=source_count,
        test_files=test_count,
        total_functions=len(functions),
        total_classes=len(class_names),
        total_dependencies=len(all_deps),
        code_chunks=len(functions),
        indexed_chunks=indexed_chunks,
        languages=lang_counts,
    )


class BugLocalizerPipeline:

    def __init__(self):
        self._keyword_localizer    = KeywordSearchLocalizer()
        self._structural_localizer = StructuralAnalysisLocalizer()
        self._llm_only_localizer   = LLMOnlyLocalizer()
        self._explainer            = BugExplainer()
        self._fix_generator        = FixGenerator()
        self._sandbox              = VerificationSandbox()

    def analyze(
        self, repo_url: str, issue_text: str, issue_id: Optional[str] = None,
        run_verification: bool = True, top_k: Optional[int] = None,
        on_progress: Optional[Callable] = None, failure_logs: str = "",
        commit_sha: Optional[str] = None, base_commit_sha: Optional[str] = None,
        pr_number: Optional[int] = None, generate_regression_test: bool = False,
        test_command: Optional[str] = None,
        docker_image: Optional[str] = None, use_memory: bool = True, memory_store=None,
    ) -> AnalysisResult:
        from core.evidence import failure_evidence, issue_context
        from core.revisions import resolve_revision, inspect_changes
        from core.telemetry import AnalysisTrace
        from verification.regression import generate_regression_test as make_test

        analysis_id = str(uuid.uuid4())
        issue_id = issue_id or analysis_id[:8]
        top_k = top_k or settings.rag_top_k
        result = AnalysisResult(
            analysis_id=analysis_id, status=AnalysisStatus.RUNNING, repo_url=repo_url,
            commit_hash="", detected_language="", issue_description=issue_text,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        trace = AnalysisTrace(analysis_id, on_progress)
        vector_store = None
        approach_results = []
        parse_stats = {}
        try:
            try:
                revision = trace.run("revision", resolve_revision, repo_url, commit_sha, base_commit_sha, pr_number)
                result.repo_url = revision["repo_url"]
                selected = revision["requested_commit"]
                if selected:
                    local_path, commit_hash = trace.run("cloning", clone_repository, result.repo_url, selected)
                else:
                    local_path, commit_hash = trace.run("cloning", clone_repository, result.repo_url)
                result.commit_hash = commit_hash
                revision["head_commit"] = commit_hash

                def parse():
                    root = Path(local_path)
                    language = _detect_language(root)
                    files = scan_source_files(local_path, "mixed")
                    parser = MultiFileParser(language)
                    originals = parser.parse_repository(files, root)
                    parse_stats.update(parser.cache_stats)
                    units = [clean_context(u) for u in originals if is_source_file(u.file_path)]
                    if not units:
                        raise ValueError(f"Scanned {len(files)} supported files but found no production functions. Supported: Python, JavaScript, TypeScript, and JavaScript inside HTML script tags. Static HTML/CSS, test-only code, or unsupported syntax cannot be localized as functions.")
                    return language, files, originals, units

                language, source_files, originals, functions = trace.run("parsing", parse)
                result.detected_language = language
                result.revision = trace.run("change_analysis", inspect_changes, local_path, revision, functions)
                result.failure_evidence = failure_evidence(failure_logs, functions)
                analysis_issue = issue_context(issue_text, result.failure_evidence, result.revision)
            except Exception as exc:
                result.status = AnalysisStatus.FAILED
                result.error = str(exc)
                return result

            from core.memory import snapshot, recall, memory_context
            cached = None
            result.memory = {"enabled": False, "reused": False, "matches": [],
                             "note": "Repository memory is disabled for this analysis."}
            if use_memory and settings.enable_repository_memory and memory_store is not None:
                try:
                    current = snapshot(source_files, local_path, functions, issue_text, failure_logs,
                                       result.revision, top_k, commit_hash)
                    result.memory, cached = trace.run("memory_lookup", recall, memory_store,
                                                      result.repo_url, issue_text, current)
                    result.memory["snapshot"] = current
                except Exception as exc:
                    logger.warning("Memory lookup unavailable: %s", exc)
                    result.memory = {"enabled": False, "reused": False, "matches": [],
                                     "note": "Memory is unavailable; a fresh analysis was run."}
            llm_issue = issue_context(issue_text, result.failure_evidence, result.revision,
                                      memory_context(result.memory))
            if cached:
                result.memory["source_analysis_id"] = cached.analysis_id
                result.memory["note"] = "Reused findings for the same commit, source, report, evidence, and model settings. Requested tests run again."
                result.memory["previous_llm_tokens"] = cached.telemetry.get("total_llm_tokens", 0)
                for name in ("keyword", "structural", "llm_only", "rag_llm"):
                    loc = getattr(cached, name + "_result").model_copy(deep=True, update={
                        "issue_id": issue_id, "commit_hash": commit_hash, "latency_ms": 0,
                        "token_usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                        "resource_usage": None, "pipeline_stages": ["Reused from repository memory"],
                    })
                    setattr(result, name + "_result", loc)
                    approach_results.append(loc)
                result.primary_predictions = cached.primary_predictions
                result.bug_explanation = cached.bug_explanation
                result.proposed_fix = cached.proposed_fix
                result.repo_stats = _build_repo_stats(result.repo_url, commit_hash, language, source_files,
                                                       functions, 0, Path(local_path))
            else:
                for name, localizer in (("keyword", self._keyword_localizer), ("structural", self._structural_localizer)):
                    try:
                        loc = trace.run(name, localizer.localize, issue_id=issue_id, issue_text=analysis_issue,
                                        functions=functions, repo_url=result.repo_url, commit_hash=commit_hash, top_k=top_k)
                    except Exception as exc:
                        from core.models import LocalizationApproach
                        loc = LocalizationResult(approach=LocalizationApproach(name), issue_id=issue_id,
                                                 repository=result.repo_url, commit_hash=commit_hash,
                                                 status="API_ERROR", error=str(exc))
                    setattr(result, name + "_result", loc)
                    approach_results.append(loc)

                vector_store = CodeVectorStore(model_name=settings.embedding_model)
                try:
                    trace.run("embedding", vector_store.build, functions)
                except Exception as exc:
                    logger.error("Embedding failed: %s", exc)
                result.repo_stats = _build_repo_stats(
                    result.repo_url, commit_hash, language, source_files, functions, vector_store.size, Path(local_path),
                )
                for name, localizer in (("llm_only", self._llm_only_localizer),
                                        ("rag_llm", RAGLLMLocalizer(vector_store))):
                    try:
                        if name == "rag_llm" and vector_store.size == 0:
                            raise ValueError("Semantic index is unavailable.")
                        loc = trace.run(name, localizer.localize, issue_id=issue_id, issue_text=llm_issue,
                                        functions=functions, repo_url=result.repo_url, commit_hash=commit_hash, top_k=top_k)
                    except Exception as exc:
                        from core.models import LocalizationApproach
                        loc = LocalizationResult(approach=LocalizationApproach(name), issue_id=issue_id,
                                                 repository=result.repo_url, commit_hash=commit_hash,
                                                 status="API_ERROR", error=str(exc))
                    setattr(result, name + "_result", loc)
                    approach_results.append(loc)

                result.primary_predictions = _rank_primary_predictions(approach_results)
            if not result.primary_predictions:
                result.status = AnalysisStatus.FAILED
                result.error = "All localization approaches returned empty predictions."
                return result
            top = result.primary_predictions[0]
            if not cached:
                try:
                    result.bug_explanation = trace.run("explanation", self._explainer.explain,
                                                      issue_text=llm_issue, predictions=result.primary_predictions,
                                                      functions=functions)
                except Exception as exc:
                    logger.error("Explanation failed: %s", exc)
            if generate_regression_test:
                result.regression_test = trace.run("regression_test", make_test, llm_issue, top,
                                                   functions, local_path, analysis_id)
            if not cached:
                try:
                    result.proposed_fix = trace.run("fix", self._fix_generator.generate,
                                                   issue_text=llm_issue, top_prediction=top,
                                                   explanation=result.bug_explanation, functions=functions)
                except Exception as exc:
                    logger.error("Fix generation failed: %s", exc)
            if result.proposed_fix:
                original = next((u for u in originals if
                                 u.file_path.replace("\\\\", "/") == top.file.replace("\\\\", "/")
                                 and u.function_name == top.function and u.class_name == top.class_name), None)
                if original:
                    from fix.generator import _generate_diff
                    result.proposed_fix.current_code = original.source_code
                    result.proposed_fix.diff = _generate_diff(original.source_code, result.proposed_fix.proposed_code,
                                                             top.file, top.function)
                if run_verification:
                    result.verification = trace.run("verification", self._sandbox.verify,
                                                     repo_path=local_path, fix=result.proposed_fix,
                                                     language="python" if top.file.endswith(".py") else "javascript",
                                                     regression_test=result.regression_test,
                                                     test_command=test_command, docker_image=docker_image)
            result.warnings = [loc.approach.value + ": " + loc.status for loc in approach_results if loc.status != "SUCCESS"]
            if not result.bug_explanation:
                result.warnings.append("Bug explanation could not be generated.")
            if not result.proposed_fix:
                result.warnings.append("A proposed fix could not be generated.")
            result.status = AnalysisStatus.PARTIAL if result.warnings else AnalysisStatus.COMPLETED
            return result
        except Exception as exc:
            result.status = AnalysisStatus.FAILED
            result.error = str(exc)
            return result
        finally:
            result.telemetry = trace.finish(approach_results, getattr(vector_store, "cache_stats", None))
            result.telemetry["parse_cache"] = parse_stats
