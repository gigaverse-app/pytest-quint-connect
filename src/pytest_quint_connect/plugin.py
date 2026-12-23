"""pytest integration: one parametrized test per declaration, one case per Quint history.

A consumer declares a contract in a test module::

    from pytest_quint_connect import quint_contract

    test_cache = quint_contract("contracts/lru/quint-connect.json", driver="lru_driver")

and supplies a fixture ``lru_driver`` that returns a driver factory. pytest then
collects ``test_cache[witness-NAME]``, ``test_cache[sample-N]``,
``test_cache[mutant-NAME]`` and ``test_cache[coverage]``. Several test functions may
declare the same contract (for example one per implementation); its traces are
generated once per session and shared.
"""

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn

import pytest

from .cache import (
    MutantMode,
    RuntimeInputs,
    merge_runtime_inputs,
    prior_passing_contract,
    proof_fingerprint,
    proof_inputs,
    runtime_inputs_id,
)
from .compare import Difference, plain
from .contract import Contract, ContractError, display_path, load_contract
from .itf import ItfError, load_trace
from .quint import Generation, GenerationSource, QuintError, QuintTool, generate, resolve_quint
from .replay import (
    DriverFactory,
    ImportEscape,
    Isolation,
    ReplayMismatch,
    ReplayResult,
    TraceError,
    call_text,
    carrier_for,
    replay_trace,
    shown_arguments,
    step_failure,
    steps,
)

__all__ = ["quint_contract"]

_MARK = "__quint_contract__"
RECEIPT = "results.json"
_WORKERS_DIR = "_workers"
_PRIOR_RECEIPT = "_prior_receipt.json"
_XDIST_OPTIONS = "quint_project_options"

WITNESS_ONLY = (
    "caught only by witnesses; no sampled history caught it. Raise bounds.n_traces or max_steps until samples "
    "catch it too, or accept knowingly that sampling adds no detection for it"
)


def witness_only(mutations: dict[str, Any], samples: int) -> list[str]:
    """The detected mutants that sampling, when it ran, never caught: only the named witnesses did.

    This module writes ``caught_by_sample`` into each receipt, and owns its reading too: the terminal
    summary and ``report`` both ask here. Receipts written before the field existed lack it, and say
    nothing either way.
    """
    if samples <= 0:
        return []
    return [name for name, entry in mutations.items() if entry.get("caught_by_sample") is False]


SAMPLE_ONLY = (
    "caught by no witness; only sampled histories caught it, and samples change with the seed, the bounds and every "
    "model edit. Write or fix a witness for the rule it breaks; replay a witness through it with --quint-replay and "
    "--quint-mutant to see whether that witness catches it"
)


def sample_only(mutations: dict[str, Any], witnesses: int) -> list[str]:
    """The detected mutants no witness caught, when the contract has witnesses: a sample caught each first.

    Witnesses replay before samples, so ``detected_by`` names a sample only when every witness matched the model.
    """
    if witnesses <= 0:
        return []
    return [name for name, entry in mutations.items() if str(entry.get("detected_by", "")).startswith("sample-")]


def sample_catches(mutation: dict[str, Any]) -> str | None:
    """``5/16``: how many sampled histories diverge through this mutant, when the receipt counted them."""
    if "samples_diverged" not in mutation or "samples" not in mutation:
        return None
    return f"{mutation['samples_diverged']}/{mutation['samples']}"


# Distinct field paths a finding keeps, and how many of them, and of a group's cases, one line of a report names.
MAX_FIELDS = 100
SHOWN_FIELDS = 4
SHOWN_CASES = 8

ONE_SYMPTOM = "a group shares one symptom, which more than one bug can cause"
UNCHECKED = "replay stops where a history first fails, so another bug after that point would not show"


def _fields(diff: list[Difference]) -> list[str]:
    """Every differing field once, without list positions: ``entries[0].key`` and ``entries[3].key`` are one field."""
    return sorted({_field(difference.path) for difference in diff})[:MAX_FIELDS]


def _field(path: str) -> str:
    return re.sub(r"\[\d+\]", "[]", path) or "<observation>"


def finding_kind(finding: dict[str, Any]) -> str | None:
    """``mismatch``, ``exception`` or ``survived``; None when the receipt says nothing about why a case failed.

    Receipts written before findings recorded their kind are read by the keys they have.
    """
    if "kind" in finding:
        # A kind a later release adds reads as no known cause, never as one of these.
        return finding["kind"] if finding["kind"] in ("mismatch", "exception", "survived") else None
    return "survived" if "survived" in finding else "mismatch" if "state" in finding else None


def finding_state(finding: dict[str, Any]) -> int | None:
    """The state a history failed at: where it left the model, or where the driver raised."""
    state = (finding.get("exception") or finding).get("state")
    return state if isinstance(state, int) else None


def isolation_phase(finding: dict[str, Any]) -> str | None:
    """``starting the history's isolation``, or ending it, when that raised rather than a step of the driver."""
    phase = {"isolation-start": "starting", "isolation-end": "ending"}.get(
        str((finding.get("exception") or {}).get("during"))
    )
    return f"{phase} the history's isolation" if phase else None


@dataclass(frozen=True)
class FailureGroup:
    """Failed cases of one contract test that show the same symptom. Presentation only: the receipt keeps each case."""

    kind: str | None
    symptom: str
    cases: tuple[str, ...]  # the one that fails earliest, then the others by name


def _symptom(case: str, finding: dict[str, Any]) -> tuple[str, str]:
    """What groups a failure, and how reports word it: the action and differing fields, or the action and exception.

    A surviving mutant and a mutant that raised each stay on their own. Cases without a finding share one group.
    """
    # dry-lint: distinct-from src/pytest_quint_connect/report.py::_what
    # _what() tells one failure with its own state and values; this keeps only what many failures share.
    kind = finding_kind(finding)
    if kind == "mismatch":
        # An older receipt lists only its first few differences: "entries[0].key: values differ; ...".
        fields = finding.get("fields") or sorted(
            {_field(str(line).partition(": ")[0]) for line in finding.get("differences", [])}
        )
        more = f" and {len(fields) - SHOWN_FIELDS} more" if len(fields) > SHOWN_FIELDS else ""
        shown = ", ".join(fields[:SHOWN_FIELDS]) + more
        return json.dumps(
            [kind, finding.get("action"), fields]
        ), f"{shown or 'the observation'}, after {finding.get('action')}"
    if kind == "exception":
        raised = finding.get("exception") or {}
        during = "observing the state after" if raised.get("during") == "observe" else "applying"
        place = isolation_phase(finding) or f"{during} {raised.get('action')}"
        symptom = f"{raised.get('type')} while {place}"
        mutant = finding.get("mutant")
        return f"{kind} {mutant} {symptom}", symptom + (f" through mutant {mutant}" if mutant else "")
    if kind == "survived":
        return case, f"{case} survived every history"
    return "", "no recorded cause; see each case's error"


def _by_name(case: str) -> tuple[bool, int, str]:
    """Sort key: named witnesses first, then ``sample-2`` before ``sample-10``."""
    number = case.rpartition("-")[2]
    return not case.startswith("witness-"), int(number) if number.isdigit() else 0, case


def _earliest(case: str, finding: dict[str, Any]) -> tuple[int, tuple[bool, int, str]]:
    """Sort key: the fewest steps to the failure, then the case's name."""
    state = finding_state(finding)
    return state if state is not None else 10**9, _by_name(case)


def group_failures(failed: dict[str, dict[str, Any]]) -> list[FailureGroup]:
    """One contract test's failed cases grouped by symptom, largest group first; both reports show these groups."""
    grouped: dict[str, list[str]] = {}
    for case in sorted(failed, key=lambda case: _earliest(case, failed[case])):
        grouped.setdefault(_symptom(case, failed[case])[0], []).append(case)
    return [
        FailureGroup(
            finding_kind(failed[first]), _symptom(first, failed[first])[1], (first, *sorted(others, key=_by_name))
        )
        for first, *others in sorted(grouped.values(), key=len, reverse=True)
    ]


