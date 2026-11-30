"""
Approach C — LLM Without RAG.

The LLM receives the issue + a controlled sample of SOURCE-ONLY repository code.
No FAISS vector retrieval is used — this measures pure LLM reasoning capability.

Predictions use exact repository paths and unambiguous function names.
Malformed JSON is reported as a parsing failure; prose is not converted into guesses.
"""
from __future__ import annotations
import hashlib
import logging
import re
import time
from typing import List, Optional, Tuple

from core.models import (
    FunctionUnit,
    LocalizationApproach,
    LocalizationResult,
    PredictedLocation,
    EvidenceStrength,
)
from localization.llm_client import get_llm_client
from localization.json_response import extract_json_object as _try_extract_json
from localization.prompts import LLM_ONLY_SYSTEM, LLM_ONLY_USER, PROMPT_VERSION
from localization.file_classifier import is_source_file, is_test_file
from config.settings import settings

logger = logging.getLogger(__name__)

MAX_SAMPLE_CHARS      = settings.context_max_chars
MAX_VERBATIM_FUNCTIONS = settings.code_sample_max_functions


# ---------------------------------------------------------------------------
# Path normalisation helpers
# ---------------------------------------------------------------------------

def _build_lookup_index(functions: List[FunctionUnit]) -> dict:
    """Index every parsed function without collapsing same-name methods."""
    return {u.chunk_id: u for u in functions}


def _lookup_unit(
    file_pred: str,
    fn_pred: str,
    index: dict,
) -> Optional[FunctionUnit]:
    """Resolve exact canonical paths and unambiguous function names."""
    norm_file = file_pred.replace("\\", "/").removeprefix("./").strip("/")
    matches = {
        u.chunk_id: u for u in index.values()
        if u.file_path.replace("\\", "/").removeprefix("./") == norm_file
        and fn_pred.strip() in (u.function_name, u.qualified_name)
    }
    return next(iter(matches.values())) if len(matches) == 1 else None


# ---------------------------------------------------------------------------
# Code sample builder
# ---------------------------------------------------------------------------

def _build_code_sample(functions: List[FunctionUnit], max_chars: int = MAX_SAMPLE_CHARS) -> Tuple[str, int]:
    """
    Build a controlled sample of SOURCE-ONLY repository code.
    Paths are always shown as forward-slash so the LLM produces consistent output.
    Returns (sample_text, context_size_chars).
    """
    source_fns = [u for u in functions if is_source_file(u.file_path)]
    if not source_fns:
        source_fns = functions

    lines: List[str] = []
    total = 0

    for i, unit in enumerate(source_fns):
        # Always use forward slashes in prompt
        fwd_path = unit.file_path.replace("\\", "/")

        if i < MAX_VERBATIM_FUNCTIONS:
            snippet = (
                f"# FILE: {fwd_path}\n"
                f"# Function: {unit.qualified_name}\n"
                f"# Lines {unit.start_line}-{unit.end_line}\n"
                f"{unit.source_code[:settings.code_sample_function_chars]}\n"
            )
        else:
            snippet = f"# FILE: {fwd_path} | def {unit.function_name}() line {unit.start_line}\n"

        if total + len(snippet) > max_chars:
            lines.append(f"# ... ({len(source_fns) - i} more functions omitted)")
            break
        lines.append(snippet)
        total += len(snippet)

    sample = "\n".join(lines)[:max_chars]
    return sample, len(sample)


# ---------------------------------------------------------------------------
# JSON extraction helpers
# ---------------------------------------------------------------------------

