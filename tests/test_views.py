"""What a receipt records of the model for its readers, from a real Quint run of ``data/library``.

The model is split over three files and keeps what matters about a hold in several places: the hold's own status, its
reader's fine, and the desk's last answer. Returning one reader's book also moves another reader's hold. The replay
answers with the model's own expectations, so these tests are about what is read from the generated histories.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from pytest_quint_connect.cli import main
from pytest_quint_connect.drawing import describe
from pytest_quint_connect.itf import QList, QMap, Record, State, Variant
from pytest_quint_connect.report import load, render_comment
from pytest_quint_connect.views import _decided_by, _Outcome, _owners, _reading

LIBRARY = Path(__file__).parent / "data" / "library"
ACTIONS = list(json.loads((LIBRARY / "quint-connect.json").read_text(encoding="utf-8"))["actions"])


def run(project: Path, *options: str, status: int = 0) -> dict[str, Any]:
    """One real session of the library project in its own process; its contract's receipt entry."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *options],
        cwd=project,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == status, result.stdout + result.stderr
    receipt = json.loads((project / ".artifacts/quint-connect/results.json").read_text(encoding="utf-8"))
    return receipt["contracts"][0]


def library(tmp_path: Path, **changes: Any) -> Path:
    project = tmp_path / "library"
    shutil.copytree(LIBRARY, project)
    # Not named test_*.py, so this repository's own test run does not collect it.
    (project / "pytest.ini").write_text("[pytest]\npython_files = library_contract.py\n", encoding="utf-8")
    manifest = project / "quint-connect.json"
    data = json.loads(manifest.read_text(encoding="utf-8")) | changes
    manifest.write_text(json.dumps({key: value for key, value in data.items() if value is not None}), encoding="utf-8")
    return project


@pytest.fixture(scope="module")
def shown(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    return run(library(tmp_path_factory.mktemp("views")))["views"]


def outcomes(views: dict[str, Any], state: str, action: str, *, other: bool = False) -> list[tuple[Any, Any, Any]]:
    """``(when, to, changes)`` of one action in one state of the only lifecycle."""
    (lifecycle,) = views["lifecycles"]
    (step,) = [
        step
        for step in lifecycle["steps"]
        if (step["from"], step["action"], step.get("other", False)) == (state, action, other)
    ]
    return [(outcome["when"], outcome["to"], outcome["changes"]) for outcome in step["outcomes"]]


def test_a_lifecycle_follows_one_fact_of_every_element_through_every_history(shown: dict[str, Any]) -> None:
    (lifecycle,) = shown["lifecycles"]
    assert shown["histories"] == 43 and shown["unknown"] == [] and shown["answer"] == "Desk"
    assert [state["value"] for state in lifecycle["states"]] == [
        "ready_for_pickup",
        "waiting",
        "borrowed",
        "returned",
        "lapsed",
    ]
    assert lifecycle["begins"] == [
        {"value": "ready_for_pickup", "actions": ["request"]},
        {"value": "waiting", "actions": ["request"]},
    ]


def test_an_outcome_says_what_told_it_from_the_others(shown: dict[str, Any]) -> None:
    # An argument of the call decides one, a fact read through a pointer to the hold's reader the other.
    assert sorted(outcomes(shown, "borrowed", "giveBack"), key=str) == [
        ({"late": [False]}, "returned", {}),
        ({"late": [True]}, "returned", {"Fined": True}),
    ]
    assert sorted(outcomes(shown, "ready_for_pickup", "collect"), key=str) == [
        ({"Fined": [False]}, "borrowed", {}),
        ({"Fined": [True]}, "ready_for_pickup", {}),
    ]


def test_a_step_about_another_element_is_recorded_as_such(shown: dict[str, Any]) -> None:
    assert [(to, changes) for _, to, changes in outcomes(shown, "waiting", "giveBack", other=True)] == [
        ("ready_for_pickup", {})
    ]
    # The same call on this very hold is another matter: a book nobody has cannot be given back.
    assert [to for _, to, _ in outcomes(shown, "waiting", "giveBack")] == ["waiting"]


def test_what_was_never_tried_is_recorded_and_not_taken_for_a_rule(shown: dict[str, Any]) -> None:
    (lifecycle,) = shown["lifecycles"]
    lapse = next(step for step in lifecycle["steps"] if (step["from"], step["action"]) == ("ready_for_pickup", "lapse"))
    assert lapse["untried"] == {"Fined": [True]}
    assert lifecycle["about"] == ["collect", "giveBack", "lapse"]


def test_a_scenario_tells_each_step_its_changes_and_its_answer(shown: dict[str, Any]) -> None:
    scenario = next(one for one in shown["scenarios"] if one["name"] == "theNextReaderGetsItTest")
    assert [step["action"] for step in scenario["steps"]] == [
        "init",
        "request",
        "request",
        "collect",
        "giveBack",
        "collect",
    ]
    returned = scenario["steps"][4]
    # "hold 0" rather than an argument's name; two holds are told apart, and the desk's reply is not a change.
    assert returned["about"] == ["Hold", 0] and returned["arguments"] == {"late": False}
    assert returned["changes"] == [
        ["Hold", 0, "borrowed", "returned"],
        ["Hold", 1, "waiting", "ready_for_pickup"],
    ]
    assert returned["answer"] == "thank_you"


def test_one_seed_gives_one_result(shown: dict[str, Any], tmp_path: Path) -> None:
    assert run(library(tmp_path))["views"] == shown


def test_a_filtered_session_shows_the_same_model(shown: dict[str, Any], tmp_path: Path) -> None:
    # Every shard of a run generates every history, so any shard's receipt can stand for the contract.
    assert run(library(tmp_path), "-k", "witness-aFine")["views"] == shown


def test_a_contract_skipped_as_unchanged_keeps_its_views_until_the_manifest_changes(
    shown: dict[str, Any], tmp_path: Path
) -> None:
    project = library(tmp_path)
    run(project, "--quint-require-complete")
    receipt = project / ".artifacts/quint-connect/results.json"
    skipped = run(project, "--quint-require-complete", "--quint-skip-unchanged", str(receipt))
    assert skipped["skipped_unchanged"] is True and skipped["views"] == shown
    manifest = project / "quint-connect.json"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace('"Fined"', '"Owes money"'), encoding="utf-8")
    renamed = run(project, "--quint-require-complete", "--quint-skip-unchanged", str(receipt))
    assert "skipped_unchanged" not in renamed
    assert set(renamed["views"]["lifecycles"][0]["states"][0]["facts"]) == {"Owes money"}


