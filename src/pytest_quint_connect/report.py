"""Render pytest-quint-connect receipts as a pull-request comment and a README block.

Both views are built from the same rows, read only from ``results.json`` receipts, so a report
never claims more than the sessions that wrote them. The README block leaves out the run, the
commit and every failure detail, so it changes only when the evidence changes: a committed block
can be checked against a fresh run the way ``codegen --check`` checks a generated driver.
"""

import ast
import difflib
import glob
import hashlib
import json
import re
import shlex
import urllib.parse
from dataclasses import dataclass, field
from html import escape
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from . import __version__, drawing
from .compare import quint_text
from .contract import display_answer, display_path, is_answer
from .drawing import describe
from .ledger import is_failure
from .markdown import code as _code
from .markdown import code_html as _code_html
from .markdown import plural as _plural
from .markdown import text as _text
from .plugin import (
    ONE_SYMPTOM,
    UNCHECKED,
    WITNESS_ONLY,
    FailureGroup,
    finding_kind,
    group_failures,
    isolation_phase,
    sample_catches,
    unchecked_states,
    witness_only,
)
from .railway import railway
from .replay import call_text

if TYPE_CHECKING:
    from .ledger import Ledger

# Whatever one test function shows about a bug: a line of text, or the cells of a mutant's row.
_Shown = TypeVar("_Shown")

START = "<!-- pytest-quint-connect:start -->"
END = "<!-- pytest-quint-connect:end -->"
_LISTED = re.compile(r"<!-- pytest-quint-connect:contracts (.*?) -->")
HOME = "https://github.com/gigaverse-app/pytest-quint-connect"
# Documentation at the tag of the version that renders the report: the one the report action is pinned to.
DOCS = f"{HOME}/blob/v{__version__}/docs"
LIMITS = f"{DOCS}/limits.md"
# "Mutant" is the industry term but jargon: every mention links to this explanation, shown on hover.
MUTANTS = f"{DOCS}/why.md#proof-that-the-tests-can-fail"
MUTANTS_TIP = (
    "Mutants are planted fake bugs: deliberately broken copies of the code, used only during this test run. "
    "Each must make some history diverge, proving the tests are meaningful: they would notice that kind of bug"
)


def _term(text: str) -> str:
    """``text`` linked to the explanation of mutants, which shows on hover."""
    return f'[{text}]({MUTANTS} "{MUTANTS_TIP}")'


# GitHub refuses comments over 65,536 characters; leave room for the publisher's trailer.
COMMENT_BUDGET = 60_000
# A job's summary takes 1 MiB for each step, so the whole report of many models fits there.
SUMMARY_BUDGET = 1_000_000
# How many rules a contract shows before the rest fold.
FIRST_RULES = 14
MAX_FAILURES = 20
MAX_CASES = 50
MAX_STEPS = 20
# Changed fields shown per step; a step that changes more says how many it leaves out.
MAX_CHANGES = 6

# Worst first: the headline names the worst status any contract reached.
SEVERITY = ("failed", "interrupted", "partial", "not run", "replay-only", "passed")
ICON = {"failed": "❌", "interrupted": "⏳", "partial": "🟡", "not run": "➖", "replay-only": "🔁", "passed": "✅"}
MEANING = {
    "failed": "a case failed, a mutant survived, or Quint could not generate histories",
    "interrupted": "the session ended before writing a final receipt",
    "partial": "some cases were filtered out or did not run; not complete evidence",
    "not run": "the contract test was collected but none of its cases were selected",
    "replay-only": "one saved trace was replayed; never complete coverage",
    "passed": "every case of the contract ran and passed",
}


class ReportError(Exception):
    """A receipt or document cannot be read as this tool's output."""


@dataclass(frozen=True)
class Failure:
    case: str
    outcome: str
    finding: dict[str, Any]


@dataclass(frozen=True)
class Catch:
    """One mutant of one contract test: what the manifest says it is, and what the receipt shows it did."""

    mutant: str
    description: str | None
    outcome: str | None
    mutation: dict[str, Any] | None
    survived: int | None


@dataclass(frozen=True)
class Claims:
    """What a contract's manifest says, as its receipt records it: the model a reviewer judges.

    ``illustrated`` is one witness step by step, read from its generated trace: each action and the
    observation the model expects after it. ``views`` is what the manifest asks to show of the model
    instead, read from every generated history (:mod:`.views`).
    """

    actions: dict[str, str]
    invariant: str
    witnesses: list[str]
    bounds: dict[str, Any]
    illustrated: dict[str, Any] | None
    views: dict[str, Any] | None = None
    invariant_meaning: str | None = None
    questions: dict[str, Any] = field(default_factory=dict)
    description: str | None = None


@dataclass(frozen=True)
class Row:
    """One contract test function in one session."""

    contract: str
    test: str
    root: str | None
    status: str
    witnesses: int
    samples: int
    seed: int | None
    passed: int
    cases: int
    mutants_detected: int
    mutants: int
    covered: bool | None
    quint: str | None
    generation_failure: str | None = None
    config_file: str | None = None
    failures: list[Failure] = field(default_factory=list)
    catches: list[Catch] = field(default_factory=list)
    # The manifest's bugs_found, as recorded in the receipt: declared facts, shared by the contract's tests.
    bugs_found: list[dict[str, str]] = field(default_factory=list)
    passed_cases: frozenset[str] = frozenset()
    # Detected mutants that no sampled history caught: only named witnesses did.
    witness_only: tuple[str, ...] = ()
    # None for receipts written before they recorded the manifest's actions and invariant.
    claims: Claims | None = None

    @property
    def replay_failures(self) -> list[Failure]:
        """A question failure has its own finding with both answers, separate from replay symptoms."""
        if self.claims and self.claims.questions:
            return [f for f in self.failures if f.case != "questions"]
        return self.failures

    @property
    def histories(self) -> int:
        return self.witnesses + self.samples


@dataclass(frozen=True)
class Evidence:
    """Every row of every receipt, and why any session is incomplete."""

    rows: list[Row]
    receipts: int
    incomplete: list[str]

    @property
    def status(self) -> str | None:
        statuses = {row.status for row in self.rows}
        return next((status for status in SEVERITY if status in statuses), None)

    @property
    def complete(self) -> bool:
        return bool(self.rows) and not self.incomplete and all(row.status == "passed" for row in self.rows)


def receipt_paths(patterns: list[str]) -> list[Path]:
    """Expand files and recursive globs; a pattern that matches nothing contributes nothing."""
    found: set[Path] = set()
    for pattern in patterns:
        magic = any(character in pattern for character in "*?[")
        matches = glob.glob(pattern, recursive=True, include_hidden=True) if magic else [pattern]
        # _work holds the sessions a driver runs inside one history (the dogfood contract runs whole pytest
        # sessions there); their receipts describe the driver's subject, not this run's contracts.
        found.update(Path(match) for match in matches if Path(match).is_file() and "_work" not in Path(match).parts)
    return sorted(found)


def load(paths: list[Path]) -> Evidence:
    rows: list[Row] = []
    incomplete: list[str] = []
    for path in paths:
        try:
            receipt = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ReportError(f"{path}: not a readable receipt: {error}") from error
        if not isinstance(receipt, dict) or receipt.get("tool") != "pytest-quint-connect":
            raise ReportError(f"{path}: not a pytest-quint-connect results.json")
        rows += _rows(receipt)
        incomplete += [str(line) for line in receipt.get("incomplete_required", [])]
    return Evidence(sorted(rows, key=lambda row: (row.contract, row.test)), len(paths), incomplete)


def _rows(receipt: dict[str, Any]) -> list[Row]:
    rows = []
    for contract in receipt.get("contracts", []):
        bounds = contract.get("bounds", {})
        witnesses, mutants = len(contract.get("witnesses", [])), len(contract.get("mutants", []))
        samples = int(bounds.get("n_traces", 0))
        failure = contract.get("generation_failure")
        # Receipts written before mutant_specs existed carry bare names only.
        specs = {spec["name"]: spec for spec in contract.get("mutant_specs", [])}
        claims = (
            Claims(
                actions=dict(contract["actions"]),
                invariant=str(contract.get("invariant")),
                witnesses=list(contract.get("witnesses", [])),
                bounds=dict(bounds),
                illustrated=contract.get("illustrated"),
                views={"error": contract["views_error"]} if "views_error" in contract else contract.get("views"),
                invariant_meaning=contract.get("invariant_meaning"),
                questions=contract.get("questions", {}),
                description=contract.get("description"),
            )
            if "actions" in contract
            else None
        )
        for test in contract.get("tests", []):
            outcomes: dict[str, str] = test.get("outcomes", {})
            failed = [case for case, outcome in outcomes.items() if outcome == "failed"]
            if failure or failed:
                status = "failed"
            elif receipt.get("status") == "running":
                status = "interrupted"
            elif not outcomes:
                status = "not run"
            elif receipt.get("mode") == "replay-only":
                status = "replay-only"
            else:
                status = "passed" if test.get("complete") else "partial"
            findings = test.get("findings", {})
            rows.append(
                Row(
                    contract=str(contract.get("name")),
                    test=str(test.get("test")),
                    root=receipt.get("root"),
                    status=status,
                    witnesses=witnesses,
                    samples=samples,
                    seed=bounds.get("seed"),
                    passed=sum(1 for outcome in outcomes.values() if outcome == "passed"),
                    cases=witnesses + samples + mutants + 1 + bool(contract.get("questions")),
                    mutants_detected=len(test.get("mutations", {})),
                    mutants=mutants,
                    covered={"passed": True, "failed": False}.get(outcomes.get("coverage", "")),
                    quint=contract.get("quint"),
                    generation_failure=failure,
                    config_file=receipt.get("config_file"),
                    failures=[Failure(case, outcomes[case], findings.get(case, {})) for case in sorted(failed)],
                    catches=[
                        Catch(
                            mutant=name,
                            description=specs.get(name, {}).get("description"),
                            outcome=outcomes.get(f"mutant-{name}"),
                            mutation=test.get("mutations", {}).get(name),
                            survived=findings.get(f"mutant-{name}", {}).get("survived"),
                        )
                        for name in contract.get("mutants", [])
                    ],
                    bugs_found=list(contract.get("bugs_found", [])),
                    passed_cases=frozenset(case for case, outcome in outcomes.items() if outcome == "passed"),
                    witness_only=tuple(witness_only(test.get("mutations", {}), samples)),
                    claims=claims,
                )
            )
    return rows


