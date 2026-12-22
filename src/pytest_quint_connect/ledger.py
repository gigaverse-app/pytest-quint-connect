"""What one pull request's contract runs found, accumulated across its pushes.

The sticky comment carries this ledger as hidden JSON, so each run extends the previous one instead of
forgetting it. It holds each history that failed, because the code reached a different state than the
model or something raised once it ran, and each mutant that survived every history; never a failure to set a history up.
An entry is *caught* on the first push that reports it and *fixed* once a later push runs that case and
it passes. A case that fails again after a fix is open again. An open case that the latest push did not
run is *not run*, which is neither fixed nor still failing.
"""

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .plugin import finding_kind, isolation_phase

if TYPE_CHECKING:
    from .report import Evidence

SCHEMA = 1
# The finding kinds that say the code and the model disagree. An exception may also be the driver's own.
DISAGREEMENTS = ("mismatch", "survived")
TAG = "pytest-quint-connect-ledger"
_HIDDEN = re.compile(r"<!-- pytest-quint-connect-ledger (\{.*?\}) -->", re.S)
# Bounds keep the hidden JSON well inside GitHub's comment limit, however long a pull request runs.
MAX_PUSHES = 50
MAX_CAUGHT = 200


@dataclass
class Ledger:
    pushes: list[dict[str, Any]] = field(default_factory=list)
    caught: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Every contract test a push reported, and whether the latest one did: how a moved test is recognized.
    tests: dict[str, bool] = field(default_factory=dict)

    @property
    def fixed(self) -> int:
        return sum(1 for entry in self.caught.values() if entry["state"] == "fixed")

    @property
    def open(self) -> int:
        return sum(1 for entry in self.caught.values() if entry["state"] == "open")

    @property
    def not_run(self) -> int:
        """Open cases the latest push did not run: a filter, a deleted test, or a history no longer generated."""
        return sum(1 for entry in self.caught.values() if entry["state"] == "open" and entry.get("not_run"))

    def to_json(self) -> dict[str, Any]:
        return {"schema": SCHEMA, "pushes": self.pushes, "caught": self.caught, "tests": self.tests}

    def comment(self) -> str:
        """The hidden comment. ``<`` and ``>`` are escaped so receipt text can never close it early."""
        text = json.dumps(self.to_json(), separators=(",", ":"), sort_keys=True)
        escaped = text.replace("<", "\\u003c").replace(">", "\\u003e")
        return f"<!-- {TAG} {escaped} -->"


def parse(text: str) -> Ledger:
    """The ledger in a previous comment or file; an empty, foreign or malformed one starts afresh."""
    match = _HIDDEN.search(text) or re.fullmatch(r"\s*(\{.*\})\s*", text, re.S)
    if not match:
        return Ledger()
    try:
        data = json.loads(match.group(1))
    except ValueError:
        return Ledger()
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        return Ledger()
    pushes = [push for push in data.get("pushes", []) if isinstance(push, dict) and isinstance(push.get("head"), str)]
    caught = {
        str(key): entry
        for key, entry in dict(data.get("caught", {})).items()
        if isinstance(entry, dict) and entry.get("state") in ("open", "fixed")
    }
    # Ledgers written before 1.7.1 carry no tests; a moved test's cases then read as not run.
    tests = data.get("tests")
    return Ledger(pushes, caught, {str(k): bool(v) for k, v in tests.items()} if isinstance(tests, dict) else {})


def is_failure(finding: dict[str, Any]) -> bool:
    """Whether a failure belongs in the ledger: a history that failed once it ran, or a mutant none caught."""
    kind = finding_kind(finding)
    return kind in DISAGREEMENTS or (kind == "exception" and isolation_phase(finding) is None)


def _moved(known: dict[str, bool], now: set[str]) -> dict[str, str]:
    """Contract tests whose file was renamed or moved: old name to new.

    The old name was in the latest push and is gone; the new one was never seen, and is the only such test of the
    same contract with the same function name. Anything less certain is left alone, so its cases read as not run.
    """

    def identity(name: str) -> tuple[str, str]:
        contract, _, test = name.partition(" · ")
        return contract, test.rpartition("::")[2]

    gone = [name for name, latest in known.items() if latest and name not in now]
    new = [name for name in now if name not in known]
    moved = {}
    for old in gone:
        targets = [name for name in new if identity(name) == identity(old)]
        if len(targets) == 1 and sum(identity(name) == identity(old) for name in gone) == 1:
            moved[old] = targets[0]
    return moved


def advance(previous: Ledger, evidence: "Evidence", *, head: str) -> Ledger:
    """``previous`` extended by this run's evidence for ``head``. A rerun of a head replaces its push."""
    pushes = [push for push in previous.pushes if push["head"] != head]
    number = next((push["push"] for push in previous.pushes if push["head"] == head), len(pushes) + 1)
    now = {f"{row.contract} · {row.test}" for row in evidence.rows}
    moved = _moved(previous.tests, now) if previous.tests else {}
    caught = {}
    for key, entry in previous.caught.items():
        test, _, case = key.rpartition(" · ")
        caught[f"{moved.get(test, test)} · {case}"] = dict(entry)
    ran: set[str] = set()
    for row in evidence.rows:
        ran.update(f"{row.contract} · {row.test} · {failure.case}" for failure in row.failures)
        ran.update(f"{row.contract} · {row.test} · {case}" for case in row.passed_cases)
        for failure in row.failures:
            if not is_failure(failure.finding):
                continue  # the history never got to run: nothing about the code or the model
            key = f"{row.contract} · {row.test} · {failure.case}"
            entry = caught.setdefault(key, {"found": number, "state": "open"})
            entry["state"], entry["kind"] = "open", finding_kind(failure.finding)
            entry.pop("fixed", None)
        for case in row.passed_cases:
            key = f"{row.contract} · {row.test} · {case}"
            if key in caught and caught[key]["state"] != "fixed":
                # The push that first ran it and passed; ledgers written before this field simply lack it.
                caught[key]["state"], caught[key]["fixed"] = "fixed", number
    for key, entry in caught.items():
        if not evidence.rows:
            continue  # nothing ran at all, so this push says nothing about any case
        entry.pop("not_run", None)
        if entry["state"] == "open" and key not in ran:
            entry["not_run"] = True
    if evidence.rows:
        tests = {name: name in now for name in {*previous.tests, *now} if name not in moved}
    else:
        tests = previous.tests
    pushes.append({"push": number, "head": head, "status": evidence.status or "none"})
    pushes.sort(key=lambda push: push["push"])
    kept = dict(sorted(caught.items(), key=lambda item: (item[1]["state"] != "open", -item[1]["found"]))[:MAX_CAUGHT])
    return Ledger(pushes[-MAX_PUSHES:], kept, dict(sorted(tests.items())))