def unchecked_states(findings: Iterable[dict[str, Any]]) -> tuple[int, int] | None:
    """Model states never compared, of all states, over the failed histories of the code under test.

    None when no finding counts them: nothing failed in a history, or the receipt predates the count.
    """
    counted = [finding for finding in findings if "unchecked_states" in finding and not finding.get("mutant")]
    if not counted:
        return None
    return sum(finding["unchecked_states"] for finding in counted), sum(finding["states"] for finding in counted)


@dataclass(frozen=True)
class _Declaration:
    manifest: Path
    driver: str


@dataclass(frozen=True)
class Case:
    """One parametrized case of a contract test."""

    contract: Contract
    kind: str  # witness | sample | mutant | coverage | questions | replay
    name: str
    test: str  # node id of the declaring test function, without the case

    @property
    def id(self) -> str:
        return self.kind if self.kind in ("coverage", "questions") else f"{self.kind}-{self.name}"


def quint_contract(
    manifest: str | os.PathLike[str], *, driver: str = "quint_driver", isolation: str | None = None
) -> Callable[..., None]:
    """Declare a Quint contract test. Assign the result to a ``test_*`` name in a test module.

    ``manifest`` is relative to the declaring module's directory. ``driver`` names a
    fixture that returns a factory ``(HistoryContext) -> Driver``. The factory is
    called once per history, and the plugin closes each driver when its history ends.

    A pytest fixture lasts one case, and a mutant case replays many histories, so state that outlives a
    driver (rows in a database) needs ``isolation``: a fixture that returns a callable giving a context
    manager. The plugin calls it for every history, enters it before the factory runs and leaves it after
    the driver is closed. ``pytest_quint_connect.django.rolled_back`` is one for Django.
    """

    def test(quint_case: Case, request: pytest.FixtureRequest) -> None:
        isolate = request.getfixturevalue(isolation) if isolation else None
        if isolation and not callable(isolate):
            raise TypeError(
                f"fixture {isolation!r} must return a callable that gives a context manager, got {type(isolate).__name__}"
            )
        factory = request.getfixturevalue(driver)
        if not callable(factory):
            raise TypeError(f"fixture {driver!r} must return a driver factory, got {type(factory).__name__}")
        try:
            request.config.stash[_STATE].run_case(quint_case, factory, request.node, isolate)
        except Exception as error:
            if (carrier := carrier_for(error)) is not None:
                raise carrier from error
            raise

    setattr(test, _MARK, _Declaration(Path(manifest), driver))
    test.__doc__ = f"Replay Quint histories of {manifest} through driver fixture {driver!r}."
    # Named on the test, not only requested while it runs: pytest-django creates test databases for the tests whose
    # declared fixtures reach `db`, and would otherwise leave this one on the project's configured database.
    fixtures = [isolation, driver] if isolation else [driver]
    return pytest.mark.usefixtures(*fixtures)(pytest.mark.quint_contract(test))


@dataclass
class _TestRun:
    """Results of one declaring test function."""

    contract: Contract
    test: str
    outcomes: dict[str, str] = field(default_factory=dict)
    steps: dict[str, int] = field(default_factory=dict)
    mutations: dict[str, Any] = field(default_factory=dict)
    imported: dict[str, str] = field(default_factory=dict)
    collected: list[str] = field(default_factory=list)
    # Why a case failed, for reports: an observed mismatch, an exception from the driver, or a mutant that
    # survived every history. ``kind`` says which, so nothing reads an exception as evidence about the model.
    findings: dict[str, dict[str, Any]] = field(default_factory=dict)
    # A --quint-replay session: where the saved history diverged ("state N, after action(...)"), or how many
    # states matched; None until the replay finishes either way.
    replayed: str | None = None
    skipped_unchanged: bool = False

    def missing(self) -> list[str]:
        if self.skipped_unchanged:
            return []
        return not_passed(self.contract.case_ids(), self.outcomes)


def not_passed(cases: list[str], outcomes: dict[str, str]) -> list[str]:
    """The declared cases that did not run or did not pass. A test is complete when there are none."""
    return [case for case in cases if outcomes.get(case) != "passed"]


def not_collected(required: list[str], collected: Iterable[str]) -> list[str]:
    """Why a session is incomplete for each ``quint_required_contracts`` name that no collected test declares."""
    present = set(collected)
    return [f"{name}: required contract was not collected" for name in required if name not in present]


def not_run(test: str, missing: list[str]) -> str:
    return f"{test}: {len(missing)} case(s) did not run or did not pass: {missing}"


def session_status(*, failed: bool, complete: bool) -> str:
    """A receipt's final status. ``passed`` means every collected contract test ran every case and passed."""
    if failed:
        return "failed"
    return "passed" if complete else "partial"


def worse_outcome(known: str | None, other: str) -> str:
    """The outcome to keep when two partial results hold the same case: a failure first, a pass last."""
    return other if known in (None, "passed") or other == "failed" else known


def _reraise_cached(error: Exception) -> NoReturn:
    """Re-raise a cached setup failure with a fresh traceback so N cases do not build O(N^2) frames."""
    try:
        fresh = type(error)(*error.args)
    except Exception:
        fresh = error.with_traceback(None)
    raise fresh from None


def _xdist_worker_input(config: pytest.Config) -> dict[str, Any] | None:
    workerinput = getattr(config, "workerinput", None)
    return workerinput if isinstance(workerinput, dict) else None


def _is_xdist_worker(config: pytest.Config) -> bool:
    # Rely on pytest-xdist's config.workerinput rather than PYTEST_XDIST_WORKER so
    # nested non-xdist pytest sessions (such as pytester runs inside an xdist worker)
    # do not misidentify themselves as workers from inherited environment variables.
    return _xdist_worker_input(config) is not None


def _worker_id(config: pytest.Config) -> str:
    workerinput = _xdist_worker_input(config)
    if workerinput is not None and workerinput.get("workerid"):
        return str(workerinput["workerid"])
    return f"worker-{os.getpid()}"


def _xdist_run_uid(config: pytest.Config) -> str | None:
    workerinput = _xdist_worker_input(config)
    if workerinput is not None and workerinput.get("testrunuid"):
        return str(workerinput["testrunuid"])
    return None


def _is_xdist_controller(config: pytest.Config) -> bool:
    if _is_xdist_worker(config):
        return False
    numprocesses = getattr(config.option, "numprocesses", None)
    return numprocesses not in (None, 0, "0", False)


def _parse_mutant_mode(raw: object) -> MutantMode:
    if raw in (None, "", "full"):
        return "full"
    if raw == "fast":
        return "fast"
    raise pytest.UsageError(f"quint_mutant_mode must be 'full' or 'fast', got {raw!r}")