def _ref(ref: object) -> str:
    """A commit, PR or URL as plain text GitHub links; anything else as inline code."""
    text = str(ref)
    return text if re.fullmatch(r"https://[^\s<>()\[\]|]+|[\w.#/-]{1,80}", text) else _code(text, 80)


def _call(action: object, arguments: object, event_fields: object = False) -> str:
    """``fetch(key='a')`` as inline code; ``fetch(event: key='a', value=0)`` for a whole event record."""
    return _code(call_text(action, dict(arguments or {}), bool(event_fields)))


@dataclass(frozen=True)
class Totals:
    """What the headline, the table's summary and the README badge count, summed once over the rows.

    Cases and mutants count per test function: each runs against its own driver. Several test
    functions can replay one contract's histories (an implementation and its refactor), so histories
    count once per contract.
    """

    contracts: int
    passed: int
    cases: int
    detected: int
    mutants: int
    histories: int

    @classmethod
    def of(cls, rows: list[Row]) -> "Totals":
        return cls(
            contracts=len({row.contract for row in rows}),
            passed=sum(row.passed for row in rows),
            cases=sum(row.cases for row in rows),
            detected=sum(row.mutants_detected for row in rows),
            mutants=sum(row.mutants for row in rows),
            histories=sum({row.contract: row.histories for row in rows}.values()),
        )

    def mutants_caught(self) -> str:
        return f"{self.detected}/{self.mutants} mutants caught"


def _green(evidence: Evidence, ledger: "Ledger | None" = None) -> bool:
    """Nothing to look at: every contract ran every case and passed, every mutant was caught, and no
    failure this pull request caught is still open. Only then does the README start its table
    collapsed and the sticky lead with what the contracts have found."""
    totals = Totals.of(evidence.rows)
    return evidence.complete and totals.detected == totals.mutants and (ledger is None or ledger.open == 0)


def _headline(evidence: Evidence) -> str:
    """What matters now: ``1 contract · all 13 cases passed · 4/4 mutants caught``.

    When anything is not passed, contract tests per status, worst first: ``1 test failed, 1 passed``.
    Bugs the contracts found earlier are history, not the state of this run, so they are credited apart.
    """
    if not evidence.rows:
        return "no contract ran in this run"
    totals = Totals.of(evidence.rows)
    counts = [(status, count) for status in SEVERITY if (count := sum(row.status == status for row in evidence.rows))]
    if [status for status, _ in counts] == ["passed"]:
        parts = [f"all {totals.cases} cases passed"]
    else:
        # Only the first count names its unit: "1 test failed, 1 passed".
        tests = [f"{_plural(counts[0][1], 'test')} {counts[0][0]}"] + [f"{n} {status}" for status, n in counts[1:]]
        parts = [", ".join(tests), f"{totals.passed}/{totals.cases} cases passed"]
    if totals.mutants:
        parts.append(totals.mutants_caught())
    return " · ".join([_plural(totals.contracts, "contract"), *parts])


def _verdict(evidence: Evidence) -> str:
    """The sticky's headline: ``every contract passed``, or contract tests per status, worst first."""
    if not evidence.rows:
        return "no contract ran in this run"
    counts = [(status, count) for status in SEVERITY if (count := sum(row.status == status for row in evidence.rows))]
    if [status for status, _ in counts] == ["passed"]:
        return "every contract passed"
    return ", ".join([f"{_plural(counts[0][1], 'test')} {counts[0][0]}"] + [f"{n} {s}" for s, n in counts[1:]])


def _found_bugs(rows: list[Row]) -> list[tuple[str, dict[str, str]]]:
    """Each bug a contract's manifest says it found, once per contract, in row order."""
    return [(contract, bug) for contract, members in _by_contract(rows).items() for bug in members[0].bugs_found]


def _fixed_here(bug: dict[str, str], pull: str) -> bool:
    """Whether ``bug`` names this pull request (``#N``, ``N`` or its URL) as its fix."""
    fixed = str(bug.get("fixed_in") or "").strip()
    return bool(pull) and (fixed.lstrip("#") == pull or fixed.rstrip("/").endswith(f"/pull/{pull}"))


def _credit(rows: list[Row], pull: str = "") -> list[str]:
    """Bugs the contracts found, credited apart from the headline so nobody reads them as open.

    A bug fixed by this very pull request is said to be, with why the failure tally does not count it:
    the tally holds only what this pull request's pushes caught, while a found bug is pinned by a mutant.
    """
    found = _found_bugs(rows)
    if not found:
        return []
    these = "these contracts" if len(_by_contract(rows)) > 1 else "this contract"
    here = sum(1 for _, bug in found if _fixed_here(bug, pull))
    title = f"🏅 This pull request fixes what {these} found" if here == len(found) else f"🏅 What {these} found"
    lines = ["> [!TIP]", f"> **{title}:**"]
    if here:
        lines += [
            ">",
            "> A mutant puts each one back, and every run must catch it. They are counted apart from"
            " the failures this pull request's own pushes caught.",
            ">",
        ]
    shown = found[:5]
    for _, bug in shown:
        # A bug this pull request fixes needs no link back to the page the reader is on.
        fixed = "" if _fixed_here(bug, pull) else f" (fixed in {_ref(bug.get('fixed_in'))})"
        lines.append(f"> - {_text(bug.get('summary'), 160).rstrip('.')}{fixed}")
    if len(found) > len(shown):
        lines.append(f"> - …and {len(found) - len(shown)} more, in the table below")
    return [*lines, ""]


def _collapsible(summary: str, body: list[str], *, expanded: bool = False) -> list[str]:
    """``body`` under a ``<details>`` whose ``summary`` is plain text: markdown does not render in a summary.

    The blank line after the summary lets GitHub render a table or list as markdown inside the block.
    """
    return [f"<details{' open' if expanded else ''}>", f"<summary>{summary}</summary>", "", *body, "</details>", ""]


def _table(rows: list[Row]) -> list[str]:
    """Four columns, so the table fits a pull-request comment at any width; details sit under each contract.

    Failing rows come first. The spacer in the Contract header stretches the table across the comment and
    gives that column the slack, so the numbers stay narrow.
    """
    lines = [
        f"| | {SPREAD}Contract | Cases passed | {_term('Mutants caught')} |",
        "| :-: | :-- | --: | --: |",
    ]
    for row in sorted(rows, key=lambda row: SEVERITY.index(row.status)):
        seed = f", seed {row.seed}" if row.seed is not None else ""
        covered = {True: "every action covered", False: "**an action never reached**", None: "coverage not run"}
        details = (
            f"{_plural(row.histories, 'history', 'histories')} ({_plural(row.witnesses, 'witness', 'witnesses')}, "
            f"{_plural(row.samples, 'sample')}{seed}) · {covered[row.covered]} · Quint {row.quint or 'not run'}"
        )
        lines.append(
            f"| {ICON[row.status]} | {_code(row.contract)} {_code(row.test)}<br><sub>{details}</sub> "
            f"| {row.passed}/{row.cases} | {row.mutants_detected}/{row.mutants} |"
        )
    return lines


def _directory(row: Row, repository: Path) -> str | None:
    """The receipt's rootdir relative to the repository, when the session ran inside it."""
    if not row.root:
        return None
    shown = display_path(Path(row.root), repository)
    return None if Path(shown).is_absolute() else shown


def _reproduce(row: Row, failure: Failure, repository: Path) -> str:
    """The command that reruns exactly this case; it regenerates the same histories from the manifest's seed."""
    # Run from the session's rootdir; a configuration chosen with -c must be named again.
    config = f"-c {shlex.quote(row.config_file)} " if row.config_file else ""
    command = f"pytest {config}" + shlex.quote(f"{row.test}[{failure.case}]")
    directory = _directory(row, repository)
    if directory and directory != ".":
        command = f"cd {shlex.quote(directory)}\n{command}"
    return command.replace("```", "'''")


def _groups(row: Row) -> list[tuple[FailureGroup, Failure]]:
    """The row's failures by symptom, largest group first, each with the failure that shows it in the fewest steps."""
    failures = {failure.case: failure for failure in row.replay_failures}
    groups = group_failures({case: failure.finding for case, failure in failures.items()})
    return [(group, failures[group.cases[0]]) for group in groups]


def _clearest(row: Row) -> Failure:
    """The failure to read first: the earliest of the symptom most cases share."""
    return _groups(row)[0][1]


_DIFFERENCE = re.compile(r"^(?P<field>.*?): (?P<reason>[^;]*); expected: (?P<expected>.*?); actual: (?P<actual>.*)$")


def _differences(finding: dict[str, Any]) -> list[str]:
    """What the code observed against what the model expects, one row per differing field."""
    rows, loose = [], []
    for line in finding.get("differences", []):
        match = _DIFFERENCE.match(str(line))
        if match:
            rows.append(
                f"| {_code(match['field'] or '(observation)')} | {_code(match['expected'])} | {_code(match['actual'])} |"
            )
        else:
            loose.append(f"- {_code(line)}")
    lines = [f"| {SPREAD}Field | Model expects | Code observed |", "| :-- | :-- | :-- |", *rows, ""] if rows else []
    lines += loose
    extra = int(finding.get("difference_count", 0)) - len(rows) - len(loose)
    if extra > 0:
        lines.append(f"<sub>…and {_plural(extra, 'more difference')}.</sub>")
    if finding.get("mismatch"):
        lines.append(f"<sub>Full mismatch in the run's artifact: {_code(finding['mismatch'])}</sub>")
    return [*lines, ""]


