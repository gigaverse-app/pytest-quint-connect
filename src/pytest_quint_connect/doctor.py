"""Fast pre-flight contract auditor for ``pytest-quint-connect doctor``.

Catches schema mistakes, Quint 0.33.1 built-in name collisions, missing model
declarations, stale generated drivers, broken historical hashes, and weak
contract hygiene before spending time in ``quint run``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .codegen import default_output
from .contract import Contract, ContractError, display_path, load_contract
from .quint import QuintError, QuintTool
from .quint import run as run_quint
from .replay import scratch_directory
from .typed import codegen_fingerprint

__all__ = [
    "Diagnostic",
    "DoctorReport",
    "QUINT_BUILTINS",
    "audit_contract",
    "discover_manifests",
    "format_report",
]

Severity = Literal["error", "warning"]

# Exact built-in names reserved by Quint 0.33.1 (QNT101 if redefined).
QUINT_BUILTINS: frozenset[str] = frozenset(
    {
        "not",
        "and",
        "or",
        "iff",
        "implies",
        "exists",
        "forall",
        "in",
        "union",
        "contains",
        "fold",
        "intersect",
        "exclude",
        "subseteq",
        "map",
        "applyTo",
        "filter",
        "powerset",
        "flatten",
        "allLists",
        "allListsUpTo",
        "getOnlyElement",
        "chooseSome",
        "oneOf",
        "isFinite",
        "size",
        "get",
        "put",
        "keys",
        "mapBy",
        "setToMap",
        "setOfMaps",
        "set",
        "setBy",
        "fields",
        "with",
        "tuples",
        "append",
        "concat",
        "head",
        "tail",
        "length",
        "nth",
        "indices",
        "replaceAt",
        "slice",
        "select",
        "foldl",
        "foldr",
        "to",
        "always",
        "eventually",
        "next",
        "then",
        "expect",
        "reps",
        "fail",
        "assert",
        "orKeep",
        "mustChange",
        "enabled",
        "weakFair",
        "strongFair",
        "leadsTo",
        "Bool",
        "Int",
        "Nat",
        "Set",
        "Map",
        "List",
        "Tup",
        "Rec",
        "range",
        "igt",
        "ilt",
        "igte",
        "ilte",
        "iadd",
        "isub",
        "iuminus",
        "imul",
        "idiv",
        "imod",
        "ipow",
        "actionAll",
        "actionAny",
        "field",
        "fieldNames",
        "item",
        "assign",
        "of",
        "eq",
        "neq",
        "ite",
        "cross",
        "difference",
        "matchVariant",
        "variant",
    }
)

_SKIP_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        ".artifacts",
        "__pycache__",
        "dist",
        "build",
        ".pytest_cache",
        ".mypy_cache",
    }
)

_COMMENT_OR_STRING_RE = re.compile(
    r'("(?:\\.|[^"\\])*")|(/\*[\s\S]*?\*/)|(//[^\n]*)',
)
_IMPORT_RE = re.compile(r'\b(?:import|export)\b[^;\n]*?\bfrom\s+"([^"]+)"')
_DECL_RE = re.compile(r"(?m)^\s*(?:pure\s+)?(def|val|var|action|run|type)\s+([A-Za-z_][A-Za-z0-9_]*)\b")
_PARAMS_RE = re.compile(r"(?m)^\s*(?:pure\s+)?(?:def|action)\s+[A-Za-z_][A-Za-z0-9_]*\s*\(([^)]*)\)")
_PARAM_NAME_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:")
_FINGERPRINT_RE = re.compile(r'__quint_fingerprint__\s*=\s*["\']([0-9a-f]+)["\']')


@dataclass(frozen=True)
class Diagnostic:
    code: str
    severity: Severity
    message: str
    path: Path
    line: int | None = None
    hint: str | None = None

    def as_json(self, base: Path) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "path": display_path(self.path, base),
        }
        if self.line is not None:
            payload["line"] = self.line
        if self.hint is not None:
            payload["hint"] = self.hint
        return payload


@dataclass(frozen=True)
class DoctorReport:
    manifest: Path
    contract_name: str | None
    diagnostics: tuple[Diagnostic, ...]

    @property
    def errors(self) -> tuple[Diagnostic, ...]:
        return tuple(item for item in self.diagnostics if item.severity == "error")

    @property
    def warnings(self) -> tuple[Diagnostic, ...]:
        return tuple(item for item in self.diagnostics if item.severity == "warning")

    def ok(self, *, strict: bool = False) -> bool:
        if self.errors:
            return False
        return not (strict and self.warnings)

    def as_json(self, base: Path) -> dict[str, Any]:
        return {
            "manifest": display_path(self.manifest, base),
            "contract": self.contract_name,
            "ok": self.ok(),
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "diagnostics": [item.as_json(base) for item in self.diagnostics],
        }


def _strip_comments(text: str, *, blank_strings: bool = False) -> str:
    """Replace Quint comments (and optionally string literals) with spaces, preserving line numbers."""

    def replace(match: re.Match[str]) -> str:
        string_lit, block_comment, line_comment = match.groups()
        if string_lit is not None:
            if not blank_strings:
                return string_lit
            return '"' + "".join("\n" if ch == "\n" else " " for ch in string_lit[1:-1]) + '"'
        token = block_comment if block_comment is not None else line_comment or ""
        return "".join("\n" if ch == "\n" else " " for ch in token)

    return _COMMENT_OR_STRING_RE.sub(replace, text)


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def discover_manifests(paths: list[Path]) -> list[Path]:
    """Find ``quint-connect.json`` manifests under files or directories, skipping build/venv dirs."""
    found: list[Path] = []
    seen: set[Path] = set()
    for raw in paths:
        path = raw.resolve()
        if path.is_file():
            if path not in seen:
                seen.add(path)
                found.append(path)
            continue
        if not path.is_dir():
            continue
        stack = [path]
        while stack:
            current = stack.pop()
            try:
                entries = sorted(current.iterdir(), key=lambda item: item.name)
            except OSError:
                continue
            for entry in entries:
                if entry.is_dir():
                    if entry.name in _SKIP_DIRS or entry.name.startswith("."):
                        continue
                    stack.append(entry)
                elif entry.name == "quint-connect.json":
                    resolved = entry.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        found.append(resolved)
    return sorted(found)


def _local_import_targets(model_path: Path, stripped_text: str) -> list[tuple[str, Path, int]]:
    targets: list[tuple[str, Path, int]] = []
    for match in _IMPORT_RE.finditer(stripped_text):
        spec = match.group(1)
        if not (spec.startswith(".") or spec.endswith(".qnt")):
            continue
        candidate = model_path.parent / spec
        if candidate.suffix != ".qnt":
            candidate = candidate.with_suffix(".qnt")
        targets.append((spec, candidate.resolve(), _line_of(stripped_text, match.start())))
    return targets


def _collect_model_graph(root_model: Path) -> tuple[list[Path], list[Diagnostic]]:
    """Collect the model and existing local imported .qnt files, reporting missing imports."""
    visited: list[Path] = []
    seen: set[Path] = set()
    warnings: list[Diagnostic] = []
    queue = [root_model.resolve()]
    while queue:
        current = queue.pop(0)
        if current in seen or not current.is_file():
            continue
        seen.add(current)
        visited.append(current)
        stripped = _strip_comments(current.read_text(encoding="utf-8"))
        for spec, target, line in _local_import_targets(current, stripped):
            if not target.is_file():
                warnings.append(
                    Diagnostic(
                        code="W006",
                        severity="warning",
                        message=f"local Quint import {spec!r} does not exist at {target.name}",
                        path=current,
                        line=line,
                        hint="check the relative import path in your .qnt file",
                    )
                )
            elif target not in seen:
                queue.append(target)
    return visited, warnings


def _check_builtins(model_files: list[Path]) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    for path in model_files:
        text = path.read_text(encoding="utf-8")
        cleaned = _strip_comments(text, blank_strings=True)
        for match in _DECL_RE.finditer(cleaned):
            kind, name = match.group(1), match.group(2)
            if name in QUINT_BUILTINS:
                diagnostics.append(
                    Diagnostic(
                        code="E004",
                        severity="error",
                        message=f"{kind} '{name}' redefines a Quint 0.33.1 built-in name (QNT101)",
                        path=path,
                        line=_line_of(cleaned, match.start(2)),
                        hint=f"rename '{name}' (e.g. avoid built-ins like get, put, set, next, keys, size, item)",
                    )
                )
        for match in _PARAMS_RE.finditer(cleaned):
            params_text = match.group(1)
            params_start = match.start(1)
            cursor = 0
            for raw_part in params_text.split(","):
                param_match = _PARAM_NAME_RE.match(raw_part)
                if param_match:
                    pname = param_match.group(1)
                    if pname in QUINT_BUILTINS:
                        offset = params_start + cursor + param_match.start(1)
                        diagnostics.append(
                            Diagnostic(
                                code="E004",
                                severity="error",
                                message=f"parameter '{pname}' redefines a Quint 0.33.1 built-in name (QNT101)",
                                path=path,
                                line=_line_of(cleaned, offset),
                                hint=f"rename parameter '{pname}' (for example 'entry', 'key', 'amount', or 'val_')",
                            )
                        )
                cursor += len(raw_part) + 1
    return diagnostics


def _check_declarations(contract: Contract, model_files: list[Path]) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    declared_names: set[str] = set()
    declared_actions: set[str] = set()
    event_ops: set[str] = set()
    op_pattern = re.compile(rf'\b{re.escape(contract.action_field)}\s*:\s*"([^"]+)"')
    for path in model_files:
        raw = path.read_text(encoding="utf-8")
        no_comments = _strip_comments(raw, blank_strings=False)
        for match in _DECL_RE.finditer(_strip_comments(raw, blank_strings=True)):
            kind, name = match.group(1), match.group(2)
            declared_names.add(name)
            if kind == "action":
                declared_actions.add(name)
        for match in op_pattern.finditer(no_comments):
            event_ops.add(match.group(1))

    required_defs: list[tuple[str, str]] = [
        ("init", contract.init),
        ("invariant", contract.invariant),
    ]
    if contract.bounds.n_traces > 0:
        required_defs.append(("step", contract.step))
    for role, name in required_defs:
        if name not in declared_names:
            diagnostics.append(
                Diagnostic(
                    code="E005",
                    severity="error",
                    message=f"manifest {role} '{name}' was not found in {contract.model.name}",
                    path=contract.model,
                    hint=f"define '{name}' in {contract.model.name} or update '{role}' in quint-connect.json",
                )
            )
    for witness in contract.witnesses:
        if witness not in declared_names:
            diagnostics.append(
                Diagnostic(
                    code="E005",
                    severity="error",
                    message=f"declared witness '{witness}' was not found in {contract.model.name}",
                    path=contract.model,
                    hint=f"add `run {witness} = ...` in {contract.model.name} or remove it from 'witnesses'",
                )
            )
    for action_name in contract.actions:
        if contract.convention == "event":
            found = action_name in event_ops or action_name in declared_actions
        else:
            found = action_name in declared_actions
        if not found:
            diagnostics.append(
                Diagnostic(
                    code="E005",
                    severity="error",
                    message=f"declared action '{action_name}' was not found in {contract.model.name}",
                    path=contract.model,
                    hint=(
                        f'emit `{contract.action_field}: "{action_name}"` or define `action {action_name}` '
                        f"in {contract.model.name}"
                    ),
                )
            )
    return diagnostics


def _check_driver(contract: Contract, base: Path) -> list[Diagnostic]:
    driver = default_output(contract)
    manifest_arg = display_path(contract.manifest, base)
    if not driver.is_file():
        return [
            Diagnostic(
                code="W007",
                severity="warning",
                message=f"typed driver base {driver.name} has not been generated yet",
                path=driver,
                hint=f"run `pytest-quint-connect codegen {manifest_arg}` (ignore if using a hand-written QuintDriver)",
            )
        ]
    text = driver.read_text(encoding="utf-8")
    match = _FINGERPRINT_RE.search(text)
    expected = codegen_fingerprint(contract)
    if match is None or match.group(1) != expected:
        return [
            Diagnostic(
                code="E003",
                severity="error",
                message=f"generated driver {driver.name} is stale relative to {contract.model.name} / quint-connect.json",
                path=driver,
                hint=f"regenerate with `pytest-quint-connect codegen {manifest_arg}`",
            )
        ]
    return []


def _check_hygiene(contract: Contract) -> list[Diagnostic]:
    warnings: list[Diagnostic] = []
    if contract.convention == "event" and not contract.witnesses:
        warnings.append(
            Diagnostic(
                code="W001",
                severity="warning",
                message="contract declares zero witnesses",
                path=contract.manifest,
                hint="add 2-4 deterministic `run ...Test` witnesses for key edge cases",
            )
        )
    if not contract.mutant_specs:
        warnings.append(
            Diagnostic(
                code="W002",
                severity="warning",
                message="contract declares zero mutants",
                path=contract.manifest,
                hint="add at least 2 mutants so a vacuous driver cannot pass silently",
            )
        )
    else:
        undescribed = [mutant.name for mutant in contract.mutant_specs if not mutant.description]
        if undescribed:
            warnings.append(
                Diagnostic(
                    code="W003",
                    severity="warning",
                    message=f"mutant(s) missing a description: {', '.join(undescribed)}",
                    path=contract.manifest,
                    hint='use {"name": ..., "description": ...} so PR reports explain what each mutant breaks',
                )
            )
    if contract.bounds.n_traces == 0 or contract.bounds.max_steps < 4 or contract.bounds.max_samples < 10:
        warnings.append(
            Diagnostic(
                code="W004",
                severity="warning",
                message=(
                    f"weak exploration bounds (n_traces={contract.bounds.n_traces}, "
                    f"max_steps={contract.bounds.max_steps}, max_samples={contract.bounds.max_samples})"
                ),
                path=contract.manifest,
                hint="increase bounds (e.g. n_traces >= 5, max_steps >= 8, max_samples >= 50) for state-space coverage",
            )
        )
    if contract.sources and contract.attest is None:
        manifest_dir = contract.manifest.parent.resolve()
        external = [src for src in contract.sources if manifest_dir not in src.resolve().parents]
        if external:
            warnings.append(
                Diagnostic(
                    code="W005",
                    severity="warning",
                    message="sources point outside the contract directory, but 'attest' is not configured",
                    path=contract.manifest,
                    hint='add `"attest": {"package": "<pkg>", "source": "<src_dir>"}` to prevent testing an installed copy',
                )
            )
    return warnings


def audit_contract(
    manifest: Path,
    *,
    base: Path | None = None,
    typecheck: bool = False,
    tool: QuintTool | None = None,
) -> DoctorReport:
    """Run all static (and optional Quint typecheck) checks against one contract manifest."""
    resolved = manifest.resolve()
    root_base = (base or Path.cwd()).resolve()
    diagnostics: list[Diagnostic] = []
    try:
        contract = load_contract(resolved)
    except ContractError as error:
        diagnostics.append(
            Diagnostic(
                code="E001",
                severity="error",
                message=str(error),
                path=resolved,
                hint="fix the manifest schema or missing file paths in quint-connect.json",
            )
        )
        return DoctorReport(manifest=resolved, contract_name=None, diagnostics=tuple(diagnostics))

    try:
        contract.check_historical()
    except ContractError as error:
        diagnostics.append(
            Diagnostic(
                code="E002",
                severity="error",
                message=str(error),
                path=contract.historical or resolved,
                hint="update historical_sha256 or restore the historical model snapshot",
            )
        )

    model_files, import_warnings = _collect_model_graph(contract.model)
    diagnostics.extend(import_warnings)
    diagnostics.extend(_check_builtins(model_files))
    diagnostics.extend(_check_declarations(contract, model_files))
    diagnostics.extend(_check_driver(contract, root_base))
    diagnostics.extend(_check_hygiene(contract))

    if typecheck:
        if tool is None:
            diagnostics.append(
                Diagnostic(
                    code="E006",
                    severity="error",
                    message="typecheck requested without a resolved Quint tool",
                    path=contract.model,
                )
            )
        else:
            with scratch_directory("quint-doctor-") as logs:
                try:
                    run_quint(
                        [*tool.command, "typecheck", str(contract.model)],
                        logs / "typecheck.log",
                        cwd=contract.directory,
                    )
                except QuintError as error:
                    diagnostics.append(
                        Diagnostic(
                            code="E006",
                            severity="error",
                            message=f"Quint typecheck failed: {error}",
                            path=contract.model,
                            hint=f"run `pytest-quint-connect typecheck {display_path(resolved, root_base)}` for details",
                        )
                    )

    return DoctorReport(manifest=resolved, contract_name=contract.name, diagnostics=tuple(diagnostics))


def format_report(reports: list[DoctorReport], *, base: Path, as_json: bool = False, strict: bool = False) -> str:
    """Format doctor findings for humans or JSON consumers."""
    if as_json:
        payload = {
            "ok": all(report.ok(strict=strict) for report in reports),
            "strict": strict,
            "contracts": [report.as_json(base) for report in reports],
        }
        return json.dumps(payload, indent=2) + "\n"

    lines: list[str] = []
    for report in reports:
        label = report.contract_name or display_path(report.manifest, base)
        status = "OK" if report.ok(strict=strict) else "FAIL"
        lines.append(
            f"[{status}] {label} ({display_path(report.manifest, base)}) — "
            f"{len(report.errors)} error(s), {len(report.warnings)} warning(s)"
        )
        for item in report.diagnostics:
            loc = display_path(item.path, base)
            if item.line is not None:
                loc = f"{loc}:{item.line}"
            lines.append(f"  {item.severity.upper():7s} {item.code} {loc}: {item.message}")
            if item.hint:
                lines.append(f"          hint: {item.hint}")
    return "\n".join(lines) + ("\n" if lines else "")