def _parse_and_validate_predictions(
    raw: dict,
    functions: List[FunctionUnit],
) -> Tuple[List[PredictedLocation], List[dict]]:
    """
    Parse LLM JSON predictions and validate against real repository.

    Returns:
        (valid_predictions, rejected_items)
        - valid_predictions: matched and resolved against actual functions
        - rejected_items: list of dicts with reason, for research integrity reporting
    """
    index  = _build_lookup_index(functions)
    raw_preds = raw.get("predictions", []) if isinstance(raw, dict) else []
    if not isinstance(raw_preds, list):
        raw_preds = []

    valid:    List[PredictedLocation] = []
    rejected: List[dict] = []

    seen = set()
    for item in raw_preds:
        if not isinstance(item, dict):
            rejected.append({"item": str(item), "reason": "not a dict"})
            continue

        file_pred = str(item.get("file", "")).strip()
        fn_pred   = str(item.get("function", "")).strip()

        if not file_pred or not fn_pred:
            rejected.append({
                "file": file_pred, "function": fn_pred,
                "reason": "empty file or function field",
            })
            continue

        unit = _lookup_unit(file_pred, fn_pred, index)

        if unit is None:
            # Record rejection with full details for research reporting
            rejected.append({
                "file": file_pred,
                "function": fn_pred,
                "reason": f"not an exact unambiguous file/function in the supplied source index",
                "llm_line_start": item.get("line_start"),
                "llm_line_end": item.get("line_end"),
            })
            logger.warning(
                "[LLM-Only] REJECTED: file=%r fn=%r — no exact matching function in repo index",
                file_pred, fn_pred,
            )
            continue

        if unit.chunk_id in seen:
            rejected.append({"file": file_pred, "function": fn_pred, "reason": "duplicate prediction"})
            continue
        seen.add(unit.chunk_id)
        strength_raw = item.get("evidence_strength", item.get("confidence", "Low"))
        try:
            strength = EvidenceStrength(str(strength_raw).capitalize())
        except ValueError:
            strength = EvidenceStrength.LOW

        is_test = is_test_file(unit.file_path)
        ctype   = "supporting_evidence" if is_test else "primary"

        valid.append(PredictedLocation(
            rank=len(valid) + 1,
            file=unit.file_path.replace("\\", "/"),   # canonical forward-slash
            function=unit.function_name,
            class_name=unit.class_name,
            line_start=unit.start_line,
            line_end=unit.end_line,
            reason=item.get("reason", item.get("reasoning", "")),
            evidence_strength=strength,
            source_code=unit.source_code,
            is_test_file=is_test,
            candidate_type=ctype,
        ))
        logger.info(
            "[LLM-Only] VALIDATED: %s :: %s (L%d–%d)",
            unit.file_path, unit.function_name, unit.start_line, unit.end_line,
        )

    # Sort: primary first, then supporting
    valid.sort(key=lambda p: (1 if p.is_test_file else 0, p.rank))
    for i, pred in enumerate(valid, start=1):
        pred.rank = i

    return valid, rejected


# ---------------------------------------------------------------------------
# Localizer
# ---------------------------------------------------------------------------

