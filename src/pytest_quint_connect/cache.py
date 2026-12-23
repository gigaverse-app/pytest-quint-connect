"""Content-addressed trace cache, transitive Quint import hashing, and proof fingerprints."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import sys
import sysconfig
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from functools import cache
from importlib.machinery import all_suffixes
from importlib.metadata import Distribution, PackageNotFoundError, distributions
from importlib.metadata import version as _dist_version
from pathlib import Path
from types import FunctionType
from typing import TYPE_CHECKING, Any, Literal

from .contract import Contract, display_path, hash_files, sha256_file, walk_files

if TYPE_CHECKING:
    from .quint import Generation, QuintTool

__all__ = [
    "MutantMode",
    "RuntimeInputs",
    "cached_quint_version",
    "file_lock",
    "installed_distributions",
    "ir_cache_key",
    "load_cached_generation",
    "load_cached_ir",
    "load_session_generation",
    "merge_runtime_inputs",
    "model_files",
    "prior_passing_contract",
    "proof_fingerprint",
    "proof_inputs",
    "runtime_inputs_id",
    "store_cached_generation",
    "store_cached_ir",
    "trace_cache_key",
    "write_session_stamp",
]

MutantMode = Literal["full", "fast"]

_CACHE_SCHEMA_VERSION = 3
_IR_CACHE_SCHEMA_VERSION = 1
_PROOF_SCHEMA_VERSION = 1
_RUNTIME_INPUTS_SCHEMA_VERSION = 1
_SESSION_STAMP = ".quint-session.json"
_SKIP_PY_DIRS = frozenset({"__pycache__", ".artifacts", ".git", ".pytest_cache", ".mypy_cache", ".venv", "venv"})
_COMMENT_OR_STRING = re.compile(r'("(?:\\.|[^"\\])*")|(/\*[\s\S]*?\*/)|(//[^\n]*)')
_QUINT_IMPORT = re.compile(r'\b(?:import|export)\b[^;]*?\bfrom\s+"([^"]+)"')

_MEMORY_VERSIONS: dict[tuple[str, int, int], str] = {}


def _strip_quint_comments(source: str) -> str:
    return _COMMENT_OR_STRING.sub(lambda m: m.group(1) if m.group(1) is not None else "", source)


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
    queue: deque[Path] = deque([root])
    while queue:
        current = queue.popleft()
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


def _expected_trace_cases(contract: Contract) -> list[str]:
    return [case_id for case_id in contract.case_ids() if case_id.startswith(("witness-", "sample-"))]


QUESTION_EVALUATOR = Path(__file__).resolve().parent / "toolchain/questions.cjs"


def trace_cache_key(contract: Contract, quint_version: str, *, tool_id: str | None = None) -> str:
    """Content-addressed key for ``contract`` trace generation under ``quint_version``."""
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
        "models": hash_files(files, contract.directory, normalize_newlines=True),
    }
    if contract.questions:
        payload["questions"] = {name: (q.setup, q.ask, q.unit) for name, q in contract.questions.items()}
        payload["evaluator"] = sha256_file(QUESTION_EVALUATOR, normalize_newlines=True)
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def ir_cache_key(contract: Contract, quint_version: str, *, tool_id: str | None = None) -> str:
    """Content-addressed key for ``quint compile --target json --flatten=false`` IR."""
    files = model_files(contract.model)
    payload: dict[str, Any] = {
        "schema": _IR_CACHE_SCHEMA_VERSION,
        "quint_version": quint_version,
        "tool_id": tool_id or f"bundled:{quint_version}",
        "module": contract.module,
        "models": hash_files(files, contract.directory, normalize_newlines=True),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _ir_digest(ir: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(ir, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def load_cached_ir(cache_root: Path, key: str) -> dict[str, Any] | None:
    """Return cached Quint JSON IR for ``key`` after SHA-256 integrity verification, or None on miss."""
    data = _read_json_dict(cache_root / "ir" / f"{key}.json")
    if data is None or data.get("schema") != _IR_CACHE_SCHEMA_VERSION:
        return None
    ir = data.get("ir")
    expected = data.get("sha256")
    if not isinstance(ir, dict) or not isinstance(expected, str):
        return None
    if _ir_digest(ir) != expected:
        return None
    return ir


def store_cached_ir(cache_root: Path, key: str, ir: dict[str, Any]) -> None:
    """Atomically store compiled Quint JSON IR under ``cache_root/ir/<key>.json``."""
    ir_root = cache_root / "ir"
    try:
        ir_root.mkdir(parents=True, exist_ok=True)
        target = ir_root / f"{key}.json"
        envelope = {"schema": _IR_CACHE_SCHEMA_VERSION, "sha256": _ir_digest(ir), "ir": ir}
        tmp = ir_root / f".ir-{uuid.uuid4().hex[:8]}.tmp"
        tmp.write_text(json.dumps(envelope, separators=(",", ":")) + "\n", encoding="utf-8")
        os.replace(tmp, target)
    except OSError:
        pass


def proof_inputs(contract: Contract, *, extra_files: Iterable[Path] = ()) -> list[Path]:
    """Return every file whose contents can change the outcome of ``contract``."""
    seen: dict[Path, None] = {}

    def add(path: Path) -> None:
        resolved = path.resolve()
        if resolved.is_file():
            seen[resolved] = None

    for path in contract.provenance_files():
        add(path)
    for path in model_files(contract.model):
        add(path)
    if contract.directory.is_dir():
        for py_file in walk_files(
            contract.directory,
            predicate=lambda entry: entry.suffix == ".py" and entry.is_file(),
            skip_dirs=_SKIP_PY_DIRS,
        ):
            add(py_file)
    # Include ancestor pytest conftest files up to contract.root so fixture edits invalidate proofs.
    root_resolved = contract.root.resolve()
    parent = contract.directory.resolve().parent
    while parent == root_resolved or root_resolved in parent.parents:
        try:
            for entry in parent.iterdir():
                if entry.stem == "conftest" and entry.suffix == ".py":
                    add(entry)
        except OSError:
            pass
        if parent == root_resolved or parent == parent.parent:
            break
        parent = parent.parent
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
    mutant_mode: MutantMode = "full",
    extra_files: Iterable[Path] = (),
) -> tuple[str, dict[str, str]]:
    """Deterministic proof digest covering model graph, manifest, sources, and drivers."""
    files = proof_inputs(contract, extra_files=extra_files)
    file_hashes = hash_files(files, contract.root, normalize_newlines=True)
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
    if contract.questions:
        payload["evaluator"] = sha256_file(QUESTION_EVALUATOR, normalize_newlines=True)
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
        tmp = store_path.with_name(f".ver-{uuid.uuid4().hex[:8]}.tmp")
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
    acquired = False
    while not acquired:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, f"{os.getpid()}\n".encode("ascii"))
            finally:
                os.close(fd)
            acquired = True
        except PermissionError:
            # On Windows, O_CREAT | O_EXCL can raise WinError 5 (PermissionError) while
            # another process is closing or unlinking the lock file.
            if os.name != "nt":
                raise
            if time.monotonic() >= deadline:
                raise TimeoutError(f"timed out waiting for lock {lock_path}") from None
            time.sleep(0.05)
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
        for _ in range(5):
            try:
                lock_path.unlink(missing_ok=True)
                break
            except PermissionError:
                if os.name != "nt":
                    raise
                time.sleep(0.02)


def _copy_directory_contents(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.name in ("meta.json", _SESSION_STAMP):
            continue
        if item.is_file():
            shutil.copyfile(item, dst / item.name)


def _read_json_dict(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _answers(meta: dict[str, Any], contract: Contract) -> dict[str, Any] | None:
    if not contract.questions:
        return {}
    answers = meta.get("answers")
    if (
        not isinstance(answers, dict)
        or answers.keys() != contract.questions.keys()
        or _ir_digest(answers) != meta.get("answers_sha256")
    ):
        return None
    return answers


def load_cached_generation(
    cache_root: Path,
    key: str,
    output: Path,
    contract: Contract,
    tool: QuintTool,
    *,
    preserve_existing_output: bool = False,
) -> Generation | None:
    """Restore cached ITF traces for ``key`` into ``output`` after SHA-256 integrity verification."""
    from .quint import Generation

    entry = cache_root / "traces" / key
    meta = _read_json_dict(entry / "meta.json")
    if meta is None or meta.get("schema") != _CACHE_SCHEMA_VERSION:
        return None
    answers = _answers(meta, contract)
    if answers is None:
        return None
    trace_map = meta.get("traces")
    trace_sha256 = meta.get("trace_sha256")
    commands = meta.get("commands")
    if not isinstance(trace_map, dict) or not isinstance(trace_sha256, dict) or not isinstance(commands, list):
        return None
    expected = _expected_trace_cases(contract)
    if set(trace_map.keys()) != set(expected) or set(trace_sha256.keys()) != set(expected):
        return None
    for case in expected:
        filename = trace_map.get(case)
        expected_sha = trace_sha256.get(case)
        if not isinstance(filename, str) or not isinstance(expected_sha, str):
            return None
        cached_trace = entry / filename
        if not cached_trace.is_file():
            return None
        try:
            if sha256_file(cached_trace) != expected_sha:
                return None
        except OSError:
            return None

    if preserve_existing_output and all((output / str(trace_map[case])).is_file() for case in expected):
        traces = {case: output / str(trace_map[case]) for case in expected}
        return Generation(
            output, traces, commands=commands, answers=answers, quint=tool, source="cached", cache_key=key
        )

    _copy_directory_contents(entry, output)
    traces = {case: output / str(trace_map[case]) for case in expected}
    return Generation(output, traces, commands=commands, answers=answers, quint=tool, source="cached", cache_key=key)


def store_cached_generation(cache_root: Path, key: str, generation: Generation, *, replace: bool = False) -> None:
    """Atomically store ``generation`` traces, logs, and per-trace SHA-256 digests under ``cache_root``.

    When ``replace`` is true (called under the cache key lock after an integrity miss), an existing
    corrupted or stale entry at ``key`` is moved aside and replaced so the cache self-heals.
    """
    traces_root = cache_root / "traces"
    traces_root.mkdir(parents=True, exist_ok=True)
    target = traces_root / key
    if not replace and (target / "meta.json").is_file():
        return
    staging = traces_root / f".p-{uuid.uuid4().hex[:8]}"
    try:
        staging.mkdir(parents=True, exist_ok=True)
        for item in generation.directory.iterdir():
            if item.is_file() and item.name != _SESSION_STAMP:
                shutil.copyfile(item, staging / item.name)
        meta = {
            "schema": _CACHE_SCHEMA_VERSION,
            "commands": generation.commands,
            "answers": generation.answers,
            "answers_sha256": _ir_digest(generation.answers),
            "traces": {case: path.name for case, path in generation.traces.items()},
            "trace_sha256": {case: sha256_file(path) for case, path in generation.traces.items()},
        }
        (staging / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        if replace and target.exists():
            stale = traces_root / f".s-{uuid.uuid4().hex[:8]}"
            try:
                target.rename(stale)
                shutil.rmtree(stale, ignore_errors=True)
            except OSError:
                shutil.rmtree(target, ignore_errors=True)
        try:
            staging.rename(target)
        except OSError:
            # Another concurrent process populated the same content-addressed directory first.
            shutil.rmtree(staging, ignore_errors=True)
    except OSError:
        shutil.rmtree(staging, ignore_errors=True)


def write_session_stamp(output: Path, generation: Generation, *, run_uid: str) -> None:
    """Stamp ``output`` with the xdist ``run_uid`` so peer workers reuse it without regenerating."""
    stamp = {
        "run_uid": run_uid,
        "cache_key": generation.cache_key,
        "source": generation.source,
        "commands": generation.commands,
        "answers": generation.answers,
        "answers_sha256": _ir_digest(generation.answers),
        "traces": {case: path.name for case, path in generation.traces.items()},
    }
    tmp = output / f".qs-{uuid.uuid4().hex[:8]}.tmp"
    tmp.write_text(json.dumps(stamp, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, output / _SESSION_STAMP)


def load_session_generation(
    output: Path,
    contract: Contract,
    tool: QuintTool,
    *,
    run_uid: str,
    key: str,
) -> Generation | None:
    """Reuse ``output`` if another worker in the same xdist ``run_uid`` already generated it."""
    from .quint import Generation

    stamp = _read_json_dict(output / _SESSION_STAMP)
    if stamp is None or stamp.get("run_uid") != run_uid or stamp.get("cache_key") != key:
        return None
    answers = _answers(stamp, contract)
    if answers is None:
        return None
    trace_map = stamp.get("traces")
    commands = stamp.get("commands")
    source = stamp.get("source")
    if not isinstance(trace_map, dict) or not isinstance(commands, list) or source not in ("generated", "cached"):
        return None
    expected = _expected_trace_cases(contract)
    if set(trace_map.keys()) != set(expected):
        return None
    traces: dict[str, Path] = {}
    for case in expected:
        filename = trace_map.get(case)
        if not isinstance(filename, str):
            return None
        path = output / filename
        if not path.is_file():
            return None
        traces[case] = path
    return Generation(output, traces, commands=commands, answers=answers, quint=tool, source=source, cache_key=key)


def prior_passing_contract(
    receipt_source: Path | dict[str, Any],
    contract_name: str,
    expected_fingerprint: str,
    *,
    required_tests: Iterable[str] = (),
) -> dict[str, Any] | None:
    """Return the verified contract entry from ``receipt_source`` when it provably matches ``expected_fingerprint``.

    Only a complete ``passed`` receipt in ``generate-and-replay`` mode is eligible. When
    ``required_tests`` is given, every listed test nodeid must also appear as complete and passing.
    """
    data = receipt_source if isinstance(receipt_source, dict) else _read_json_dict(receipt_source)
    if data is None:
        return None
    if data.get("status") != "passed" or data.get("mode") != "generate-and-replay":
        return None
    required = set(required_tests)
    for entry in data.get("contracts", []):
        if not isinstance(entry, dict) or entry.get("name") != contract_name:
            continue
        if entry.get("proof_fingerprint") != expected_fingerprint:
            return None
        tests = entry.get("tests")
        if not isinstance(tests, list) or not tests:
            return None
        passing_tests: set[str] = set()
        for test in tests:
            if not (isinstance(test, dict) and test.get("complete") is True and not test.get("not_passed")):
                return None
            nodeid = test.get("test")
            if isinstance(nodeid, str):
                passing_tests.add(nodeid)
        if required and not required.issubset(passing_tests):
            return None
        return entry
    return None


@cache
def _interpreter_directories() -> tuple[Path, ...]:
    """Where Python keeps its own modules and console scripts; never a whole prefix, which may hold a checkout."""
    names = ("stdlib", "platstdlib", "scripts")
    found = [Path(path) for name in names if (path := sysconfig.get_path(name))]
    return tuple(path.resolve() for path in (*found, Path(sys.base_exec_prefix) / "DLLs"))


def _is_installed(path: Path) -> bool:
    """Whether ``path`` belongs to Python or an installed distribution, which versions identify instead of hashes."""
    if "site-packages" in path.parts or "dist-packages" in path.parts:
        return True
    return any(path.is_relative_to(directory) for directory in _interpreter_directories())


def _module_file(module: object) -> str | None:
    """The file ``module`` was loaded from, read without triggering a lazy module's import."""
    try:
        file = object.__getattribute__(module, "__dict__").get("__file__")
    except (AttributeError, TypeError):
        file = None
    if isinstance(file, str):
        return file
    # A module may replace itself in sys.modules with an instance of a class it defines.
    methods = (value for value in vars(type(module)).values() if isinstance(value, FunctionType))
    sources = (method.__code__.co_filename for method in methods)
    return next((source for source in sources if not source.startswith("<")), None)


