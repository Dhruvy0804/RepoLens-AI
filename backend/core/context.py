"""Remove comments and docstrings from research inputs without changing line numbers."""
from pathlib import Path

from pygments.lexers import get_lexer_for_filename
from pygments.token import Comment, String

from core.models import FunctionUnit


def clean_context(unit: FunctionUnit) -> FunctionUnit:
    path = Path(unit.file_path)
    lexer = get_lexer_for_filename("inline.js" if path.suffix in (".html", ".htm") else path.name)
    # Pygments preserves strings such as URLs while identifying comments/docstrings.
    code = "".join(
        "".join("\n" if char == "\n" else " " for char in value)
        if token in Comment or token in String.Doc else value
        for _, token, value in lexer.get_tokens_unprocessed(unit.source_code)
    )
    # Remove masked padding so annotations cannot consume the snippet budget.
    code = "\n".join(line.rstrip() for line in code.split("\n"))
    return unit.model_copy(update={"source_code": code})
