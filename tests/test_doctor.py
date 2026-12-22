"""Tests for ``pytest-quint-connect doctor`` pre-flight contract auditor."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from pytest_quint_connect.cli import main
from pytest_quint_connect.contract import DEFAULT_QUINT_VERSION, load_contract
from pytest_quint_connect.doctor import QUINT_BUILTINS, audit_contract, discover_manifests
from pytest_quint_connect.itf import load_trace
from pytest_quint_connect.quint import generate, resolve_quint
from pytest_quint_connect.replay import TraceError, steps
from pytest_quint_connect.typed import codegen_fingerprint


def _write_minimal_contract(
    directory: Path,
    *,
    model_text: str | None = None,
    manifest_overrides: dict[str, Any] | None = None,
    write_driver: bool = True,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    default_model = """\
module demo {
  type Event = { op: str, delta: int }
  type View = { count: int }
  var event: Event
  var observed: View

  action init = all {
    event' = { op: "init", delta: 0 },
    observed' = { count: 0 },
  }

  action bump(delta: int): bool = all {
    event' = { op: "bump", delta: delta },
    observed' = { count: observed.count + delta },
  }

  action step = {
    nondet delta = Set(1, 2).oneOf()
    bump(delta)
  }

  val nonNegative = observed.count >= 0

  run bumpTest = init.then(bump(1)).then(all { assert(observed.count == 1), bump(0) })
}
"""
    model_path = directory / "model.qnt"
    model_path.write_text(model_text if model_text is not None else default_model, encoding="utf-8")

    manifest_data: dict[str, Any] = {
        "version": 1,
        "name": "demo",
        "module": "demo",
        "model": "model.qnt",
        "invariant": "nonNegative",
        "actions": {"bump": "counter.bump"},
        "witnesses": ["bumpTest"],
        "mutants": [{"name": "skip_bump", "description": "ignores delta"}],
        "bounds": {"seed": 7, "max_samples": 50, "max_steps": 8, "n_traces": 5},
    }
    if manifest_overrides:
        manifest_data.update(manifest_overrides)
    manifest_path = directory / "quint-connect.json"
    manifest_path.write_text(json.dumps(manifest_data, indent=2) + "\n", encoding="utf-8")

    if write_driver:
        contract = load_contract(manifest_path)
        fp = codegen_fingerprint(contract)
        (directory / "demo_driver.py").write_text(f'__quint_fingerprint__ = "{fp}"\n', encoding="utf-8")
    return manifest_path


def test_quint_builtins_matches_bundled_quint(tmp_path: Path) -> None:
    """Single source of truth: QUINT_BUILTINS must match the bundled Quint's builtinNames."""
    tool = resolve_quint(DEFAULT_QUINT_VERSION, tmp_path, None)
    names_module = tool.executable.parent.parent / "@informalsystems/quint/dist/src/names/base.js"
    script = "console.log(JSON.stringify(require(process.argv[1]).builtinNames))"
    output = subprocess.run(["node", "-e", script, str(names_module)], capture_output=True, text=True, check=True)
    reserved = {name for name in json.loads(output.stdout) if name.isidentifier()}
    assert QUINT_BUILTINS == reserved


