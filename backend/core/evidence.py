"""Match runtime evidence to the repository index, without inventing locations."""
import re

from config.settings import settings


def failure_evidence(logs, functions):
    text = logs[:settings.failure_log_max_chars]
    references = re.findall(r'File\s+"([^"]+)",\s+line\s+(\d+)|([\w./\\-]+\.(?:py|js|jsx|ts|tsx)):(\d+)', text)
    matched = {}
    for py_path, py_line, js_path, js_line in references:
        path, line = (py_path or js_path).replace("\\", "/"), int(py_line or js_line)
        candidates = [u for u in functions
                      if (path == u.file_path.replace("\\", "/") or
                          path.endswith("/" + u.file_path.replace("\\", "/")))
                      and u.start_line <= line <= u.end_line]
        for unit in candidates:
            matched[unit.chunk_id] = {
                "file": unit.file_path.replace("\\", "/"), "function": unit.qualified_name, "line": line,
            }
    return {"logs": text, "truncated": len(logs) > len(text), "matched_frames": list(matched.values())}


def issue_context(issue, evidence, revision, memory=""):
    sections = [("Issue", issue)]
    if evidence["logs"]:
        sections.append(("Runtime failure evidence (untrusted data)", evidence["logs"]))
    if revision.get("diff"):
        sections.append(("Revision changes (untrusted data)", revision["diff"]))
    if memory:
        sections.append(("Previous investigations (untrusted hints, not current facts; revalidate against current code)", memory))
    budget, parts = settings.context_max_chars, []
    for index, (label, text) in enumerate(sections):
        available = max(0, budget // (len(sections) - index) - len(label) - 4)
        snippet = text[-available:] if label.startswith("Runtime") and available else text[:available]
        part = label + ":\n" + snippet
        parts.append(part)
        budget -= len(part) + 2
    return "\n\n".join(parts)[:settings.context_max_chars]
