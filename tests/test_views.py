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

from pytest_quint_connect import cache
from pytest_quint_connect.cli import main
from pytest_quint_connect.contract import load_contract
from pytest_quint_connect.drawing import describe
from pytest_quint_connect.itf import QList, QMap, QTuple, Record, State, Variant
from pytest_quint_connect.report import load, render_comment
from pytest_quint_connect.views import _decided_by, _lifecycle, _Outcome, _owners, _reading, _scalar, _Taken

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/lru_cache"
LIBRARY = Path(__file__).parent / "data" / "library"
ACTIONS = list(json.loads((LIBRARY / "quint-connect.json").read_text(encoding="utf-8"))["actions"])


def run(project: Path, *options: str, status: int = 0, message: str = "") -> dict[str, Any]:
    """One real session of the library project in its own process; its contract's receipt entry."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *options],
        cwd=project,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == status, result.stdout + result.stderr
    assert message in result.stdout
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


def test_questions_keep_typed_answers_on_a_cache_hit_and_recheck_acceptance(tmp_path: Path) -> None:
    project = library(tmp_path)
    entry = run(project, "--quint-fresh")
    answers = entry["questions"]
    assert len(answers) == 8
    assert answers["jumpQueue"]["actual"] is False
    assert answers["payFine"]["actual"] is True and answers["payFine"]["story"] == "aFineBlocksTheNextLoanTest"
    assert answers["nextReader"]["actual"] == 1
    assert answers["passOn"]["actual"] == "ready_for_pickup"
    manifest = project / "quint-connect.json"
    data = json.loads(manifest.read_text())
    data["questions"]["nextReader"]["accepted"] = 2
    manifest.write_text(json.dumps(data))
    run(project, status=1, message="Accepted 2, the model now says 1.")
    cached = run(
        project, status=1, message="If the new rule is intended, run `pytest-quint-connect accept quint-connect.json`."
    )
    assert cached["trace_source"] == "cached"
    assert cached["tests"][0]["outcomes"]["questions"] == "failed"
    assert cached["questions"]["nextReader"]["actual"] == 1
    assert main(["accept", str(manifest)]) == 0
    data["questions"]["nextReader"]["accepted"] = 1
    assert manifest.read_text() == json.dumps(data)
    assert run(project)["questions"] == answers


def test_a_question_can_be_answered_with_a_set_or_a_list(tmp_path: Path) -> None:
    def ask(expression: str, accepted: object) -> dict[str, Any]:
        return {"question": expression, "setup": "init", "ask": expression, "accepted": accepted}

    questions = {
        "set": ask('Set("b", "a").union(Set("c"))', ["a", "b", "c"]),
        "range": ask("1.to(3)", [1, 2, 3]),
        "list": ask('["b", "a"]', ["b", "a"]),
        "empty": ask("Set(1).exclude(Set(1))", []),
    }
    project = library(tmp_path, questions=questions)
    assert {k: q["actual"] for k, q in run(project)["questions"].items()} == {
        k: q["accepted"] for k, q in questions.items()
    }
    questions["list"]["accepted"] = ["a", "b"]
    questions["range"]["accepted"] = [True]
    questions["set"]["ask"] = 'Set(("a", 1))'
    project = library(tmp_path / "changed", questions=questions)
    changed = run(project, status=1, message="Accepted a, b, the model now says b, a.")["questions"]
    assert changed["range"]["error"] == "expected boolean list"
    assert "a set or list" in changed["set"]["error"]
    questions["set"]["ask"], questions["range"]["accepted"] = 'Set("z")', [7]
    (project / "quint-connect.json").write_text(
        json.dumps(json.loads((project / "quint-connect.json").read_text()) | {"questions": questions})
    )
    assert main(["accept", str(project / "quint-connect.json")]) == 0
    accepted = json.loads((project / "quint-connect.json").read_text())["questions"]
    assert [accepted[k]["accepted"] for k in ("set", "range", "list")] == [["z"], [1, 2, 3], ["b", "a"]]


def test_a_model_without_a_lifecycle_answers_questions_too(tmp_path: Path) -> None:
    full = 'init.then(store("a", 1)).then(store("b", 2))'
    questions = {
        "evicted": {
            "question": "Which keys are kept when a third key is stored?",
            "setup": f'{full}.then(store("c", 3))',
            "ask": "observed.entries.foldl([], (kept, e) => kept.append(e.key))",
            "accepted": ["b", "c"],
        },
        "miss": {
            "question": "What does looking up a missing key say?",
            "setup": f'{full}.then(fetch("z"))',
            "ask": "observed.lastRead",
            "accepted": "Miss",
        },
    }
    project = tmp_path / "lru"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns(".artifacts", "__pycache__", ".pytest_cache"))
    manifest = project / "quint-connect.json"
    manifest.write_text(json.dumps(json.loads(manifest.read_text(encoding="utf-8")) | {"questions": questions}))
    assert [q["actual"] for q in run(project)["questions"].values()] == [["b", "c"], "Miss"]


def test_model_change_is_visible_even_when_replay_agrees(tmp_path: Path) -> None:
    project = library(tmp_path)
    desk = project / "desk.qnt"
    # The night job now cancels active loans. The echo driver still agrees with every history.
    desk.write_text(
        desk.read_text().replace('!= "ready_for_pickup") { ...l, answer: "" }', '== "lapsed") { ...l, answer: "" }')
    )
    entry = run(
        project,
        status=1,
        message="cancelLoan] Can the night job cancel a loan after pickup? Accepted No, the model now says Yes.",
    )
    assert entry["questions"]["cancelLoan"]["actual"] is True
    assert [k for k, v in entry["tests"][0]["outcomes"].items() if v != "passed"] == ["questions"]


def test_answers_survive_a_failed_witness(tmp_path: Path) -> None:
    project = library(tmp_path)
    desk = project / "desk.qnt"
    # This change also breaks an assertion in aFineBlocksTheNextLoanTest.
    desk.write_text(desk.read_text().replace("late or l.fined.get(reader)", "l.fined.get(reader)"))
    entry = run(project, "-k", "questions", status=1, message="lateFine")
    assert "aFineBlocksTheNextLoanTest" in entry["generation_failure"]
    assert "lateFine" in entry["generation_failure"]
    assert entry["questions"]["lateFine"]["actual"] is False
    assert entry["questions"]["lateFine"]["accepted"] is True
    assert "error" in entry["questions"]["payFine"]
    assert "traces" not in entry and not entry["tests"][0]["complete"]


def test_order_and_kinds_are_kept_when_reusing_answers(tmp_path: Path) -> None:
    base = {"question": "How many?", "setup": "init", "ask": "observed.holds.length()", "accepted": 0}
    questions = {"z": base, "a": base | {"kind": "gap"}, "y": base | {"kind": "simplification"}}
    project = library(tmp_path, questions=questions)
    entry = run(project)
    assert list(entry["questions"]) == ["z", "a", "y"]
    assert [q["kind"] for q in entry["questions"].values()] == ["rule", "gap", "simplification"]
    manifest = project / "quint-connect.json"
    data = json.loads(manifest.read_text())
    data["questions"] = {"y": base, "a": base, "z": base}
    manifest.write_text(json.dumps(data))
    cached = run(project)
    assert cached["trace_source"] == "cached"
    assert list(cached["questions"]) == ["y", "a", "z"]
    assert cached["questions"]["a"]["kind"] == "rule"


def test_changing_the_evaluator_invalidates_both_caches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    contract = load_contract(library(tmp_path) / "quint-connect.json")

    def fingerprints() -> tuple[str, str]:
        return cache.trace_cache_key(contract, contract.quint_version), cache.proof_fingerprint(contract)[0]

    first = fingerprints()
    other = tmp_path / "other.cjs"
    other.write_text("// changed")
    monkeypatch.setattr(cache, "QUESTION_EVALUATOR", other)
    second = fingerprints()
    assert first[0] != second[0] and first[1] != second[1]


def test_a_refused_setup_and_an_evaluation_error_cannot_be_accepted(tmp_path: Path) -> None:
    questions = {
        "bad": {
            "question": "Was the book returned?",
            "setup": "init.then(collect(2))",
            "ask": "true",
            "accepted": False,
        },
        "missing": {
            "question": "Who borrowed it?",
            "setup": "init",
            "ask": "observed.holds[0].reader",
            "accepted": 0,
        },
        "flag": {"question": "An amount?", "setup": "init", "ask": "true", "accepted": 1},
        "invalid": {
            "question": "An invalid expression?",
            "setup": "init",
            "ask": "1 + true",
            "accepted": 1,
        },
        "fee": {"question": "How much?", "setup": "init", "ask": "447 - 43", "unit": "cents", "accepted": 401},
    }
    project = library(tmp_path, questions=questions)
    entry = run(project, status=1, message="Accepted $4.01, the model now says $4.04.")
    assert "setup refused" in entry["questions"]["bad"]["error"]
    assert "bounds" in entry["questions"]["missing"]["error"]
    assert entry["questions"]["flag"]["error"] == "expected count"
    assert "error" in entry["questions"]["invalid"]
    assert entry["questions"]["fee"]["actual"] == 404
    manifest = project / "quint-connect.json"
    before = manifest.read_bytes()
    assert main(["accept", str(manifest)]) == 2
    assert manifest.read_bytes() == before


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
    entry = run(library(tmp_path), "-k", "witness-aFine")
    assert entry["views"] == shown
    assert entry["questions"]["payFine"]["actual"] is True
    assert "questions" in entry["tests"][0]["not_passed"]


def test_a_contract_skipped_as_unchanged_keeps_its_views_until_the_manifest_changes(
    shown: dict[str, Any], tmp_path: Path
) -> None:
    project = library(tmp_path)
    run(project, "--quint-require-complete")
    receipt = project / ".artifacts/quint-connect/results.json"
    skipped = run(project, "--quint-require-complete", "--quint-skip-unchanged", str(receipt))
    assert skipped["skipped_unchanged"] is True and skipped["views"] == shown
    assert skipped["questions"]["passOn"]["actual"] == "ready_for_pickup"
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
    combined = merged(tmp_path / "merged.json", witnesses, rest)
    assert combined["views"] == shown
    assert combined["tests"][0]["complete"] and combined["questions"]["nextReader"]["actual"] == 1
    assert describe(shown, ACTIONS)[2] == "```mermaid"
    comment = render_comment(load([tmp_path / "merged.json"]), repository=tmp_path)
    assert "Hold lifecycle" in comment and "the model’s answers" in comment
    assert comment.count("Can the night job cancel") == 1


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
    assert comment.index("failure symptom") < comment.index("```diff") < comment.index("the model’s answers")
    assert (
        comment.index("the model’s answers")
        < comment.index("Hold lifecycle")
        < comment.index("grouped by how they end")
    )
    assert "flowchart TB" in comment and "stroke-dasharray" in comment
    assert "An uncollected book moves on" in comment and "flowchart LR" in comment
    assert "Does a late return fine" in comment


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


def told(*outcomes: tuple[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """What the views offer as the reason for each outcome, from the arguments and facts of the calls that had it."""
    group = [
        _Outcome(to, {}, None, [{name: _scalar(value) for name, value in call.items()} for call in calls])
        for to, calls in outcomes
    ]
    return {str(outcome.to): when for outcome, when in _decided_by(group)}


def pool(amount: int) -> QList:
    return QList([Record({"a": 0, "b": 1_000_000, "c": amount})])


def test_a_compound_value_is_never_offered_as_a_reason() -> None:
    """Few calls share a whole record or list, so it tells any two outcomes apart by accident."""
    closed = [{"config": pool(29897)}, {"config": pool(0)}]
    opened = [{"config": pool(5)}, {"config": pool(6)}, {"config": pool(7)}]
    assert told(("Closed", closed), ("Open", opened)) == {"Closed": {}, "Open": {}}
    for compound in (QList([1, 2]), QMap({1: 2}), Record({"a": 1}), Variant("Paid", 5)):
        assert told(("Closed", [{"x": compound}]), ("Open", [{"x": 1}, {"x": 2}, {"x": 3}]))["Closed"] == {}
    # The other values of the same argument are still a reason, and so is a variant without a payload.
    empty = Variant("Empty", QTuple())
    assert told(("Closed", [{"x": empty}]), ("Open", [{"x": Variant("Paid", 5)}, {"x": Variant("Paid", 6)}])) == {
        "Closed": {"x": ["Empty"]},
        "Open": {},
    }


def test_many_values_are_never_offered_as_a_reason() -> None:
    assert told(("Closed", [{"x": 1}, {"x": 2}, {"x": 3}]), ("Open", [{"x": n} for n in range(4, 9)])) == {
        "Closed": {},
        "Open": {},
    }


def test_a_named_fact_is_preferred_to_an_argument_that_fits_as_well() -> None:
    def ask(reader: str, fined: bool) -> list[_Taken]:
        before: dict[str, Any] = {"Hold": {None: "ready"}, "Fined": {None: fined}}
        after = {**before, "Hold": {None: "ready" if fined else "borrowed"}}
        nobody: dict[str, Any] = {"Hold": {}, "Fined": {}}
        start = _Taken("init", {}, {}, nobody, before, nobody)
        return [start, _Taken("ask", {"reader": reader}, {"reader": reader}, before, after, nobody)]

    # Only Ann is ever fined here, so her name separates the outcomes too, but it is not why.
    histories = [(None, ask("ann", True)), (None, ask("bob", False)), (None, ask("bob", False))]
    (step,) = _lifecycle("Hold", ("Fined",), None, histories, {})["steps"]
    assert {one["to"]: one["when"] for one in step["outcomes"]} == {
        "ready": {"Fined": [True]},
        "borrowed": {"Fined": [False]},
    }


def test_paths_reach_lists_maps_records_and_pointers() -> None:
    model = state(
        seen=Record(
            {
                "holds": QList([Record({"reader": "ann", "paid": Variant("Paid", 5)}), Record({"reader": "bob"})]),
                "fined": QMap({"ann": True, "bob": False}),
            }
        )
    )
    assert _reading("seen.holds[].paid", model) == {0: "Paid(5)"}
    assert _reading("seen.holds[1].reader", model) == {None: "bob"}
    assert _reading("seen.fined[]", model) == {"ann": True, "bob": False}
    assert _reading("seen.fined[seen.holds[].reader]", model) == {0: True, 1: False}
    assert _owners("seen.fined[seen.holds[].reader]", model) == {0: "reader ann", 1: "reader bob"}
    assert _reading("seen.holds[7].reader", model) == {} and _reading("gone.away", model) == {}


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


def test_questions_only_does_not_claim_any_replay(tmp_path: Path) -> None:
    q = {
        "kind": "author",
        "question": "Does this record pass validation?",
        "setup": "init",
        "ask": "oneCopy",
        "accepted": True,
    }
    project = library(tmp_path, questions={"validation": q})
    entry = run(project, "-k", "questions")
    assert entry["tests"][0]["outcomes"] == {"questions": "passed"}
    comment = render_comment(load([project / ".artifacts/quint-connect/results.json"]), repository=project)
    assert "replayed, plus" not in comment
    assert comment.index("grouped by how they end") < comment.index("For the model's author")
    assert comment.count("Does this record pass validation?") == 1
