"""The replay engine on real Quint traces, without running Quint."""

import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from lru_support import DATA, IMPLEMENTATIONS, MANIFEST, CacheDriver

from pytest_quint_connect import HistoryContext, ImportEscape, ReplayMismatch, Step, TraceError, replay_trace
from pytest_quint_connect.contract import Attestation, load_contract
from pytest_quint_connect.itf import load_trace
from pytest_quint_connect.replay import MAX_MESSAGE, step_failure, steps

CONTRACT = load_contract(MANIFEST)
SAMPLE = DATA / "lru" / "sample-5.itf.json"
WITNESS = DATA / "lru" / "witness-evicts.itf.json"


def factory(name: str = "list"):
    return lambda context: CacheDriver(IMPLEMENTATIONS[context.mutant or name])


def edited(tmp_path: Path, source: Path, edit) -> Path:
    document = json.loads(source.read_text())
    edit(document)
    path = tmp_path / source.name
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_correct_and_refactored_caches_conform() -> None:
    for name in ("list", "ordered"):
        for trace in (SAMPLE, WITNESS):
            result = replay_trace(trace, CONTRACT, factory(name))
            assert result.actions[0] == "init" and len(result.actions) == len(load_trace(trace).states)


def test_behavioral_fault_is_a_mismatch_with_a_located_diff() -> None:
    with pytest.raises(ReplayMismatch) as caught:
        replay_trace(WITNESS, CONTRACT, factory("stale-read"), reproduce="pytest x --quint-replay y")
    mismatch = caught.value
    assert mismatch.state == 3 and mismatch.action == "fetch"
    assert {d.path for d in mismatch.diff} == {
        "entries[0].key",
        "entries[0].value",
        "entries[1].key",
        "entries[1].value",
    }
    text = str(mismatch)
    assert "seed:   7" in text and "reproduce: pytest x --quint-replay y" in text
    assert json.loads(json.dumps(mismatch.as_json()))["expected"]["entries"][0] == {"key": "b", "value": 2}


def test_a_generated_driver_names_only_the_actions_own_arguments() -> None:
    # The event record also carries value=0 for fetch, which takes only a key; the generated base knows that.
    with pytest.raises(ReplayMismatch) as caught:
        replay_trace(WITNESS, CONTRACT, factory("stale-read"))
    mismatch = caught.value
    assert dict(mismatch.arguments) == {"key": "a"} and mismatch.event_fields is False
    assert "state:  3 after action fetch(key='a')" in str(mismatch)
    assert mismatch.as_json()["arguments"] == {"key": "a"} and mismatch.as_json()["event_fields"] is False
    parameters = replay_trace(WITNESS, CONTRACT, factory()).parameters
    assert parameters == {"init": (), "store": ("key", "value"), "fetch": ("key",), "inspect": ()}


def test_a_hand_written_driver_labels_the_whole_event_record() -> None:
    # Without declared parameters the engine cannot tell an argument from a filler field, so it says which it shows.
    with pytest.raises(ReplayMismatch) as caught:
        replay_trace(WITNESS, CONTRACT, lambda context: Recording(implementation="stale-read"))
    mismatch = caught.value
    assert mismatch.event_fields is True and dict(mismatch.arguments) == {"key": "a", "value": 0}
    assert "state:  3 after action fetch(event: key='a', value=0)" in str(mismatch)
    assert replay_trace(WITNESS, CONTRACT, lambda context: Recording()).parameters is None


def test_changed_expectation_in_a_real_trace_is_rejected(tmp_path: Path) -> None:
    def corrupt(document: dict) -> None:
        document["states"][2]["observed"]["lastRead"] = {"tag": "Miss", "value": {"#tup": []}}

    with pytest.raises(ReplayMismatch, match="lastRead"):
        replay_trace(edited(tmp_path, WITNESS, corrupt), CONTRACT, factory())


@pytest.mark.parametrize("keep", [0, 1])
def test_empty_and_single_state_traces_fail(tmp_path: Path, keep: int) -> None:
    path = edited(tmp_path, SAMPLE, lambda document: document.update(states=document["states"][:keep]))
    with pytest.raises(TraceError, match="at least two"):
        replay_trace(path, CONTRACT, factory())


def test_undeclared_action_fails(tmp_path: Path) -> None:
    def rename(document: dict) -> None:
        document["states"][1]["event"]["op"] = "delete"
        document["states"][1]["mbt::actionTaken"] = "delete"

    with pytest.raises(TraceError, match="undeclared action 'delete'"):
        replay_trace(edited(tmp_path, SAMPLE, rename), CONTRACT, factory())