class _Session:
    def __init__(self, config: pytest.Config) -> None:
        self.config = config
        self.root = Path(str(config.rootpath))
        artifacts = config.getoption("quint_artifacts") or config.getini("quint_artifacts")
        self.artifacts = (self.root / artifacts).resolve()
        self.replay_path: str | None = config.getoption("quint_replay")
        self.replay_mutant: str | None = config.getoption("quint_mutant")
        self.require_complete = bool(config.getoption("quint_require_complete"))
        self.fresh = bool(config.getoption("quint_fresh"))
        self.use_cache = (not self.fresh) and bool(config.getini("quint_trace_cache"))
        raw_mode = config.getoption("quint_mutant_mode") or config.getini("quint_mutant_mode")
        self.mutant_mode: MutantMode = _parse_mutant_mode(raw_mode)
        selected = config.getoption("quint_contracts") or []
        self.selected_contracts: set[str] = {name for name in selected if name}
        self.required = [name for name in config.getini("quint_required_contracts") if name]
        if self.selected_contracts:
            self.required = [name for name in self.required if name in self.selected_contracts]
        self.timeout = float(config.getini("quint_timeout"))
        self.is_worker = _is_xdist_worker(config)
        self.is_controller = _is_xdist_controller(config)
        skip_receipt = config.getoption("quint_skip_unchanged")
        self.skip_unchanged_path: Path | None = Path(skip_receipt).resolve() if skip_receipt else None
        self.prior_receipt_data: dict[str, Any] | None = None
        if self.skip_unchanged_path is not None:
            # Under xdist, the controller snapshots the prior receipt before overwriting results.json with "running".
            snapshot = self.artifacts / _WORKERS_DIR / _PRIOR_RECEIPT
            source = snapshot if (self.is_worker and snapshot.is_file()) else self.skip_unchanged_path
            if source.is_file():
                try:
                    loaded = json.loads(source.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        self.prior_receipt_data = loaded
                except (OSError, json.JSONDecodeError):
                    self.prior_receipt_data = None
        self.xdist_run_uid: str | None = _xdist_run_uid(config) if self.is_worker else None
        # The configuration file named with -c, relative to rootdir; None when pytest found it itself.
        explicit = config.getoption("inifilename", None) and config.inipath
        self.config_file = display_path(explicit, self.root) if explicit else None
        self.contracts: dict[str, Contract] = {}
        self.generations: dict[str, Generation] = {}
        self.failures: dict[str, Exception] = {}
        self.failure_messages: dict[str, str] = {}
        self.failed_answers: dict[str, dict[str, dict[str, Any]]] = {}
        self.runs: dict[str, _TestRun] = {}
        self.tool: QuintTool | None = None
        self.tool_error: Exception | None = None
        self.incomplete: list[str] = []
        self.quint_note: str | None = None
        # Per contract, each action's own arguments, as the first generated driver to replay it declares them.
        self.parameters: dict[str, dict[str, tuple[str, ...]]] = {}
        self.proof_fingerprints: dict[str, str] = {}
        self.skipped_unchanged: dict[str, dict[str, Any]] = {}
        # Per contract, why --quint-skip-unchanged did not skip it.
        self.skip_refusals: dict[str, str] = {}
        self.test_files: dict[str, set[Path]] = {}
        self.runtime = RuntimeInputs(
            self.root,
            self.artifacts,
            started_ns=config.stash.get(_STARTED_NS, None) or time.time_ns(),
            options=_project_options(config),
        )
        self.runtime_inputs: list[dict[str, Any]] = []

    def note(self, line: str) -> None:
        """Which Quint this session uses, for the summary; a first install, which can take a minute, also now."""
        self.quint_note = line
        reporter = self.config.pluginmanager.get_plugin("terminalreporter")
        if reporter is not None and line.startswith("installing"):
            reporter.write_line(f"pytest-quint-connect: {line}")

    @property
    def mode(self) -> str:
        return "replay-only" if self.replay_path else "generate-and-replay"

    def configured_quint(self) -> str | None:
        return self.config.getoption("quint") or self.config.getini("quint_executable") or os.environ.get("QUINT")

    def register(self, contract: Contract, test: str, test_path: Path | None = None) -> None:
        known = self.contracts.setdefault(contract.name, contract)
        if known.manifest != contract.manifest:
            raise ContractError(
                f"two manifests declare contract {contract.name!r}: {known.manifest} and {contract.manifest}"
            )
        self.runs.setdefault(test, _TestRun(known, test))
        if test_path is not None:
            self.test_files.setdefault(contract.name, set()).add(test_path.resolve())

    def proof_of(self, contract: Contract) -> str:
        cached = self.proof_fingerprints.get(contract.name)
        if cached is not None:
            return cached
        digest, _ = proof_fingerprint(
            contract,
            mutant_mode=self.mutant_mode,
            extra_files=self.test_files.get(contract.name, ()),
        )
        self.proof_fingerprints[contract.name] = digest
        return digest

    def check_skip_unchanged(self, contract: Contract) -> dict[str, Any] | None:
        """The prior receipt's entry when it still proves ``contract``; decided once per session."""
        if self.fresh or self.replay_path or self.skip_unchanged_path is None:
            return None
        if contract.name not in self.skipped_unchanged and contract.name not in self.skip_refusals:
            prior = self._prior_proof(contract)
            if isinstance(prior, str):
                self.skip_refusals[contract.name] = prior
            else:
                self.skipped_unchanged[contract.name] = prior
        return self.skipped_unchanged.get(contract.name)

    def _prior_proof(self, contract: Contract) -> dict[str, Any] | str:
        """The prior receipt's entry that proves ``contract`` for this session, or why none does."""
        receipt = self.prior_receipt_data
        if receipt is None:
            return f"{self.skip_unchanged_path} is missing or is not a receipt"
        runs = [run for run in self.runs.values() if run.contract.name == contract.name]
        if any(not set(contract.case_ids()).issubset(run.collected) for run in runs):
            return "this session does not run every case of it"
        if receipt.get("status") != "passed" or receipt.get("mode") != "generate-and-replay":
            return "the prior receipt is not a complete passing run"
        entries = [item for item in receipt.get("contracts") or () if isinstance(item, dict)]
        entry = next((item for item in entries if item.get("name") == contract.name), None)
        if entry is None:
            return "the prior receipt does not include it"
        recorded, pool = entry.get("runtime_inputs"), receipt.get("runtime_inputs")
        if not (isinstance(recorded, list) and recorded and isinstance(pool, dict)):
            return "the prior receipt records no runtime inputs for it (an older version wrote it)"
        digest = self.proof_of(contract)
        if entry.get("proof_fingerprint") != digest:
            return "its proof fingerprint changed (model, manifest, sources, contract files, plugin or mutant mode)"
        prior = prior_passing_contract(receipt, contract.name, digest, required_tests=[run.test for run in runs])
        if prior is None:
            return "the prior receipt does not show each of its tests complete"
        loaded = set(self._loaded_for(contract))
        for key in recorded:
            reason = self.runtime.mismatch(pool.get(key), loaded, dict(sys.modules))
            if reason is not None:
                return reason
        return prior

    def _loaded_for(self, contract: Contract) -> Iterator[Path]:
        """The configuration, contract test modules, conftest files and plugins this session loaded for ``contract``."""
        tests = self.test_files.get(contract.name, set())
        yield from tests
        if self.config.inipath is not None:
            yield self.config.inipath.resolve()
        for path in self.runtime.observe(self.config.pluginmanager.get_plugins()):
            # Another directory's conftest.py does not apply to this contract's tests.
            if path.stem != "conftest" or any(path.parent in test.parents for test in tests):
                yield path

    def observe_runtime(self) -> None:
        """Remember every module loaded so far; a driver may unload its own before the session ends."""
        self.runtime.observe(sys.modules.values())
        self.runtime.observe(self.config.pluginmanager.get_plugins())

    def record_runtime_inputs(self) -> None:
        """Hash what this process used, once its last case has run."""
        self.observe_runtime()
        extra = set().union(*self.test_files.values())
        if self.config.inipath is not None:
            extra.add(self.config.inipath)
        stable = {
            path
            for name, contract in self.contracts.items()
            for path in proof_inputs(contract, extra_files=self.test_files.get(name, ()))
        }
        self.runtime_inputs = [self.runtime.evidence(extra=extra, stable=stable)]

    def generation(self, contract: Contract) -> Generation:
        """Generate or restore this contract's traces once per session; a failure is remembered and re-raised."""
        if contract.name in self.failures:
            _reraise_cached(self.failures[contract.name])
        if contract.name not in self.generations:
            try:
                if self.tool is None:
                    if self.tool_error is not None:
                        _reraise_cached(self.tool_error)
                    try:
                        self.tool = resolve_quint(
                            contract.quint_version, self.artifacts / "_toolchain", self.configured_quint(), self.note
                        )
                    except Exception as error:
                        self.tool_error = error
                        raise
                if self.tool.version != contract.quint_version:
                    raise QuintError(
                        f"{contract.name} requires Quint {contract.quint_version}; this session uses {self.tool.version}"
                    )
                self.generations[contract.name] = generate(
                    contract,
                    self.artifacts / contract.name,
                    self.tool,
                    timeout=self.timeout,
                    use_cache=self.use_cache,
                    preserve_existing_output=self.is_worker,
                    session_run_uid=self.xdist_run_uid,
                )
            except Exception as error:
                self.failures[contract.name] = error
                message = f"{type(error).__name__}: {error}"
                if isinstance(error, QuintError) and error.answers:
                    self.failed_answers[contract.name] = error.answers
                    if changes := self.question_failure(contract, error.answers):
                        message = f"{changes}\n{message}"
                self.failure_messages[contract.name] = message
                raise
        return self.generations[contract.name]

    def question_failure(self, contract: Contract, answers: dict[str, dict[str, Any]]) -> str:
        lines = []
        changed = False
        for name, question in contract.questions.items():
            answer = answers[name]
            prefix = f"[{name}] {question.question} Accepted {question.display(question.accepted)}"
            if "error" in answer:
                lines.append(f"{prefix}. No answer ({answer['error']}).")
            elif answer["actual"] != question.accepted:
                lines.append(f"{prefix}, the model now says {question.display(answer['actual'])}.")
                changed = True
        if changed:
            manifest = display_path(contract.manifest, self.config.invocation_params.dir)
            lines.append(f"If the new rule is intended, run `pytest-quint-connect accept {shlex.quote(manifest)}`.")
        return "\n".join(lines)

    def reproduce(self, case: Case, trace: Path, mutant: str | None) -> str:
        """A command that replays ``trace`` as printed, from the directory pytest was invoked in."""
        invoked = self.config.invocation_params.dir
        words = ["pytest"]
        if self.config_file is not None:
            # An explicit -c chose the configuration (and so the rootdir); without it the node does not resolve.
            words += ["-c", display_path(self.root / self.config_file, invoked)]
        path, separator, function = case.test.partition("::")
        words += [display_path(self.root / path, invoked) + separator + function]
        shown = display_path(trace, invoked)
        # Joined with "=" outside this directory, where a separate path would move rootdir (_reject_moved_rootdir).
        words += [f"--quint-replay={shown}"] if Path(shown).is_absolute() else ["--quint-replay", shown]
        if mutant:
            words += ["--quint-mutant", mutant]
        return shlex.join(words)

    def run_case(
        self, case: Case, factory: DriverFactory, item: pytest.Item, isolation: Isolation | None = None
    ) -> None:
        run = self.runs[case.test]
        prior = self.check_skip_unchanged(case.contract)
        if prior is not None:
            run.skipped_unchanged = True
            prior_test = next(
                (t for t in prior.get("tests", []) if isinstance(t, dict) and t.get("test") == run.test),
                None,
            )
            if prior_test is not None:
                run.outcomes.update(prior_test.get("outcomes", {}))
                run.mutations.update(prior_test.get("mutations", {}))
                run.steps.update(prior_test.get("steps", {}))
                run.imported.update(prior_test.get("imported_modules", {}))
            digest = self.proof_of(case.contract)
            pytest.skip(f"unchanged: verified by prior receipt (proof {digest[:12]})")
        work = self.artifacts / "_work"
        if case.kind == "replay":
            trace = Path(self.replay_path or "").resolve()
            item.user_properties.append(("quint_trace", str(trace)))
            try:
                result = replay_trace(
                    trace,
                    case.contract,
                    factory,
                    mutant=self.replay_mutant,
                    work_base=work,
                    reproduce=self.reproduce(case, trace, self.replay_mutant),
                    isolation=isolation,
                )
            except ReplayMismatch as mismatch:
                called = call_text(mismatch.action, mismatch.arguments, mismatch.event_fields)
                run.replayed = f"diverged from the model at state {mismatch.state}, after action {called}"
                raise
            run.replayed = f"matched the model at all {len(result.actions)} states"
            run.steps[case.id] = len(result.actions)
            return
        generation = self.generation(case.contract)
        if case.kind in ("witness", "sample"):
            trace = generation.traces[case.id]
            item.user_properties.append(("quint_trace", str(trace)))
            item.user_properties.append(("quint_seed", case.contract.bounds.seed))
            try:
                result = replay_trace(
                    trace,
                    case.contract,
                    factory,
                    work_base=work,
                    reproduce=self.reproduce(case, trace, None),
                    isolation=isolation,
                )
            except ReplayMismatch as mismatch:
                saved = self.save_mismatch(case, mismatch)
                run.findings[case.id] = {
                    "kind": "mismatch",
                    "state": mismatch.state,
                    "action": mismatch.action,
                    "arguments": mismatch.as_json()["arguments"],
                    "event_fields": mismatch.event_fields,
                    # "entries[0].key: values differ; expected: 'b'; actual: 'a'"
                    "differences": [
                        "; ".join(" ".join(line.split()) for line in difference.render().splitlines())
                        for difference in mismatch.diff[:3]
                    ],
                    "difference_count": len(mismatch.diff),
                    "fields": _fields(mismatch.diff),
                    "states": mismatch.states,
                    "unchecked_states": mismatch.unchecked_states,
                    "mismatch": display_path(saved, self.root),
                }
                raise
            except Exception as error:
                self.record_exception(run, case, error)
                raise
            run.steps[case.id] = len(result.actions)
            run.imported.update(result.imported)
            self.learn_parameters(case.contract, result)
            return
        if case.kind == "mutant":
            self.run_mutant(case, generation, factory, item, isolation)
            return
        if case.kind == "questions":
            if changes := self.question_failure(case.contract, generation.answers):
                pytest.fail(changes, pytrace=False)
            return
        if case.kind == "coverage":
            reached: set[str] = set()
            for trace in generation.traces.values():
                document = json.loads(trace.read_text(encoding="utf-8"))
                reached.update(_action_of(state, case.contract) for state in document["states"])
            missing = sorted(set(case.contract.actions) - reached)
            if missing:
                pytest.fail(
                    f"{case.contract.name}: declared actions never reached by any generated history: {missing}",
                    pytrace=False,
                )
            return
        raise AssertionError(f"unknown case kind {case.kind}")

    def run_mutant(
        self,
        case: Case,
        generation: Generation,
        factory: DriverFactory,
        item: pytest.Item,
        isolation: Isolation | None = None,
    ) -> None:
        """Replay histories through the mutant until caught (fast mode) or across all samples (full mode).

        Only an observed-state mismatch counts as detection. Any other exception (a setup error, a
        crash in the mutant, an isolation that cannot end) propagates and fails the case, and the receipt
        then records no detection, whatever an earlier history showed. In ``full`` mode, witnesses replay until
        one catches the mutant and every sample replays so the receipt reports ``samples_diverged``;
        a mutant that reintroduces a found bug replays every history. In ``fast`` mode, replay stops
        immediately on the first catching history.
        """
        run = self.runs[case.test]
        fast = self.mutant_mode == "fast"
        every_history = (not fast) and (case.contract.bug_reintroduced_by(case.name) is not None)
        diverged: list[str] = []
        mutation: dict[str, Any] = {}
        samples = 0
        for trace_id, trace in generation.traces.items():
            sample = trace_id.startswith("sample-")
            if diverged and fast:
                break
            if diverged and not every_history and not sample:
                continue
            samples += sample
            try:
                result = replay_trace(
                    trace,
                    case.contract,
                    factory,
                    mutant=case.name,
                    work_base=self.artifacts / "_work",
                    reproduce=self.reproduce(case, trace, case.name),
                    isolation=isolation,
                )
            except ReplayMismatch as mismatch:
                if mismatch.isolation_error:
                    raise
                if not diverged:
                    # Where it was first caught: the trace id here, its state, action and differences below.
                    mutation = {"detected_by": trace_id, **mismatch.as_json()}
                diverged.append(trace_id)
                if fast:
                    break
            except Exception as error:
                self.record_exception(run, case, error, mutant=case.name, history=trace_id)
                raise
            else:
                self.learn_parameters(case.contract, result)
        if diverged:
            run.mutations[case.name] = mutation
            item.user_properties.append(("quint_detected_by", mutation["detected_by"]))
            if not fast:
                caught = sum(trace_id.startswith("sample-") for trace_id in diverged)
                mutation.update(caught_by_sample=caught > 0, samples_diverged=caught, samples=samples)
                if every_history:
                    mutation.update(histories=len(generation.traces), diverged=diverged)
            return
        run.findings[case.id] = {"kind": "survived", "survived": len(generation.traces)}
        pytest.fail(
            f"mutant {case.name!r} survived all {len(generation.traces)} generated histories of "
            f"{case.contract.name!r}: no observation differed from the model",
            pytrace=False,
        )

    def learn_parameters(self, contract: Contract, result: ReplayResult) -> None:
        """Keep the action parameters the first generated driver declares, so the receipt's witness names them."""
        if result.parameters is not None:
            self.parameters.setdefault(contract.name, result.parameters)

    def record_exception(self, run: _TestRun, case: Case, error: Exception, **through: str) -> None:
        """Keep what the driver or the isolation raised, and where; ``through`` names a mutant case's mutant and history.

        Anything raised elsewhere, such as by a fixture or a factory that cannot start, leaves no finding.
        """
        failure = step_failure(error)
        if failure is not None:
            run.findings[case.id] = {
                "kind": "exception",
                # Nested, so a reader that knows only mismatches does not take it for one by its "state".
                "exception": failure.as_json(),
                "states": failure.states,
                "unchecked_states": failure.unchecked_states,
                **through,
            }

    def save_mismatch(self, case: Case, mismatch: ReplayMismatch) -> Path:
        directory = self.artifacts / case.contract.name
        directory.mkdir(parents=True, exist_ok=True)
        stem = case.test.rsplit("::", 1)[-1]
        path = directory / f"mismatch-{stem}-{case.id}.json"
        path.write_text(json.dumps(mismatch.as_json(), indent=2) + "\n", encoding="utf-8")
        return path

    def write_worker_state(self) -> None:
        """Persist this xdist worker's partial results so the controller merges them atomically."""
        workers_dir = self.artifacts / _WORKERS_DIR
        workers_dir.mkdir(parents=True, exist_ok=True)
        worker_id = _worker_id(self.config)
        payload = _serialize_worker_state(self, worker_id)
        target = workers_dir / f"{worker_id}.json"
        tmp = workers_dir / f".{worker_id}-{uuid.uuid4().hex[:8]}.tmp"
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, target)

    def merge_worker_states(self) -> bool:
        """Load and merge all xdist worker result files into this controller session."""
        workers_dir = self.artifacts / _WORKERS_DIR
        if not workers_dir.is_dir():
            return False
        files = sorted(path for path in workers_dir.glob("*.json") if path.name != _PRIOR_RECEIPT)
        if not files:
            shutil.rmtree(workers_dir, ignore_errors=True)
            return False
        for path in files:
            _merge_worker_state_file(self, path)
        shutil.rmtree(workers_dir, ignore_errors=True)
        return True

    def receipt(self, status: str) -> dict[str, Any]:
        contracts = []
        evidence = {runtime_inputs_id(item): item for item in self.runtime_inputs}
        used_evidence: dict[str, dict[str, Any]] = {}
        for name, contract in sorted(self.contracts.items()):
            entry: dict[str, Any] = {
                "name": name,
                "manifest": contract.manifest.as_posix(),
                **({"description": contract.description} if contract.description else {}),
                "bounds": vars(contract.bounds),
                "invariant": contract.invariant,
                **({"invariant_meaning": contract.invariant_meaning} if contract.invariant_meaning else {}),
                "actions": dict(contract.actions),
                "convention": contract.convention,
                "witnesses": list(contract.witnesses),
                "mutants": list(contract.mutants),
                "mutant_specs": [mutant.as_json() for mutant in contract.mutant_specs],
                "mutant_mode": self.mutant_mode,
                "bugs_found": [bug.as_json() for bug in contract.bugs_found],
                "limits": list(contract.limits),
            }
            try:
                entry["sha256"] = contract.fingerprints()
                entry["proof_fingerprint"] = self.proof_of(contract)
            except OSError as error:
                entry["sha256_error"] = str(error)
            if contract.questions:
                entry["questions"] = {key: q.as_json() for key, q in contract.questions.items()}
            prior = self.skipped_unchanged.get(name)
            if prior is not None:
                entry["skipped_unchanged"] = True
                for preserved in (
                    "quint",
                    "commands",
                    "trace_source",
                    "trace_cache_key",
                    "traces",
                    "illustrated",
                    "views",
                    "views_error",
                    "questions",
                ):
                    if prior.get(preserved) is not None:
                        entry[preserved] = prior[preserved]
                # Nothing ran here, so the skipped run's own evidence still stands behind these outcomes.
                pool = (self.prior_receipt_data or {}).get("runtime_inputs", {})
                proven_by = {key: pool[key] for key in prior.get("runtime_inputs", ()) if key in pool}
            else:
                proven_by = evidence
            if proven_by:
                entry["runtime_inputs"] = list(proven_by)
                used_evidence.update(proven_by)
            generation = self.generations.get(name)
            if generation is not None:
                entry["quint"] = generation.quint.version if generation.quint else None
                entry["commands"] = generation.commands
                entry["trace_source"] = generation.source
                if generation.cache_key is not None:
                    entry["trace_cache_key"] = generation.cache_key
                entry["traces"] = {case: path.as_posix() for case, path in generation.traces.items()}
                if contract.views is not None:
                    # Only sessions that asked for views load them; every session loads this module.
                    from .views import views

                    try:
                        entry["views"] = views(contract, generation.traces, self.parameters.get(name))
                    except Exception as error:  # A picture for reviewers must never decide a session's result.
                        entry["views_error"] = f"{type(error).__name__}: {error}"
                if contract.witnesses:
                    witness = contract.witnesses[0]
                    try:
                        entry["illustrated"] = _illustration(
                            contract, witness, generation.traces[f"witness-{witness}"], self.parameters.get(name)
                        )
                    except (OSError, ItfError, TraceError) as error:
                        entry["illustrated_error"] = f"{type(error).__name__}: {error}"
            answers = generation.answers if generation else self.failed_answers.get(name, {})
            for key, answer in answers.items():
                entry["questions"][key].update(answer)
            if name in self.failure_messages:
                entry["generation_failure"] = self.failure_messages[name]
            elif name in self.failures:
                failure = self.failures[name]
                entry["generation_failure"] = f"{type(failure).__name__}: {failure}"
            entry["tests"] = [
                {
                    "test": run.test,
                    "complete": self.mode == "generate-and-replay" and not run.missing(),
                    "skipped_unchanged": run.skipped_unchanged,
                    "not_passed": run.missing() if self.mode == "generate-and-replay" else [],
                    "outcomes": dict(sorted(run.outcomes.items())),
                    "steps": run.steps,
                    "mutations": run.mutations,
                    "imported_modules": run.imported,
                    "findings": dict(sorted(run.findings.items())),
                }
                for run in self.runs.values()
                if run.contract.name == name
            ]
            contracts.append(entry)
        return {
            "tool": "pytest-quint-connect",
            "status": status,
            "mode": self.mode,
            "mutant_mode": self.mutant_mode,
            "source_trace": str(Path(self.replay_path).resolve()) if self.replay_path else None,
            "replay_mutant": self.replay_mutant,
            "head": _git_head(self.root),
            "root": self.root.as_posix(),
            "config_file": self.config_file,
            "required": self.required,
            "incomplete_required": self.incomplete,
            "contracts": contracts,
            "runtime_inputs": used_evidence,
        }

    def write_receipt(self, status: str) -> None:
        self.artifacts.mkdir(parents=True, exist_ok=True)
        (self.artifacts / RECEIPT).write_text(json.dumps(self.receipt(status), indent=2) + "\n", encoding="utf-8")

    def check_required(self) -> None:
        """Record why this session is not complete: a replay, a filtered run, or a missing required contract."""
        if self.replay_path:
            self.incomplete.append("replay-only session: replaying one saved trace is never complete coverage")
            return
        self.incomplete += not_collected(self.required, (run.contract.name for run in self.runs.values()))
        for run in self.runs.values():
            missing = run.missing()
            if missing:
                self.incomplete.append(not_run(run.test, missing))


