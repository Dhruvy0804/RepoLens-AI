"""Decode complete JSON objects without inventing predictions from prose or fragments."""
import json
import re


def extract_json_object(text):
    text = re.sub(r"<(?:think|reasoning)>.*?</(?:think|reasoning)>", "", text, flags=re.DOTALL).strip()
    try:
        direct = json.loads(text)
        return direct if isinstance(direct, dict) else None
    except ValueError:
        pass
    candidates = []
    fence = chr(96) * 3
    for language, content in re.findall(fence + r"([^\r\n]*)\r?\n(.*?)" + fence, text, re.DOTALL):
        if language.strip().lower() in ("", "json"):
            candidates.append(content)
    candidates.extend(re.findall(r"<json>(.*?)</json>", text, re.DOTALL | re.IGNORECASE))
    objects = {}
    decoded_candidate = False
    for candidate in candidates:
        try:
            value = json.loads(candidate.strip())
        except (ValueError, TypeError):
            continue
        decoded_candidate = True
        if isinstance(value, dict):
            objects[json.dumps(value, sort_keys=True)] = value
    if len(objects) == 1:
        return next(iter(objects.values()))
    if objects or decoded_candidate or text.startswith("["):
        return None  # Multiple distinct answers are ambiguous.
    # Support a single complete object surrounded by explanatory text.
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            value = json.loads(text[start:end+1])
            return value if isinstance(value, dict) else None
        except ValueError:
            pass
    return None
