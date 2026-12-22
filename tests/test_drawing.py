"""How reports show a model's views, from the receipt a real Quint run of ``data/library`` wrote.

The limits here were set by looking at rendered pull-request comments: past them, labels shrink until nobody can
read them. They are checked on the text of the diagram, because CI has no Mermaid to render it with.
"""

import copy
import difflib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from pytest_quint_connect.drawing import MAX_WIDTH, describe, words
from pytest_quint_connect.report import START, check_readme, embed, load, render_comment, render_readme

RECEIPT = Path(__file__).parent / "data" / "receipts" / "library-passed.json"
ACTIONS = ["init", "request", "collect", "lapse", "giveBack", "payFine"]


def recorded() -> dict[str, Any]:
    return json.loads(RECEIPT.read_text(encoding="utf-8"))["contracts"][0]["views"]


def drawn(edit: Callable[[dict[str, Any]], object] = lambda _: None) -> str:
    views = recorded()
    edit(views)
    return "\n".join(describe(views, ACTIONS))


def edited(tmp_path: Path, edit: Callable[[dict[str, Any]], object]) -> Path:
    receipt = json.loads(RECEIPT.read_text(encoding="utf-8"))
    edit(receipt["contracts"][0])
    path = tmp_path / "results.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    return path


def mermaid(text: str) -> list[str]:
    return text.split("```mermaid\n", 1)[1].split("\n```", 1)[0].splitlines()


def chain(states: int, arrows: list[tuple[int, int]], action: str = "go") -> dict[str, Any]:
    """A lifecycle of ``states`` numbered states with one step on each arrow."""
    return {
        "name": "Order",
        "about": [],
        "states": [{"value": f"s{index}", "facts": {}} for index in range(states)],
        "begins": [{"value": "s0", "actions": ["open"]}],
        "steps": [
            {
                "from": f"s{start}",
                "action": f"{action}{number}",
                "untried": {},
                "outcomes": [{"to": f"s{to}", "changes": {}, "answer": None, "when": {}, "count": 1, "scenario": None}],
            }
            for number, (start, to) in enumerate(arrows)
        ],
    }


def alone(lifecycle: dict[str, Any]) -> str:
    return drawn(lambda views: views.update(lifecycles=[lifecycle], scenarios=[]))


def test_a_lifecycle_is_a_small_diagram_in_the_authors_words() -> None:
    assert mermaid(drawn()) == [
        "flowchart TB",
        '  s0(["<b>Ready for pickup</b>"])',
        '  s1(["<b>Waiting</b><br>Fined: no"])',
        '  s2(["<b>Borrowed</b><br>Fined: no"])',
        '  s3(["<b>Returned</b>"])',
        '  s4(["<b>Lapsed</b><br>Fined: no"])',
        '  b0(( )) -->|"Request"| s0',
        '  b1(( )) -->|"Request"| s1',
        '  s0 -->|"Collect, if not Fined"| s2',
        '  s2 -->|"Give back"| s3',
        '  s1 -->|"#8226; Give back (another<br>Hold)<br>#8226; Lapse (another Hold)"| s0',
        '  s0 -->|"Lapse"| s4',
    ]


def test_the_table_gives_every_outcome_with_what_decided_it() -> None:
    text = drawn()
    assert (
        "| **Ready for pickup** | **Collect** | if Fined → nothing changes, Desk: Pay the fine first"
        "<br>if not Fined → **Borrowed**, Desk: Handed over |"
    ) in text
    assert "|  | **Give back (another Hold)** | → **Ready for pickup**, Desk: Thank you |" in text.replace(
        "**Waiting**", ""
    )
    assert "|  | *No change to this Hold* | Request (Desk: Waiting), Give back (Desk: Not borrowed) |" in text


def test_a_missing_arrow_is_never_presented_as_a_rule() -> None:
    text = drawn()
    assert "A missing arrow is something they never did, not proof that it cannot happen." in text
    assert "No history left **Returned** (7 later steps) or **Lapsed** (41 later steps)." in text
    # What nobody tried is said where a reader would otherwise conclude that it is refused.
    assert "|  | *Never tried here* | Collect, Lapse, Give back |" in text
    assert "|  | *Never tried here* | while Fined: Lapse |" in text


