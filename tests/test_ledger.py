"""The pull request ledger: disagreements caught, fixed and reopened across pushes."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from pytest_quint_connect.cli import main
from pytest_quint_connect.ledger import MAX_CAUGHT, Ledger, advance, parse
from pytest_quint_connect.report import Evidence, load, render_comment

RECEIPTS = Path(__file__).parent / "data" / "receipts"


def evidence(name: str):
    return load([RECEIPTS / f"lru-{name}.json"])


def test_a_disagreement_is_caught_once_and_fixed_by_a_later_push() -> None:
    first = advance(Ledger(), evidence("failed"), head="a")
    assert (len(first.caught), first.fixed, first.open) == (4, 0, 4)
    assert {entry["found"] for entry in first.caught.values()} == {1}
    second = advance(parse(first.comment()), evidence("passed"), head="b")
    assert (len(second.caught), second.fixed, second.open) == (4, 4, 0)
    assert [push["push"] for push in second.pushes] == [1, 2]


def test_a_failure_after_a_fix_reopens_without_counting_twice() -> None:
    ledger = advance(
        advance(advance(Ledger(), evidence("failed"), head="a"), evidence("passed"), head="b"),
        evidence("failed"),
        head="c",
    )
    assert (len(ledger.caught), ledger.open) == (4, 4)
    assert {entry["found"] for entry in ledger.caught.values()} == {1}


def test_a_rerun_of_the_same_head_replaces_its_push() -> None:
    ledger = advance(advance(Ledger(), evidence("failed"), head="a"), evidence("failed"), head="a")
    assert [push["push"] for push in ledger.pushes] == [1]


def test_cases_that_did_not_run_neither_fix_nor_reopen() -> None:
    # -k "test_lru_cache and witness": the samples that failed before did not run, so they stay open.
    ledger = advance(advance(Ledger(), evidence("failed"), head="a"), evidence("partial"), head="b")
    assert (ledger.fixed, ledger.open, ledger.not_run) == (1, 3, 3)
    # They run and fail again: still failing, not merely unrun.
    assert advance(ledger, evidence("failed"), head="c").not_run == 0


def test_failures_with_no_recorded_cause_are_not_caught(tmp_path: Path) -> None:
    receipt = json.loads((RECEIPTS / "lru-failed.json").read_text(encoding="utf-8"))
    for test in receipt["contracts"][0]["tests"]:
        test["findings"] = {}
    path = tmp_path / "results.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    assert advance(Ledger(), load([path]), head="a").caught == {}


def edited(tmp_path: Path, name: str, change: Callable[[dict[str, Any]], None]) -> Evidence:
    """A receipt with ``change`` applied to each of its contract tests."""
    receipt = json.loads((RECEIPTS / f"lru-{name}.json").read_text(encoding="utf-8"))
    for contract in receipt["contracts"]:
        for test in contract["tests"]:
            change(test)
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    return load([path])


def raised(during: str) -> Callable[[dict[str, Any]], None]:
    exception = {"type": "KeyError", "message": "gone", "during": during, "state": 1}

    def change(test: dict[str, Any]) -> None:
        test["findings"] = {case: {"kind": "exception", "exception": exception} for case in test["findings"]}

    return change


@pytest.mark.parametrize("during", ["step", "observe"])
def test_a_history_that_raised_is_caught_and_its_fix_is_named(tmp_path: Path, during: str) -> None:
    first = advance(Ledger(), edited(tmp_path, "failed", raised(during)), head="a")
    assert {entry["kind"] for entry in first.caught.values()} == {"exception"}
    fixed = advance(first, evidence("passed"), head="b")
    comment = render_comment(evidence("passed"), repository=Path("/repo"), ledger=fixed)
    assert "| **4/4** |" in comment and "it raised an exception (" in comment


@pytest.mark.parametrize("during", ["isolation-start", "isolation-end"])
def test_a_history_whose_isolation_failed_is_not_caught(tmp_path: Path, during: str) -> None:
    assert advance(Ledger(), edited(tmp_path, "failed", raised(during)), head="a").caught == {}


def renamed(tmp_path: Path, name: str, old: str, new: str) -> Evidence:
    def change(test: dict[str, Any]) -> None:
        test["test"] = test["test"].replace(old, new)

    return edited(tmp_path, name, change)


def test_a_renamed_test_file_neither_counts_a_failure_twice_nor_leaves_it_open(tmp_path: Path) -> None:
    first = advance(Ledger(), evidence("failed"), head="a")
    moved = renamed(tmp_path, "failed", "test_lru_contract.py", "test_lru_replay.py")
    second = advance(parse(first.comment()), moved, head="b")
    assert (len(second.caught), second.open, second.not_run) == (4, 4, 0)
    assert {entry["found"] for entry in second.caught.values()} == {1}
    passed = renamed(tmp_path, "passed", "test_lru_contract.py", "test_lru_replay.py")
    third = advance(parse(second.comment()), passed, head="c")
    assert (len(third.caught), third.fixed, third.open) == (4, 4, 0)


def test_an_uncertain_move_leaves_the_old_failures_as_not_run(tmp_path: Path) -> None:
    # Another function name could be another test: passing there does not fix what failed here.
    first = advance(Ledger(), evidence("failed"), head="a")
    second = advance(first, renamed(tmp_path, "passed", "::test_", "::test_other_"), head="b")
    assert (second.fixed, second.open, second.not_run) == (0, 4, 4)
    comment = render_comment(evidence("passed"), repository=Path("/repo"), ledger=second)
    assert "0 fixed, 0 still failing, 4 not run in the last push" in comment


def test_a_push_that_ran_nothing_changes_no_case() -> None:
    first = advance(Ledger(), evidence("failed"), head="a")
    empty = advance(first, Evidence([], 0, []), head="b")
    assert (empty.caught, empty.tests) == (first.caught, first.tests)


@pytest.mark.parametrize("text", ["", "not json", '{"schema": 99, "caught": {}}', "<!-- other -->"])
def test_a_missing_or_foreign_ledger_starts_afresh(text: str) -> None:
    assert parse(text) == Ledger()


def test_the_hidden_json_cannot_close_its_comment(tmp_path: Path) -> None:
    receipt = json.loads((RECEIPTS / "lru-failed.json").read_text(encoding="utf-8"))
    receipt["contracts"][0]["name"] = "x --> <img src=x>"
    path = tmp_path / "results.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    hidden = advance(Ledger(), load([path]), head="a").comment()
    assert hidden.count("-->") == 1 and "<img" not in hidden
    assert len(parse(hidden).caught) == 4


def test_the_ledger_stays_bounded() -> None:
    ledger = Ledger(caught={f"k{i}": {"found": 1, "kind": "mismatch", "state": "fixed"} for i in range(500)})
    assert len(advance(ledger, evidence("passed"), head="a").caught) == MAX_CAUGHT


def test_the_comment_spans_the_page_and_carries_the_ledger() -> None:
    ledger = advance(Ledger(), evidence("failed"), head="a")
    comment = render_comment(
        evidence("failed"), repository=Path("/repo"), assets="https://x.test/assets", ledger=ledger
    )
    assert comment.startswith('<picture>\n  <source media="(prefers-color-scheme: dark)"')
    assert 'src="https://x.test/assets/sticky-banner-failed-light.svg" width="100%"' in comment
    assert 'srcset="https://x.test/assets/sticky-banner-failed-dark.svg"' in comment
    # The header counts this pull request's failures, and spans the comment like every table.
    names = next(line for line in comment.splitlines() if "**failures fixed**" in line)
    assert names.count('<img width="2000" height="1" align="right" alt="">') == 4
    assert 'alt="0/4 failures fixed"' in comment
    assert "across this pull request's 1 push: 0 fixed, 4 still failing" in names
    assert parse(comment).caught == ledger.caught
    plain = render_comment(evidence("failed"), repository=Path("/repo"))
    assert "<picture>" not in plain and "pytest-quint-connect-ledger" not in plain


def test_cli_extends_the_previous_comment(tmp_path: Path) -> None:
    previous, comment = tmp_path / "previous.md", tmp_path / "comment.md"
    previous.write_text("", encoding="utf-8")
    failed, passed = str(RECEIPTS / "lru-failed.json"), str(RECEIPTS / "lru-passed.json")
    assert main(["report", failed, "--ledger", str(previous), "--head", "a", "--comment", str(comment)]) == 0
    previous.write_text(comment.read_text(encoding="utf-8"), encoding="utf-8")
    assert main(["report", passed, "--ledger", str(previous), "--head", "b", "--comment", str(comment)]) == 0
    assert parse(comment.read_text(encoding="utf-8")).fixed == 4
    assert main(["report", passed, "--ledger", str(tmp_path / "missing.md"), "--comment", str(comment)]) == 0


@pytest.mark.parametrize(
    "receipt, variant", [("passed", "-passed"), ("failed", "-failed"), ("partial", ""), ("replay", "")]
)
def test_quinty_matches_the_outcome(receipt: str, variant: str) -> None:
    comment = render_comment(evidence(receipt), repository=Path("/repo"), assets="https://x.test/assets")
    assert f'src="https://x.test/assets/sticky-banner{variant}-light.svg"' in comment


def test_every_banner_the_comment_can_name_exists() -> None:
    assets = Path(__file__).resolve().parents[1] / "docs" / "assets"
    for variant in ("", "-passed", "-failed"):
        for theme in ("light", "dark"):
            assert (assets / f"sticky-banner{variant}-{theme}.svg").is_file()


def test_the_comment_names_each_history_this_pull_request_fixed() -> None:
    ledger = advance(advance(Ledger(), evidence("failed"), head="a"), evidence("passed"), head="b")
    assert {entry["fixed"] for entry in ledger.caught.values()} == {2}
    comment = render_comment(evidence("passed"), repository=Path("/repo"), ledger=ledger)
    # What went wrong the same way is one line, its named witnesses before its numbered samples.
    assert "**Fixed in this PR**:" in comment
    assert (
        "- ✅ `lru-cache` in `test_lru_contract.py::test_lru_cache`: the code left the model (4); "
        "caught in push 1, fixed in push 2: `witness-evictsLeastRecentlyUsedTest`, " in comment
    )
    assert comment.count("- ✅ `lru-cache` in") == 1
    # A history that fails again is open again, and forgets when it was fixed.
    reopened = advance(ledger, evidence("failed"), head="c")
    assert not any("fixed" in entry for entry in reopened.caught.values())
    assert "**Fixed in this PR**" not in render_comment(evidence("failed"), repository=Path("/repo"), ledger=reopened)


def test_the_header_counts_disagreements_across_every_push() -> None:
    quiet = advance(Ledger(), evidence("passed"), head="a")
    first = render_comment(evidence("passed"), repository=Path("/repo"), ledger=quiet)
    assert "no history left the model or raised, across this pull request's 1 push" in first
    later = advance(advance(quiet, evidence("failed"), head="b"), evidence("passed"), head="c")
    third = render_comment(evidence("passed"), repository=Path("/repo"), ledger=later)
    assert "across this pull request's 3 pushes: 4 fixed, 0 still failing" in third
    assert "| **4/4** |" in third and "**Fixed in this PR**:" in third


def test_the_header_never_contradicts_the_fixes_below_it() -> None:
    ledger = advance(advance(Ledger(), evidence("failed"), head="a"), evidence("passed"), head="b")
    comment = render_comment(evidence("passed"), repository=Path("/repo"), ledger=ledger)
    assert "**Fixed in this PR**:" in comment
    assert "real bugs found" not in comment and "none recorded" not in comment