def _what(failure: Failure) -> str:
    """One line: where this history left the model."""
    finding = failure.finding
    kind = finding_kind(finding)
    if kind == "survived":
        return f"the mutant (a planted fake bug) survived all {finding['survived']} histories; no observation differed from the model"
    if kind == "exception":
        raised = finding.get("exception") or {}
        if phase := isolation_phase(finding):
            return f"{phase} raised {_code(raised.get('type'))}, which is not a difference from the model"
        call = _call(raised.get("action"), raised.get("arguments"), raised.get("event_fields"))
        during = "reading the state back after" if raised.get("during") == "observe" else "applying"
        mutant = (
            f" through mutant {_code(finding['mutant'])}, in {_code(finding.get('history'))},"
            if finding.get("mutant")
            else ""
        )
        return (
            f"the driver raised {_code(raised.get('type'))} at state {raised.get('state')}{mutant} while {during} "
            f"{call}, so this state was not compared"
        )
    if kind == "mismatch":
        action = _call(finding.get("action"), finding.get("arguments"), finding.get("event_fields"))
        return f"the code left the model at state {finding['state']}, after {action}"
    return "failed; see the job log"


def _failure(row: Row, failure: Failure, repository: Path, *, command: bool = True) -> list[str]:
    """One failing history in full: where it diverged, each differing field, and the command that reruns it
    unless the alert above already gave it."""
    lines = [f"**{_code(row.contract)}** · {_code(failure.case)}: {_what(failure)}.", ""]
    kind = finding_kind(failure.finding)
    if kind == "mismatch":
        lines += _differences(failure.finding)
    elif kind == "exception":
        lines += [f"Message: {_code((failure.finding.get('exception') or {}).get('message') or '(none)', 320)}", ""]
    if command:
        lines += ["```bash", _reproduce(row, failure, repository), "```", ""]
    return lines


def _alerted(rows: list[Row]) -> Failure | None:
    """The failure the alert tells a person to start with: the first failing test's clearest one."""
    failing = [row for row in rows if row.replay_failures]
    return _clearest(failing[0]) if failing else None


def _failures(rows: list[Row], repository: Path, *, alerted: Failure | None = None) -> list[str]:
    """Per contract test: each symptom's earliest failure open, and the cases that share it folded to their names."""
    grouped = [(row, group, first) for row in rows for group, first in _groups(row)]
    lines: list[str] = []
    if any(len(group.cases) > 1 for _, group, _ in grouped):
        lines += [f"<sub>Failures are grouped by symptom: {ONE_SYMPTOM}. Rerun every case after a fix.</sub>", ""]
    for row, group, first in grouped[:MAX_FAILURES]:
        lines += _failure(row, first, repository, command=first is not alerted)
        others = group.cases[1:]
        if others:
            shared = "with the same symptom" if group.kind else "failed too"
            summary = f"{len(others)} more {shared} ({_code_html(group.symptom)}) in {_code_html(row.test)}"
            named = ", ".join(_code(case) for case in others[:MAX_CASES])
            more = f" and {len(others) - MAX_CASES} more" if len(others) > MAX_CASES else ""
            another = _reproduce(row, next(f for f in row.failures if f.case == others[0]), repository)
            body = [f"{named}{more}.", "", "Rerun any of them by name:", "", "```bash", another, "```", ""]
            lines += _collapsible(summary, body)
    if len(grouped) > MAX_FAILURES:
        hidden = sum(len(group.cases) for _, group, _ in grouped[MAX_FAILURES:])
        lines += [f"…and {hidden} more; every failure is in the run's artifact.", ""]
    counted = unchecked_states(failure.finding for row in rows for failure in row.failures)
    if counted is not None:
        lines += [
            f"**Not checked:** {counted[0]} of {counted[1]} model states in the failing histories; {UNCHECKED}.",
            "",
        ]
    return lines


def _symptoms(rows: list[Row], repository: Path) -> list[str]:
    """Lead with counts by symptom and the shortest example of the largest group."""
    groups = [
        (row, group, first) for row in rows for group, first in _groups(row) if group.kind in {"exception", "mismatch"}
    ]
    details = _failures(rows, repository)
    if not groups:
        return details
    groups.sort(key=lambda t: -len(t[1].cases))
    lines = [
        f"**{_plural(len(groups), 'failure symptom')}** <sub>Grouped by action and differing fields or exception. Causes may differ.</sub>",
        "",
        "| Count | Action | Same symptom | Shortest example |",
        "| --: | :-- | :-- | :-- |",
    ]
    for _, group, first in groups[:MAX_FAILURES]:
        finding = first.finding
        step = finding.get("exception") or finding
        action = drawing.text(drawing.words(step.get("action", "")))
        symptom = str(step.get("type", "")).split(".")[-1] or group.symptom.rpartition(", after ")[0] or group.symptom
        label = drawing.text(drawing.words(first.case.removeprefix("witness-").removesuffix("Test")))
        lines.append(
            f"| **{len(group.cases)}** | {action} | {_code(symptom)} | **{label}**<br><sub>step {_text(step.get('state', '?'))}</sub> |"
        )
    lines.append("")
    row, _, first = groups[0]
    finding = first.finding
    if finding_kind(finding) == "mismatch":
        # Keep receipt data on one line inside the fence. Named steps come only from this witness's trace.
        def literal(value: object) -> str:
            shown = " ".join(str(value).split()).replace("`", "'")
            return shown if len(shown) <= 65 else shown[:64] + "…"

        lines += [f"**Shortest example** · {_code(first.case)}", "", "```diff"]
        views = row.claims.views if row.claims else None
        index = int(finding["state"])
        for scenario in (views or {}).get("scenarios", []):
            if first.case == f"witness-{scenario['name']}":
                for i, step in enumerate(scenario["steps"][1:index], 1):
                    lines.append(f"  {i}. {literal(drawing.words(step['action']))}")
        lines.append(f"! {index}. {literal(drawing.words(finding.get('action')))} [DIVERGED]")
        for line in finding.get("differences", [])[:MAX_CHANGES]:
            if match := _DIFFERENCE.match(str(line)):
                label = literal(match["field"])
                lines += [
                    f"- expected {label}: {literal(match['expected'])}",
                    f"+ observed {label}: {literal(match['actual'])}",
                ]
            else:
                lines += [f"! {literal(line)}"]
        lines += ["```", ""]
    return lines + _collapsible("All failure details and replay commands", details)


def _tally(rows: list[Row]) -> str:
    """How the failed cases failed, each kind in its own words: ``4 histories left the model, 2 raised``."""
    kinds = [finding_kind(failure.finding) for row in rows for failure in row.replay_failures]
    words = {
        "mismatch": ("history left the model", "histories left the model"),
        "exception": ("case stopped on an exception", "cases stopped on an exception"),
        "survived": ("mutant survived every history", "mutants survived every history"),
        None: ("case failed without a recorded cause", "cases failed without a recorded cause"),
    }
    return ", ".join(_plural(kinds.count(kind), *text) for kind, text in words.items() if kind in kinds)


_RESTATED = re.compile(r"^(?P<test>.+?): \d+ case\(s\) did not run or did not pass: (?P<cases>\[.*\])$")


def _new_reasons(evidence: Evidence) -> list[str]:
    """Why the run is incomplete, without the lines that only restate cases already shown as failed."""
    failed = {(row.test, failure.case) for row in evidence.rows for failure in row.failures}
    reasons = []
    for line in evidence.incomplete:
        match = _RESTATED.match(line)
        if match:
            try:
                cases = ast.literal_eval(match["cases"])
            except (ValueError, SyntaxError):
                cases = None
            if isinstance(cases, list) and all((match["test"], case) in failed for case in cases):
                continue
        reasons.append(line)
    return reasons


def _alert(evidence: Evidence, repository: Path) -> list[str]:
    """One GitHub alert, before anything else, when the run needs a person: what is wrong, and what to run.

    A green run gets none. A red run gets a caution with the clearest failure's command; an incomplete one
    a warning saying why it is not evidence.
    """
    status = evidence.status
    if status is None or (status == "passed" and evidence.complete):
        return []
    if status == "failed":
        lines = ["> [!CAUTION]"]
        broken = [row for row in evidence.rows if row.generation_failure]
        failing = [row for row in evidence.rows if row.replay_failures]
        if failing:
            contracts = ", ".join(dict.fromkeys(_code(row.contract) for row in failing))
            lines.append(f"> **{_tally(failing)} in {contracts}.**")
            row = failing[0]
            first = _clearest(row)
            lines += [">", f"> Start with {_code(first.case)}: {_what(first)}.", ">", "> ```bash"]
            lines += [f"> {line}" for line in _reproduce(row, first, repository).splitlines()] + ["> ```"]
        if broken:
            names = ", ".join(dict.fromkeys(_code(row.contract) for row in broken))
            lines += [*([">"] if failing else []), f"> **Quint could not generate histories for {names}.**"]
        if not failing and not broken:
            lines.append(f"> **{MEANING['failed'][0].upper()}{MEANING['failed'][1:]}.**")
        return [*lines, ""]
    lines = ["> [!WARNING]", "> **This run is not complete evidence: nothing failed, but not every case ran.**"]
    present = [state for state in SEVERITY if state != "passed" and any(row.status == state for row in evidence.rows)]
    for state in present:
        lines += [">", f"> {ICON[state]} **{state}**: {MEANING[state]}."]
    for reason in _new_reasons(evidence)[:5]:
        lines += [">", f"> {_code(reason, 300)}"]
    return [*lines, ""]


