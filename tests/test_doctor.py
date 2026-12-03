"""Tests for ``pytest-quint-connect doctor`` pre-flight contract auditor."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from pytest_quint_connect.cli import main
from pytest_quint_connect.contract import load_contract
from pytest_quint_connect.doctor import audit_contract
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


def test_doctor_healthy_contract_passes_strict_and_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    manifest = _write_minimal_contract(tmp_path / "healthy")
    assert main(["doctor", str(manifest), "--strict", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["strict"] is True
    assert len(payload["contracts"]) == 1
    assert payload["contracts"][0]["errors"] == 0
    assert payload["contracts"][0]["warnings"] == 0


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


def test_doctor_e003_stale_driver_and_w007_missing_driver(tmp_path: Path) -> None:
    manifest = _write_minimal_contract(tmp_path / "missing_drv", write_driver=False)
    report = audit_contract(manifest)
    assert not report.errors
    assert any(d.code == "W007" for d in report.warnings)

    manifest_stale = _write_minimal_contract(tmp_path / "stale_drv", write_driver=True)
    (tmp_path / "stale_drv" / "demo_driver.py").write_text('__quint_fingerprint__ = "deadbeef"\n', encoding="utf-8")
    stale_report = audit_contract(manifest_stale)
    assert any(d.code == "E003" for d in stale_report.errors)


def test_doctor_e004_builtin_collisions_ignore_comments_and_strings(tmp_path: Path) -> None:
    bad_model = """\
// get put next set keys size — comments must NOT trigger E004
/* action get = ... */
module demo {
  type Event = { op: str, next: int }
  type View = { count: int }
  var event: Event
  var observed: View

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
    # Comments and string literals must not produce false positives
    assert "'get'" not in messages
    assert "'keys'" not in messages


def test_doctor_e005_missing_declarations(tmp_path: Path) -> None:
    manifest = _write_minimal_contract(
        tmp_path / "missing_decls",
        manifest_overrides={
            "invariant": "ghostInvariant",
            "witnesses": ["ghostWitness"],
            "actions": {"bump": "counter.bump", "ghostAction": "counter.ghost"},
        },
    )
    report = audit_contract(manifest)
    e005 = [d.message for d in report.errors if d.code == "E005"]
    assert any("ghostInvariant" in m for m in e005)
    assert any("ghostWitness" in m for m in e005)
    assert any("ghostAction" in m for m in e005)


def test_doctor_e006_typecheck_catches_real_quint_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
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