def test_event_label_must_agree_with_the_action_quint_took(tmp_path: Path) -> None:
    def mislabel(document: dict) -> None:
        state = document["states"][1]
        state["mbt::actionTaken"] = "store" if state["event"]["op"] == "fetch" else "fetch"

    with pytest.raises(TraceError, match="wrong event"):
        replay_trace(edited(tmp_path, SAMPLE, mislabel), CONTRACT, factory())


def test_unbranched_step_is_recorded_under_the_step_name_and_still_replays() -> None:
    # Found by the dogfood contract: session.qnt's `step` calls one action without `any`, so
    # Quint 0.35.0 records mbt::actionTaken as "step"; the event still names the real action.
    contract = load_contract(Path(__file__).resolve().parents[1] / "dogfood" / "quint-connect.json")
    trace = load_trace(DATA / "session" / "sample-0.itf.json")
    assert [state["mbt::actionTaken"] for state in trace.states][1:] == ["step"] * (len(trace.states) - 1)
    assert [step.action for step, _ in steps(trace, contract)][1:] == ["session"] * (len(trace.states) - 1)


def test_mbt_steps_carry_unwrapped_picks() -> None:
    planned = list(steps(load_trace(SAMPLE), CONTRACT))
    step, _ = planned[1]
    assert step.picks is not None and set(step.picks) == {"key", "value"}
    assert step.args["key"] == step.picks["key"]
    init, _ = planned[0]
    assert init.picks is not None and dict(init.picks) == {"key": None, "value": None}


class Recording:
    """A driver that implements only the protocol: no generated base, so no declared action parameters."""

    def __init__(self, fail_at: int | None = None, implementation: str = "list") -> None:
        self.inner = CacheDriver(IMPLEMENTATIONS[implementation])
        self.fail_at = fail_at
        self.closed = False

    def step(self, step: Step) -> None:
        if step.index == self.fail_at:
            raise RuntimeError("driver crashed")
        self.inner.step(step)

    def observe(self) -> Any:
        return self.inner.observe()

    def close(self) -> None:
        self.closed = True


def test_each_history_gets_a_fresh_driver_and_work_dir_and_is_closed_on_failure() -> None:
    made: list[tuple[Recording, HistoryContext]] = []

    def start(context: HistoryContext) -> Recording:
        assert context.work_dir.is_dir() and not any(context.work_dir.iterdir())
        driver = Recording(fail_at=2 if made else None)
        made.append((driver, context))
        return driver

    replay_trace(SAMPLE, CONTRACT, start)
    with pytest.raises(RuntimeError, match="driver crashed"):
        replay_trace(SAMPLE, CONTRACT, start)
    assert [driver.closed for driver, _ in made] == [True, True]
    assert made[0][0] is not made[1][0]
    assert not made[0][1].work_dir.exists() and not made[1][1].work_dir.exists()


class Isolated:
    """An isolation that logs when it starts and ends around a driver, and can fail to end."""

    def __init__(self, *, broken: bool = False, fail_at: int | None = None, implementation: str = "list") -> None:
        self.broken, self.fail_at, self.implementation = broken, fail_at, implementation
        self.log: list[str] = []

    @contextmanager
    def isolation(self) -> Iterator[None]:
        self.log.append("enter")
        try:
            yield
        finally:
            self.log.append("exit")
            if self.broken:
                raise OSError("rollback refused")

    def factory(self, context: HistoryContext) -> Recording:
        self.log.append("factory")
        log = self.log

        class Logged(Recording):
            def close(self) -> None:
                log.append("close")

        return Logged(fail_at=self.fail_at, implementation=self.implementation)

    def replay(self, trace: Path = WITNESS) -> None:
        replay_trace(trace, CONTRACT, self.factory, isolation=self.isolation)


@pytest.mark.parametrize(
    ("options", "raised"),
    [({}, None), ({"implementation": "stale-read"}, ReplayMismatch), ({"fail_at": 2}, RuntimeError)],
    ids=["success", "mismatch", "exception"],
)
def test_isolation_surrounds_the_driver_however_the_history_ends(options: dict, raised: type | None) -> None:
    run = Isolated(**options)
    if raised is None:
        run.replay()
    else:
        with pytest.raises(raised):
            run.replay()
    assert run.log == ["enter", "factory", "close", "exit"]


def test_an_isolation_that_fails_to_end_fails_a_matching_history() -> None:
    with pytest.raises(OSError, match="rollback refused") as caught:
        Isolated(broken=True).replay()
    assert f"isolation raised this while starting or ending, replaying {WITNESS}" in "".join(caught.value.__notes__)


def test_an_isolation_that_fails_to_end_never_masks_the_mismatch() -> None:
    with pytest.raises(ReplayMismatch) as caught:
        Isolated(broken=True, implementation="stale-read").replay()
    assert caught.value.state == 3
    assert caught.value.isolation_error == "OSError: rollback refused"
    assert "isolation also failed to end: OSError: rollback refused" in str(caught.value)
    assert caught.value.as_json()["isolation_error"] == "OSError: rollback refused"
    with pytest.raises(ReplayMismatch) as clean:
        Isolated(implementation="stale-read").replay()
    assert clean.value.isolation_error is None and "isolation" not in str(clean.value)
    assert "isolation_error" not in clean.value.as_json()


