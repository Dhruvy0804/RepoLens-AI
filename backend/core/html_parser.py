"""Extract inline JavaScript without executing HTML or fetching external scripts."""
import logging
from html.parser import HTMLParser

logger = logging.getLogger(__name__)
SCRIPT_TYPES = {"", "module", "text/javascript", "application/javascript", "text/ecmascript", "application/ecmascript"}


def parse_inline_javascript(file_path, repo_root, parser):
    try:
        source = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        logger.warning("Cannot read %s: %s", file_path, exc)
        return []
    offsets = [0]
    for line in source.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))

    class Scripts(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=False)
            self.start = None
            self.spans = []

        def source_position(self):
            line, column = self.getpos()
            return offsets[line-1] + column

        def handle_starttag(self, tag, attrs):
            if tag == "script":
                attrs = dict(attrs)
                kind = (attrs.get("type") or "").split(";", 1)[0].strip().lower()
                self.start = self.source_position() + len(self.get_starttag_text()) if "src" not in attrs and kind in SCRIPT_TYPES else None

        def handle_endtag(self, tag):
            if tag == "script" and self.start is not None:
                self.spans.append((self.start, self.source_position()))
                self.start = None

    html = Scripts()
    html.feed(source)
    units = []
    relative_path = file_path.relative_to(repo_root).as_posix()
    for start, end in html.spans:
        # Blank the HTML prefix to preserve original line/column coordinates.
        prefix = "".join("\n" if char == "\n" else " " for char in source[:start])
        for unit in parser.parse_source(prefix + source[start:end], relative_path):
            first_script_line = source.count("\n", 0, start) + 1
            if unit.start_line == first_script_line:
                column = start - (source.rfind("\n", 0, start) + 1)
                unit.source_code = unit.source_code[column:]
            units.append(unit)
    return units