def _serialize_worker_state(session: _Session, worker_id: str) -> dict[str, Any]:
    return {
        "worker": worker_id,
        "quint_note": session.quint_note,
        "contracts": {name: str(contract.manifest) for name, contract in session.contracts.items()},
        "proof_fingerprints": {name: session.proof_of(contract) for name, contract in session.contracts.items()},
        "skipped_unchanged": session.skipped_unchanged,
        "skip_refusals": session.skip_refusals,
        "runtime_inputs": session.runtime_inputs,
        "parameters": {
            name: {action: list(params) for action, params in table.items()}
            for name, table in session.parameters.items()
        },
        "generations": {
            name: {
                "directory": str(gen.directory),
                "traces": {case_id: str(path) for case_id, path in gen.traces.items()},
                "commands": gen.commands,
                "answers": gen.answers,
                "quint_version": gen.quint.version if gen.quint else None,
                "quint_executable": str(gen.quint.executable) if gen.quint else None,
                "source": gen.source,
                "cache_key": gen.cache_key,
            }
            for name, gen in session.generations.items()
        },
        "failures": dict(session.failure_messages),
        "failed_answers": session.failed_answers,
        "runs": [
            {
                "contract": run.contract.name,
                "test": run.test,
                "collected": run.collected,
                "outcomes": run.outcomes,
                "steps": run.steps,
                "mutations": run.mutations,
                "imported": run.imported,
                "findings": run.findings,
                "replayed": run.replayed,
                "skipped_unchanged": run.skipped_unchanged,
            }
            for run in session.runs.values()
        ],
    }