def _glossary() -> list[str]:
    """What the comment's words and numbers mean, folded at the bottom for whoever needs it."""
    body = [
        "- **History**: one run of the Quint model, replayed step by step against the code. *Witnesses* are "
        "named scenarios replayed exactly as written; *samples* are generated from the manifest's seed.",
        "- **Case**: one history, one mutant check, the coverage check or the optional model questions. A contract passes "
        "only when every case ran and passed.",
        f"- **{_term('Mutant')}**: a planted fake bug. Each must make some history diverge, which proves the "
        "histories would notice that kind of bug.",
        "- **Real bug**: a bug in the code under test that a contract found, recorded in its manifest's "
        "`bugs_found` with the pull request that fixed it. A mutant puts each back, so every run re-checks it.",
        "- **Disagreement**: a history where the code reached a different state than the model, or a mutant no "
        "history caught. Crashes and setup errors are not counted. *Fixed* means a later push ran the case and "
        "it passed.",
        *(f"- {ICON[state]} **{state}**: {MEANING[state]}." for state in SEVERITY),
        "",
        f"Reproduce commands regenerate the same histories from the manifest's seed. [What a passing run proves]({LIMITS}).",
        "",
    ]
    return _collapsible("<strong>What do these words and numbers mean?</strong>", body)


def _missed(catch: Catch) -> str:
    """Why the receipt shows no history caught the mutant."""
    if catch.survived is not None:
        return f"survived all {_plural(catch.survived, 'history', 'histories')}"
    return "its case failed; see the job log" if catch.outcome == "failed" else "not run in this session"


def _mutant_cells(catch: Catch) -> tuple[bool, str, str]:
    """Whether it was caught, then the Caught by and At cells: the case and the step that first caught it,
    or that it was not caught and why."""
    mutation = catch.mutation
    if mutation is None:
        verdict = "➖ **not run**" if catch.outcome is None else "❌ **not caught**"
        return False, verdict, _missed(catch)
    if mutation.get("event_fields"):
        # A whole event record holds every action's fields; the action alone says which step it was.
        call = _code(mutation.get("action"))
    else:
        call = _call(mutation.get("action"), mutation.get("arguments"))
    by = _code(mutation.get("detected_by"))
    counted = sample_catches(mutation)
    if counted is not None:
        by += f"<br><sub>samples: {counted} diverge</sub>"
    elif mutation.get("caught_by_sample") is False:
        by += "<br><sub>no sample caught it</sub>"
    return True, by, f"state {mutation.get('state')}, after {call}{_gave_away(mutation)}"


def _gave_away(mutation: dict[str, Any]) -> str:
    """The first value that differed: what a wrong result looked like, which a step's name alone does not say."""
    first = next(iter(mutation.get("differences") or []), None)
    if not isinstance(first, dict) or not {"path", "expected", "actual"} <= first.keys():
        return ""
    expected, actual = (_code(quint_text(first[key]), 60) for key in ("expected", "actual"))
    return f"<br><sub>{_code(first['path'], 60)}: expected {expected}, got {actual}</sub>"


def _filled(header: tuple[str, ...], rows: list[tuple[str, ...]]) -> tuple[list[str], list[str]]:
    """The header and rows as table lines, without the columns no row fills."""
    used = [at for at in range(len(header)) if any(row[at] for row in rows)]
    head, *body = [f"| {' | '.join(row[at] for at in used)} |" for row in (header, *rows)]
    return [head, f"| {' | '.join([':--'] * len(used))} |"], body


def _rechecked(catch: Catch | None) -> str:
    """What this run shows about a found bug: only what the receipt of the mutant that reintroduces it proves."""
    if catch is None:
        return "no mutant re-checks it"
    named = f"mutant {_code(catch.mutant)} reintroduces it"
    mutation = catch.mutation
    if mutation is None:
        return f"{named}: **{_missed(catch)}**"
    if "diverged" not in mutation:
        # A receipt from before the mutant replayed every history: it proves the catch, not a count.
        return f"{named}: caught by {_code(mutation.get('detected_by'))}"
    histories = _plural(int(mutation.get("histories", 0)), "history", "histories")
    return f"{named}: {len(mutation.get('diverged', []))} of {histories} diverge"


def _per_test(seen: dict[str, _Shown]) -> list[tuple[str | None, _Shown]]:
    """One entry when every test of a contract shows the same thing (no test named); otherwise one per test."""
    first, *rest = seen.values()
    return [(None, first)] if all(shown == first for shown in rest) else list(seen.items())


def _catch_of(row: Row, mutant: str) -> Catch | None:
    return next((catch for catch in row.catches if catch.mutant == mutant), None)


def _by_contract(rows: list[Row]) -> dict[str, list[Row]]:
    """Rows grouped by contract, in row order: several test functions can check one contract."""
    contracts: dict[str, list[Row]] = {}
    for row in rows:
        contracts.setdefault(row.contract, []).append(row)
    return contracts


def _capped(rows: list[str], limit: int) -> list[str]:
    """At most ``limit`` table rows, then a line that says how many the receipts hold beyond them."""
    if len(rows) <= limit:
        return rows
    return [*rows[:limit], "", f"…and {len(rows) - limit} more in the receipts."]


def _node(node: str) -> str:
    """A pytest node id in a table cell, small, with its file and its test on separate lines.

    Inline code never wraps inside a word, so a whole node id would set the column's minimum width and
    push a full-width table past the comment's edge.
    """
    path, separator, name = str(node).rpartition("::")
    lines = [_code(path), _code(separator + name)] if separator else [_code(node)]
    return f"<sub>{'<br>'.join(lines)}</sub>"


def _bugs_table(rows: list[Row], *, counted: bool = True) -> list[str]:
    """Bugs the contracts found earlier, as their manifests declare them, and what this run re-checks of each."""
    contracts = _by_contract(rows)
    found = _found_bugs(rows)
    if not found:
        return []
    lines: list[tuple[str, ...]] = []
    for contract, bug in found:
        mutant = bug.get("mutant")
        seen = {row.test: _rechecked(_catch_of(row, mutant) if mutant else None) for row in contracts[contract]}
        checks = [text if test is None else f"{text} in {_code(test)}" for test, text in _per_test(seen)]
        facts = [f"found by {_text(bug['found_by'])}"] if bug.get("found_by") else []
        details = " · ".join([*facts, *checks])
        regression = _node(bug["regression_test"]) if bug.get("regression_test") else ""
        lines.append(
            (
                _code(contract) if len(contracts) > 1 else "",
                f"{_text(bug.get('summary')).rstrip('.')}<br><sub>{details}</sub>",
                _ref(bug.get("fixed_in")),
                regression,
            )
        )
    these = "these contracts" if len(contracts) > 1 else "this contract"
    head, body = _filled(("Contract", f"{SPREAD}Bug", "Fixed in", "Regression test"), lines)
    table = [*head, *_capped(body, MAX_FAILURES * 2), ""]
    title = f"🐞 {_plural(len(found), 'real bug')} found by {these}" if counted else "🐞 Real bugs: what each was"
    return _collapsible(title if counted else f"{title}, and the test that pins it", table)


def _mutants_table(rows: list[Row], *, counted: bool = True) -> list[str]:
    """Every mutant: what it breaks and where it was caught, one row per bug and contract.

    A mutant that reintroduces a found bug is listed here too, and marked: the found bug's row says
    what it proves about that bug. Bugs any test did not catch come first, the tests that missed them first
    among their rows, and keep the block open.
    """
    missed: list[tuple[str, ...]] = []
    caught: list[tuple[str, ...]] = []
    bugs = uncaught = 0
    contracts = _by_contract(rows)
    for contract, members in contracts.items():
        reintroducing = {bug.get("mutant") for bug in members[0].bugs_found if bug.get("mutant")}
        for catch in members[0].catches:
            bugs += 1
            breaks = _text(catch.description).rstrip(".") if catch.description else "—"
            if catch.mutant in reintroducing:
                breaks += "<br><sub>reintroduces a real bug this contract found</sub>"
            per_test = _per_test({row.test: _mutant_cells(_catch_of(row, catch.mutant) or catch) for row in members})
            target = caught if all(hit for _, (hit, _, _) in per_test) else missed
            uncaught += target is missed
            for test, (_, by, at) in sorted(per_test, key=lambda item: item[1][0]):
                named = _code(catch.mutant) + (f"<br><sub>{_code(test)}</sub>" if test else "")
                target.append((_code(contract) if len(contracts) > 1 else "", named, breaks, by, at))
    if not bugs:
        return []
    verdict = f"{uncaught} not caught" if uncaught else "all caught" if bugs > 1 else "caught"
    head, body = _filled(("Contract", _term("Mutant"), f"{SPREAD}What it breaks", "Caught by", "At"), missed + caught)
    table = [*head, *_capped(body, MAX_FAILURES), ""]
    fake = "planted fake bug" if bugs == 1 else "planted fake bugs"
    title = (
        f"🧪 {_plural(bugs, 'mutant')} ({fake}), {verdict}"
        if counted
        else "🧪 Mutants: what each planted fake bug breaks, and which history caught it"
    )
    return _collapsible(title, table, expanded=bool(missed))


# A field one observation has and the other lacks; Quint records keep their fields, but receipts are data.
_ABSENT = object()


def _record(value: object) -> bool:
    """A Quint record as ``compare.plain`` writes it: not a variant, nor a tuple, set, map or unserializable."""
    return isinstance(value, dict) and set(value) != {"tag", "value"} and not any(key.startswith("#") for key in value)