def test_a_scenario_reads_as_a_story() -> None:
    row = next(line for line in drawn().splitlines() if line.startswith("| The next reader gets it |"))
    assert (
        "4. **Give back** (hold 0) → Hold 0: Borrowed → Returned; Hold 1: Waiting → Ready for pickup; Desk: Thank you"
        in row
    )
    late = next(line for line in drawn().splitlines() if line.startswith("| A fine blocks the next loan |"))
    assert "3. **Give back** (hold 0, late) → Hold 0: Borrowed → Returned; Fined (reader 0): no → yes" in late


@pytest.mark.parametrize(
    ("lifecycle", "why"),
    [
        (chain(8, [(index, index + 1) for index in range(7)]), "8 states are too many to follow in one picture"),
        (
            chain(4, [(a, b) for a in range(4) for b in range(4) if a != b]),
            "12 arrows between 4 states would tangle",
        ),
        (chain(2, []), "no step moved it from one state to another"),
    ],
)
def test_a_diagram_nobody_could_read_is_not_drawn_and_the_table_stays(lifecycle: dict[str, Any], why: str) -> None:
    text = alone(lifecycle)
    assert "```mermaid" not in text and f"Not drawn as a diagram, because {why}." in text
    assert "| While Order is | Step | What followed |" in text


def test_a_wide_diagram_turns_downwards_and_one_too_wide_either_way_is_not_drawn() -> None:
    line = [(index, index + 1) for index in range(5)]
    assert mermaid(alone(chain(3, line[:2])))[0] == "flowchart LR"
    assert mermaid(alone(chain(6, line, action="sendForReview")))[0] == "flowchart TB"
    # Four boxes side by side, then two more below: too wide both ways once every label is long.
    fan = chain(7, [(0, 1), (0, 2), (0, 3), (0, 4), (4, 5), (5, 6)], action="askTheNextReviewer")
    renamed = {f"s{index}": f"waiting for reviewer {index} to answer" for index in range(1, 7)}
    for state in fan["states"]:
        state["value"] = renamed.get(state["value"], state["value"])
    for step in fan["steps"]:
        step["from"] = renamed.get(step["from"], step["from"])
        step["outcomes"][0]["to"] = renamed[step["outcomes"][0]["to"]]
    assert "because its labels are too wide to stay readable" in alone(fan)


def test_labels_stay_short_whatever_the_model_calls_things() -> None:
    lifecycle = chain(2, [(0, 1)] * 5, action="settleTheOutstandingBalanceOfTheCustomerWithTheExternalProviderAttempt")
    arrow = next(line for line in mermaid(alone(lifecycle)) if line.startswith("  s0 -->"))
    lines = arrow.split('"')[1].split("<br>")
    # Three steps of at most three lines each, then how many more the table has.
    assert len(lines) == 10 and lines[-1] == "and 2 more"
    assert all(len(re.sub(r"#\d+;", "x", line)) <= 24 for line in lines)
    assert MAX_WIDTH / 830 < 1.4, "a pull-request comment is about 830 pixels wide"


def test_a_small_change_to_the_model_is_a_small_change_to_the_text() -> None:
    """A reviewer sees the difference in the README's diff, so one new outcome must not reshuffle the rest."""

    def lapse_takes_borrowed_books(views: dict[str, Any]) -> None:
        for step in views["lifecycles"][0]["steps"]:
            if (step["from"], step["action"]) == ("borrowed", "lapse"):
                step["outcomes"][0]["to"] = "lapsed"

    before, after = drawn().splitlines(), drawn(lapse_takes_borrowed_books).splitlines()
    changed = [line for line in difflib.ndiff(before, after) if line[0] in "+-"]
    assert changed == [
        '+   s2 -->|"Lapse"| s4',
        "+ |  | **Lapse** | → **Lapsed** |",
        "- |  | *No change to this Hold* | Request (Desk: Waiting), Lapse, Pay fine, Collect (Desk: Not ready) |",
        "+ |  | *No change to this Hold* | Request (Desk: Waiting), Pay fine, Collect (Desk: Not ready) |",
    ]