def _merge_worker_state_file(session: _Session, path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("quint_note") and not session.quint_note:
        session.quint_note = str(data["quint_note"])
    for name, manifest_str in data.get("contracts", {}).items():
        if name not in session.contracts:
            session.contracts[name] = load_contract(Path(manifest_str))
    for name, digest in data.get("proof_fingerprints", {}).items():
        session.proof_fingerprints.setdefault(name, str(digest))
    for name, prior in data.get("skipped_unchanged", {}).items():
        session.skipped_unchanged.setdefault(name, prior)
    for name, reason in data.get("skip_refusals", {}).items():
        session.skip_refusals.setdefault(name, str(reason))
    session.runtime_inputs = merge_runtime_inputs([*session.runtime_inputs, *data.get("runtime_inputs", [])])
    for name, table in data.get("parameters", {}).items():
        session.parameters.setdefault(name, {action: tuple(params) for action, params in table.items()})
    for name, gen_data in data.get("generations", {}).items():
        if name not in session.generations:
            q_ver = gen_data.get("quint_version")
            q_exe = gen_data.get("quint_executable")
            tool = QuintTool(Path(q_exe), str(q_ver)) if q_ver and q_exe else None
            raw_source = gen_data.get("source")
            source: GenerationSource = "cached" if raw_source == "cached" else "generated"
            session.generations[name] = Generation(
                directory=Path(gen_data["directory"]),
                traces={k: Path(v) for k, v in gen_data.get("traces", {}).items()},
                commands=list(gen_data.get("commands", [])),
                answers=gen_data["answers"],
                quint=tool,
                source=source,
                cache_key=gen_data.get("cache_key"),
            )
    session.failed_answers.update(data.get("failed_answers", {}))
    for name, message in data.get("failures", {}).items():
        session.failure_messages.setdefault(name, str(message))
    for run_data in data.get("runs", []):
        contract = session.contracts[run_data["contract"]]
        test_id = str(run_data["test"])
        run = session.runs.setdefault(test_id, _TestRun(contract, test_id))
        for cid in run_data.get("collected", []):
            if cid not in run.collected:
                run.collected.append(cid)
        for cid, outcome in run_data.get("outcomes", {}).items():
            run.outcomes[cid] = worse_outcome(run.outcomes.get(cid), outcome)
        run.steps.update(run_data.get("steps", {}))
        run.mutations.update(run_data.get("mutations", {}))
        run.imported.update(run_data.get("imported", {}))
        run.findings.update(run_data.get("findings", {}))
        if run_data.get("replayed"):
            run.replayed = str(run_data["replayed"])
        if run_data.get("skipped_unchanged"):
            run.skipped_unchanged = True


def _illustration(
    contract: Contract, witness: str, trace: Path, parameters: dict[str, tuple[str, ...]] | None
) -> dict[str, Any]:
    """One witness, step by step: each action the model took and the observation it expects afterwards.

    Reports show it so a reviewer can judge the model itself; it is read from the generated trace, like
    every expectation, and witnesses are scripted runs, so it is the same in every session. Each step names
    the action's own arguments when a generated driver declared them; otherwise the whole event record,
    marked ``event_fields``.
    """
    shown = []
    for step, expected in steps(load_trace(trace), contract):
        arguments, event_fields = shown_arguments(step, parameters, contract.convention)
        entry = {"state": step.index, "action": step.action, "arguments": plain(arguments), "observed": plain(expected)}
        if event_fields:
            entry["event_fields"] = True
        shown.append(entry)
    return {"witness": witness, "steps": shown}


def _action_of(raw_state: dict[str, Any], contract: Contract) -> str:
    if contract.convention == "mbt":
        return raw_state["mbt::actionTaken"]
    return raw_state[contract.event][contract.action_field]


def _git_head(root: Path) -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True, capture_output=True, check=True, timeout=30
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


_STATE = pytest.StashKey[_Session]()
_STARTED_NS = pytest.StashKey[int]()
_COMMON_OPTIONS = pytest.StashKey[frozenset[str]]()


def _project_options(config: pytest.Config) -> dict[str, str]:
    """A digest of each option that can change what is checked: those the project's conftest files declare, and ``-o``.

    A digest, because a receipt is published and an option may hold a credential.
    """
    workerinput = _xdist_worker_input(config)
    if workerinput is not None:
        return dict(workerinput.get(_XDIST_OPTIONS, {}))
    common = config.stash.get(_COMMON_OPTIONS, None)
    if common is None:
        return {}
    declared = {
        name: value for name, value in vars(config.option).items() if name not in common or name == "override_ini"
    }
    return {name: hashlib.sha256(repr(value).encode("utf-8")).hexdigest()[:16] for name, value in declared.items()}


_PATH_OPTIONS = ("--quint", "--quint-artifacts", "--quint-replay", "--quint-skip-unchanged")
_CONFIG_TABLES = {
    "pytest.toml": "",
    ".pytest.toml": "",
    "pytest.ini": "",
    ".pytest.ini": "",
    "pyproject.toml": "[tool.pytest",
    "tox.ini": "[pytest]",
    "setup.cfg": "[tool:pytest]",
}


def _configures_pytest(directory: Path) -> bool:
    for name, table in _CONFIG_TABLES.items():
        try:
            if table in (directory / name).read_text(encoding="utf-8"):
                return True
        except (OSError, UnicodeDecodeError):
            continue
    return False


def _reject_moved_rootdir(config: pytest.Config) -> None:
    """Refuse ``--quint-artifacts PATH`` when PATH moved rootdir away from the project.

    pytest chooses rootdir and its configuration file before it loads plugins. It then reads the PATH of an option
    it does not know yet as one more test path, if it exists: the project's ini, with its required contracts, may
    be ignored and artifacts land elsewhere. By the time this plugin loads, that choice cannot be undone.
    """
    known = config.known_args_namespace
    if known.inifilename or known.rootdir:
        return
    invoked = config.invocation_params.dir
    words = [*shlex.split(os.environ.get("PYTEST_ADDOPTS", "")), *map(str, config.invocation_params.args)]
    paths = [
        (option, path)
        for option, value in zip(words, words[1:], strict=False)
        if option in _PATH_OPTIONS and (path := (invoked / value).resolve()).exists()
    ]
    outside = [(option, path) for option, path in paths if not path.is_relative_to(invoked.resolve())]
    if not outside:
        return
    named = [(invoked / str(word).split("::")[0]).resolve() for word in known.file_or_dir]
    try:
        start = Path(os.path.commonpath([path for path in named if path.exists()] or [invoked.resolve()]))
    except ValueError:  # test paths on different Windows drives have no common directory
        return
    expected = next((path for path in (start, *start.parents) if _configures_pytest(path)), None)
    if expected is not None and expected == config.rootpath.resolve():
        return
    option, path = outside[0]
    raise pytest.UsageError(
        f"write {option}={path}, joined with '=': pytest read the separate path as a test path and chose rootdir "
        f"{config.rootpath}, not {expected or start}"
    )


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config: pytest.Config) -> None:
    """Before any project code loads: when the session began, and which options pytest and installed plugins own."""
    early_config.stash[_STARTED_NS] = time.time_ns()
    early_config.stash[_COMMON_OPTIONS] = frozenset(vars(early_config.known_args_namespace))
    _reject_moved_rootdir(early_config)


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node: Any) -> None:
    """An xdist worker receives every option at once, so the controller tells it which ones the project declares."""
    node.workerinput[_XDIST_OPTIONS] = node.config.stash[_STATE].runtime.options


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("quint-connect", "Quint model-based testing (pytest-quint-connect)")
    group.addoption("--quint", dest="quint", help="Quint executable (default: QUINT, ini, or the locked install)")
    group.addoption("--quint-artifacts", dest="quint_artifacts", help="directory for traces, logs and results.json")
    group.addoption(
        "--quint-replay", dest="quint_replay", help="replay one saved .itf.json trace instead of generating"
    )
    group.addoption("--quint-mutant", dest="quint_mutant", help="with --quint-replay: replay through this mutant")
    group.addoption(
        "--quint-require-complete",
        dest="quint_require_complete",
        action="store_true",
        help="fail the session unless every required contract ran every case and passed",
    )
    group.addoption(
        "--quint-fresh",
        dest="quint_fresh",
        action="store_true",
        help="bypass the trace cache and --quint-skip-unchanged, regenerating every history from Quint",
    )
    group.addoption(
        "--quint-mutant-mode",
        dest="quint_mutant_mode",
        choices=("full", "fast"),
        default=None,
        help="mutant replay strategy: 'full' audits every sample (default); 'fast' stops at the first catch",
    )
    group.addoption(
        "--quint-contract",
        dest="quint_contracts",
        action="append",
        default=None,
        help="select only the named contract(s); may be repeated",
    )
    group.addoption(
        "--quint-skip-unchanged",
        dest="quint_skip_unchanged",
        default=None,
        help="a prior passing results.json, written --quint-skip-unchanged=PATH; skip contracts whose recorded inputs "
        "are all unchanged",
    )
    parser.addini("quint_executable", "Quint executable path", default="")
    parser.addini("quint_artifacts", "artifact directory, relative to rootdir", default=".artifacts/quint-connect")
    parser.addini("quint_required_contracts", "contract names a complete run must include", type="linelist")
    parser.addini("quint_timeout", "seconds allowed for each Quint command", default="300")
    parser.addini("quint_trace_cache", "reuse content-addressed Quint traces across runs", type="bool", default=True)
    parser.addini("quint_mutant_mode", "mutant replay strategy: 'full' or 'fast'", default="full")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "quint_contract: a pytest-quint-connect contract test (set automatically)")
    if config.getoption("quint_mutant") and not config.getoption("quint_replay"):
        raise pytest.UsageError("--quint-mutant needs --quint-replay")
    state = _Session(config)
    config.stash[_STATE] = state
    if not state.is_worker:
        workers_dir = state.artifacts / _WORKERS_DIR
        if workers_dir.exists():
            shutil.rmtree(workers_dir, ignore_errors=True)
        if state.is_controller and state.prior_receipt_data is not None:
            workers_dir.mkdir(parents=True, exist_ok=True)
            (workers_dir / _PRIOR_RECEIPT).write_text(
                json.dumps(state.prior_receipt_data, indent=2) + "\n",
                encoding="utf-8",
            )
        if (state.artifacts / RECEIPT).exists():
            # A crash later in this session must not leave an earlier success standing.
            state.write_receipt("running")


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    declaration = getattr(metafunc.function, _MARK, None)
    if not isinstance(declaration, _Declaration):
        return
    state: _Session = metafunc.config.stash[_STATE]
    manifest = declaration.manifest
    test_path = Path(str(metafunc.definition.path))
    if not manifest.is_absolute():
        manifest = test_path.parent / manifest
    contract = load_contract(manifest)
    test = metafunc.definition.nodeid
    state.register(contract, test, test_path=test_path)
    if state.replay_path:
        cases = [Case(contract, "replay", Path(state.replay_path).name, test)]
    else:
        cases = [Case(contract, "witness", name, test) for name in contract.witnesses]
        cases += [Case(contract, "sample", str(index), test) for index in range(contract.bounds.n_traces)]
        cases += [Case(contract, "mutant", name, test) for name in contract.mutants]
        cases.append(Case(contract, "coverage", "", test))
        if contract.questions:
            cases.append(Case(contract, "questions", "", test))
    metafunc.parametrize("quint_case", cases, ids=[case.id for case in cases], indirect=True)