class LLMOnlyLocalizer:
    """
    Approach C: LLM localization without RAG.
    Source-only code sample — no vector retrieval.
    """

    def localize(
        self,
        issue_id: str,
        issue_text: str,
        functions: List[FunctionUnit],
        repo_url: str,
        commit_hash: str,
        top_k: int = 5,
    ) -> LocalizationResult:
        start  = time.perf_counter()
        stages: List[str] = []

        client = get_llm_client()
        stages.append("context_selection")

        code_sample, context_size = _build_code_sample(functions)
        source_count = sum(1 for u in functions if is_source_file(u.file_path))
        offered = [u for u in functions if f"# FILE: {u.file_path.replace(chr(92), '/')}\n# Function: {u.qualified_name}\n" in code_sample]
        coverage = {"available_functions": source_count, "included_functions": len(offered),
                    "omitted_functions": source_count - len(offered)}

        stages.append("prompt_built")

        logger.info(
            "[LLM-Only] Sending %d chars to LLM (%d source functions)",
            context_size, source_count,
        )

        user_prompt = LLM_ONLY_USER.format(
            issue_text=issue_text,
            repo_url=repo_url,
            commit_hash=commit_hash,
            code_sample=code_sample,
            source_file_count=len(offered),
        )

        user_prompt += "\nValid file/function pairs (copy exactly; do not invent paths):\n" + "\n".join(
            u.file_path.replace(chr(92), '/') + " :: " + u.qualified_name for u in offered)

        # ── LLM call ─────────────────────────────────────────────────
        try:
            raw_text, usage = client.complete(
                system_prompt=LLM_ONLY_SYSTEM,
                user_prompt=user_prompt,
                max_tokens=settings.llm_max_tokens,   # a 5-prediction JSON is ~200-300 tokens; 400 gives headroom
                temperature=0.0,
                response_schema={"type":"object","properties":{"predictions":{"type":"array","maxItems":5,
                    "items":{"type":"object","properties":{
                        "file":{"type":"string","enum":sorted({u.file_path.replace(chr(92), '/') for u in offered})},
                        "function":{"type":"string","enum":sorted({u.qualified_name for u in offered})},
                        "reason":{"type":"string"}},"required":["file","function","reason"],"additionalProperties":False}}},
                    "required":["predictions"],"additionalProperties":False} if offered else None,
            )
            stages.append("llm_response_received")
            logger.info("[LLM-Only] Raw response (%d chars): %s", len(raw_text), raw_text[:400])
        except Exception as exc:
            elapsed = (time.perf_counter() - start) * 1000
            err_str = str(exc)
            status  = "TIMEOUT" if "timeout" in err_str.lower() else "API_ERROR"
            logger.error("[LLM-Only] LLM call failed (%s): %s", status, exc)
            return LocalizationResult(
                approach=LocalizationApproach.LLM_ONLY,
                issue_id=issue_id, repository=repo_url, commit_hash=commit_hash,
                predictions=[], model=settings.llm_model,
                prompt_version=PROMPT_VERSION, latency_ms=elapsed,
                status=status, error=str(exc),
                raw_response=locals().get("raw_text"),
                prompt_sha256=hashlib.sha256((LLM_ONLY_SYSTEM + user_prompt).encode()).hexdigest() if "user_prompt" in locals() else None,
                pipeline_stages=stages, context_size_chars=context_size, context_coverage=coverage,
            )

        # ── Parse ────────────────────────────────────────────────────
        stages.append("parsing")
        raw_dict = _try_extract_json(raw_text)

        if not isinstance(raw_dict, dict) or not isinstance(raw_dict.get("predictions"), list):
            return LocalizationResult(
                approach=LocalizationApproach.LLM_ONLY, issue_id=issue_id,
                repository=repo_url, commit_hash=commit_hash, model=settings.llm_model,
                status="PARSING_ERROR", error="The model did not return a complete JSON object with a predictions array. Retry the analysis; truncated replies may need a larger LLM_MAX_TOKENS setting.",
                latency_ms=(time.perf_counter() - start) * 1000, token_usage=usage,
                raw_response=locals().get("raw_text"),
                prompt_sha256=hashlib.sha256((LLM_ONLY_SYSTEM + user_prompt).encode()).hexdigest() if "user_prompt" in locals() else None,
                pipeline_stages=stages, context_size_chars=context_size, context_coverage=coverage,
            )

        stages.append("validation")
        predictions, rejected = _parse_and_validate_predictions(raw_dict, functions)

        elapsed = (time.perf_counter() - start) * 1000

        if rejected:
            logger.warning(
                "[LLM-Only] %d predictions rejected: %s",
                len(rejected),
                "; ".join(f"{r['file']}::{r['function']} ({r['reason']})" for r in rejected if 'file' in r),
            )

        if not predictions:
            return LocalizationResult(
                approach=LocalizationApproach.LLM_ONLY,
                issue_id=issue_id, repository=repo_url, commit_hash=commit_hash,
                predictions=[], model=settings.llm_model,
                prompt_version=PROMPT_VERSION, latency_ms=elapsed,
                status="EMPTY_RESPONSE",
                error=(
                    f"LLM returned {len(rejected)} prediction(s) but none matched real repository functions. "
                    f"Rejected: {[r.get('file','?')+'::'+r.get('function','?') for r in rejected]}. "
                    f"Raw: {raw_text[:200]}"
                ),
                raw_response=locals().get("raw_text"),
                prompt_sha256=hashlib.sha256((LLM_ONLY_SYSTEM + user_prompt).encode()).hexdigest() if "user_prompt" in locals() else None,
                pipeline_stages=stages, context_size_chars=context_size, context_coverage=coverage, token_usage=usage,
                rejected_predictions=rejected,
            )

        stages.append("complete")
        source_preds = [p for p in predictions if not p.is_test_file]
        test_preds   = [p for p in predictions if p.is_test_file]

        logger.info(
            "[LLM-Only] %d valid predictions (%d source, %d test) in %.1f ms",
            len(predictions), len(source_preds), len(test_preds), elapsed,
        )

        return LocalizationResult(
            approach=LocalizationApproach.LLM_ONLY,
            issue_id=issue_id, repository=repo_url, commit_hash=commit_hash,
            predictions=predictions[:top_k],
            model=settings.llm_model, prompt_version=PROMPT_VERSION,
            latency_ms=elapsed, token_usage=usage,
            status="SUCCESS",
            raw_response=locals().get("raw_text"),
                prompt_sha256=hashlib.sha256((LLM_ONLY_SYSTEM + user_prompt).encode()).hexdigest() if "user_prompt" in locals() else None,
                pipeline_stages=stages, context_size_chars=context_size, context_coverage=coverage,
            num_source_predictions=len(source_preds),
            num_test_predictions=len(test_preds),
            rejected_predictions=rejected,
        )