def _distribution_identity(distribution: Distribution) -> str | None:
    """What a change to this installed distribution changes, or None when its files are recorded one by one."""
    if not _is_installed(Path(str(distribution.locate_file(""))).resolve()):
        return None  # metadata beside the source in a checkout
    try:
        identity = f"{distribution.name}=={distribution.version}"
    except (AttributeError, KeyError, OSError, TypeError):
        return "unreadable"  # a half-removed installation has no metadata
    direct = distribution.read_text("direct_url.json")
    if direct is None:
        return identity
    try:
        if json.loads(direct).get("dir_info", {}).get("editable"):
            return None
    except (ValueError, AttributeError):
        pass
    # Installed from a directory, archive or repository (`pip install .`, tox): the version need not change with the
    # code, so identify it by its files' hashes. Files outside the package directory embed this environment's path.
    rows = [row.rsplit(",", 2) for row in (distribution.read_text("RECORD") or "").splitlines()]
    hashed = [row[:2] for row in rows if len(row) == 3 and row[1] and not row[0].startswith(("..", "/"))]
    return json.dumps([identity, sorted(row for row in hashed if ".dist-info/" not in row[0])])


def installed_distributions() -> str:
    """A digest of every installed distribution: its version, or its content when it was not installed from an index."""
    found = {identity for item in distributions() if (identity := _distribution_identity(item)) is not None}
    return hashlib.sha256("\n".join(sorted(found)).encode("utf-8")).hexdigest()