def _changes(before: object, after: object, path: str = "") -> list[tuple[str, object, object]]:
    """The fields that differ between two observations, as ``(path, before, after)``, records opened field by field.

    Anything that is not a record (a list, variant, set, map or scalar) changes as a whole.
    """
    # dry-lint: distinct-from src/pytest_quint_connect/compare.py::differences
    # differences() judges decoded ITF against runtime data by Quint type rules; this lists, for readers, which
    # fields of the model's own observation one step changed, from receipt JSON, where no runtime value exists.
    if before == after:
        return []
    if not (_record(before) and _record(after)):
        return [(path or "observation", before, after)]
    assert isinstance(before, dict) and isinstance(after, dict)
    found: list[tuple[str, object, object]] = []
    for key in [*after, *(key for key in before if key not in after)]:
        found += _changes(before.get(key, _ABSENT), after.get(key, _ABSENT), f"{path}.{key}" if path else str(key))
    return found


def _changed(before: object, after: object) -> str:
    """One table cell: each changed field as ``path: before → after``, or that nothing changed."""
    changes = _changes(before, after)
    if not changes:
        return "unchanged"

    def shown_value(value: object) -> str:
        return "absent" if value is _ABSENT else quint_text(value)

    shown = [_code(f"{path}: {shown_value(old)} → {shown_value(new)}", 160) for path, old, new in changes[:MAX_CHANGES]]
    if len(changes) > MAX_CHANGES:
        shown.append(f"and {_plural(len(changes) - MAX_CHANGES, 'more field')}")
    return "<br>".join(shown)


def _steps(illustrated: dict[str, Any]) -> list[str]:
    """One witness as a table: the observation it starts from, then what each action changes in it.

    Showing whole observations would bury the change: a wide observation is cut at the same unchanged
    prefix in every row.
    """
    steps = list(illustrated.get("steps", []))
    lines = [
        f"**Witness {_code(illustrated.get('witness'))}, step by step**: the observation the model starts from, "
        "then what it expects each action to change.",
        "",
        "| State | Action | Model expects |",
        "| --: | :-- | :-- |",
    ]
    previous: object = None
    for index, step in enumerate(steps[:MAX_STEPS]):
        call = _call(step.get("action"), step.get("arguments"), step.get("event_fields"))
        observed = step.get("observed")
        expects = _code(quint_text(observed), 600) if index == 0 else _changed(previous, observed)
        lines.append(f"| {_code(step.get('state'))} | {call} | {expects} |")
        previous = observed
    lines.append("")
    if len(steps) > MAX_STEPS:
        lines += [f"…and {_plural(len(steps) - MAX_STEPS, 'more state')} in the receipt.", ""]
    return lines


def _views(claims: Claims) -> tuple[list[str], bool]:
    """The manifest's views, and whether they were shown: a problem costs the reader the picture and nothing else."""
    if claims.views is None:
        return [], False
    if "error" in claims.views:
        return [f"The model's `views` could not be read: {_code(claims.views['error'])}", ""], False
    try:
        return describe(claims.views, list(claims.actions), details=bool(claims.questions)), True
    except Exception as error:
        return [f"The model's `views` could not be drawn: {_code(f'{type(error).__name__}: {error}')}", ""], False


def _cell(value: object) -> str:
    """A single question cell. Currency symbols must survive GitHub's inline math parser."""
    return drawing.text(value).replace("$", "&#36;").replace("[", "&#91;").replace("*", "&#42;")


def _answer(item: dict[str, Any], key: str = "actual") -> str:
    value = item.get(key)
    if not is_answer(item.get("unit", ""), value):
        return _cell(item.get("error") or "no answer")
    return _cell(display_answer(item["unit"], value))


def _question_table(header: tuple[str, ...], rows: list[tuple[str, ...]]) -> list[str]:
    """A column that no row fills says nothing, so it is left out."""
    used = [i for i in range(len(header)) if any(row[i] for row in rows)]
    lines = [[row[i] for i in used] for row in (header, *rows)]
    lines.insert(1, [":--:" if header[i] == "Model" else ":--" for i in used])
    return [*(f"| {' | '.join(line)} |" for line in lines), ""]


@dataclass(frozen=True)
class Decisions:
    """A model's answers: ``findings`` changed or failed, ``first`` is what to judge first, ``rest`` is folded."""

    findings: list[tuple[str, ...]]
    counts: str
    first: list[str]
    rest: list[str]
    author: list[str]

    @property
    def changes(self) -> list[str]:
        if not self.findings:
            return []
        return ["### Answers to review", "", *_question_table(("Question", "Change", "Context"), self.findings)]


def _decisions(questions: dict[str, Any], before: dict[str, Any]) -> Decisions:
    """Compare with the base separately from acceptance. A reviewer still needs to see an accepted change."""
    findings: list[tuple[str, ...]] = []
    rows: dict[str, list[tuple[str, ...]]] = {"rule": [], "simplification": [], "gap": [], "author": []}
    for name, item in questions.items():
        old = before.get(name, {})
        actual = _answer(item)
        question = _cell(item["question"])
        story = _cell(drawing.words(str(item.get("story", "")).removesuffix("Test")))
        context = "<br>".join(filter(None, [_cell(item.get("context", "")), f"<sub>{story}</sub>" if story else ""]))
        changed = "actual" in old and (old["actual"], old.get("unit")) != (item.get("actual"), item.get("unit"))
        failed = "actual" not in item or ("accepted" in item and item["actual"] != item["accepted"])
        if failed or changed:
            comparisons = [f"was {_answer(old)}"] if changed else []
            if failed and "accepted" in item and (not changed or _answer(old) != _answer(item, "accepted")):
                comparisons.append(f"accepted {_answer(item, 'accepted')}")
            if item.get("error") == "setup refused" and not comparisons:
                result = "The model can't reach this case"
            else:
                now = f"now {actual}" if "actual" in item else f"no answer: {actual}"
                result = ", ".join([*comparisons, now]) if comparisons else actual
            findings.append((question, f"**{result}**", context))
        else:
            rows[item.get("kind", "rule")].append((_cell(item.get("state", "")), question, f"**{actual}**", context))
    for key in before:
        if key in questions:
            continue
        findings.append((_cell(before[key]["question"]), "**Missing from this receipt**", _code(key)))
    header = ("When", "Question", "Model", "Context")
    lines = [
        "These are the model’s answers. Compare them with the rules you want."
        + (
            " Even an answer accepted by the author can be wrong."
            if any("accepted" in item for item in questions.values())
            else ""
        ),
        "",
    ]
    if rows["rule"]:
        lines += _question_table(header, rows["rule"][:FIRST_RULES])
    rest: list[str] = []
    for title, group in [
        ("More of our rules", rows["rule"][FIRST_RULES:]),
        ("Simplifications", rows["simplification"]),
        ("Gaps", rows["gap"]),
    ]:
        if group:
            rest += _collapsible(f"{title} ({len(group)})", _question_table(header, group))
    author = rows["author"]
    last = _collapsible(f"For the model's author ({len(author)})", _question_table(header, author)) if author else []
    counts = ", ".join(_plural(len(rows[kind]), kind) for kind in ("rule", "simplification", "gap") if rows[kind])
    return Decisions(findings, counts, lines if counts else [], rest, last)


def _pictures(views: dict[str, Any], *, mapped: bool = True) -> list[str]:
    """The model drawn: each lifecycle, and every story on one map."""
    drawn = drawing.lifecycles(views)
    if not drawn:
        return []
    names = [drawing.lifecycle_name(each) for each in views["lifecycles"]]
    if mapped and (rails := railway(views)):
        count = _plural(len(views["scenarios"]), "story", "stories")
        drawn += [f"#### {count} on one map", "", *rails]
        names.append(f"a map of {count}")
    return _collapsible(f"<b>The model in pictures</b>: {', '.join(names)}", drawn)


@dataclass(frozen=True)
class Model:
    """One contract's model as a reviewer judges it, each part folded under what it holds."""

    decisions: Decisions
    lifecycles: list[str]
    pictures: list[str]
    stories: list[str]

    @classmethod
    def of(cls, claims: Claims, before: Claims | None) -> "Model":
        decisions = _decisions(claims.questions, before.questions if before else {})
        views = claims.views
        lifecycles: list[str] = []
        pictures: list[str] = []
        stories: list[str] = []
        if views and "error" not in views:
            try:
                lifecycles, pictures = _pictures(views, mapped=False), _pictures(views)
                if claims.questions and views.get("scenarios"):
                    count = _plural(len(views["scenarios"]), "story", "stories")
                    stories = _collapsible(
                        f"All {count} the author wrote, grouped by how they end", drawing.stories(views)
                    )
            except Exception as error:
                stories = [f"Could not draw the model. {_code(error)}", ""]
        return cls(decisions, lifecycles, pictures, stories)


def _decisions_fold(decisions: Decisions) -> list[str]:
    if not decisions.counts:
        return []
    return _collapsible(f"<b>Decisions to check</b>: {decisions.counts}", [*decisions.first, *decisions.rest])


def _models(rows: list[Row]) -> list[str]:
    """The README block's models, one after the other."""
    pages: list[str] = []
    grouped = _by_contract(rows)
    for name, members in grouped.items():
        if (claims := members[0].claims) is None:
            continue
        model = Model.of(claims, None)
        decided = model.decisions
        page = [*decided.changes, *model.pictures, *_decisions_fold(decided), *model.stories, *decided.author]
        if page:
            pages += [*([f"### {_code(name)}", ""] if len(grouped) > 1 else []), *page]
    return pages


@dataclass(frozen=True)
class Part:
    """One version of one part of a contract's section. ``rank`` says how soon it is given up when the comment
    is too long, last rank first; a later version of the same ``slot`` replaces an earlier, shorter one."""

    rank: int
    slot: str
    lines: list[str]
    name: str


# The order a contract's section shows its parts in, whatever order they are given room in.
SLOTS = ("questions", "pictures", "stories", "author", "tests", "claims")


