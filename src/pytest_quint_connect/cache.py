"""Content-addressed trace cache, transitive Quint import hashing, and proof fingerprints."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _dist_version
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .contract import Contract, display_path
from .itf import ItfError, load_trace

if TYPE_CHECKING:
    from .quint import Generation, QuintTool

__all__ = [
    "cached_quint_version",
    "file_lock",
    "load_cached_generation",
    "model_files",
    "prior_passing_contract",
    "proof_fingerprint",
    "proof_inputs",
    "store_cached_generation",
    "trace_cache_key",
]

_CACHE_SCHEMA_VERSION = 1
_PROOF_SCHEMA_VERSION = 1
_ACCEPTED_STATUS = {"ok", "passed"}
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT = re.compile(r"//[^\n]*")
_QUINT_IMPORT = re.compile(r'\b(?:import|export)\b[^;\n]*?\bfrom\s+"([^"]+)"')

_MEMORY_VERSIONS: dict[tuple[str, int, int], str] = {}


def _strip_quint_comments(source: str) -> str:
    return _LINE_COMMENT.sub("", _BLOCK_COMMENT.sub("", source))


def _resolve_import_path(base_dir: Path, spec: str) -> Path | None:
    """Resolve a local Quint ``from "..."`` import relative to ``base_dir``, or None if non-local/missing."""
    raw = base_dir / spec
    for candidate in (raw, raw.with_suffix(".qnt")):
        if candidate.is_file():
            return candidate.resolve()
    return None


def model_files(model: Path) -> tuple[Path, ...]:
    """Return ``(model, *sorted_transitive_imports)`` for a Quint model file.

    Follows local ``import ... from "..."`` and ``export ... from "..."`` paths recursively
    with cycle protection so hashes cover every local module the model depends on.
    """
    root = model.resolve()
    visited: set[Path] = {root}
    imported: list[Path] = []
    queue: list[Path] = [root]
    while queue:
        current = queue.pop(0)
        try:
            text = current.read_text(encoding="utf-8")
        except OSError:
            continue
        cleaned = _strip_quint_comments(text)
        for spec in _QUINT_IMPORT.findall(cleaned):
            resolved = _resolve_import_path(current.parent, spec)
            if resolved is not None and resolved not in visited:
                visited.add(resolved)
                imported.append(resolved)
                queue.append(resolved)
    imported.sort(key=lambda item: item.as_posix())
    return (root, *imported)


def _normalized_bytes(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(_normalized_bytes(path)).hexdigest()


def trace_cache_key(contract: Contract, quint_version: str, *, tool_id: str | None = None) -> str:
    """Content-addressed key for ``contract`` trace generation under ``quint_version``."""
    digest = hashlib.sha256()
    files = model_files(contract.model)
    payload: dict[str, Any] = {
        "schema": _CACHE_SCHEMA_VERSION,
        "quint_version": quint_version,
        "tool_id": tool_id or f"bundled:{quint_version}",
        "module": contract.module,
        "init": contract.init,
        "step": contract.step,
        "invariant": contract.invariant,
        "bounds": {
            "seed": contract.bounds.seed,
            "max_samples": contract.bounds.max_samples,
            "max_steps": contract.bounds.max_steps,
            "n_traces": contract.bounds.n_traces,
        },
        "witnesses": list(contract.witnesses),
        "mbt": contract.mbt,
        "backend": contract.backend,
        "convention": contract.convention,
        "event": contract.event,
        "action_field": contract.action_field,
        "observe": list(contract.observe),
        "observe_single": contract.observe_single,
        "historical_sha256": contract.historical_sha256,
        "models": [[display_path(path, contract.directory), _sha256_file(path)] for path in files],
    }
    digest.update(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return digest.hexdigest()


def proof_inputs(contract: Contract, *, extra_files: Iterable[Path] = ()) -> list[Path]:
    """Return every file whose contents can change the outcome of ``contract``."""
    seen: dict[Path, None] = {}

    def add(path: Path) -> None:
        resolved = path.resolve()
        if resolved.is_file():
            seen[resolved] = None

    add(contract.manifest)
    for path in model_files(contract.model):
        add(path)
    if contract.historical is not None:
        add(contract.historical)
    for path in contract.sources:
        add(path)
    if contract.directory.is_dir():
        for py_file in sorted(contract.directory.glob("*.py")):
            add(py_file)
    for extra in extra_files:
        add(extra)
    return sorted(seen, key=lambda item: display_path(item, contract.root))


def _package_version() -> str:
    try:
        return _dist_version("pytest-quint-connect")
    except PackageNotFoundError:
        return "0+unknown"


def proof_fingerprint(
    contract: Contract,
    *,
    package_version: str | None = None,
    mutant_mode: str = "full",
    extra_files: Iterable[Path] = (),
) -> tuple[str, dict[str, str]]:
    """Deterministic proof digest covering model graph, manifest, sources, and drivers."""
    files = proof_inputs(contract, extra_files=extra_files)
    file_hashes = {display_path(path, contract.root): _sha256_file(path) for path in files}
    payload: dict[str, Any] = {
        "schema": _PROOF_SCHEMA_VERSION,
        "package_version": package_version or _package_version(),
        "quint_version": contract.quint_version,
        "mutant_mode": mutant_mode,
        "contract": contract.name,
        "attest": (
            {"package": contract.attest.package, "source": display_path(contract.attest.source, contract.root)}
            if contract.attest is not None
            else None
        ),
        "files": file_hashes,
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return digest, file_hashes


def _version_cache_path(cache_root: Path) -> Path:
    return cache_root / "versions.json"


def cached_quint_version(executable: Path, cache_root: Path, resolver: Callable[[], str]) -> str:
    """Cache ``quint --version`` by executable path, mtime_ns, and byte size."""
    resolved = executable.resolve()
    stat = resolved.stat()
    mem_key = (str(resolved), stat.st_mtime_ns, stat.st_size)
    if mem_key in _MEMORY_VERSIONS:
        return _MEMORY_VERSIONS[mem_key]
    disk_key = f"{resolved}|{stat.st_mtime_ns}|{stat.st_size}"
    store_path = _version_cache_path(cache_root)
    disk: dict[str, str] = {}
    if store_path.is_file():
        try:
            loaded = json.loads(store_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                disk = {str(k): str(v) for k, v in loaded.items()}
        except (OSError, json.JSONDecodeError):
            disk = {}
    if disk_key in disk:
        version = disk[disk_key]
        _MEMORY_VERSIONS[mem_key] = version
        return version
    version = resolver()
    _MEMORY_VERSIONS[mem_key] = version
    disk[disk_key] = version
    try:
        cache_root.mkdir(parents=True, exist_ok=True)
        tmp = store_path.with_name(f"versions.{os.getpid()}.{uuid.uuid4().hex}.tmp")
        tmp.write_text(json.dumps(disk, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, store_path)
    except OSError:
        pass
    return version


@contextmanager
def file_lock(lock_path: Path, *, timeout: float = 300.0, stale_after: float = 600.0) -> Iterator[None]:
    """Cross-platform exclusive lock file using atomic ``O_CREAT | O_EXCL``."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    fd: int | None = None
    while fd is None:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
            os.close(fd)
        except FileExistsError:
            try:
                age = time.time() - lock_path.stat().st_mtime
                if age > stale_after:
                    lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError(f"timed out waiting for lock {lock_path}") from None
            time.sleep(0.05)
    try:
        yield
    finally:
        lock_path.unlink(missing_ok=True)