def test_an_isolation_that_fails_to_end_never_masks_a_driver_error() -> None:
    with pytest.raises(RuntimeError, match="driver crashed") as caught:
        Isolated(broken=True, fail_at=2).replay()
    assert "isolation also failed to end: OSError: rollback refused" in "".join(caught.value.__notes__)


def test_an_isolation_cannot_swallow_a_mismatch() -> None:
    # A context manager whose __exit__ returns true would turn a divergence into a pass.
    @contextmanager
    def swallowing() -> Iterator[None]:
        try:
            yield
        except Exception:
            pass

    with pytest.raises(ReplayMismatch):
        replay_trace(WITNESS, CONTRACT, factory("stale-read"), isolation=swallowing)


def test_a_driver_error_names_the_history_and_step_it_happened_in() -> None:
    with pytest.raises(RuntimeError, match="driver crashed") as caught:
        replay_trace(
            WITNESS,
            CONTRACT,
            lambda context: Recording(fail_at=3),
            mutant="stale-read",
            reproduce="pytest x --quint-replay y",
        )
    # The driver's own exception propagates unchanged; the location is a note on it.
    assert type(caught.value) is RuntimeError and str(caught.value) == "driver crashed"
    note = "\n".join(caught.value.__notes__)
    assert "Quint contract 'lru-cache': the driver raised during this history" in note
    assert f"trace:  {WITNESS}" in note
    assert "state:  3, applying action fetch(event: key='a', value=0)" in note
    assert "mutant: stale-read" in note and "seed:   7" in note
    assert "reproduce: pytest x --quint-replay y" in note


def test_a_driver_error_carries_where_it_happened_and_a_bounded_message() -> None:
    class Unreadable(Recording):
        def observe(self) -> Any:
            raise LookupError("no\nsuch row " + "x" * 1000)

    with pytest.raises(RuntimeError) as applying:
        replay_trace(WITNESS, CONTRACT, lambda context: Recording(fail_at=3))
    failure = step_failure(applying.value)
    assert failure is not None
    assert (failure.during, failure.state, failure.action, failure.exception) == ("step", 3, "fetch", "RuntimeError")
    assert dict(failure.arguments) == {"key": "a", "value": 0} and failure.event_fields is True
    assert (failure.states, failure.unchecked_states) == (6, 3)
    with pytest.raises(LookupError) as observing:
        replay_trace(WITNESS, CONTRACT, lambda context: Unreadable())
    failure = step_failure(observing.value)
    assert failure is not None and (failure.during, failure.state, failure.unchecked_states) == ("observe", 0, 6)
    assert failure.message.startswith("no such row xxx") and len(failure.message) == MAX_MESSAGE
    # Outside step() and observe() there is no state to name.
    with pytest.raises(TypeError) as building:
        replay_trace(WITNESS, CONTRACT, lambda context: object())
    assert step_failure(building.value) is None


@dataclass(frozen=True)
class Refused(Exception):
    """What a library that models its errors as values raises: Python cannot set an attribute on it."""

    reason: str


@dataclass(frozen=True, slots=True)
class RefusedWithSlots(Exception):
    reason: str


class Sealed(Exception):
    """Immutable by hand, so nothing about it says "dataclass"."""

    __slots__ = ("reason",)

    def __init__(self, reason: str) -> None:
        object.__setattr__(self, "reason", reason)

    def __setattr__(self, name: str, value: object) -> None:
        raise TypeError(f"{name} is read-only")


@pytest.mark.parametrize("isolated", [False, True], ids=["alone", "isolated"])
@pytest.mark.parametrize("during", ["step", "observe"])
@pytest.mark.parametrize("kind", [Refused, RefusedWithSlots, Sealed])
def test_a_driver_exception_that_refuses_attributes_surfaces_with_its_step(
    kind: type[Exception], during: str, isolated: bool
) -> None:
    raised = kind("quota")

    class Raising(Recording):
        def step(self, step: Step) -> None:
            self.at = step.index
            if during == "step" and self.at == 3:
                raise raised
            super().step(step)

        def observe(self) -> Any:
            if during == "observe" and self.at == 3:
                raise raised
            return super().observe()

    with pytest.raises(Exception) as caught:
        replay_trace(WITNESS, CONTRACT, lambda context: Raising(), isolation=Isolated().isolation if isolated else None)
    assert caught.value is raised
    notes = "\n".join(raised.__notes__)
    assert "state:  3, applying action fetch(event: key='a', value=0)" in notes
    # Python itself fails to pass such an exception through a @contextmanager; the isolation did end.
    assert "isolation also failed" not in notes
    failure = step_failure(raised)
    assert failure is not None
    assert (failure.during, failure.state, failure.unchecked_states) == (during, 3, 3)
    assert failure.exception.endswith(kind.__name__)