class Section:
    """One contract in the comment's list: its line, then everything about it and nothing about another."""

    def __init__(self, name: str, rows: list[Row], before: Claims | None, *, alone: bool) -> None:
        self.rows = rows
        claims = rows[0].claims
        self.model = Model.of(claims, before) if claims else None
        decided = self.model.decisions if self.model else None
        self.open = len(decided.findings) if decided else 0
        self.severity = min(SEVERITY.index(row.status) for row in rows)
        totals = Totals.of(rows)
        facts = [f"<b>{_text(name, 120)}</b>"]
        if not alone:  # The header has just said so of the only contract.
            facts += [
                f"{totals.passed}/{totals.cases} cases",
                totals.mutants_caught() if totals.mutants else "no mutants",
            ]
        if decided and decided.counts:
            facts.append(decided.counts if alone else decided.counts.split(",")[0])
        if self.open:
            facts.append(f"<b>{_plural(self.open, 'answer')} to review</b>")
        about = f"<br><sub>&emsp;&emsp;{_text(claims.description, 200)}</sub>" if claims and claims.description else ""
        self.summary = f"{ICON[SEVERITY[self.severity]]} {' · '.join(facts)}{about}"
        self.changes = decided.changes if decided else []
        self.parts = [part for part in self._parts() if part.lines]
        self.shown: dict[str, Part] = {}

    def _parts(self) -> list[Part]:
        rows, parts = self.rows, []
        if self.model:
            decided = self.model.decisions
            # Beside an answer to review the others step back; otherwise they are what opening a contract is for.
            whole = _decisions_fold(decided) if self.open else [*decided.first, *decided.rest]
            first = [] if self.open else decided.first
            parts += [
                Part(1, "questions", first, "the questions"),
                Part(2, "pictures", self.model.lifecycles, "the pictures"),
                Part(3, "questions", whole, "the other questions"),
                Part(4, "pictures", self.model.pictures, "the map of all stories"),
                Part(7, "author", decided.author, "the author's checks"),
                Part(8, "stories", self.model.stories, "the stories step by step"),
            ]
        tests = _overview(Evidence(rows, 1, []), green=True, legend=False, expanded=False, counted=False)
        parts += [
            Part(5, "tests", tests, "the tests and mutants"),
            Part(6, "claims", _says(rows, expanded=False), "what the model says"),
        ]
        return parts

    def render(self, rest: str) -> list[str]:
        """``rest`` is where a reader finds what did not fit."""
        lines = [*self.changes]
        for slot in SLOTS:
            if slot in self.shown:
                lines += self.shown[slot].lines
        left = [part.name for part in self.parts if part.rank > self._rank(part.slot)]
        if left:
            lines += [f"<sub>Left out to fit: {', '.join(left)}; {rest}.</sub>", ""]
        # GitHub does not indent what a summary opens. A quote would, but it greys the text out.
        return _collapsible(self.summary, ["<dl><dd>", "", *lines, "</dd></dl>", ""], expanded=bool(self.open))

    def _rank(self, slot: str) -> int:
        return self.shown[slot].rank if slot in self.shown else 0


def _sections(rows: list[Row], base: Evidence | None) -> list[Section]:
    """Every contract, those that need a person first: failing, then with answers to review, then by name."""
    previous = _by_contract(base.rows) if base else {}
    contracts = _by_contract(rows)
    sections = [
        Section(name, members, previous[name][0].claims if name in previous else None, alone=len(contracts) == 1)
        for name, members in contracts.items()
    ]
    return sorted(sections, key=lambda section: (section.severity, not section.open))


def _length(lines: list[str]) -> int:
    return sum(len(line) + 1 for line in lines)


def _list(sections: list[Section], room: int, rest: str) -> list[str]:
    """The contracts within ``room`` characters. Each part is offered to every contract before the next part
    is offered to any, so ten models all show their questions before one shows its stories."""
    room -= sum(_length(section.render(rest)) for section in sections)
    offers = sorted(((part.rank, at) for at, section in enumerate(sections) for part in section.parts))
    for rank, at in offers:
        section = sections[at]
        part = next(part for part in section.parts if part.rank == rank)
        before = section.shown.get(part.slot)
        needed = _length(part.lines) - (_length(before.lines) if before else 0)
        if needed <= room:
            section.shown[part.slot] = part
            room -= needed
    return [line for section in sections for line in section.render(rest)]


def _says(rows: list[Row], *, expanded: bool = True) -> list[str]:
    """What each contract claims: its actions, invariant, witnesses, bounds and one witness's steps.

    A passing run proves the code agrees with the model; this is what a reviewer reads to judge the model.
    The README shows it open. The pull-request comment folds it below decisions and counts.
    """
    lines: list[str] = []
    for contract, members in _by_contract(rows).items():
        claims = members[0].claims
        if claims is None:
            continue
        bounds = " · ".join(f"{key} {_code(value)}" for key, value in claims.bounds.items())
        witnesses = ", ".join(_code(name) for name in claims.witnesses) or "none"
        views, shown = _views(claims)
        if not claims.questions:
            views += [f"[Add questions]({DOCS}/manifest.md#questions) to show the model’s answers here.", ""]
        meaning = claims.invariant_meaning
        invariant = f"**Invariant** {_code(claims.invariant)}" + (
            f": {_text(meaning)}<br>Checked while sampling histories."
            if meaning
            else ", checked while sampling histories."
        )
        lines += _collapsible(
            f"What <code>{_text(contract, 120)}</code> says",
            [
                *views,
                "**Actions**, and the code each one drives:",
                "",
                *(f"- {_code(action)}: {_text(boundary)}" for action, boundary in claims.actions.items()),
                "",
                invariant,
                "",
                f"**Witnesses**, scenarios {'replayed exactly as written' if all(r.status == 'passed' for r in members) else 'declared by the author'}: {witnesses}.",
                "",
                f"**Bounds**: {bounds}.",
                "",
                *(_steps(claims.illustrated) if claims.illustrated and not shown else []),
            ],
            expanded=expanded,
        )
    return lines


def _overview(
    evidence: Evidence,
    *,
    green: bool,
    legend: bool = True,
    expanded: bool | None = None,
    counted: bool = True,
) -> list[str]:
    """The contract table, what each status means, then the bugs found and the mutants; the sticky and
    the README block share it.

    The table's summary carries the numbers, unless ``counted`` is false because a header above already
    gives them. When everything is green the table starts collapsed; when anything is red or incomplete it
    stays open, failing rows first.
    """
    if not evidence.rows:
        return []
    totals = Totals.of(evidence.rows)
    numbers = [
        _plural(totals.contracts, "contract"),
        f"{totals.passed}/{totals.cases} cases",
        *([totals.mutants_caught()] if totals.mutants else []),
        _plural(totals.histories, "history", "histories"),
    ]
    each = "Each contract test: its status, cases, histories and coverage"
    summary = f"{ICON[evidence.status or 'passed']} {' · '.join(numbers) if counted else each}"
    lines = _collapsible(summary, [*_table(evidence.rows), ""], expanded=not green if expanded is None else expanded)
    # The sticky explains statuses in its alert and glossary; the README block, which has neither, here.
    present = [state for state in SEVERITY if state != "passed" and any(row.status == state for row in evidence.rows)]
    if present and legend:
        lines.append("<br>".join(f"<sub>{ICON[state]} {state}: {MEANING[state]}.</sub>" for state in present))
        lines.append("")
    return [*lines, *_bugs_table(evidence.rows, counted=counted), *_mutants_table(evidence.rows, counted=counted)]


# GitHub sizes a comment's tables to their content. A wide spacer floated into each cell, which GitHub caps
# at the comment's width, stretches the table across the comment on any screen for one pixel of height.
# It floats right: GitHub pads a floated image on the side away from its float, and padding past the right
# edge would give the table a scrollbar. (The same trick as dry-lint's sticky.)
SPREAD = '<img width="2000" height="1" align="right" alt="">'


# Quinty the starfish stamps approval when every contract passed and traces the failing path when one
# failed; otherwise (filtered, replayed, interrupted, nothing ran) Quinty inspects the contract.
BANNERS = {
    "passed": ("-passed", "every history matched the model"),
    "failed": ("-failed", "the code left the model's path"),
}


def _banner(assets: str, status: str | None) -> list[str]:
    """The full-width banner, light or dark with the reader's theme, served from the action's own revision."""
    variant, words = BANNERS.get(status or "", ("", "contract report"))
    return [
        "<picture>",
        f'  <source media="(prefers-color-scheme: dark)" srcset="{assets}/sticky-banner{variant}-dark.svg">',
        f'  <img alt="pytest-quint-connect: {words}" src="{assets}/sticky-banner{variant}-light.svg" width="100%">',
        "</picture>",
        "",
    ]


# The header's numbers, in this order. Every count the comment gives is one of these, said once, with what it
# counts, so "case", "mutant" and "real bug" each keep one meaning (the glossary's). Real bugs are the ones a
# manifest records; without any the number is left out, because a 0 beside fixed failures reads as "found nothing".
SCOREBOARD = ("contracts", "cases passed", "mutants caught", "real bugs found", "failures fixed")
GLYPH_WIDTH, GLYPH_HEIGHT = 14, 28


@dataclass(frozen=True)
class Score:
    """One header number: its text, its color (good, bad, warning or neutral), and what it counts."""

    text: str
    color: str
    label: str
    meaning: str


