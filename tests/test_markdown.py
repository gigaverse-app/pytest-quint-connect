"""Receipt text in a GitHub comment: it is read, and it never notifies a person or links anywhere.

What GitHub links was read from its Markdown API (``gh api markdown``, ``gfm`` mode with this repository as context).
CI cannot ask it, so ``linked`` repeats those findings, and first resolves entities as GitHub does: written as
``&#64;octocat``, a name is still a mention.
"""

import json
import re
from html import unescape
from pathlib import Path
from typing import Any

import pytest

from pytest_quint_connect import drawing, markdown
from pytest_quint_connect.report import load, render_comment

RECEIPTS = Path(__file__).parent / "data" / "receipts"
# Each of these is a link on GitHub.
REFERENCES = [
    "@octocat",
    "(@octocat)",
    "@octo-org/team",
    "me@example.com",
    "#88",
    "GH-88",
    "gh-88",
    r"GH\-88",
    "octo-org/repo#88",
    "octo-org/repo@4d07680",
    "CVE-2021-44228",
    "octo-org/repo/pull/88",
    r"octo-org/repo/pull\/88",
    "https://github.com/octo-org/repo/issues/88",
    "https://example.com/x",
    "HTTP://example.com",
    "www.example.com",
    "WWW.Example.com",
    "[docs](https://example.com)",
    "[docs](//example.com)",
    "![pixel](//example.com/x.png)",
]
_LINKS = re.compile(
    r"@[a-z0-9]|#\d|\b(?:gh|cve)\\?-\d|/(?:pull|issues|discussions)\\?/\d|https?://\w|\bwww\.|\]\(", re.IGNORECASE
)


def linked(rendered: str) -> list[str]:
    """What GitHub would link in this Markdown. Inline code links nothing; an entity counts as its character."""
    return _LINKS.findall(unescape(re.sub(r"`[^`\n]*`", "", rendered)))


@pytest.mark.parametrize("reference", REFERENCES)
@pytest.mark.parametrize("render", [markdown.text, markdown.code_html, drawing.text])
def test_receipt_text_never_links(render: Any, reference: str) -> None:
    assert linked(reference), "the control: unescaped, GitHub links it"
    rendered = render(f"before {reference} after")
    assert linked(rendered) == []
    # A reader still sees every character: only an invisible one was added.
    assert unescape(rendered).replace(markdown.JOINER, "").removeprefix("<code>").removesuffix("</code>") == (
        f"before {reference} after"
    )


@pytest.mark.parametrize("plain", ["issue # 88", "C# and F#", "3 > 2 & 1 < 2", "a: b", "arr[0] (first)", "x://"])
def test_text_that_links_nothing_gains_no_invisible_character(plain: str) -> None:
    assert linked(plain) == []
    assert markdown.JOINER not in markdown.text(plain) + markdown.code_html(plain)


def test_a_cut_never_brings_a_link_back() -> None:
    cut = {limit: markdown.text("see @octocat, #88 and https://example.com", limit) for limit in range(1, 45)}
    assert {limit: found for limit, text in cut.items() if (found := linked(text))} == {}


@pytest.mark.parametrize("name", ["library-passed", "lru-bug-found", "lru-failed", "lru-grouped", "session-passed"])
def test_no_name_or_sentence_in_a_receipt_links_from_the_comment(tmp_path: Path, name: str) -> None:
    hostile = " @octocat repo/x#88 https://example.com [x](//example.com)"
    sentences = {
        "name",
        "actions",
        "description",
        "summary",
        "found_by",
        "invariant_meaning",
        "type",
        "message",
        "views",
    }

    def poison(value: Any, reached: bool = False) -> Any:
        if isinstance(value, dict):
            return {key: poison(item, reached or key in sentences) for key, item in value.items()}
        if isinstance(value, list):
            return [poison(item, reached) for item in value]
        return value + hostile if reached and isinstance(value, str) else value

    receipt = json.loads((RECEIPTS / f"{name}.json").read_text(encoding="utf-8"))
    receipt["contracts"] = poison(receipt["contracts"])
    path = tmp_path / "results.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    comment = render_comment(load([path]), repository=Path("/repo"))
    assert "octocat" in comment, "the control: the comment shows the poisoned text"
    read = unescape(re.sub(r"```.*?```|`[^`\n]*`", "", comment, flags=re.DOTALL))
    assert re.findall(r"@octocat|x#88|https://example|x\]\(", read) == []
