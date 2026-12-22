"""Guided contract scaffolding for ``pytest-quint-connect init``."""

from __future__ import annotations

import json
import keyword
import os
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from string import Template
from typing import Any

from .blueprints import BLUEPRINTS, Blueprint
from .codegen import _pascal, compile_ir, default_output, generate_module
from .contract import ContractError, load_contract
from .doctor import QUINT_BUILTINS
from .quint import QuintTool

__all__ = ["BLUEPRINTS", "Blueprint", "ScaffoldError", "ScaffoldResult", "scaffold_contract"]


class ScaffoldError(ValueError):
    """Invalid template, contract name, or existing file conflict during ``init``."""


@dataclass(frozen=True)
class ScaffoldResult:
    directory: Path
    manifest: Path
    files_written: tuple[Path, ...]
    driver_path: Path | None
    ini_path: Path | None


_SLUG_RE = re.compile(r"^[a-z][a-z0-9_-]*$")

_TEST_TEMPLATE = Template(
    """\
\"\"\"Contract tests for $contract_name.\"\"\"

from pytest_quint_connect import quint_contract

test_${slug}_contract = quint_contract("quint-connect.json", driver="quint_driver")
"""
)

_INI_TEMPLATE = Template(
    """\
[pytest]
testpaths = .
pythonpath =
$pythonpath_lines
addopts = --strict-config --strict-markers
quint_required_contracts =
    $contract_name
"""
)


def _slug_to_module(name: str) -> str:
    return name.replace("-", "_")


def _validate_name(name: str) -> str:
    if not _SLUG_RE.match(name):
        raise ScaffoldError(
            f"invalid contract name {name!r}: use lowercase letters, digits, '-' or '_', starting with a letter"
        )
    module = _slug_to_module(name)
    if keyword.iskeyword(module):
        raise ScaffoldError(f"invalid contract name {name!r}: {module!r} is a Python reserved keyword")
    if module in QUINT_BUILTINS:
        raise ScaffoldError(f"invalid contract name {name!r}: {module!r} is a Quint built-in name")
    return module


def _resolve_ini_path(target: Path, *, force: bool) -> Path | None:
    local_ini = target / "quint.ini"
    if local_ini.exists():
        return local_ini if force else None
    if (target / "pytest.ini").exists() or (target.parent / "quint.ini").exists():
        return None
    return local_ini


def scaffold_contract(
    name: str,
    *,
    template: str,
    directory: Path,
    package: str | None = None,
    source: str | None = None,
    force: bool = False,
    run_codegen: bool = True,
    tool: QuintTool | None = None,
    resolve_tool: Callable[[], QuintTool] | None = None,
) -> ScaffoldResult:
    """Create a ready-to-run Quint contract directory from a named blueprint."""
    module = _validate_name(name)
    blueprint = BLUEPRINTS.get(template)
    if blueprint is None:
        choices = ", ".join(sorted(BLUEPRINTS))
        raise ScaffoldError(f"unknown template {template!r}; available templates: {choices}")
    if bool(package) != bool(source):
        raise ScaffoldError("--package and --source must be given together to configure attest")
    if run_codegen and tool is None and resolve_tool is None:
        raise ContractError("Quint tool is required when run_codegen=True")

    target = directory.resolve()
    if target.exists() and not target.is_dir():
        raise ScaffoldError(f"target path is not a directory: {target}")
    driver_module = f"{module}_driver"
    class_name = f"{_pascal(name)}Driver"
    test_file = target / f"test_{module}_contract.py"
    manifest_path = target / "quint-connect.json"
    model_path = target / "model.qnt"
    conftest_path = (target / "conftest").with_suffix(".py")
    driver_path = target / f"{driver_module}.py"
    ini_path = _resolve_ini_path(target, force=force)

    planned = [manifest_path, model_path, conftest_path, test_file]
    if run_codegen:
        planned.append(driver_path)
    if ini_path is not None:
        planned.append(ini_path)
    if not force:
        existing = [path for path in planned if path.exists()]
        if existing:
            joined = ", ".join(str(p) for p in existing)
            raise ScaffoldError(f"refusing to overwrite existing file(s) without --force: {joined}")

    manifest_data: dict[str, Any] = {
        "version": 1,
        "name": name,
        "description": blueprint.summary,
        "module": module,
        "model": "model.qnt",
        "invariant": blueprint.invariant,
        "actions": dict(blueprint.actions),
        "witnesses": list(blueprint.witnesses),
        "mutants": [mutant.as_json() for mutant in blueprint.mutants],
        "bounds": asdict(blueprint.bounds),
        "limits": list(blueprint.limits),
    }
    pythonpath_entries = ["."]
    if package and source:
        src_path = Path(source).resolve()
        if not src_path.is_dir():
            raise ScaffoldError(f"--source directory does not exist: {src_path}")
        try:
            common = Path(os.path.commonpath([target, src_path]))
            rel_root = Path(os.path.relpath(common, target)).as_posix()
            rel_attest_source = Path(os.path.relpath(src_path, common)).as_posix()
            rel_pythonpath = Path(os.path.relpath(src_path, target)).as_posix()
        except ValueError:
            rel_root = "."
            rel_attest_source = src_path.as_posix()
            rel_pythonpath = src_path.as_posix()
        manifest_data["root"] = rel_root
        manifest_data["attest"] = {"package": package, "source": rel_attest_source}
        pythonpath_entries.insert(0, rel_pythonpath)

    active_tool: QuintTool | None = None
    if run_codegen:
        if tool is not None:
            active_tool = tool
        else:
            assert resolve_tool is not None
            active_tool = resolve_tool()

    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    manifest_path.write_text(json.dumps(manifest_data, indent=2) + "\n", encoding="utf-8", newline="\n")
    written.append(manifest_path)

    model_path.write_text(Template(blueprint.model_qnt).substitute(module=module), encoding="utf-8", newline="\n")
    written.append(model_path)

    conftest_path.write_text(
        Template(blueprint.conftest_py).substitute(
            contract_name=name,
            driver_module=driver_module,
            class_name=class_name,
        ),
        encoding="utf-8",
        newline="\n",
    )
    written.append(conftest_path)

    test_file.write_text(
        _TEST_TEMPLATE.substitute(contract_name=name, slug=module),
        encoding="utf-8",
        newline="\n",
    )
    written.append(test_file)

    if ini_path is not None:
        pythonpath_lines = "\n".join(f"    {entry}" for entry in pythonpath_entries)
        ini_path.write_text(
            _INI_TEMPLATE.substitute(contract_name=name, pythonpath_lines=pythonpath_lines),
            encoding="utf-8",
            newline="\n",
        )
        written.append(ini_path)

    generated_driver: Path | None = None
    if run_codegen:
        assert active_tool is not None
        contract = load_contract(manifest_path)
        output = default_output(contract)
        ir = compile_ir(contract, active_tool)
        source_text = generate_module(contract, ir, output=output, class_name=class_name)
        output.write_text(source_text, encoding="utf-8", newline="\n")
        generated_driver = output
        written.append(output)

    return ScaffoldResult(
        directory=target,
        manifest=manifest_path,
        files_written=tuple(written),
        driver_path=generated_driver,
        ini_path=ini_path,
    )