def runtime_inputs_id(evidence: dict[str, Any]) -> str:
    """The key of ``evidence`` in a receipt's ``runtime_inputs``: a digest of its content."""
    return hashlib.sha256(json.dumps(evidence, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def merge_runtime_inputs(found: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Unite what several processes of one run loaded, keeping different environments apart.

    A path recorded with two hashes becomes null: no single content was tested, so it never matches again.
    """
    merged: list[dict[str, Any]] = []
    for evidence in found:
        environment = {key: value for key, value in evidence.items() if key not in ("files", "folders")}
        same = next((item for item in merged if all(item[key] == value for key, value in environment.items())), None)
        if same is None:
            merged.append(environment | {key: dict(evidence[key]) for key in ("files", "folders")})
            continue
        for key in ("files", "folders"):
            for path, digest in evidence[key].items():
                same[key][path] = digest if same[key].get(path, digest) == digest else None
    return merged


class RuntimeInputs:
    """The code and environment one pytest process ran with: recorded in a receipt, compared before a skip.

    Code counts as an input wherever it lies unless it was installed: installed distributions are identified by
    version, everything else file by file. ``started_ns`` is when the session began: a file modified later may
    not hold the code that ran, so it is recorded with a null hash, which never matches.
    """

    def __init__(self, rootdir: Path, artifacts: Path, *, started_ns: int, options: dict[str, str]) -> None:
        start = rootdir.resolve()
        self.root = next((path for path in (start, *start.parents) if (path / ".git").exists()), start)
        self.artifacts = artifacts.resolve()
        self.started_ns = started_ns
        self.options = options
        self._files: dict[str, Path | None] = {}
        self._environment: dict[str, Any] | None = None

    def environment(self) -> dict[str, Any]:
        """The interpreter, installed distributions and project options, as they were when first asked."""
        if self._environment is None:
            self._environment = {
                "schema": _RUNTIME_INPUTS_SCHEMA_VERSION,
                "python": f"{platform.python_implementation()} {platform.python_version()}",
                "platform": sysconfig.get_platform(),
                "distributions": installed_distributions(),
                "options": self.options,
            }
        return self._environment

    def observe(self, modules: Iterable[object]) -> set[Path]:
        """Remember the files ``modules`` were loaded from; return those that are not installed code."""
        observed = set()
        for module in tuple(modules):
            name = _module_file(module)
            if name is None:
                continue
            if name not in self._files:
                path = Path(name).resolve()
                # An imported archive's members have paths below the archive file.
                path = next((item for item in (path, *path.parents) if item.is_file()), path)
                generated = name.startswith("<") or path.is_relative_to(self.artifacts)
                self._files[name] = None if generated or _is_installed(path) else path
            file = self._files[name]
            if file is not None:
                observed.add(file)
        return observed

    def evidence(self, *, extra: Iterable[Path] = (), stable: Iterable[Path] = ()) -> dict[str, Any]:
        """What this process used. ``extra`` files count too; ``stable`` ones only if they changed during the run."""
        used = {path for path in self._files.values() if path is not None} | {path.resolve() for path in extra}
        files = {display_path(path, self.root): self._digest(path) for path in sorted(used)}
        files.update({display_path(path, self.root): None for path in stable if self._changed_during_run(path)})
        folders = {display_path(path, self.root): _importable(path) for path in sorted({item.parent for item in used})}
        return self.environment() | {"files": files, "folders": folders}

    def mismatch(self, evidence: object, used: Iterable[Path], modules: Mapping[str, object]) -> str | None:
        """Why ``evidence`` does not describe this session, or None when it does.

        ``used`` are files this session certainly uses for the contract. ``modules`` are all it has loaded, other
        contracts' included, so one that ``evidence`` lacks counts only if the earlier run had the same module name.
        """
        if not isinstance(evidence, dict) or evidence.get("schema") != _RUNTIME_INPUTS_SCHEMA_VERSION:
            return "its runtime inputs are missing or in an unknown format"
        files, folders, options = (evidence.get(key) for key in ("files", "folders", "options"))
        if not (isinstance(files, dict) and files and isinstance(folders, dict) and isinstance(options, dict)):
            return "its runtime inputs are incomplete"
        current = self.environment()
        for key, label in (("python", "Python"), ("platform", "the platform")):
            if evidence.get(key) != current[key]:
                return f"{label} changed from {evidence.get(key)} to {current[key]}"
        if evidence.get("distributions") != current["distributions"]:
            return "the installed distributions changed"
        for option in sorted({*options, *self.options}):
            if options.get(option) != self.options.get(option):
                return f"the option --{option.replace('_', '-')} changed"
        for name, digest in files.items():
            path = self.root / name
            if digest is None:
                return f"{name} changed while the earlier run used it"
            if not path.is_file():
                return f"{name} is missing"
            if self._digest(path) != digest:
                return f"{name} changed"
        for path in sorted({*used, *self._same_names(files, modules)}):
            if (name := display_path(path, self.root)) not in files:
                return f"{name} is new: the earlier run did not load it"
        for name, digest in folders.items():
            if digest is None or _importable(self.root / name) != digest:
                return f"the modules in {name}/ changed"
        return None

    def _same_names(self, files: Iterable[str], modules: Mapping[str, object]) -> set[Path]:
        """The files of those ``modules`` whose names could also name one of ``files``."""
        stems = [Path(file).with_suffix("").as_posix().removesuffix("/__init__") for file in files]
        names = {stem.split("/", depth)[-1] for stem in stems for depth in range(stem.count("/") + 1)}
        # Each directory may have its own conftest.py; ``used`` holds the ones that apply.
        names.discard("conftest")
        return self.observe(module for name, module in modules.items() if name.replace(".", "/") in names)

    def _changed_during_run(self, path: Path) -> bool:
        try:
            return path.stat().st_mtime_ns > self.started_ns
        except OSError:
            return True

    def _digest(self, path: Path) -> str | None:
        """The file's hash, or None when it cannot be read or may differ from what this process loaded."""
        if self._changed_during_run(path):
            return None
        try:
            return sha256_file(path, normalize_newlines=path.suffix in (".py", ".ini", ".toml", ".cfg"))
        except OSError:
            return None


def _importable(directory: Path) -> str | None:
    """A digest of the names importable from ``directory``: a new one can shadow a module or be discovered."""
    suffixes = tuple(all_suffixes())
    try:
        with os.scandir(directory) as entries:
            names = [
                entry.name
                for entry in entries
                if entry.name.endswith(suffixes)
                or (entry.is_dir() and os.path.isfile(os.path.join(entry.path, "__init__.py")))
            ]
    except OSError:
        return None
    return hashlib.sha256("\n".join(sorted(names)).encode("utf-8")).hexdigest()
