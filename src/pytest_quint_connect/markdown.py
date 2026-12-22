"""Receipt text as GitHub Markdown: whatever a receipt contains, it stays one line and cannot add markup."""

from html import escape

__all__ = ["code", "code_html", "plural", "text"]


def _one_line(value: object) -> str:
    return " ".join(str(value).split())


def code(value: object, limit: int = 200) -> str:
    """Inline code safe inside a table cell, whatever the receipt contains."""
    shown = _one_line(value).replace("`", "'").replace("|", "\\|")
    return f"`{shown if len(shown) <= limit else shown[: limit - 1] + '…'}`"


def code_html(value: object) -> str:
    """Inline code inside HTML, such as a ``<summary>``, where Markdown backticks do not render."""
    return f"<code>{escape(_one_line(value))}</code>"


def text(value: object, limit: int = 300) -> str:
    """Prose from a receipt, safe inside a list item or a table cell: one line, no HTML, no @-mentions."""
    shown = _one_line(value)
    shown = shown.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("@", "&#64;")
    shown = shown if len(shown) <= limit else shown[: limit - 1] + "…"
    return shown.replace("|", "\\|")


def plural(count: int, word: str, plural: str = "") -> str:
    return f"{count} {word if count == 1 else plural or word + 's'}"
