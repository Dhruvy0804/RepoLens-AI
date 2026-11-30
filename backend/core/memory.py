"""Repository-scoped recall with code fingerprints; previous findings remain untrusted."""
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

from config.settings import settings
from core.models import AnalysisResult
from localization.prompts import PROMPT_VERSION

STOP_WORDS = set("a an and are as at be been bug but by can code does for from has have i in is it its my not of on or repo repository return that the then this to was when with".split())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def repository_key(url):
    return url.strip().rstrip("/").lower().removesuffix(".git")


def function_key(unit):
    return unit.file_path.replace("\\", "/") + "::" + unit.qualified_name


def snapshot(files, root, functions, issue, logs, revision, top_k, commit_hash):
    root = Path(root)
    source = [(Path(f).relative_to(root).as_posix(), hashlib.sha256(Path(f).read_bytes()).hexdigest())
              for f in sorted(files)]
    configuration = settings.model_dump(exclude={"llm_api_key", "github_token", "ci_api_token",
                                                  "database_url", "workspace_dir", "index_cache_dir"})
    return {
        "commit_hash": commit_hash,
        "source_hash": digest(source),
        "context_hash": digest([issue, logs, revision.get("diff", ""), revision.get("base_commit"), top_k]),
        "settings_hash": digest([configuration, PROMPT_VERSION, "repository-memory-v1"]),
        "function_hashes": {function_key(u): digest(u.source_code) for u in functions},
    }


def tokens(text):
    return Counter(t for t in re.findall(r"[a-z_][a-z_0-9]*", text.lower()) if t not in STOP_WORDS)


def similarity(first, second):
    left, right = tokens(first), tokens(second)
    if first.strip().casefold() == second.strip().casefold():
        return 1.0
    if len(left.keys() & right.keys()) < 2:
        return 0.0
    denominator = math.sqrt(sum(v*v for v in left.values()) * sum(v*v for v in right.values()))
    return sum(v * right[k] for k, v in left.items()) / denominator if denominator else 0.0


def recall(database, repo_url, issue, current):
    matches, cached, seen = [], None, set()
    for saved in database.memory_candidates(repository_key(repo_url), settings.memory_search_limit):
        if repository_key(saved.get("repo_url", "")) != repository_key(repo_url):
            continue
        score = similarity(issue, saved.get("issue_description", ""))
        if score < settings.memory_min_similarity:
            continue
        previous = saved.get("memory", {}).get("snapshot", {})
        identity = (saved.get("issue_description"), *(previous.get(key) for key in
                    ("source_hash", "context_hash", "settings_hash", "commit_hash")))
        if identity in seen:
            continue
        seen.add(identity)
        locations = []
        for prediction in saved["primary_predictions"][:5]:
            name = ((prediction.get("class_name") + ".") if prediction.get("class_name") else "") + prediction["function"]
            key = prediction["file"].replace("\\", "/") + "::" + name
            old_hash = previous.get("function_hashes", {}).get(key)
            now = current["function_hashes"].get(key)
            state = "missing" if now is None else "unknown" if old_hash is None else "unchanged" if old_hash == now else "changed"
            locations.append({"file": prediction["file"], "function": name, "code_status": state})
        explanation = saved.get("bug_explanation") or {}
        verification = (saved.get("verification") or {}).get("status", "NOT_RUN")
        reasons = []
        for key, label in (("source_hash", "Source code changed"), ("context_hash", "Issue, logs or comparison context changed"),
                           ("settings_hash", "Model or settings changed"), ("commit_hash", "Repository commit changed")):
            if previous.get(key) != current[key]:
                reasons.append(label)
        incomplete = [name for name in ("keyword", "structural", "llm_only", "rag_llm")
                      if (saved.get(name + "_result") or {}).get("status") != "SUCCESS"]
        if incomplete:
            reasons.append("Previous methods did not all succeed: " + ", ".join(incomplete))
        if not saved.get("bug_explanation") or not saved.get("proposed_fix"):
            reasons.append("Previous explanation or fix is incomplete")
        matches.append({
            "reuse_reasons": reasons, "analysis_id": saved["analysis_id"], "timestamp": saved.get("timestamp", ""),
            "commit_hash": saved.get("commit_hash", ""), "issue": saved.get("issue_description", "")[:1000],
            "similarity": round(score, 4), "locations": locations,
            "root_cause": str((explanation.get("root_cause") or {}).get("explanation", explanation.get("what_is_wrong", "")))[:500],
            "verification_status": verification,
            "evidence": "test_verified" if verification == "VERIFIED" else "unconfirmed",
        })
        same_inputs = all(previous.get(key) == current[key] for key in ("source_hash", "context_hash", "settings_hash", "commit_hash"))
        if cached is None and same_inputs and saved.get("bug_explanation") and saved.get("proposed_fix"):
            try:
                candidate = AnalysisResult.model_validate(saved)
                localizations = [getattr(candidate, name + "_result") for name in ("keyword", "structural", "llm_only", "rag_llm")]
                if candidate.status.value == "completed" and all(loc is not None and loc.status == "SUCCESS" for loc in localizations):
                    cached = candidate
            except (ValueError, TypeError):
                continue
    matches.sort(key=lambda match: (match["similarity"], match["timestamp"]), reverse=True)
    selected = matches[:settings.memory_max_matches]
    if cached and not any(m["analysis_id"] == cached.analysis_id for m in selected):
        selected = [next(m for m in matches if m["analysis_id"] == cached.analysis_id), *selected][:settings.memory_max_matches]
    note = "Exact inputs and all previous methods matched; findings reused." if cached else (
        "Related history was found, but reuse checks require a fresh analysis." if selected else "No related investigation matched this report.")
    return {"enabled": True, "reused": cached is not None, "matches": selected, "note": note}, cached


def memory_context(memory):
    parts = []
    for match in memory.get("matches", []):
        parts.append(json.dumps({key: match[key] for key in
                                 ("issue", "locations", "root_cause", "verification_status", "evidence")}))
    return ("\n".join(parts))[:settings.memory_context_chars]