def test_doctor_healthy_contract_passes_strict_and_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    manifest = _write_minimal_contract(tmp_path / "healthy")
    assert main(["doctor", str(manifest), "--strict", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["strict"] is True
    assert len(payload["contracts"]) == 1
    assert payload["contracts"][0]["errors"] == 0
    assert payload["contracts"][0]["warnings"] == 0


def test_doctor_reads_invariant_and_observation_definitions(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    manifest = _write_minimal_contract(tmp_path / "declared")
    model = manifest.parent / "model.qnt"
    text = model.read_text(encoding="utf-8")
    # `invariant` and `observation` stay usable as names, so a wrapped expression that starts with one is not a definition.
    declared = (
        "  invariant nonNegative = observed.count >= 0\n"
        "  observation reachedTwo: bool = observed.count == 2\n"
        "  val invariant = true\n"
        "  val both =\n    invariant\n    and observed.count >= 0\n"
    )
    model.write_text(text.replace("  val nonNegative = observed.count >= 0\n", declared), encoding="utf-8")
    contract = load_contract(manifest)
    fingerprint = codegen_fingerprint(contract)
    (manifest.parent / "demo_driver.py").write_text(f'__quint_fingerprint__ = "{fingerprint}"\n', encoding="utf-8")
    assert main(["typecheck", str(manifest)]) == 0, "Quint itself accepts the model"
    capsys.readouterr()
    assert main(["doctor", str(manifest), "--strict"]) == 0, capsys.readouterr().out

    model.write_text(model.read_text().replace("observation reachedTwo", "observation size"), encoding="utf-8")
    assert main(["doctor", str(manifest)]) == 1
    assert "observation 'size' redefines a Quint 0.35.0 built-in name (QNT101)" in capsys.readouterr().out


def test_doctor_e001_schema_error_and_missing_manifests(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["doctor", str(empty)]) == 2
    assert "no quint-connect.json manifests found" in capsys.readouterr().err

    broken_dir = tmp_path / "broken"
    broken_dir.mkdir()
    manifest = broken_dir / "quint-connect.json"
    manifest.write_text('{"version": 1}\n', encoding="utf-8")
    assert main(["doctor", str(manifest)]) == 1
    out = capsys.readouterr().out
    assert "E001" in out


def test_doctor_e002_historical_hash_mismatch(tmp_path: Path) -> None:
    contract_dir = tmp_path / "hist"
    contract_dir.mkdir()
    (contract_dir / "old.qnt").write_text("module old {}\n", encoding="utf-8")
    manifest = _write_minimal_contract(
        contract_dir,
        manifest_overrides={"historical": "old.qnt", "historical_sha256": "0" * 64},
    )
    report = audit_contract(manifest)
    assert any(d.code == "E002" for d in report.errors)


def test_doctor_e003_stale_or_unfingerprinted_driver_and_w007_missing_driver(tmp_path: Path) -> None:
    manifest = _write_minimal_contract(tmp_path / "missing_drv", write_driver=False)
    report = audit_contract(manifest)
    assert not report.errors
    assert any(d.code == "W007" for d in report.warnings)

    manifest_stale = _write_minimal_contract(tmp_path / "stale_drv", write_driver=True)
    (tmp_path / "stale_drv" / "demo_driver.py").write_text('__quint_fingerprint__ = "deadbeef"\n', encoding="utf-8")
    stale_report = audit_contract(manifest_stale)
    assert any(d.code == "E003" and "stale" in d.message for d in stale_report.errors)

    # Hand-written QuintDriver named <module>_driver.py must NOT trigger E003.
    (tmp_path / "stale_drv" / "demo_driver.py").write_text(
        "from pytest_quint_connect import QuintDriver\nclass DemoDriver(QuintDriver):\n    pass\n",
        encoding="utf-8",
    )
    handwritten_report = audit_contract(manifest_stale)
    assert not handwritten_report.errors

    # Corrupted/truncated generated driver (still carries generated marker, missing fingerprint) triggers E003.
    (tmp_path / "stale_drv" / "demo_driver.py").write_text(
        "# Generated by pytest-quint-connect\nclass DemoDriver(TypedQuintDriver):\n    pass\n",
        encoding="utf-8",
    )
    missing_fp_report = audit_contract(manifest_stale)
    assert any(d.code == "E003" and "missing __quint_fingerprint__" in d.message for d in missing_fp_report.errors)


def test_doctor_e004_builtin_collisions_ignore_comments_strings_and_record_fields(tmp_path: Path) -> None:
    # Control: record-typed param `{ a: int, next: int }` MUST NOT false-positive on field `next`,
    # while tuple-typed param `(int, str)` followed by real built-in param `size: int` MUST be caught!
    bad_model = """\
// get put next set keys size — comments must NOT trigger E004
/* action get = ... */
module demo {
  type Event = { op: str, next: int }
  type View = { count: int }
  var event: Event
  var observed: View

  pure def readRecord(entry: { a: int, next: int }): int = entry.next
  pure def afterTuple(pair: (int, str), keys: int): int = keys

  action init = all {
    event' = { op: "get", next: 0 },
    observed' = { count: 0 },
  }

  action put(size: int): bool = all {
    event' = { op: "put", next: size },
    observed' = { count: size },
  }

  action step = put(1)
  val nonNegative = observed.count >= 0
  run bumpTest = init.then(put(1))
}
"""
    manifest = _write_minimal_contract(
        tmp_path / "builtins",
        model_text=bad_model,
        manifest_overrides={"actions": {"put": "store.put"}},
    )
    report = audit_contract(manifest)
    e004 = [d for d in report.errors if d.code == "E004"]
    messages = "\n".join(d.message for d in e004)
    assert "action 'put'" in messages
    assert "parameter 'size'" in messages
    assert "parameter 'keys'" in messages
    # Comments, string literals, and record field names must NOT produce false positives
    assert "'get'" not in messages
    assert "'next'" not in messages


def test_doctor_e005_missing_declarations_and_state_vars(tmp_path: Path) -> None:
    manifest = _write_minimal_contract(
        tmp_path / "missing_decls",
        manifest_overrides={
            "invariant": "ghostInvariant",
            "event": "ghostEvent",
            "observe": "ghostObserved",
            "witnesses": ["ghostWitness"],
            "actions": {"bump": "counter.bump", "ghostAction": "counter.ghost"},
        },
    )
    report = audit_contract(manifest)
    e005 = [d.message for d in report.errors if d.code == "E005"]
    assert any("ghostInvariant" in m for m in e005)
    assert any("ghostEvent" in m for m in e005)
    assert any("ghostObserved" in m for m in e005)
    assert any("ghostWitness" in m for m in e005)
    assert any("ghostAction" in m for m in e005)


def test_doctor_e006_typecheck_passes_valid_and_catches_real_quint_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Control: valid model passes --typecheck cleanly.
    good_manifest = _write_minimal_contract(tmp_path / "valid")
    assert main(["doctor", str(good_manifest), "--strict", "--typecheck"]) == 0
    capsys.readouterr()

    bad_types = """\
module demo {
  type Event = { op: str }
  type View = { count: int }
  var event: Event
  var observed: View

  action init = all {
    event' = { op: "init" },
    observed' = { count: "not_an_int" },
  }
  action bump = all {
    event' = { op: "bump" },
    observed' = observed,
  }
  action step = bump
  val nonNegative = observed.count >= 0
  run bumpTest = init.then(bump)
}
"""
    manifest = _write_minimal_contract(tmp_path / "typeerr", model_text=bad_types)
    assert main(["doctor", str(manifest), "--typecheck"]) == 1
    out = capsys.readouterr().out
    assert "E006" in out


def test_doctor_warnings_w001_through_w006_and_strict_mode(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    external_src = tmp_path / "src" / "app.py"
    external_src.parent.mkdir(parents=True)
    external_src.write_text("x = 1\n", encoding="utf-8")

    model_with_missing_import = """\
module demo {
  import missing_helpers.* from "./missing_helpers"
  type Event = { op: str }
  type View = { count: int }
  var event: Event
  var observed: View
  action init = all { event' = { op: "init" }, observed' = { count: 0 } }
  action bump = all { event' = { op: "bump" }, observed' = observed }
  action step = bump
  val nonNegative = observed.count >= 0
}
"""
    manifest = _write_minimal_contract(
        tmp_path / "contract",
        model_text=model_with_missing_import,
        manifest_overrides={
            "witnesses": [],
            "mutants": [],
            "bounds": {"seed": 1, "max_samples": 5, "max_steps": 2, "n_traces": 1},
            "sources": ["../src/app.py"],
        },
    )
    report = audit_contract(manifest)
    codes = {d.code for d in report.warnings}
    assert {"W001", "W002", "W004", "W005", "W006"}.issubset(codes)
    assert not report.errors

    # Non-strict passes with warnings; --strict fails with exit 1
    assert main(["doctor", str(manifest)]) == 0
    capsys.readouterr()
    assert main(["doctor", str(manifest), "--strict"]) == 1
    capsys.readouterr()

    # Undescribed mutant triggers W003
    manifest_w003 = _write_minimal_contract(
        tmp_path / "undescribed_mutant",
        manifest_overrides={"mutants": ["bare_mutant_name"]},
    )
    assert any(d.code == "W003" for d in audit_contract(manifest_w003).warnings)


def test_doctor_resolves_local_imported_qnt_files(tmp_path: Path) -> None:
    contract_dir = tmp_path / "multi"
    contract_dir.mkdir()
    (contract_dir / "helpers.qnt").write_text(
        """\
module helpers {
  pure def nextStep(x: int): int = x + 1
}
""",
        encoding="utf-8",
    )
    model_text = """\
module demo {
  import helpers.* from "./helpers"
  type Event = { op: str, delta: int }
  type View = { count: int }
  var event: Event
  var observed: View
  action init = all { event' = { op: "init", delta: 0 }, observed' = { count: 0 } }
  action bump(delta: int): bool = all {
    event' = { op: "bump", delta: delta },
    observed' = { count: nextStep(observed.count) },
  }
  action step = bump(1)
  val nonNegative = observed.count >= 0
  run bumpTest = init.then(bump(1))
}
"""
    manifest = _write_minimal_contract(contract_dir, model_text=model_text)
    report = audit_contract(manifest)
    assert report.ok(strict=True)


MODULAR = Path(__file__).parent / "data" / "modular"


def _modular_with_labels(directory: Path, **changes: Any) -> Path:
    """The order lifecycle, whose `inspection` action labels its event `inspect` through a helper definition."""
    shutil.copytree(MODULAR, directory)
    lifecycle = directory / "lifecycle.qnt"
    text = lifecycle.read_text(encoding="utf-8")
    assert "action inspect =" in text
    lifecycle.write_text(text.replace("action inspect =", "action inspection ="), encoding="utf-8")
    scenarios = directory / "scenarios.qnt"
    text = scenarios.read_text(encoding="utf-8").replace(", inspect })", ", inspection })")
    # Sampled too, so Quint names the action it took beside the event's label.
    scenarios.write_text(text.replace("cancel(id) }", "cancel(id), inspection }"), encoding="utf-8")
    manifest = directory / "quint-connect.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    manifest.write_text(json.dumps(data | changes), encoding="utf-8")
    return manifest


def _doctor(manifest: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, list[str]]:
    capsys.readouterr()
    main(["doctor", str(manifest), "--json"])
    [contract] = json.loads(capsys.readouterr().out)["contracts"]
    found: dict[str, list[str]] = {}
    for item in contract["diagnostics"]:
        found.setdefault(item["code"], []).append(item["message"])
    return found


def test_doctor_follows_a_label_through_a_helper(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    manifest = _modular_with_labels(tmp_path / "labels")
    assert main(["codegen", str(manifest)]) == 0, "codegen accepts the model"
    assert not {"E005", "W008"} & _doctor(manifest, capsys).keys()


def test_doctor_still_reports_an_action_no_event_is_labelled_with(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    actions = json.loads((MODULAR / "quint-connect.json").read_text(encoding="utf-8"))["actions"]
    # "book" is a string in the model, but a stock item: only "refund" is in no string at all.
    manifest = _modular_with_labels(tmp_path / "ghosts", actions=actions | {"refund": "Shop.refund", "book": "Shop"})
    found = _doctor(manifest, capsys)
    assert [message.split("'")[1] for message in found["E005"]] == ["refund", "book"]
    assert "W008" not in found


def test_doctor_does_not_call_a_label_it_cannot_follow_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = _modular_with_labels(tmp_path / "unknown")
    lifecycle = manifest.parent / "lifecycle.qnt"
    text = lifecycle.read_text(encoding="utf-8")
    listed = 'write(request(["inspect"].head(), 0), orders, shelf)'
    lifecycle.write_text(text.replace('write(request("inspect", 0), orders, shelf)', listed), encoding="utf-8")
    assert main(["typecheck", str(manifest)]) == 0
    found = _doctor(manifest, capsys)
    assert "E005" not in found
    assert "'inspect'" in found["W008"][0] and "inspection" in found["W008"][0]
    # Without Quint the question stays open too.
    codes = {item.code for item in audit_contract(manifest).diagnostics}
    assert "W008" in codes and "E005" not in codes


def test_a_label_that_differs_from_its_action_replays_with_mbt_off(tmp_path: Path) -> None:
    """docs/drivers.md: Quint's own name for the step is compared with the label unless `mbt` is false."""
    tool = resolve_quint(DEFAULT_QUINT_VERSION, tmp_path, os.environ.get("QUINT"))

    def refused(mbt: bool) -> set[str]:
        contract = load_contract(_modular_with_labels(tmp_path / f"mbt-{mbt}", mbt=mbt))
        problems = set()
        for trace in generate(contract, tmp_path / f"traces-{mbt}", tool).traces.values():
            try:
                list(steps(load_trace(trace), contract))
            except TraceError as error:
                problems.add(str(error).partition(": ")[2].partition(";")[0])
        return problems

    assert refused(mbt=True) == {"event says 'inspect' but Quint took action 'inspection'"}
    assert refused(mbt=False) == set()


def test_doctor_discover_manifests_skips_hidden_and_build_dirs(tmp_path: Path) -> None:
    m1 = _write_minimal_contract(tmp_path / "contracts" / "one")
    m2 = _write_minimal_contract(tmp_path / "contracts" / "two")
    _write_minimal_contract(tmp_path / ".artifacts" / "ignored")
    _write_minimal_contract(tmp_path / ".hidden" / "ignored")
    _write_minimal_contract(tmp_path / "node_modules" / "ignored")

    discovered = discover_manifests([tmp_path])
    assert discovered == sorted([m1.resolve(), m2.resolve()])


def test_doctor_e004_catches_nondet_and_lambda_builtin_collisions(tmp_path: Path) -> None:
    bad_model = """\
module demo {
  type Event = { op: str, delta: int }
  type View = { count: int }
  var event: Event
  var observed: View

  pure def mapped(xs: Set[int]): Set[int] = xs.map(item => item + 1)
  pure def folded(xs: Set[int]): int = xs.fold(0, (acc, next) => acc + next)

  action init = all {
    event' = { op: "init", delta: 0 },
    observed' = { count: 0 },
  }

  action bump(delta: int): bool = all {
    event' = { op: "bump", delta: delta },
    observed' = { count: observed.count + delta },
  }

  action step = {
    nondet item = Set(1, 2).oneOf()
    bump(item)
  }

  val nonNegative = observed.count >= 0
  run bumpTest = init.then(bump(1))
}
"""
    manifest = _write_minimal_contract(tmp_path / "nondet_lambda", model_text=bad_model)
    report = audit_contract(manifest)
    e004 = [d.message for d in report.errors if d.code == "E004"]
    assert any("nondet 'item'" in m for m in e004)
    assert any("lambda parameter 'item'" in m for m in e004)
    assert any("lambda parameter 'next'" in m for m in e004)
    # Benign lambda param 'acc' must not false-positive
    assert not any("'acc'" in m for m in e004)


def test_doctor_e005_catches_wrong_module_name_and_nondet_does_not_mask_missing_decl(tmp_path: Path) -> None:
    model_text = """\
module actual_module {
  type Event = { op: str, delta: int }
  type View = { count: int }
  var event: Event
  var observed: View

  action init = all { event' = { op: "init", delta: 0 }, observed' = { count: 0 } }
  action step = {
    nondet nonNegative = Set(1, 2).oneOf()
    all { event' = { op: "bump", delta: nonNegative }, observed' = observed }
  }
  run bumpTest = init.then(step)
}
"""
    manifest = _write_minimal_contract(
        tmp_path / "wrong_mod",
        model_text=model_text,
        manifest_overrides={"module": "wrong_module"},
    )
    report = audit_contract(manifest)
    e005 = [d.message for d in report.errors if d.code == "E005"]
    assert any("manifest module 'wrong_module'" in m for m in e005)
    # `nondet nonNegative` must NOT satisfy top-level `invariant: nonNegative`
    assert any("invariant 'nonNegative'" in m for m in e005)


def test_doctor_strict_json_marks_contract_ok_false_on_warnings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = _write_minimal_contract(tmp_path / "warn_json", manifest_overrides={"witnesses": []})
    assert main(["doctor", str(manifest), "--strict", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["strict"] is True
    assert payload["ok"] is False
    assert payload["contracts"][0]["ok"] is False
    assert payload["contracts"][0]["errors"] == 0
    assert payload["contracts"][0]["warnings"] >= 1

    # Non-strict JSON marks both ok=True when only warnings exist
    assert main(["doctor", str(manifest), "--json"]) == 0
    non_strict = json.loads(capsys.readouterr().out)
    assert non_strict["ok"] is True
    assert non_strict["contracts"][0]["ok"] is True