def _scores(evidence: Evidence, ledger: "Ledger | None" = None, pull: str = "") -> list[Score]:
    """The header's numbers, colored by pytest-obligation's rule: red only for a failure, amber for what did
    not run, green for what passed or was caught, plain for what is only counted."""
    rows = evidence.rows
    totals = Totals.of(rows)
    by_contract = {row.contract: row for row in rows}.values()
    witnesses, samples = sum(row.witnesses for row in by_contract), sum(row.samples for row in by_contract)
    failing = any(row.failures or row.generation_failure or row.covered is False for row in rows)
    cases_color = "good" if totals.passed == totals.cases else "bad" if failing else "warning"
    found = _found_bugs(rows)
    here = sum(1 for _, bug in found if _fixed_here(bug, pull))
    fixes = list(dict.fromkeys(_ref(bug.get("fixed_in")) for _, bug in found if not _fixed_here(bug, pull)))
    if here == len(found):
        bugs = "found by a contract and fixed in this pull request; a mutant now puts each back"
    else:
        where = f"{here} in this pull request, " if here else ""
        bugs = f"found by a contract and fixed: {where}{', '.join(fixes)}; a mutant now puts each back"
    if ledger is not None:
        caught, fixed, not_run = len(ledger.caught), ledger.fixed, ledger.not_run
        still = ledger.open - not_run
        across = f"across this pull request's {_plural(len(ledger.pushes), 'push', 'pushes')}"
        # A history that failed in this pull request is the proof that they can.
        can_fail = any(entry.get("kind") == "mismatch" for entry in ledger.caught.values())
    else:
        caught = still = sum(is_failure(f.finding) for row in rows for f in row.failures)
        fixed, not_run, across = 0, 0, "in this run"
        can_fail = any(finding_kind(f.finding) == "mismatch" for row in rows for f in row.failures)
    unplanted = "histories failed in this pull request, so they can fail" if can_fail else "nothing shows they can fail"
    outcome = f"{fixed} fixed, {still} still failing" + (f", {not_run} not run in the last push" if not_run else "")
    return [
        Score(str(totals.contracts), "neutral", "contracts", "Quint models checked against the code"),
        Score(
            f"{totals.passed}/{totals.cases}",
            cases_color,
            "cases passed",
            f"{_plural(totals.histories, 'history', 'histories')} ({witnesses} witnesses, {samples} samples) "
            + ("replayed, plus mutant and coverage checks" if evidence.complete else "declared in the manifest"),
        ),
        Score(
            f"{totals.detected}/{totals.mutants}",
            "good" if totals.detected == totals.mutants else "bad",
            "mutants caught",
            "planted fake bugs; each must make some history disagree with the model",
        )
        if totals.mutants
        else Score("0", "warning", "mutants caught", f"no planted fake bugs; {unplanted}"),
        *([Score(str(len(found)), "good", "real bugs found", bugs)] if found else []),
        Score(
            # Without a pull request's earlier pushes there is nothing this run could have fixed.
            f"{fixed}/{caught}" if caught and ledger else str(caught),
            "bad" if still else "warning" if not_run else "good" if caught else "neutral",
            "failures fixed" if caught and ledger else "failures",
            f"histories where the code left the model or raised, and mutants no history caught, {across}: {outcome}"
            if caught
            else f"no history left the model or raised, {across}",
        ),
    ]


def _glyph(base: str, name: str, alt: str = "") -> str:
    return (
        f'<picture><source media="(prefers-color-scheme: dark)" srcset="{base}{name}-dark.svg">'
        f'<img src="{base}{name}-light.svg" width="{GLYPH_WIDTH}" height="{GLYPH_HEIGHT}" '
        f'alt="{escape(alt, quote=True)}"></picture>'
    )


def _number(score: Score, base: str) -> str:
    """Large colored digits from the action's fixed glyphs; bold text without them. Only the first glyph
    carries the count as alt text, so a screen reader reads ``13/13 cases passed`` once, not digit by digit."""
    if not base:
        return f"**{score.text}**"
    slugs = ["slash" if char == "/" else char for char in score.text]
    alts = [f"{score.text} {score.label}"] + [""] * (len(slugs) - 1)
    return "".join(_glyph(base, f"{score.color}-{slug}", alt) for slug, alt in zip(slugs, alts, strict=True))


def _scoreboard(evidence: Evidence, base: str = "", ledger: "Ledger | None" = None, pull: str = "") -> list[str]:
    """The comment's header: each key number over its name and what it counts, spanning the comment."""
    scores = _scores(evidence, ledger, pull)
    return [
        "| " + " | ".join(_number(score, base) for score in scores) + " |",
        "| " + " | ".join(":-:" for _ in scores) + " |",
        "| " + " | ".join(f"{SPREAD}**{score.label}**<br><sub>{score.meaning}</sub>" for score in scores) + " |",
        "",
    ]


MAX_FIXED = 10
FIXED = {
    "mismatch": "the code left the model",
    "exception": "it raised an exception",
    "survived": "a mutant no history caught",
}


def _fixed(ledger: "Ledger") -> list[str]:
    """Which histories this pull request fixed, by name: a count alone does not say what got better."""
    fixed = [(key, entry) for key, entry in ledger.caught.items() if entry["state"] == "fixed"]
    if not fixed:
        return []
    # One line for what went wrong the same way at the same time; the histories it names say which.
    alike: dict[tuple[str, str, str, str], list[str]] = {}
    for key, entry in sorted(fixed, key=lambda item: (item[1]["found"], item[0])):
        contract, test, case = (key.split(" · ", 2) + ["", ""])[:3]
        what = FIXED.get(str(entry.get("kind")), FIXED["mismatch"])
        when = f"caught in push {entry['found']}" + (f", fixed in push {entry['fixed']}" if entry.get("fixed") else "")
        alike.setdefault((contract, test, what, when), []).append(case)
    lines = []
    for (contract, test, what, when), cases in list(alike.items())[:MAX_FIXED]:
        # Named witnesses mean something to a reader; samples are only numbers.
        cases.sort(key=lambda case: (case.startswith("sample-"), case))
        more = f" and {len(cases) - MAX_FIXED} more" if len(cases) > MAX_FIXED else ""
        names = ", ".join(_code(case) for case in cases[:MAX_FIXED])
        lines.append(f"- ✅ {_code(contract)} in {_code(test)}: {what} ({len(cases)}); {when}: {names}{more}.")
    if len(alike) > MAX_FIXED:
        lines.append(f"- …and {len(alike) - MAX_FIXED} more groups.")
    return ["**Fixed in this PR**:", "", *lines, ""]


def render_comment(
    evidence: Evidence,
    *,
    repository: Path,
    title: str = "",
    head: str = "",
    run_url: str = "",
    readme_note: str = "",
    assets: str = "",
    ledger: "Ledger | None" = None,
    pull: str = "",
    base: Evidence | None = None,
    budget: int = COMMENT_BUDGET,
) -> str:
    """The pull-request sticky: what ran, what failed, and the command that reproduces each failure.

    ``assets`` is the URL of the action's own ``docs/assets`` when its banner exists; ``ledger`` is this
    pull request's history, rendered as the headline tally and carried forward as hidden JSON; ``pull`` is
    its number, so a bug this pull request fixes is credited to it. Within ``budget`` characters every contract
    is listed, and what does not fit is named with where to find it.
    """
    status = evidence.status
    reviewing = any(row.claims and row.claims.questions for row in evidence.rows)
    lines = _banner(assets, status) if assets else []
    lines.append(f"### {ICON.get(status or '', '➖')} Quint contracts: {_verdict(evidence)}")
    if title:
        lines.append(f"<sub>{_code(title, 120)}</sub>")
    lines.append("")
    # A changed answer has its own comparison. Only replay failures belong in the symptom table.
    failures = [row for row in evidence.rows if row.replay_failures]
    if reviewing and failures:
        lines += [f"**{_tally(failures)}**", ""]
    elif not reviewing or status != "failed":
        lines += _alert(evidence, repository)
    # The key numbers, once, each with what it counts; everything below names items, not new counts.
    if evidence.rows:
        lines += _scoreboard(evidence, f"{assets}/score/" if assets else "", ledger, pull)
    generation = [row for row in evidence.rows if row.generation_failure]
    if failures or generation:
        lines += ["#### What failed", ""]
        for row in {row.contract: row for row in generation}.values():
            reason = _code(row.generation_failure, 400)
            lines += [f"**{_code(row.contract)}**: Quint could not generate histories: {reason}", ""]
        if failures:
            lines += (
                _symptoms(failures, repository)
                if reviewing
                else _failures(failures, repository, alerted=_alerted(failures))
            )
    # A failed run's alert names its failures, an incomplete one's its reasons: list only what neither says.
    reasons = _new_reasons(evidence) if evidence.status == "failed" else []
    if reasons:
        lines += ["#### Not complete", ""]
        lines += [f"- {_code(line, 300)}" for line in reasons[:MAX_FAILURES]]
        lines.append("")
    above = len(lines)
    if base is not None and not base.rows:
        lines += [
            "**No base receipt was found.** Only the author’s accepted answers are available for comparison.",
            "",
        ]
    lines += _credit(evidence.rows, pull)
    # The header counts this pull request's failures; here, the histories it fixed, by name.
    if ledger is not None:
        lines += _fixed(ledger)
    weak = [(row, mutant) for row in evidence.rows for mutant in row.witness_only]
    if weak:
        lines += [f"<sub>⚠️ {_code(row.test)}: mutant {_code(mutant)} {WITNESS_ONLY}.</sub>" for row, mutant in weak]
        lines.append("")
    if readme_note:
        lines += [readme_note, ""]
    lines += _glossary()
    footer = [_plural(evidence.receipts, "receipt")]
    if head:
        footer.append(f"head {_code(head[:12])}")
    if run_url:
        footer.append(f"[run]({run_url})")
    footer.append(f"[what a passing run proves]({LIMITS})")
    lines.append(f'<sub>{" · ".join(footer)} · <a href="{HOME}">pytest-quint-connect</a></sub>')
    hidden = f"\n{ledger.comment()}\n" if ledger is not None else ""
    # Opening a contract is the way into everything about it: its questions, pictures, tests and claims.
    rest = f"[everything is in the run's summary]({run_url})" if run_url else "everything is in the run's summary"
    contracts = _list(_sections(evidence.rows, base), budget - len(hidden) - _length(lines), rest)
    body = "\n".join([*lines[:above], *contracts, *lines[above:]]) + "\n"
    if len(body) + len(hidden) > budget:
        body = body[: budget - 300 - len(hidden)]
        # Close any block the cut fell inside, so the note below it is not hidden in a collapsed section.
        for tag in ("dd", "dl", "details"):
            body += "\n\n" * (tag == "dd") + f"</{tag}>\n" * (body.count(f"<{tag}") - body.count(f"</{tag}>"))
        body += "\n…truncated; the full report is in the run's artifact.\n"
    return body + hidden