def _expected_cases(contract: Contract) -> list[str]:
    return [f"witness-{name}" for name in contract.witnesses] + [
        f"sample-{index}" for index in range(contract.bounds.n_traces)
    ]


def _copy_directory_contents(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.name == "meta.json":
            continue
        if item.is_file():
            shutil.copyfile(item, dst / item.name)


def load_cached_generation(
    cache_root: Path,
    key: str,
    output: Path,
    contract: Contract,
    tool: QuintTool,
    *,
    preserve_existing_output: bool = False,
) -> Generation | None:
    """Restore cached ITF traces for ``key`` into ``output`` if complete and valid."""
    from .quint import Generation

    entry = cache_root / "traces" / key
    meta_path = entry / "meta.json"
    if not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(meta, dict):
        return None
    trace_map = meta.get("traces")
    commands = meta.get("commands")
    if not isinstance(trace_map, dict) or not isinstance(commands, list):
        return None
    expected = _expected_cases(contract)
    if set(trace_map.keys()) != set(expected):
        return None
    for case in expected:
        filename = trace_map.get(case)
        if not isinstance(filename, str):
            return None
        cached_trace = entry / filename
        if not cached_trace.is_file():
            return None
        try:
            loaded = load_trace(cached_trace)
        except ItfError:
            return None
        if loaded.status not in _ACCEPTED_STATUS:
            return None

    if preserve_existing_output and all((output / str(trace_map[case])).is_file() for case in expected):
        traces = {case: output / str(trace_map[case]) for case in expected}
        return Generation(output, traces, commands=commands, quint=tool, source="cached", cache_key=key)

    _copy_directory_contents(entry, output)
    traces = {case: output / str(trace_map[case]) for case in expected}
    return Generation(output, traces, commands=commands, quint=tool, source="cached", cache_key=key)


def store_cached_generation(cache_root: Path, key: str, generation: Generation) -> None:
    """Atomically store ``generation`` traces and logs under ``cache_root/traces/<key>``."""
    traces_root = cache_root / "traces"
    traces_root.mkdir(parents=True, exist_ok=True)
    target = traces_root / key
    if (target / "meta.json").is_file():
        return
    staging = traces_root / f"{key}.{os.getpid()}.{uuid.uuid4().hex}.partial"
    try:
        staging.mkdir(parents=True, exist_ok=True)
        for item in generation.directory.iterdir():
            if item.is_file():
                shutil.copyfile(item, staging / item.name)
        meta = {
            "schema": _CACHE_SCHEMA_VERSION,
            "commands": generation.commands,
            "traces": {case: path.name for case, path in generation.traces.items()},
        }
        (staging / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        try:
            staging.rename(target)
        except OSError:
            # Another concurrent process populated the same content-addressed directory first.
            shutil.rmtree(staging, ignore_errors=True)
    except OSError:
        shutil.rmtree(staging, ignore_errors=True)


def prior_passing_contract(
    receipt_source: Path | dict[str, Any],
    contract_name: str,
    expected_fingerprint: str,
) -> dict[str, Any] | None:
    """Return the verified contract entry from ``receipt_source`` when it provably matches ``expected_fingerprint``.

    Only a complete ``passed`` receipt in ``generate-and-replay`` mode is eligible.
    """
    if isinstance(receipt_source, dict):
        data: Any = receipt_source
    else:
        if not receipt_source.is_file():
            return None
        try:
            data = json.loads(receipt_source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
    if not isinstance(data, dict):
        return None
    if data.get("status") != "passed" or data.get("mode") != "generate-and-replay":
        return None
    for entry in data.get("contracts", []):
        if not isinstance(entry, dict) or entry.get("name") != contract_name:
            continue
        if entry.get("proof_fingerprint") != expected_fingerprint:
            return None
        tests = entry.get("tests")
        if not isinstance(tests, list) or not tests:
            return None
        if all(
            isinstance(test, dict) and test.get("complete") is True and not test.get("not_passed") for test in tests
        ):
            return entry
    return None