def job(directory: Path, project: Path, *options: str, **changes: Any) -> Path:
    """One job of a split run: its receipt, as a final job downloads it, with ``changes`` to its contract."""
    run(project, *options)
    receipt = json.loads((project / ".artifacts/quint-connect/results.json").read_text(encoding="utf-8"))
    receipt["contracts"][0] |= changes
    directory.mkdir()
    (directory / "results.json").write_text(json.dumps(receipt), encoding="utf-8")
    return directory / "results.json"


def merged(output: Path, *receipts: Path) -> dict[str, Any]:
    assert main(["merge", *map(str, receipts), "--output", str(output)]) == 0
    return json.loads(output.read_text(encoding="utf-8"))["contracts"][0]


def test_a_split_run_merges_to_the_views_of_a_full_one(shown: dict[str, Any], tmp_path: Path) -> None:
    project = library(tmp_path)
    witnesses = job(tmp_path / "a", project, "-k", "witness")
    rest = job(tmp_path / "b", project, "-k", "not witness")
    assert merged(tmp_path / "merged.json", witnesses, rest)["views"] == shown
    assert describe(shown, ACTIONS)[2] == "```mermaid"
    assert "\n".join(describe(shown, ACTIONS)) in render_comment(load([tmp_path / "merged.json"]), repository=tmp_path)


def test_a_failing_run_shows_its_grouped_failures_and_the_same_model(shown: dict[str, Any], tmp_path: Path) -> None:
    """The views say what the model claims, so a bug in the code changes the verdict above them and not them."""
    project = library(tmp_path)
    driver = project / "library_contract.py"
    faulty = driver.read_text(encoding="utf-8").replace(
        "return self.current", 'return dict(self.current) | {"answer": "?"}'
    )
    driver.write_text(faulty, encoding="utf-8")
    entry = run(project, status=1)
    assert entry["views"] == shown
    receipt = project / ".artifacts/quint-connect/results.json"
    comment = render_comment(load([receipt]), repository=project)
    assert "43 histories left the model" in comment
    assert "\n".join(describe(shown, ACTIONS)) in comment