def _badge(label: str, message: str, color: str) -> str:
    def part(text: str) -> str:
        return urllib.parse.quote(text.replace("-", "--").replace("_", "__").replace(" ", "_"), safe="")

    return f"https://img.shields.io/badge/{part(label)}-{part(message)}-{color}"


COUNTER = "https://pytest-quint-connect-counter.gigaverse-oss.workers.dev"
_SIGN = re.compile(r"/v1/sign\.svg\?key=([0-9a-f]{64})&amp;name=([^\"&]*)")


@dataclass(frozen=True)
class Sign:
    """A repository's sign on the global counter: its key (the SHA-256 of its numeric id) and the name it shows."""

    key: str
    name: str

    @classmethod
    def of(cls, repository_id: str, name: str) -> "Sign":
        return cls(hashlib.sha256(f"github-repository:{repository_id}".encode()).hexdigest(), name)

    @classmethod
    def found(cls, document: str) -> "Sign | None":
        """The sign an existing block already shows, so a local refresh keeps it without the repository id."""
        match = _SIGN.search(document)
        return cls(match.group(1), urllib.parse.unquote(match.group(2))) if match else None

    def picture(self) -> str:
        query = f"key={self.key}&amp;name={urllib.parse.quote(self.name, safe='')}"
        alt = f"What pytest-quint-connect's contracts caught in {self.name}'s pull requests"
        return (
            f'<a href="{HOME}#impact"><picture>'
            f'<source media="(prefers-color-scheme: dark)" srcset="{COUNTER}/v1/sign.svg?{query}&amp;theme=dark">'
            f'<img alt="{escape(alt, quote=True)}" src="{COUNTER}/v1/sign.svg?{query}" width="100%">'
            "</picture></a>"
        )


_EVIDENCE = re.compile(r"<!-- pytest-quint-connect:evidence ([0-9a-f]{16}) renderer (\S+) -->")


def renderer_version() -> str:
    try:
        return metadata.version("pytest-quint-connect")
    except metadata.PackageNotFoundError:  # a source tree without installation
        return "unknown"


def _caught(catch: Catch) -> dict[str, Any]:
    """What the block shows of a mutant: never the trace paths a receipt records, which differ by machine."""
    mutation = catch.mutation or {}
    shown = {key: mutation.get(key) for key in ("detected_by", "state", "action", "arguments", "histories", "diverged")}
    # Fields later receipts added count only when present, so a receipt without them keeps its fingerprint.
    shown |= {
        key: mutation[key]
        for key in ("event_fields", "caught_by_sample", "samples_diverged", "samples")
        if key in mutation
    }
    return {
        "mutant": catch.mutant,
        "description": catch.description,
        "outcome": catch.outcome,
        "survived": catch.survived,
        **shown,
    }


def evidence_fingerprint(evidence: Evidence) -> str:
    """The facts the README block shows, hashed: the same evidence always gives the same fingerprint, whatever
    version of the renderer lays it out. The block stores it, so a check compares evidence, not formatting:
    a release that changes how blocks look never makes an adopter's committed block stale."""
    rows = []
    for row in sorted(evidence.rows, key=lambda row: (row.contract, row.test)):
        claims = row.claims
        rows.append(
            {
                "contract": row.contract,
                "test": row.test,
                "status": row.status,
                "histories": [row.witnesses, row.samples, row.seed],
                "cases": [row.passed, row.cases],
                "mutants": [row.mutants_detected, row.mutants, [_caught(catch) for catch in row.catches]],
                "covered": row.covered,
                "quint": row.quint,
                "bugs_found": row.bugs_found,
                # Hashed as receipts before per-mutant warnings had it: whether only witnesses caught every mutant.
                "witnesses_only": bool(row.witness_only) and len(row.witness_only) == row.mutants_detected,
                # `views` is left out: it is drawn from the same histories, and a block committed before it existed
                # must not become stale because the plugin was upgraded.
                "claims": None
                if claims is None
                else [
                    claims.actions,
                    claims.invariant,
                    claims.witnesses,
                    claims.bounds,
                    claims.illustrated,
                    # Only when given, so a block committed before the field existed keeps its fingerprint.
                    *([claims.invariant_meaning] if claims.invariant_meaning else []),
                    *([list(claims.questions.items())] if claims.questions else []),
                ],
            }
        )
    # Incomplete evidence is never checked against a block, so only a complete run needs a stable fingerprint.
    canonical = json.dumps(rows, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def render_readme(evidence: Evidence, sign: Sign | None = None) -> str:
    """The README block: the same table, with nothing that differs between two runs of the same evidence.

    With ``sign``, the block opens with the repository's live sign from the global counter: what its
    contracts caught in pull requests. The sign's address never changes, so neither does the block.
    """
    contracts = sorted({row.contract for row in evidence.rows})
    totals = Totals.of(evidence.rows)
    status = evidence.status or "none"
    color = {"passed": "brightgreen", "failed": "red"}.get(status, "yellow")
    message = (
        f"{_plural(totals.contracts, 'contract')} {status} · {_plural(totals.histories, 'history', 'histories')}"
        f" · {totals.mutants_caught()}"
    )
    alt = f"Quint contracts: {message}"
    return "\n".join(
        [
            f"<!-- pytest-quint-connect:contracts {','.join(contracts)} -->",
            f"<!-- pytest-quint-connect:evidence {evidence_fingerprint(evidence)} renderer {renderer_version()} -->",
            *([sign.picture(), ""] if sign else []),
            f'<a href="{HOME}" title="{MUTANTS_TIP}"><img alt="{alt}" src="{_badge("Quint contracts", message, color)}"></a>',
            "",
            *_models(evidence.rows),
            *_overview(evidence, green=_green(evidence)),
            *_says(evidence.rows),
            f"<sub>Generated by [pytest-quint-connect]({HOME}) from contract receipts; "
            f"[what a passing run proves]({LIMITS}).</sub>",
        ]
    )


def embed(document: str, block: str) -> str:
    """``document`` with the text between its markers replaced by ``block``; text outside is untouched."""
    if document.count(START) != 1 or document.count(END) != 1 or document.index(START) > document.index(END):
        raise ReportError(f"the document must contain {START} once, followed by {END} once")
    before, _, rest = document.partition(START)
    _, _, after = rest.partition(END)
    return f"{before}{START}\n{block.strip()}\n{END}{after}"


def has_markers(document: str) -> bool:
    return START in document or END in document


@dataclass(frozen=True)
class ReadmeCheck:
    """``current``, ``stale`` (the diff says how), or ``unverifiable`` (this run lacks the evidence to say)."""

    state: str
    reason: str = ""
    diff: str = ""
    # Refreshing the block with this renderer would settle the reason (an older block, an older layout).
    refresh: bool = False


def check_readme(document: str, evidence: Evidence, *, name: str = "README.md") -> ReadmeCheck:
    """Whether the block still matches the evidence.

    The counter sign is not evidence, so it never makes a block stale: the check keeps whatever sign the block
    shows (a block filled locally has none, and the action adds one only when it writes the block). A block
    another renderer version wrote, its doc links pointing at that version's tag, is judged by the evidence
    fingerprint it records.
    """
    rendered = embed(document, render_readme(evidence, Sign.found(document))).replace("\r\n", "\n")
    current = document.replace("\r\n", "\n")
    # The renderer's version is provenance, not content: a release that renders the same text stays current.
    if _EVIDENCE.sub("", rendered) == _EVIDENCE.sub("", current):
        return ReadmeCheck("current")
    listed = _LISTED.search(current)
    previous = set(filter(None, listed.group(1).split(","))) if listed else set()
    missing = sorted(previous - {row.contract for row in evidence.rows})
    if not evidence.complete or missing:
        why = (
            f"contracts {', '.join(missing)} did not run"
            if missing
            else "not every contract ran every case and passed in this run"
        )
        return ReadmeCheck("unverifiable", why)
    # The text differs. A block another renderer version wrote is judged by the evidence it records, not its
    # layout: a release that lays out the same evidence differently must not fail every adopter's check.
    recorded = _EVIDENCE.search(current.partition(START)[2].partition(END)[0])
    if recorded is None:
        return ReadmeCheck(
            "unverifiable",
            "the block was written before pytest-quint-connect recorded the evidence a block shows, so a newer "
            "layout cannot be told from changed evidence; refresh it once",
            refresh=True,
        )
    fingerprint, written_by = recorded.groups()
    if written_by != renderer_version() and fingerprint == evidence_fingerprint(evidence):
        return ReadmeCheck(
            "current",
            f"it shows this run's evidence in the layout of pytest-quint-connect {written_by}; "
            f"{renderer_version()} lays it out differently, so refresh it to update its look",
            refresh=True,
        )
    diff = "".join(
        difflib.unified_diff(
            current.splitlines(keepends=True), rendered.splitlines(keepends=True), name, f"{name} (from receipts)"
        )
    )
    return ReadmeCheck("stale", "the evidence changed since the block was generated", diff)