def _case_of(item: pytest.Item) -> Case | None:
    if not isinstance(item, pytest.Function) or not hasattr(item, "callspec"):
        return None
    case = item.callspec.params.get("quint_case")
    return case if isinstance(case, Case) else None


def pytest_collection_modifyitems(session: pytest.Session, config: pytest.Config, items: list[pytest.Item]) -> None:
    state: _Session = config.stash[_STATE]
    if state.selected_contracts:
        discovered = set(state.contracts)
        unknown = sorted(state.selected_contracts - discovered)
        if discovered and unknown:
            raise pytest.UsageError(
                f"--quint-contract unknown contract(s): {', '.join(unknown)}; "
                f"discovered: {', '.join(sorted(discovered))}"
            )
        kept: list[pytest.Item] = []
        deselected: list[pytest.Item] = []
        for item in items:
            case = _case_of(item)
            if case is None or case.contract.name in state.selected_contracts:
                kept.append(item)
            else:
                deselected.append(item)
        if deselected:
            config.hook.pytest_deselected(items=deselected)
            items[:] = kept
        for name in list(state.contracts):
            if name not in state.selected_contracts:
                state.contracts.pop(name, None)
                state.test_files.pop(name, None)
        for test_id, run in list(state.runs.items()):
            if run.contract.name not in state.selected_contracts:
                state.runs.pop(test_id, None)
    if state.replay_path:
        tests = {case.test for case in map(_case_of, items) if case is not None}
        if len(tests) != 1:
            raise pytest.UsageError(
                f"--quint-replay needs exactly one selected contract test; {len(tests)} were collected. "
                "Name the test node, e.g. pytest tests/test_x.py::test_contract --quint-replay TRACE"
            )