def test_an_immutable_driver_error_still_says_that_the_isolation_failed_to_end() -> None:
    def refusing(context: HistoryContext) -> Recording:
        raise Refused("quota")

    with pytest.raises(Refused) as caught:
        replay_trace(WITNESS, CONTRACT, refusing, isolation=Isolated(broken=True).isolation)
    assert "isolation also failed to end: OSError: rollback refused" in "".join(caught.value.__notes__)


def test_an_isolation_failure_is_recorded_without_a_step() -> None:
    @contextmanager
    def closed() -> Iterator[None]:
        raise Refused("no database")
        yield

    def uncallable() -> Any:
        raise OSError("no server")

    for isolation, kind, message in ((closed, Refused, "no database"), (uncallable, OSError, "no server")):
        with pytest.raises(kind) as starting:
            replay_trace(WITNESS, CONTRACT, factory(), isolation=isolation)
        failure = step_failure(starting.value)
        assert failure is not None and message in failure.message
        assert (failure.during, failure.states, failure.unchecked_states) == ("isolation-start", 6, 6)
        # There was no step, so the record does not name one.
        assert set(failure.as_json()) == {"type", "message", "during"}

    with pytest.raises(OSError) as ending:
        Isolated(broken=True).replay()
    failure = step_failure(ending.value)
    assert failure is not None
    assert (failure.during, failure.exception, failure.unchecked_states) == ("isolation-end", "OSError", 0)
    # The driver's own failure is the one recorded when both fail.
    with pytest.raises(RuntimeError) as both:
        Isolated(broken=True, fail_at=2).replay()
    failure = step_failure(both.value)
    assert failure is not None and (failure.during, failure.state) == ("step", 2)


def test_a_reused_exception_does_not_keep_the_place_it_was_raised_before() -> None:
    kept = RuntimeError("no connection")

    class Reusing(Recording):
        def step(self, step: Step) -> None:
            raise kept

    def unavailable(context: HistoryContext) -> Any:
        raise kept

    with pytest.raises(RuntimeError):
        replay_trace(WITNESS, CONTRACT, lambda context: Reusing())
    failure = step_failure(kept)
    assert failure is not None and failure.during == "step"
    # The next history cannot even build its driver: that raise belongs to no step.
    with pytest.raises(RuntimeError):
        replay_trace(WITNESS, CONTRACT, unavailable)
    assert step_failure(kept) is None


def test_a_mismatch_counts_the_states_after_it() -> None:
    with pytest.raises(ReplayMismatch) as caught:
        replay_trace(WITNESS, CONTRACT, factory("stale-read"))
    # States 0 to 3 of 6 were compared.
    assert (caught.value.state, caught.value.states, caught.value.unchecked_states) == (3, 6, 2)
    assert caught.value.as_json()["unchecked_states"] == 2


def test_factory_must_return_a_driver() -> None:
    with pytest.raises(TypeError, match="lacks step"):
        replay_trace(SAMPLE, CONTRACT, lambda context: object())


def test_import_attestation_rejects_an_escaped_module(tmp_path: Path) -> None:
    attested = CONTRACT.__class__(**{**CONTRACT.__dict__, "attest": Attestation("lru_cache", tmp_path)})
    with pytest.raises(ImportEscape, match="outside the attested source") as caught:
        replay_trace(SAMPLE, attested, factory(), reproduce="pytest x --quint-replay y")
    assert "lru_cache" in sys.modules
    text = str(caught.value)
    # Where it happened, which module came from where, where it should have come from, and how to fix it.
    assert "Quint contract 'lru-cache': the code under test did not come from the attested source" in text
    assert f"trace:  {SAMPLE}" in text and "state:  0, after action init()" in text
    assert f"lru_cache was imported from {sys.modules['lru_cache'].__file__}" in text
    assert f"outside the attested source directory {tmp_path}" in text
    assert "set `pythonpath` to that directory" in text and "pip install -e ." in text
    assert "reproduce: pytest x --quint-replay y" in text


def test_import_attestation_of_a_package_the_driver_never_imports_says_what_to_check() -> None:
    attested = CONTRACT.__class__(**{**CONTRACT.__dict__, "attest": Attestation("no_such_package_here", CONTRACT.root)})
    with pytest.raises(
        ImportEscape, match="imported no module of the attested package 'no_such_package_here'"
    ) as caught:
        replay_trace(SAMPLE, attested, factory())
    assert "the top-level import name" in str(caught.value)
