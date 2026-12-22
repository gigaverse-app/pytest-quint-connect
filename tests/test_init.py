"""End-to-end tests for ``pytest-quint-connect init`` starter blueprints."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from pytest_quint_connect.cli import main
from pytest_quint_connect.contract import ContractError
from pytest_quint_connect.scaffold import BLUEPRINTS, scaffold_contract


def test_list_templates_prints_all_blueprints(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["init", "--list-templates"]) == 0
    output = capsys.readouterr().out
    for name in BLUEPRINTS:
        assert name in output


def test_init_requires_name_and_rejects_invalid_keywords_and_builtins(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["init"]) == 2
    assert "contract name is required" in capsys.readouterr().err

    assert main(["init", "Bad Name!", "--no-codegen", "--dir", str(tmp_path / "bad")]) == 2
    assert "invalid contract name" in capsys.readouterr().err

    assert main(["init", "class", "--no-codegen", "--dir", str(tmp_path / "kw")]) == 2
    assert "Python reserved keyword" in capsys.readouterr().err

    assert main(["init", "next", "--no-codegen", "--dir", str(tmp_path / "builtin")]) == 2
    assert "Quint built-in name" in capsys.readouterr().err


def test_init_refuses_overwrite_without_force_and_regenerates_ini_with_force(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "leases"
    assert main(["init", "leases", "--template", "fenced-lease", "--no-codegen", "--dir", str(target)]) == 0
    capsys.readouterr()

    assert main(["init", "leases", "--template", "fenced-lease", "--no-codegen", "--dir", str(target)]) == 2
    assert "refusing to overwrite" in capsys.readouterr().err

    # --force must also regenerate quint.ini when --package/--source are added later.
    src_dir = tmp_path / "pkg_src"
    src_dir.mkdir()
    assert (
        main(
            [
                "init",
                "leases",
                "--template",
                "fenced-lease",
                "--no-codegen",
                "--force",
                "--dir",
                str(target),
                "--package",
                "demo_pkg",
                "--source",
                str(src_dir),
            ]
        )
        == 0
    )
    assert "../pkg_src" in (target / "quint.ini").read_text(encoding="utf-8")


def test_init_missing_tool_writes_no_partial_files(tmp_path: Path) -> None:
    target = tmp_path / "untouched"
    with pytest.raises(ContractError, match="Quint tool is required"):
        scaffold_contract("leases", template="fenced-lease", directory=target, run_codegen=True, tool=None)
    assert not target.exists()


def test_init_wires_attest_and_pythonpath(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    src_dir = tmp_path / "src"
    (src_dir / "my_pkg").mkdir(parents=True)
    (src_dir / "my_pkg" / "__init__.py").write_text("", encoding="utf-8")
    target = tmp_path / "contracts" / "leases"

    # --package without --source fails cleanly
    assert main(["init", "leases", "--no-codegen", "--dir", str(target), "--package", "my_pkg"]) == 2
    assert "--package and --source must be given together" in capsys.readouterr().err

    assert (
        main(
            [
                "init",
                "leases",
                "--template",
                "fenced-lease",
                "--no-codegen",
                "--dir",
                str(target),
                "--package",
                "my_pkg",
                "--source",
                str(src_dir),
            ]
        )
        == 0
    )
    manifest = json.loads((target / "quint-connect.json").read_text(encoding="utf-8"))
    assert manifest["root"] == "../.."
    assert manifest["attest"] == {"package": "my_pkg", "source": "src"}
    ini = (target / "quint.ini").read_text(encoding="utf-8")
    assert "../../src" in ini


@pytest.mark.parametrize("template", sorted(BLUEPRINTS))
def test_every_blueprint_scaffolds_audits_and_passes_real_quint(
    template: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    contract_name = f"demo-{template}"
    target = tmp_path / template

    assert main(["init", contract_name, "--template", template, "--dir", str(target)]) == 0
    capsys.readouterr()

    manifest = target / "quint-connect.json"
    assert manifest.is_file()

    # 1. Pre-flight doctor passes cleanly with --strict (and --typecheck + codegen --check on
    # a representative blueprint; init already compiled the IR and pytest below runs Quint on all 5).
    doctor_args = ["doctor", str(manifest), "--strict"]
    if template == "fenced-lease":
        doctor_args.append("--typecheck")
    assert main(doctor_args) == 0
    doctor_out = capsys.readouterr().out
    assert "[OK]" in doctor_out
    assert "0 error(s), 0 warning(s)" in doctor_out

    if template == "fenced-lease":
        # 2. Generated driver is up to date
        assert main(["codegen", str(manifest), "--check"]) == 0
        capsys.readouterr()

    # 3. Real pytest run passes every witness, sample, coverage check, and catches every mutant
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(target / "quint.ini"),
            str(target),
            "--quint-require-complete",
            "--quint-mutant-mode=full",
            "-p",
            "no:cacheprovider",
            "-p",
            "no:cov",
            "-p",
            "no:xdist",
            "-p",
            "no:timeout",
            "-p",
            "no:pytester",
            "-q",
        ],
        cwd=target,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, f"{template} failed:\nSTDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
    receipt = json.loads((target / ".artifacts" / "quint-connect" / "results.json").read_text(encoding="utf-8"))
    assert receipt["status"] == "passed"
    assert receipt["incomplete_required"] == []
    contract_entry = next(entry for entry in receipt["contracts"] if entry["name"] == contract_name)
    test_entry = contract_entry["tests"][0]
    assert test_entry["complete"] is True
    assert len(test_entry["mutations"]) == len(BLUEPRINTS[template].mutants)
    assert all(info["detected_by"] for info in test_entry["mutations"].values())
    assert all(info["caught_by_sample"] for info in test_entry["mutations"].values())


def test_init_rejects_existing_file_as_target_dir(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("file contents\n", encoding="utf-8")
    assert main(["init", "leases", "--no-codegen", "--dir", str(blocker)]) == 2
    assert "target path is not a directory" in capsys.readouterr().err


def test_init_lazy_tool_resolution_skips_quint_on_invalid_input_and_writes_no_files_on_tool_error(
    tmp_path: Path,
) -> None:
    calls = 0

    def _boom():
        nonlocal calls
        calls += 1
        raise ContractError("broken quint")

    # Invalid input fails before resolve_tool is ever called
    with pytest.raises(ValueError, match="invalid contract name"):
        scaffold_contract("Bad Name!", template="fenced-lease", directory=tmp_path / "x", resolve_tool=_boom)
    assert calls == 0

    # Valid input with failing resolve_tool leaves no partial files on disk
    target = tmp_path / "clean_fail"
    with pytest.raises(ContractError, match="broken quint"):
        scaffold_contract("leases", template="fenced-lease", directory=target, resolve_tool=_boom)
    assert calls == 1
    assert not target.exists()


def test_init_quotes_paths_with_spaces_and_numbers_next_steps(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "dir with spaces" / "leases"
    assert main(["init", "leases", "--template", "fenced-lease", "--no-codegen", "--dir", str(target)]) == 0
    out = capsys.readouterr().out
    assert "  1. pytest-quint-connect codegen '" in out
    assert "  2. pytest-quint-connect doctor '" in out
    assert "  3. pytest -c '" in out
