"""Paired experiments: every requested case counts, including failed model calls."""
from __future__ import annotations
import hashlib
import importlib.metadata
import json
import logging
import platform
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from config.settings import settings
from core.context import clean_context
from core.ingestion import clone_repository, scan_source_files
from core.models import LocalizationApproach, LocalizationResult
from core.parser import MultiFileParser
from evaluation.metrics import EvaluationEngine, ranked_predictions
from localization import KeywordSearchLocalizer, StructuralAnalysisLocalizer, LLMOnlyLocalizer, RAGLLMLocalizer
from localization.embeddings import CodeVectorStore
from localization.file_classifier import is_source_file
from localization.prompts import PROMPT_VERSION
from localization.resource_monitor import run_with_resources

logger = logging.getLogger(__name__)


@dataclass
class BugEntry:
    bug_id: str
    repo_url: str
    issue_description: str
    ground_truth_file: str
    ground_truth_function: str
    category: str = ""
    difficulty: str = ""
    issue_quality: str = ""
    scope: str = ""
    issue_type: str = ""
    commit_hash: Optional[str] = None
    repo_path: Optional[str] = None
    source_sha256: Optional[str] = None
    failure_logs: str = ""


def _clean_dataset_path(path: str) -> str:
    path = path.strip()
    if len(path) >= 2 and path[0] in ("\"", "'") and path[-1] == path[0]:
        path = path[1:-1]
    if not path:
        raise ValueError("Enter the path to a labelled bug dataset JSON file.")
    return path


def load_bug_dataset(path: str, default_repo_url: Optional[str] = None) -> list[BugEntry]:
    path = _clean_dataset_path(path)
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if isinstance(raw, dict) and ("analysis_id" in raw or "primary_predictions" in raw):
        raise ValueError("This file is an exported analysis, not an evaluation dataset. Provide a JSON array of bug reports with independently confirmed ground_truth_file and ground_truth_function. To try the bundled example, use local_smoke_dataset.json.")
    if not isinstance(raw, list) or not raw:
        raise ValueError("Dataset must be a non-empty JSON array.")
    entries, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Every dataset entry must be an object.")
        values = {
            "bug_id": item.get("bug_id"),
            "repo_url": item.get("repo_url") or default_repo_url or "",
            "issue_description": item.get("issue_description") or item.get("issue_report"),
            "ground_truth_file": item.get("ground_truth_file") or item.get("root_cause_file"),
            "ground_truth_function": item.get("ground_truth_function") or item.get("root_cause_function"),
        }
        missing = [k for k, v in values.items() if k != "repo_url" and not v]
        if missing or not (values["repo_url"] or item.get("repo_path")):
            raise ValueError(f"Dataset entry {values['bug_id']}: missing {missing or ['repo_url or repo_path']}.")
        if values["bug_id"] in seen:
            raise ValueError(f"Duplicate bug_id: {values['bug_id']}")
        seen.add(values["bug_id"])
        local = item.get("repo_path")
        entries.append(BugEntry(
            **values, category=item.get("category", ""), difficulty=item.get("difficulty", ""),
            issue_quality=item.get("issue_quality") or item.get("issue_report_quality", ""),
            scope=item.get("scope", ""), issue_type=item.get("issue_type", ""),
            commit_hash=item.get("commit_hash"),
            repo_path=str((Path(path).resolve().parent / local).resolve()) if local else None,
            source_sha256=item.get("source_sha256"), failure_logs=item.get("failure_logs", ""),
        ))
    return entries


def dataset_metadata(path: str, default_repo_url: str = "") -> dict:
    path = _clean_dataset_path(path)
    entries = load_bug_dataset(path, default_repo_url)
    return {
        "name": Path(path).stem, "path": path, "total": len(entries),
        "repositories": sorted({e.repo_url or e.repo_path for e in entries}),
        "breakdowns": {d: dict(Counter(getattr(e, d) or "unspecified" for e in entries))
                       for d in ("category", "difficulty", "issue_quality", "scope")},
    }


