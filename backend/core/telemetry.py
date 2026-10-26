"""Measured per-analysis spans; persisted with results and emitted as JSON logs."""
import json
import logging
import time
from contextvars import ContextVar
from datetime import datetime, timezone

from localization.resource_monitor import run_with_resources

logger = logging.getLogger(__name__)
_current_trace = ContextVar("analysis_trace", default=None)


def record_llm_call(provider, model, duration_ms, usage=None, error=None):
    trace = _current_trace.get()
    if trace is not None:
        trace.llm_calls.append({"provider": provider, "model": model, "duration_ms": duration_ms,
                                "usage": usage or {}, "error": error})



class AnalysisTrace:
    def __init__(self, analysis_id, on_progress=None):
        self.analysis_id = analysis_id
        self.on_progress = on_progress
        self.started = time.perf_counter()
        self.spans = []
        self.llm_calls = []
        self._token = _current_trace.set(self)

    def run(self, name, fn, *args, **kwargs):
        span = {"stage": name, "started_at": datetime.now(timezone.utc).isoformat(), "status": "running"}
        start = time.perf_counter()
        if self.on_progress:
            self.on_progress({"stage": name, "message": name.replace("_", " ").capitalize() + "..."})
        try:
            value, resources = run_with_resources(fn, *args, **kwargs)
            span["resources"] = resources
            if hasattr(value, "resource_usage"):
                value.resource_usage = resources
            status = value.get("status") if isinstance(value, dict) else getattr(value, "status", None)
            status = getattr(status, "value", status)
            span["status"] = "completed" if status in (None, "SUCCESS", "VERIFIED", "completed") else str(status)
            if value is None and name in ("explanation", "fix", "regression_test"):
                span["status"] = "unavailable"
            return value
        except Exception as exc:
            span.update(status="error", error=str(exc))
            raise
        finally:
            span["duration_ms"] = round((time.perf_counter() - start) * 1000, 3)
            self.spans.append(span)
            logger.info(json.dumps({"analysis_id": self.analysis_id, **span}))

    def finish(self, results, cache_stats=None):
        _current_trace.reset(self._token)
        tokens = sum((r.token_usage or {}).get("total_tokens", 0) for r in results if r)
        return {"analysis_id": self.analysis_id, "duration_ms": round((time.perf_counter() - self.started) * 1000, 3),
                "stages": self.spans, "localization_tokens": tokens, "llm_calls": self.llm_calls,
                "total_llm_tokens": sum(c["usage"].get("total_tokens", 0) for c in self.llm_calls), "index_cache": cache_stats or {},
                "resource_scope": "Backend process only; external model servers and GPUs excluded."}
