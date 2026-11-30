"""Observed memory reuse costs. These are historical pairs, not causal benchmarks."""
from core.memory import repository_key

INPUT_KEYS = ("source_hash", "context_hash", "settings_hash", "commit_hash")


def summarize_memory_usage(analyses, load_analysis):
    enabled = [value for value in analyses if value.get("memory", {}).get("enabled")]
    reused = [value for value in enabled if value["memory"].get("reused")]
    pairs = []
    for value in reused:
        source_id = value["memory"].get("source_analysis_id")
        baseline = load_analysis(source_id) if source_id else None
        if not baseline or baseline.get("status") != "completed" or value.get("status") != "completed":
            continue
        if baseline.get("memory", {}).get("reused"):
            continue
        previous = baseline.get("memory", {}).get("snapshot", {})
        current = value["memory"].get("snapshot", {})
        if repository_key(baseline.get("repo_url", "")) != repository_key(value.get("repo_url", "")):
            continue
        if not all(previous.get(key) is not None and previous[key] == current.get(key) for key in INPUT_KEYS):
            continue
        old_tokens = baseline.get("telemetry", {}).get("localization_tokens")
        new_tokens = value.get("telemetry", {}).get("localization_tokens")
        pairs.append({"analysis_id": value["analysis_id"], "source_analysis_id": source_id,
                      "previous_localization_tokens": old_tokens, "current_localization_tokens": new_tokens,
                      "previous_total_ms": baseline.get("telemetry", {}).get("duration_ms"),
                      "current_total_ms": value.get("telemetry", {}).get("duration_ms")})

    def comparison(before_key, after_key):
        measured = [(p[before_key], p[after_key]) for p in pairs
                    if isinstance(p[before_key], (int, float)) and isinstance(p[after_key], (int, float))
                    and p[before_key] >= 0 and p[after_key] >= 0]
        before, after = sum(p[0] for p in measured), sum(p[1] for p in measured)
        return {"pairs": len(measured), "previous_mean": before/len(measured) if measured else None,
                "current_mean": after/len(measured) if measured else None,
                "reduction_percent": round(100*(before-after)/before, 2) if measured and before > 0 else None}

    return {
        "memory_enabled_runs": len(enabled), "reused_runs": len(reused), "matched_pairs": len(pairs),
        "unmatched_reused_runs": len(reused)-len(pairs),
        "reuse_rate": round(len(reused)/len(enabled), 4) if enabled else None,
        "localization_tokens": comparison("previous_localization_tokens", "current_localization_tokens"),
        "end_to_end_latency": comparison("previous_total_ms", "current_total_ms"),
        "pairs": pairs,
        "note": "Observational exact-repeat pairs from saved history, not a controlled benchmark. "
                "End-to-end latency includes clone/parse and optional tests, and is affected by caches and hardware. "
                "Localization tokens exclude explanation, fix and regression generation. "
                "Repeated use of one source is not independent evidence. No accuracy improvement is inferred.",
    }