class ExperimentRunner:
    def __init__(self, top_k: int = 5):
        if not 1 <= top_k <= 20:
            raise ValueError("top_k must be between 1 and 20.")
        self.top_k = top_k
        self._engine = EvaluationEngine()

    def run(self, dataset_path: str, approaches=None, default_repo_url=None, use_failure_logs=True) -> dict:
        dataset_path = _clean_dataset_path(dataset_path)
        approaches = list(dict.fromkeys(approaches if approaches is not None else [a.value for a in LocalizationApproach]))
        if not approaches or any(a not in {v.value for v in LocalizationApproach} for a in approaches):
            raise ValueError("Select one or more valid localization approaches.")
        dataset_bytes = Path(dataset_path).read_bytes()
        dataset = load_bug_dataset(dataset_path, default_repo_url)
        input_counts = Counter((bug.repo_path or bug.repo_url, bug.commit_hash, bug.source_sha256,
                                " ".join(bug.issue_description.lower().split()),
                                bug.failure_logs if use_failure_logs else "") for bug in dataset)
        duplicate_inputs = sum(count-1 for count in input_counts.values())
        repositories, preparation_errors, rag, index_builds = {}, {}, {}, []
        records = {a: [] for a in approaches}
        runs, failures, repository_info = [], [], []
        started = time.perf_counter()
        backend_root = Path(__file__).resolve().parent.parent
        implementation = hashlib.sha256()
        implementation_files = list(backend_root.glob("*.py"))
        for directory in backend_root.iterdir():
            if directory.is_dir() and (directory / "__init__.py").exists():
                implementation_files.extend(directory.rglob("*.py"))
        for file in sorted(implementation_files):
            implementation.update(file.relative_to(backend_root).as_posix().encode())
            implementation.update(file.read_bytes())
        configuration = {
            "implementation_sha256": implementation.hexdigest(),
            "dataset_path": str(Path(dataset_path).resolve()),
            "dataset_sha256": hashlib.sha256(dataset_bytes).hexdigest(),
            "dataset": json.loads(dataset_bytes.decode("utf-8-sig")), "top_k": self.top_k,
            "llm_provider": settings.llm_provider, "llm_model": settings.llm_model,
            "embedding_model": settings.embedding_model, "prompt_version": PROMPT_VERSION,
            "metrics_version": "2.0", "repository_memory": False,
            "use_failure_logs": use_failure_logs, "temperature": 0, "llm_max_tokens": settings.llm_max_tokens,
            "context_max_chars": settings.context_max_chars,
            "code_sample_max_functions": settings.code_sample_max_functions,
            "code_sample_function_chars": settings.code_sample_function_chars, "rag_chunk_chars": settings.rag_chunk_chars,
            "rag_context_chunks": settings.rag_context_chunks, "dependency_chunks": settings.dependency_chunks,
            "python": platform.python_version(), "platform": platform.platform(),
            "packages": {n: importlib.metadata.version(n) for n in ("fastapi", "pydantic", "pydantic-settings", "numpy", "faiss-cpu", "sentence-transformers", "torch", "openai", "anthropic", "httpx", "pygments", "GitPython", "sqlalchemy", "psutil")},
            "source_policy": "All supported languages; source functions only; comments/docstrings masked.",
            "failure_policy": "Every requested bug/approach pair counts; failures are misses.",
            "latency_policy": "Per-issue localization; index build recorded separately.",
            "resource_policy": "Backend process only; model server and GPU excluded.",
        }
        for bug in dataset:
            if not use_failure_logs:
                from dataclasses import replace
                bug = replace(bug, failure_logs="")
            logger.info("Processing %s", bug.bug_id)
            key = (bug.repo_path or bug.repo_url, bug.commit_hash)
            functions, commit, preparation_error = [], bug.commit_hash or "", None
            try:
                if key in preparation_errors:
                    raise ValueError(preparation_errors[key])
                if key not in repositories:
                    try:
                        if bug.repo_path:
                            root = Path(bug.repo_path)
                            if bug.commit_hash:
                                from git import Repo
                                actual_commit = Repo(root, search_parent_directories=True).head.commit.hexsha
                                if actual_commit != bug.commit_hash:
                                    raise ValueError("Local Git revision differs from the dataset commit.")
                                commit = actual_commit
                            if not root.is_dir():
                                raise ValueError(f"Local source directory not found: {root}")
                        else:
                            root_path, commit = clone_repository(bug.repo_url, bug.commit_hash)
                            root = Path(root_path)
                        files = scan_source_files(str(root), "mixed")
                        digest = hashlib.sha256()
                        for file in files:
                            relative, content = file.relative_to(root).as_posix().encode(), file.read_bytes()
                            digest.update(len(relative).to_bytes(8, "big") + relative)
                            digest.update(len(content).to_bytes(8, "big") + content)
                        source_hash = digest.hexdigest()
                        if bug.source_sha256 and source_hash != bug.source_sha256:
                            raise ValueError("Source SHA256 differs from the pinned dataset snapshot.")
                        functions = [clean_context(u) for u in MultiFileParser("mixed").parse_repository(files, root)
                                     if is_source_file(u.file_path)]
                        if not functions:
                            raise ValueError("No supported production functions parsed.")
                        repositories[key] = (functions, commit, source_hash)
                        repository_info.append({
                            "repository": bug.repo_url or bug.repo_path, "commit_hash": commit or None,
                            "source_sha256": source_hash, "functions": len(functions), "files": len(files),
                            "pinned": bool(bug.source_sha256 if bug.repo_path else bug.commit_hash or bug.source_sha256),
                        })
                    except Exception as exc:
                        preparation_errors[key] = str(exc)
                        raise
                functions, commit, source_hash = repositories[key]
                if bug.source_sha256 and source_hash != bug.source_sha256:
                    raise ValueError("Source SHA256 differs from this entry's pinned snapshot.")
                # Coverage validation never selects the context supplied to a model.
                expected = bug.ground_truth_file.replace("\\", "/").removeprefix("./")
                targets = [u for u in functions if u.file_path.replace("\\", "/") == expected
                           and bug.ground_truth_function in (u.function_name, u.qualified_name)]
                if len(targets) != 1:
                    raise ValueError("Dataset target must identify exactly one parsed source function at this snapshot; use Class.method for ambiguous names.")
            except Exception as exc:
                preparation_error = str(exc)
            for approach in approaches:
                call_start = time.perf_counter()
                try:
                    if preparation_error:
                        raise ValueError(preparation_error)
                    if approach == "rag_llm" and key not in rag:
                        store = CodeVectorStore()
                        index_start = time.perf_counter()
                        store.build(functions)
                        rag[key] = RAGLLMLocalizer(store)
                        index_builds.append({
                            "repository": bug.repo_url or bug.repo_path, "commit_hash": commit or None,
                            "embedding_model": store.actual_model_used, "backend": store.backend_used,
                            "latency_ms": (time.perf_counter() - index_start) * 1000, "chunks": store.size,
                            "cache": store.cache_stats,
                        })
                    call_start = time.perf_counter()
                    loc, resources = run_with_resources(self._run_approach, approach, bug, functions, commit, rag.get(key))
                    if loc.latency_ms is None:
                        loc.latency_ms = (time.perf_counter() - call_start) * 1000
                    loc.resource_usage = resources
                except Exception as exc:
                    loc = LocalizationResult(
                        approach=LocalizationApproach(approach), issue_id=bug.bug_id,
                        repository=bug.repo_url or bug.repo_path, commit_hash=commit,
                        status="PREPARATION_ERROR" if preparation_error else "API_ERROR",
                        error=str(exc), latency_ms=(time.perf_counter() - call_start) * 1000,
                    )
                predictions = ranked_predictions(loc.predictions, self.top_k) if loc.status == "SUCCESS" else []
                loc.predictions = predictions
                record = self._engine.evaluate_single(
                    bug_id=bug.bug_id, approach=loc.approach, predictions=predictions,
                    ground_truth_file=bug.ground_truth_file, ground_truth_function=bug.ground_truth_function,
                    category=bug.category, difficulty=bug.difficulty, issue_quality=bug.issue_quality,
                    scope=bug.scope, issue_type=bug.issue_type,
                    retrieved_chunks=loc.retrieved_chunk_details[:self.top_k] if "vector_retrieval" in loc.pipeline_stages else None,
                    rejected_prediction_count=len(loc.rejected_predictions), latency_ms=loc.latency_ms,
                    token_count=(loc.token_usage or {}).get("total_tokens"),
                    cpu_avg_percent=(loc.resource_usage or {}).get("cpu_avg_percent"),
                    memory_peak_mb=(loc.resource_usage or {}).get("memory_rss_mb_peak"),
                    run_status=loc.status, top_k=self.top_k,
                )
                records[approach].append(record)
                runs.append(loc.model_dump(mode="json"))
                if not record.top1_correct:
                    failures.append({
                        "bug_id": bug.bug_id, "approach": approach, "issue": bug.issue_description,
                        "expected_file": bug.ground_truth_file, "expected_function": bug.ground_truth_function,
                        "predictions": [p.model_dump(mode="json") for p in predictions],
                        "type": loc.status if loc.status != "SUCCESS" else (
                            "retrieval_miss" if record.retrieval_hit is False else "ranking_miss"),
                        "error": loc.error, "top5_correct": record.top5_correct, "retrieval_hit": record.retrieval_hit,
                    })
        summaries = [self._engine.summarize(LocalizationApproach(a), records[a]) for a in approaches]
        successful = sum(r["status"] == "SUCCESS" for r in runs)
        interpretation = [f"{len(failures)} bug/approach pairs missed the correct top-1 location, including execution failures."]
        if duplicate_inputs:
            interpretation.append(f"{duplicate_inputs} duplicate-input cases have distinct IDs; they remain in counts but are not independent evidence.")
        if "llm_only" in records and "rag_llm" in records:
            pairs = list(zip(records["llm_only"], records["rag_llm"]))
            wins = sum(r.top1_correct and not l.top1_correct for l, r in pairs)
            losses = sum(l.top1_correct and not r.top1_correct for l, r in pairs)
            interpretation.append(f"Paired RAG vs LLM-only: {wins} RAG wins, {losses} LLM-only wins, {len(pairs)-wins-losses} ties.")
        interpretation.append("A small synthetic dataset or failed model calls cannot establish general superiority; inspect failures and repeat on independent bugs.")
        return {
            "experiment_id": str(uuid.uuid4()), "timestamp": datetime.now(timezone.utc).isoformat(),
            "status": "failed" if successful == 0 else "partial" if successful < len(runs) else "completed",
            "total_bugs": len(dataset), "evaluated_bugs": len(dataset), "approaches_run": approaches,
            "configuration": configuration, "repositories": repository_info,
            "dataset_quality": {"unique_inputs": len(input_counts), "duplicate_input_cases": duplicate_inputs,
                                "note": "Confidence intervals assume independent cases; bugs from one repository may be correlated."},
            "summaries": [s.model_dump(mode="json") for s in summaries],
            "comparison": self._engine.compare_approaches(summaries),
            "breakdowns": {d: {
                v: {a: self._engine.summarize(LocalizationApproach(a), [
                    r for r in records[a] if (getattr(r, d) or "unspecified") == v
                ]).model_dump(mode="json", exclude={"records"}) for a in approaches}
                for v in sorted({getattr(b, d) or "unspecified" for b in dataset})
            } for d in ("category", "difficulty", "issue_quality", "scope")},
            "runs": runs, "failures": failures, "successful_runs": successful, "total_runs": len(runs),
            "duration_seconds": time.perf_counter() - started, "index_builds": index_builds,
            "interpretation": interpretation,
        }

    def _run_approach(self, approach, bug, functions, commit, rag):
        classes = {"keyword": KeywordSearchLocalizer, "structural": StructuralAnalysisLocalizer,
                   "llm_only": LLMOnlyLocalizer}
        localizer = rag if approach == "rag_llm" else classes[approach]()
        from core.evidence import failure_evidence, issue_context
        context = issue_context(bug.issue_description, failure_evidence(bug.failure_logs, functions), {})
        return localizer.localize(
            issue_id=bug.bug_id, issue_text=context, functions=functions,
            repo_url=bug.repo_url or bug.repo_path, commit_hash=commit, top_k=self.top_k,
        )
