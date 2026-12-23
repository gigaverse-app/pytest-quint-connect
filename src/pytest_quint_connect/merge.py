"""Union the partial receipts of one run that a CI splitter spread over several jobs.

Each job of a split run replays some of a contract's cases, so its ``results.json`` is ``partial``. The union is
judged by the rules a pytest session applies to itself (``not_passed``, ``not_collected`` and ``session_status`` in
``plugin.py``). Receipts that do not describe the same code, model and histories are refused, never reconciled.
"""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .contract import declared_cases
from .plugin import not_collected, not_passed, not_run, session_status, worse_outcome
from .report import receipt_paths

__all__ = ["MergeError", "Merged", "merge_receipts"]

_FINAL = ("passed", "partial", "failed")
# What identifies a contract, its model and its histories: the bounds first, so a changed seed is named as one.
_CONTRACT_IDENTITY = (
    "bounds",
    "quint",
    "mutant_mode",
    "sha256",
    "trace_cache_key",
    "invariant",
    "invariant_meaning",
    "description",
    "actions",
    "convention",
    "witnesses",
    "mutants",
    "mutant_specs",
    "bugs_found",
    "limits",
)
# Facts about one job, or about the tests it collected: each has its own rule in _contract.
_CONTRACT_OWN = (
    "name",
    "manifest",
    "tests",
    "proof_fingerprint",
    "skipped_unchanged",
    "generation_failure",
    "commands",
    "trace_source",
    "traces",
    "illustrated",
    "illustrated_error",
    "views",
    "views_error",
)
_TEST_OWN = ("test", "complete", "skipped_unchanged", "not_passed", "outcomes", "steps", "mutations", "findings")
_SESSION_OWN = ("tool", "status", "root", "required", "incomplete_required", "contracts")


class MergeError(Exception):
    """The receipts do not describe one run, so no merged receipt can be written."""


@dataclass(frozen=True)
class Merged:
    receipt: dict[str, Any]
    found: int
    used: int
    short: bool


@dataclass(frozen=True)
class _Shard:
    """One usable receipt and where it was read from."""

    path: Path
    data: dict[str, Any]

    @property
    def shown(self) -> str:
        return self.path.as_posix()


@dataclass(frozen=True)
class _Part:
    """One shard's entry for a contract."""

    shard: _Shard
    entry: dict[str, Any]

    @property
    def ran(self) -> bool:
        return any(test["outcomes"] for test in self.entry["tests"])