def test_jobs_that_read_the_views_differently_merge_to_one_of_them_in_any_order(
    shown: dict[str, Any], tmp_path: Path
) -> None:
    """A job that replayed nothing does not know which arguments a generated driver declares."""
    project = library(tmp_path)
    guessed = shown | {"scenarios": shown["scenarios"][:1]}
    declared = shown | {"declared_arguments": True}
    receipts = [
        job(tmp_path / "a", project, "-k", "witness-aFine", views=guessed),
        job(tmp_path / "b", project, "-k", "witness-theNext", views=declared),
        job(tmp_path / "c", project, "-k", "sample-1", views=None),
        job(tmp_path / "d", project, "-k", "sample-2", views=None, views_error="OSError: no trace"),
    ]
    for order in (receipts, receipts[::-1]):
        entry = merged(tmp_path / "merged.json", *order)
        assert entry["views"] == declared and "views_error" not in entry
    entry = merged(tmp_path / "merged.json", *receipts[2:])
    assert "views" not in entry and entry["views_error"] == "OSError: no trace"


def test_a_path_the_model_does_not_have_is_named_and_fails_nothing(tmp_path: Path) -> None:
    views = {
        "facts": {"Hold": "observed.holds[].status", "Shelf": "observed.shelves[].status"},
        "lifecycles": {"Hold": [], "Shelf": []},
    }
    entry = run(library(tmp_path, views=views), "-k", "witness")
    assert entry["views"]["unknown"] == ["Shelf"] and [one["name"] for one in entry["views"]["lifecycles"]] == ["Hold"]


def test_a_fact_with_too_many_values_is_no_lifecycle(tmp_path: Path) -> None:
    views = {"facts": {"Holds": "observed.holds"}, "lifecycles": {"Holds": []}}
    (lifecycle,) = run(library(tmp_path, views=views), "-k", "witness")["views"]["lifecycles"]
    assert set(lifecycle) == {"name", "too_many"} and lifecycle["too_many"] > 12


def test_a_contract_that_asks_for_no_views_records_none(tmp_path: Path) -> None:
    entry = run(library(tmp_path, views=None), "-k", "witness")
    assert "views" not in entry and "views_error" not in entry and entry["illustrated"]


def test_a_fault_while_reading_views_is_reported_and_fails_nothing(tmp_path: Path) -> None:
    project = library(tmp_path)
    (project / "broken_views.py").write_text(
        "import pytest_quint_connect.views as module\n\n\n"
        "def broken(*_):\n    raise RuntimeError('no picture today')\n\n\nmodule.views = broken\n",
        encoding="utf-8",
    )
    entry = run(project, "-p", "broken_views", "-k", "witness")
    assert entry["views_error"] == "RuntimeError: no picture today" and "views" not in entry


def state(**values: Any) -> State:
    return State(0, values, {})


def test_paths_reach_lists_maps_records_and_pointers() -> None:
    model = state(
        seen=Record(
            {
                "orders": QList([Record({"buyer": "ann", "paid": Variant("Paid", 5)}), Record({"buyer": "bob"})]),
                "let_in": QMap({"ann": True, "bob": False}),
            }
        )
    )
    assert _reading("seen.orders[].paid", model) == {0: "Paid(5)"}
    assert _reading("seen.orders[1].buyer", model) == {None: "bob"}
    assert _reading("seen.let_in[]", model) == {"ann": True, "bob": False}
    assert _reading("seen.let_in[seen.orders[].buyer]", model) == {0: True, 1: False}
    assert _owners("seen.let_in[seen.orders[].buyer]", model) == {0: "buyer ann", 1: "buyer bob"}
    assert _reading("seen.orders[7].buyer", model) == {} and _reading("gone.away", model) == {}


def test_a_condition_is_claimed_only_when_no_other_call_had_it() -> None:
    def outcome(to: str, *calls: dict[str, Any]) -> _Outcome:
        return _Outcome(to, {}, None, list(calls))

    full, part = outcome("over", {"amount": 5}, {"amount": 5}), outcome("open", {"amount": 2}, {"amount": 1})
    assert {one.to: when for one, when in _decided_by([part, full])} == {
        "over": {"amount": [5]},
        "open": {"amount": [2, 1]},
    }
    # The same argument led to both: nothing here explains the difference, so nothing is claimed.
    mixed = _decided_by([outcome("over", {"amount": 5}), outcome("open", {"amount": 5}, {"amount": 2})])
    assert all(when == {} for _, when in mixed)
    # A flag is not the number 0, though Python calls them equal.
    flags = _decided_by([outcome("over", {"late": False}), outcome("open", {"late": True})])
    assert {one.to: when for one, when in flags} == {"over": {"late": [False]}, "open": {"late": [True]}}
