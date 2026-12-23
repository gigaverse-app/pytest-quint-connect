"""Receipt text as GitHub Markdown: whatever a receipt contains, it stays one line, adds no markup and links nothing."""

import re
from html import escape

__all__ = ["JOINER", "code", "code_html", "plural", "text"]

# Invisible, and GitHub links nothing across it. An entity does not help: GitHub resolves ``&#64;name`` first and
# then notifies the person.
JOINER = "\N{WORD JOINER}"
# Where GitHub starts a link: @name and name@host, #12, GH-12 and CVE-2026-1, a URL, www., the target of a Markdown
# link, and owner/repo/pull/12 even without a host. A commit's hash is left alone: it notifies nobody, and any long
# number looks like one. A backslash the author wrote may stand before punctuation, because Markdown drops it.
_LINK = re.compile(
    r"@(?=\w)|#(?=\d)|\b(?:GH|CVE)(?=\\?-\d)|:(?=//\w)|\bwww(?=\.\w)|\](?=\()|\b(?:pull|issues|discussions)(?=\\?/\d)",
    re.IGNORECASE,
)


def _one_line(value: object) -> str:
    return " ".join(str(value).split())


def _unlinked(shown: str) -> str:
    return _LINK.sub(lambda start: start[0] + JOINER, shown)


def code(value: object, limit: int = 200) -> str:
    """Inline code safe inside a table cell, whatever the receipt contains."""
    shown = _one_line(value).replace("`", "'").replace("|", "\\|")
    return f"`{shown if len(shown) <= limit else shown[: limit - 1] + '…'}`"


def code_html(value: object) -> str:
    """Inline code inside HTML, such as a ``<summary>``, where Markdown backticks do not render.

    Unlike backticks, ``<code>`` in a paragraph still links a URL.
    """
    return f"<code>{escape(_unlinked(_one_line(value)))}</code>"


def text(value: object, limit: int = 300) -> str:
    """Prose from a receipt, safe inside a list item or a table cell: one line, no HTML, no mentions, no links."""
    shown = _one_line(value)
    shown = shown.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    shown = shown if len(shown) <= limit else shown[: limit - 1] + "…"
    return _unlinked(shown).replace("|", "\\|")


def plural(count: int, word: str, plural: str = "") -> str:
    return f"{count} {word if count == 1 else plural or word + 's'}"