def merge_receipts(patterns: list[str], output: Path, *, expect: int | None = None) -> Merged:
    """Write the union of the receipts ``patterns`` name to ``output``; refuse receipts of different runs."""
    sources = _sources(patterns, output)
    shards: list[_Shard] = []
    unusable: dict[str, str] = {}
    for path in sources:
        data, reason = _read(path)
        if data is None:
            unusable[path.as_posix()] = reason
        else:
            shards.append(_Shard(path, data))
    # An earlier merge must not stand in for this one if it is refused.
    output.unlink(missing_ok=True)
    short = expect is not None and len(shards) < expect
    incomplete = [f"{path}: {reason}" for path, reason in unusable.items()]
    if short:
        incomplete.append(f"expected {expect} receipts, found {len(shards)} usable: a job's receipt is missing")
    elif not shards:
        incomplete.append("no usable receipt was found")
    receipt = _merge(shards, incomplete)
    receipt["merged"] |= {
        "expected": expect,
        "receipts": [
            {"path": shard.shown, "status": shard.data["status"], "root": shard.data.get("root")} for shard in shards
        ],
        "unusable": unusable,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return Merged(receipt, len(sources), len(shards), short)


def _sources(patterns: list[str], output: Path) -> list[Path]:
    """The receipts to read. A path that names no file stays, to be reported; a glob that matches nothing cannot."""
    named = [Path(pattern) for pattern in patterns if not any(character in pattern for character in "*?[")]
    paths = sorted({*receipt_paths(patterns), *(path for path in named if not path.is_file())})
    kept = []
    for path in paths:
        if path.resolve() == output.resolve():
            if path in named or not _is_merged(path):
                raise MergeError(f"--output {output} is also one of the receipts to merge; write it somewhere else")
            continue  # this command's own earlier output, matched by a glob
        kept.append(path)
    return kept


def _is_merged(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and "merged" in data


def _read(path: Path) -> tuple[dict[str, Any] | None, str]:
    """A final receipt of a session that generated its histories, or why this file is not one."""
    if not path.is_file():
        return None, "missing"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return None, f"not a readable receipt ({type(error).__name__})"
    if not isinstance(data, dict) or data.get("tool") != "pytest-quint-connect":
        return None, "not a pytest-quint-connect results.json"
    if "merged" in data:
        # Its cases alone do not show that a job's receipt was missing from it.
        return None, "itself a merged receipt; merge the jobs' own receipts instead"
    if data.get("mode") == "replay-only":
        return None, "a replay of one saved trace, never part of a complete run"
    if data.get("status") == "running":
        return None, "still 'running': its session ended before writing a final receipt"
    if data.get("status") not in _FINAL or data.get("mode") != "generate-and-replay" or not _well_formed(data):
        return None, "malformed receipt"
    return data, ""


def _well_formed(data: dict[str, Any]) -> bool:
    """Whether every field this module reads has its type. The rest is carried, not read."""
    contracts = data.get("contracts")
    if not _all(contracts, dict) or not _all(data.get("required", []), str):
        return False
    for entry in contracts:
        if not (
            isinstance(entry.get("name"), str)
            and isinstance(entry.get("bounds"), dict)
            and isinstance(entry["bounds"].get("n_traces"), int)
            and _all(entry.get("witnesses"), str)
            and _all(entry.get("mutants"), str)
            and _all(entry.get("tests"), dict)
            and isinstance(entry.get("traces") or {}, dict)
            and _illustrated(entry.get("illustrated"))
        ):
            return False
        for test in entry["tests"]:
            tables = [test.get("outcomes"), *(test.get(name, {}) for name in ("steps", "mutations", "findings"))]
            if not isinstance(test.get("test"), str) or not all(isinstance(table, dict) for table in tables):
                return False
    return True


def _illustrated(value: object) -> bool:
    return not value or (isinstance(value, dict) and _all(value.get("steps"), dict))


def _all(value: object, kind: type) -> bool:
    return isinstance(value, list) and all(isinstance(item, kind) for item in value)


def _merge(shards: list[_Shard], incomplete: list[str]) -> dict[str, Any]:
    for field in ("head", "config_file", "mutant_mode"):
        _same(field, [(shard, shard.data.get(field)) for shard in shards])
    parts: dict[str, list[_Part]] = {}
    for shard in shards:
        for entry in shard.data["contracts"]:
            parts.setdefault(entry["name"], []).append(_Part(shard, entry))
    owners: dict[str, str] = {}
    for name, members in parts.items():
        for test in (test["test"] for part in members for test in part.entry["tests"]):
            if owners.setdefault(test, name) != name:
                raise MergeError(f"{test} declares contract {owners[test]!r} in one receipt and {name!r} in another")
    disagreements: list[str] = []
    contracts = [_contract(parts[name], disagreements) for name in sorted(parts)]
    required = list(dict.fromkeys(name for shard in shards for name in shard.data.get("required", [])))
    tests = [test for contract in contracts for test in contract["tests"]]
    incomplete = (
        incomplete
        + not_collected(required, (contract["name"] for contract in contracts if contract["tests"]))
        + [not_run(test["test"], test["not_passed"]) for test in tests if test["not_passed"]]
    )
    failed = (
        any(shard.data["status"] == "failed" for shard in shards)
        or any(contract.get("generation_failure") for contract in contracts)
        or any("failed" in test["outcomes"].values() for test in tests)
    )
    first = shards[0].data if shards else {}
    return {
        "tool": "pytest-quint-connect",
        "status": session_status(failed=failed, complete=bool(tests) and not incomplete),
        "mode": "generate-and-replay",
        "mutant_mode": first.get("mutant_mode"),
        "source_trace": None,
        "replay_mutant": None,
        "head": first.get("head"),
        "root": first.get("root"),
        "config_file": first.get("config_file"),
        "required": required,
        "incomplete_required": incomplete,
        "contracts": contracts,
        **_carried([(shard, shard.data) for shard in shards], _SESSION_OWN, "session"),
        "merged": {"disagreements": disagreements},
    }


def _contract(parts: list[_Part], disagreements: list[str]) -> dict[str, Any]:
    first = parts[0].entry
    name = first["name"]
    for part in parts:
        if not part.entry.get("sha256"):
            raise MergeError(f"{name}: {part.shard.shown} records no source hashes, so it cannot be matched")
    for field in _CONTRACT_IDENTITY:
        # Absent when the job selected none of the contract's cases, or in a receipt older than the field.
        present = [(part.shard, part.entry[field]) for part in parts if part.entry.get(field) is not None]
        _same(f"{name}: {field}", present)
    _same(f"{name}: manifest", [(part.shard, _manifest(part)) for part in parts])
    entries = [(part.shard, part.entry) for part in parts]
    merged = dict(first) | _carried(entries, _CONTRACT_OWN, name)
    for field in (
        "proof_fingerprint",
        "skipped_unchanged",
        "illustrated",
        "illustrated_error",
        "views",
        "views_error",
        "traces",
    ):
        merged.pop(field, None)
    generated = next((part.entry for part in parts if part.entry.get("commands")), None)
    if generated is not None:
        merged |= {field: generated[field] for field in ("commands", "trace_source") if field in generated}
    traces: dict[str, str] = {}
    for part in parts:
        for case, recorded in (part.entry.get("traces") or {}).items():
            traces.setdefault(case, _beside(part.shard, name, str(recorded)))
    if traces:
        merged["traces"] = traces
    drawn = [part.entry["illustrated"] for part in parts if part.entry.get("illustrated")]
    if drawn:
        # A job that replayed no history does not know the actions' own arguments; prefer one that did.
        merged["illustrated"] = min(drawn, key=lambda item: sum("event_fields" in step for step in item["steps"]))
    else:
        errors = [part.entry["illustrated_error"] for part in parts if part.entry.get("illustrated_error")]
        merged |= {"illustrated_error": errors[0]} if errors else {}
    merged |= _views(parts)
    failures = [part.entry["generation_failure"] for part in parts if part.entry.get("generation_failure")]
    merged |= {"generation_failure": failures[0]} if failures else {}
    ran = [part for part in parts if part.ran]
    if ran and all(part.entry.get("skipped_unchanged") for part in ran):
        merged["skipped_unchanged"] = True
    proof = _proof(parts, name)
    if proof is not None:
        merged["proof_fingerprint"] = proof
    cases = declared_cases(
        first["witnesses"], first["bounds"]["n_traces"], first["mutants"], questions=bool(merged.get("questions"))
    )
    ids = dict.fromkeys(test["test"] for part in parts for test in part.entry["tests"])
    merged["tests"] = [_test(name, test, cases, parts, disagreements) for test in ids]
    return merged


def _views(parts: list[_Part]) -> dict[str, Any]:
    """One job's views, never a mix: every job reads the same traces, so they differ only in the arguments named.

    A job that replayed a history knows which arguments the driver declares; prefer one, whatever order jobs come in.
    """
    read = [part.entry["views"] for part in parts if isinstance(part.entry.get("views"), dict)]
    if read:
        return {
            "views": min(read, key=lambda one: (not one.get("declared_arguments"), json.dumps(one, sort_keys=True)))
        }
    errors = sorted(str(part.entry["views_error"]) for part in parts if part.entry.get("views_error"))
    return {"views_error": errors[0]} if errors else {}


def _test(contract: str, node: str, cases: list[str], parts: list[_Part], disagreements: list[str]) -> dict[str, Any]:
    """One test function's cases from every job. Each case keeps everything the deciding job recorded about it."""
    found = [(part.shard, test) for part in parts for test in part.entry["tests"] if test["test"] == node]
    outcomes: dict[str, str] = {}
    decided: dict[str, _Shard] = {}
    tables: dict[str, dict[str, Any]] = {"steps": {}, "mutations": {}, "findings": {}}
    for shard, test in found:
        for case, outcome in test["outcomes"].items():
            known = outcomes.get(case)
            if known is not None and known != outcome:
                disagreements.append(f"{node}[{case}]: {known} in {decided[case].shown}, {outcome} in {shard.shown}")
            if known is not None and worse_outcome(known, outcome) == known:
                continue
            outcomes[case], decided[case] = outcome, shard
            for table, kept in tables.items():
                key = case.removeprefix("mutant-") if table == "mutations" else case
                kept.pop(key, None)
                if key in test.get(table, {}):
                    entry = test[table][key]
                    if table == "mutations" and isinstance(entry, dict) and isinstance(entry.get("trace"), str):
                        entry = entry | {"trace": _beside(shard, contract, entry["trace"])}
                    kept[key] = entry
    missing = not_passed(cases, outcomes)
    ran = [test for _, test in found if test["outcomes"]]
    return {
        "test": node,
        "complete": not missing,
        "skipped_unchanged": bool(ran) and all(test.get("skipped_unchanged") for test in ran),
        "not_passed": missing,
        "outcomes": dict(sorted(outcomes.items())),
        **{table: dict(sorted(kept.items())) for table, kept in tables.items()},
        **_carried(found, _TEST_OWN, f"{contract}: {node}"),
    }


def _manifest(part: _Part) -> str:
    """The manifest's path inside the job's rootdir: jobs may check the repository out in different places."""
    manifest = str(part.entry.get("manifest"))
    root = part.shard.data.get("root")
    return manifest.removeprefix(f"{root}/") if root else manifest


def _beside(shard: _Shard, contract: str, recorded: str) -> str:
    """The trace beside the receipt that was read, else the path its own machine recorded."""
    # Sessions write each contract's traces to a directory of its name beside results.json. The path may be Windows'.
    beside = shard.path.parent / contract / re.split(r"[\\/]", recorded)[-1]
    return beside.resolve().as_posix() if beside.is_file() else recorded


def _proof(parts: list[_Part], name: str) -> str | None:
    """The proof fingerprint a later run may skip on, only when it covers everything this merge used.

    It hashes the test files each job collected, so jobs that split files differ in it without disagreeing.
    A job that ran cases without evidence another job recorded leaves the union's evidence unproven.
    """
    tests = {frozenset(test["test"] for test in part.entry["tests"]) for part in parts}
    if len(tests) > 1:
        return None
    present = [(part.shard, part.entry["proof_fingerprint"]) for part in parts if part.entry.get("proof_fingerprint")]
    _same(f"{name}: proof_fingerprint", present)
    ran = [part for part in parts if part.ran]
    ignored = {*_CONTRACT_OWN, *_CONTRACT_IDENTITY}
    if len(present) < len(parts) or len({frozenset(set(part.entry) - ignored) for part in ran}) > 1:
        return None
    return present[0][1]


def _same(field: str, values: list[tuple[_Shard, Any]]) -> None:
    """Refuse receipts that differ in ``field``, naming two that do."""
    for shard, value in values[1:]:
        first, known = values[0]
        if value == known:
            continue
        if isinstance(value, dict) and isinstance(known, dict):
            keys = [key for key in {**known, **value} if known.get(key) != value.get(key)]
            field, known, value = f"{field}.{keys[0]}", known.get(keys[0]), value.get(keys[0])
        raise MergeError(
            f"these receipts are not from one run: {field} is {_short(known)} in {first.shown} "
            f"and {_short(value)} in {shard.shown}"
        )


def _short(value: object) -> str:
    text = json.dumps(value)
    return text if len(text) <= 100 else text[:99] + "…"


def _carried(entries: list[tuple[_Shard, dict[str, Any]]], own: Iterable[str], what: str) -> dict[str, Any]:
    """Every field without a rule of its own, united: absent in some jobs is fine, two different values are not."""
    names = dict.fromkeys(name for _, entry in entries for name in entry if name not in own)
    return {
        name: _united(
            [(shard, entry[name]) for shard, entry in entries if entry.get(name) is not None], f"{what}: {name}"
        )
        for name in names
    }


def _united(values: list[tuple[_Shard, Any]], field: str) -> Any:
    if not values:
        return None
    if all(isinstance(value, dict) for _, value in values):
        return _carried(values, (), field)
    if all(isinstance(value, list) for _, value in values):
        union: list[Any] = []
        for _, value in values:
            union += [item for item in value if item not in union]
        return union
    _same(field, values)
    return values[0][1]