def pytest_collection_finish(session: pytest.Session) -> None:
    state: _Session = session.config.stash[_STATE]
    for item in session.items:
        case = _case_of(item)
        if case is not None:
            state.runs[case.test].collected.append(case.id)
    if state.runs and not state.replay_path and not state.is_controller:
        state.runtime.environment()  # Taken here in every session, before product code can extend sys.path.
    if state.runs and not state.is_worker:
        state.write_receipt("running")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Any:
    report = yield
    case = _case_of(item)
    if case is not None:
        run = item.config.stash[_STATE].runs[case.test]
        if report.when == "call":
            item.config.stash[_STATE].observe_runtime()
        if (report.when == "call" or report.outcome != "passed") and not (
            run.skipped_unchanged and report.outcome == "skipped"
        ):
            run.outcomes[case.id] = worse_outcome(run.outcomes.get(case.id), report.outcome)
        # These explain themselves: where the history failed, why, and the command or fix. A traceback adds noise.
        explained = (ReplayMismatch, ImportEscape)
        if report.when == "call" and call.excinfo is not None and isinstance(call.excinfo.value, explained):
            report.longrepr = str(call.excinfo.value)
    return report


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    state = session.config.stash.get(_STATE, None)
    if state is None:
        return
    if (state.runs or state.contracts) and not state.replay_path and not state.is_controller:
        state.record_runtime_inputs()
    if state.is_worker:
        if state.runs or state.contracts:
            state.write_worker_state()
        return
    merged = state.merge_worker_states()
    if not state.runs and not state.required and not merged:
        return
    state.check_required()
    failed = exitstatus not in (pytest.ExitCode.OK, pytest.ExitCode.NO_TESTS_COLLECTED) or bool(
        state.failures or state.failure_messages
    )
    # check_required named every filtered run and missing contract, so nothing to name means a complete session.
    complete = bool(state.runs) and not state.incomplete
    state.write_receipt(session_status(failed=failed, complete=complete))
    if state.require_complete and state.incomplete and session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def _failure_lines(state: _Session, run: _TestRun) -> list[str]:
    """A test's failures by symptom: how many cases, the earliest one, how to replay it, and which others."""
    failed = {case: run.findings.get(case, {}) for case, outcome in run.outcomes.items() if outcome == "failed"}
    groups = group_failures(failed)
    if not groups:
        return []
    note = f"; {ONE_SYMPTOM}" if len(groups) < len(failed) else ""
    lines = [f"{run.test}: {len(failed)} failed case(s) in {len(groups)} group(s){note}"]
    generation = state.generations.get(run.contract.name)
    for group in groups:
        first, *others = group.cases
        finding = failed[first]
        lines.append(f"  {len(group.cases)} x {group.kind or 'failure'}: {group.symptom}")
        at = finding_state(finding)
        if at is not None:
            lines.append(f"      earliest: {first}, at state {at}")
        if group.kind == "exception":
            lines.append(f"      message: {finding['exception'].get('message')}")
        history = finding.get("history", first)
        if at is not None and generation is not None and history in generation.traces:
            case = Case(run.contract, "replay", history, run.test)
            command = state.reproduce(case, generation.traces[history], finding.get("mutant"))
            lines.append(f"      reproduce: {command}")
        if others:
            more = f" and {len(others) - SHOWN_CASES} more" if len(others) > SHOWN_CASES else ""
            lines.append(f"      same symptom: {', '.join(others[:SHOWN_CASES])}{more}")
    counted = unchecked_states(failed.values())
    if counted is not None:
        lines.append(f"  not checked: {counted[0]} of {counted[1]} model states in these histories; {UNCHECKED}")
    return lines