def test_outcomes_nothing_explains_say_how_often_each_happened() -> None:
    def unexplained(views: dict[str, Any]) -> None:
        for step in views["lifecycles"][0]["steps"]:
            for outcome in step["outcomes"]:
                outcome["when"] = {}

    text = drawn(unexplained)
    assert re.search(r"\*\*Collect\*\* \| in \d+ of \d+ calls → [^|]*<br>in \d+ of \d+ calls → ", text)
    assert re.search(r'"Collect, in \d+ of#?\d*;? ?', "\n".join(mermaid(text)))
    # Two outcomes that differ by one more fact read as one in which that sometimes happened.
    assert re.search(r"→ \*\*Returned\*\*, Desk: Thank you; in \d+ of \d+ calls also Fined: yes", text)


def test_receipt_text_cannot_escape_the_diagram_or_the_table() -> None:
    hostile = 'x"] --> evil["`</details>```\n<img src=x>|#;: @octocat'

    def inject(views: dict[str, Any]) -> None:
        lifecycle = views["lifecycles"][0]
        lifecycle["name"] = hostile
        lifecycle["states"][0]["value"] = hostile
        for step in lifecycle["steps"]:
            step["action"] = hostile
            step["from"] = hostile if step["from"] == "ready_for_pickup" else step["from"]
        views["scenarios"][0]["name"] = hostile
        views["scenarios"][0]["steps"][1].update(action=hostile, arguments={hostile: hostile})

    text = drawn(inject)
    assert text.count("```") == 2 and "<img" not in text and "@octocat" not in text and "</details>" not in text
    for line in mermaid(text)[1:]:
        label = line.split('"')[1]
        assert not set(re.sub(r"</?b>|<br>|#\d+;", "", label)) & set('"`<>|\n;#'), line
    rows = [line for line in text.splitlines() if line.startswith("|")]
    assert {len(re.findall(r"(?<!\\)\|", line)) for line in rows} == {4, 3}


def test_a_receipt_that_cannot_be_drawn_costs_only_the_picture(tmp_path: Path) -> None:
    broken = edited(tmp_path, lambda contract: contract["views"].update(lifecycles=[{"name": "Hold", "states": 3}]))
    comment = render_comment(load([broken]), repository=Path("/repo"))
    assert "The model's `views` could not be drawn: `TypeError:" in comment
    assert "**Actions**, and the code each one drives:" in comment
    failed = tmp_path / "failed"
    failed.mkdir()
    unread = edited(failed, lambda contract: contract.update(views=None, views_error="KeyError: 'gone'"))
    assert "The model's `views` could not be read: `KeyError: 'gone'`" in render_comment(
        load([unread]), repository=Path("/repo")
    )


def test_views_replace_the_first_witness_and_a_receipt_without_them_keeps_it(tmp_path: Path) -> None:
    comment = render_comment(load([RECEIPT]), repository=Path("/repo"))
    assert "```mermaid" in comment and "step by step**: the observation the model starts from" not in comment
    older = render_comment(load([edited(tmp_path, lambda contract: contract.pop("views"))]), repository=Path("/repo"))
    assert "```mermaid" not in older and "step by step**: the observation the model starts from" in older


def test_a_readme_written_before_views_stays_current_after_an_upgrade(tmp_path: Path) -> None:
    """An adopter's CI must not fail because a release draws the same evidence differently."""
    before = load([edited(tmp_path, lambda contract: contract.pop("views"))])
    committed = embed(f"{START}\n<!-- pytest-quint-connect:end -->\n", render_readme(before))
    committed = re.sub(r"renderer \S+ -->", "renderer 1.5.0-before -->", committed)
    check = check_readme(committed, load([RECEIPT]))
    assert (check.state, check.refresh) == ("current", True)
    # The same release draws the same text, so there a changed picture is a changed model.
    same_release = embed(committed, render_readme(load([RECEIPT])))

    def rename(contract: dict[str, Any]) -> None:
        contract["views"] = copy.deepcopy(contract["views"])
        contract["views"]["lifecycles"][0]["states"][0]["value"] = "on_the_shelf"

    assert check_readme(same_release, load([edited(tmp_path, rename)])).state == "stale"


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("awaiting_payment", "Awaiting payment"),
        ("evictsLeastRecentlyUsed", "Evicts least recently used"),
        ("noQuintTTL", "No quint TTL"),
        ("HTTPServerDown", "HTTP server down"),
        ("IN_PROGRESS", "In progress"),
        ("TTL", "TTL"),
        ("Already written, by a person", "Already written, by a person"),
    ],
)
def test_an_identifier_reads_as_words(name: str, shown: str) -> None:
    assert words(name) == shown
