"""The railway map and the outcome bars, from the receipt a real Quint run of ``data/library`` wrote.

CI has no Mermaid to draw with, so these check the diagram's text: every story and state it must show, and that
each style points at an element that exists. How it looks was judged on rendered pull-request comments.
"""

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from pytest_quint_connect import railway as module
from pytest_quint_connect.drawing import outcomes
from pytest_quint_connect.railway import railway
from pytest_quint_connect.report import load, render_comment

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = Path(__file__).parent / "data" / "receipts" / "library-passed.json"
ASSETS = "https://x.test/assets"


@pytest.fixture
def views() -> dict[str, Any]:
    return json.loads(RECEIPT.read_text(encoding="utf-8"))["contracts"][0]["views"]


def test_every_story_ends_a_rail_and_shared_steps_are_drawn_once(views: dict[str, Any]) -> None:
    drawn = "\n".join(railway(views))
    for name in ("A fine blocks the next loan", "The next reader gets it", "An uncollected book moves on"):
        assert drawn.count(name) == 1
    assert "gitGraph LR:" in drawn and 'tag: "Borrowed"' in drawn and "‘Pay the fine first’" in drawn
    steps = sum(len(scenario["steps"]) - 1 for scenario in views["scenarios"])
    stops = [line for line in drawn.splitlines() if re.search(r'id: "[A-Z][a-z ]+"', line)]
    assert len(stops) < steps + len(views["scenarios"])


def test_every_style_points_at_a_commit_that_exists(views: dict[str, Any]) -> None:
    drawn = "\n".join(railway(views))
    commits, css = drawn.count("\n  commit id:"), drawn.split('themeCSS: "')[1].split('"\n')[0]
    assert max(int(number) for number in re.findall(r"nth-of-type\((\d+)\)", css)) <= commits
    # Mermaid drops a style that holds a child selector, and commits must not share an id.
    assert ">" not in css
    ids = re.findall(r'commit id: "([^"]*)"', drawn)
    assert len(set(ids)) == len(ids)


def test_names_from_the_model_cannot_break_out_of_the_map(views: dict[str, Any]) -> None:
    hostile = copy.deepcopy(views)
    hostile["scenarios"][0]["name"] = 'x"\n```\n<img src=x> @octocat'
    hostile["scenarios"][0]["steps"][1]["action"] = 'go" tag: "`'
    drawn = "\n".join(railway(hostile))
    assert drawn.count("```") == 2 and "<img" not in drawn and "@octocat" not in drawn
    assert all(line.count('"') in (0, 2, 4) for line in drawn.splitlines())


def test_a_map_too_large_for_the_comment_is_left_out(views: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "MAX_SIZE", 1000)
    assert railway(views) == []
    assert railway({**views, "scenarios": []}) == railway({**views, "lifecycles": []}) == []


def test_the_bar_fills_its_width_and_every_segment_has_its_row_and_image(views: dict[str, Any]) -> None:
    drawn = "\n".join(outcomes(views, ASSETS))
    assert sum(int(width) for width in re.findall(r'width="(\d+)%"', drawn)) == 100
    names = set(re.findall(r"outcomes/([\w-]+)\.svg", drawn))
    assert {"bar-a", "a", "bar-b", "b"} <= names
    assert all((ROOT / "docs/assets/outcomes" / f"{name}.svg").is_file() for name in names)
    assert "| Calls | When |" not in drawn and "<b>" in drawn
    # Without the action's images the same outcomes are a table.
    assert "| Calls | When |" in "\n".join(outcomes(views)) and "<img" not in "\n".join(outcomes(views))


def test_the_comment_draws_the_model_even_without_questions() -> None:
    comment = render_comment(load([RECEIPT]), repository=ROOT, assets=ASSETS)
    order = ["The model in pictures", "Hold lifecycle", "What led where", "stories on one map", "What <code>"]
    assert sorted(order, key=comment.index) == order