def pytest_terminal_summary(terminalreporter: Any, exitstatus: int, config: pytest.Config) -> None:
    state = config.stash.get(_STATE, None)
    if state is None or state.is_worker or not state.runs:
        return
    terminalreporter.section("pytest-quint-connect")
    for run in state.runs.values():
        if not run.collected:
            terminalreporter.write_line(f"{run.test}: not selected")
            continue
        if state.replay_path:
            # One saved history, through the code or one mutant: say what it showed, never a session-wide tally.
            source = Path(state.replay_path).name
            through = f" through mutant {state.replay_mutant!r}" if state.replay_mutant else ""
            terminalreporter.write_line(
                f"{run.test}: replay of {source}{through}: {run.replayed or 'did not finish; see the error above'}"
            )
            continue
        if run.skipped_unchanged:
            digest = state.proof_of(run.contract)[:12]
            terminalreporter.write_line(f"{run.test}: skipped (unchanged; verified by prior receipt, proof {digest})")
            continue
        passed = sum(1 for outcome in run.outcomes.values() if outcome == "passed")
        generation = state.generations.get(run.contract.name)
        kind_label = "cached histories" if generation and generation.source == "cached" else "fresh histories"
        terminalreporter.write_line(
            f"{run.test}: {passed}/{len(run.contract.case_ids())} cases passed; "
            f"{len(generation.traces) if generation else 0} {kind_label}; "
            f"{len(run.mutations)}/{len(run.contract.mutants)} mutants detected"
        )
        for line in _failure_lines(state, run):
            terminalreporter.write_line(line, red=not line.startswith(" "))
        counted = {name: sample_catches(mutation) for name, mutation in run.mutations.items()}
        if any(counted.values()):
            shown = ", ".join(f"{name} {count}" for name, count in counted.items() if count)
            terminalreporter.write_line(f"{run.test}: sampled histories that catch each mutant: {shown}")
        for name in witness_only(run.mutations, run.contract.bounds.n_traces):
            terminalreporter.write_line(f"{run.test}: mutant {name!r} {WITNESS_ONLY}", yellow=True)
        for name in sample_only(run.mutations, len(run.contract.witnesses)):
            terminalreporter.write_line(f"{run.test}: mutant {name!r} {SAMPLE_ONLY}", yellow=True)
    for name, answers in state.failed_answers.items():
        if changes := state.question_failure(state.contracts[name], answers):
            terminalreporter.write_line(changes, red=True)
    for name, reason in sorted(state.skip_refusals.items()):
        terminalreporter.write_line(f"{name}: not skipped: {reason}", yellow=True)
    if state.replay_path:
        terminalreporter.write_line("replay-only: one saved trace was checked; this is not complete coverage")
    for line in state.incomplete:
        terminalreporter.write_line(f"INCOMPLETE {line}", red=True)
    if state.quint_note:
        terminalreporter.write_line(f"quint: {state.quint_note}")
    terminalreporter.write_line(f"receipt: {state.artifacts / RECEIPT}")


@pytest.fixture
def quint_case(request: pytest.FixtureRequest) -> Case:
    """The history being checked. Generation happens here, so a Quint failure is a setup error."""
    case: Case = request.param
    state = request.config.stash[_STATE]
    if case.kind != "replay" and state.check_skip_unchanged(case.contract) is None:
        state.generation(case.contract)
    return case
