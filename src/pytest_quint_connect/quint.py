"""Find the pinned Quint CLI and generate ITF traces with it."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from .cache import (
    QUESTION_EVALUATOR,
    _strip_quint_comments,
    cached_quint_version,
    file_lock,
    load_cached_generation,
    load_session_generation,
    model_files,
    store_cached_generation,
    trace_cache_key,
    write_session_stamp,
)
from .contract import Contract, is_answer
from .itf import ItfError, QList, decode, load_trace

__all__ = ["Generation", "GenerationSource", "QuintError", "QuintTool", "generate", "resolve_quint"]

GenerationSource = Literal["generated", "cached"]

TOOLCHAIN = Path(__file__).resolve().parent / "toolchain"
_ACCEPTED_STATUS = {"ok", "passed"}
# An `invariant NAME` definition. A model that only uses `invariant` as a name can match too, which costs one more run.
_INVARIANT_DEFINITION = re.compile(r"\binvariant\s+([A-Za-z_][\w:]*)")
_VIOLATED_INVARIANT = re.compile(r"(?m)^\s*\u274c (.+?)\s*$")
# QNT101 for a definition or parameter that reuses a Quint built-in name (`next`, `assign`, `head`, ...).
_BUILTIN_REDEFINED = re.compile(r"Built-in name '([^']+)' is redefined")


class QuintError(RuntimeError):
    """Quint is missing, has the wrong version, failed, or generated no usable trace."""

    answers: dict[str, dict[str, Any]] | None = None


@dataclass(frozen=True)
class QuintTool:
    executable: Path
    version: str
    prefix: tuple[str, ...] = ()

    @property
    def command(self) -> list[str]:
        """How to start Quint: ``[executable]``, or ``[node, cli.js]`` in place of a Windows npm shim."""
        return list(self.prefix) if self.prefix else [str(self.executable)]


def _launcher(executable: Path) -> tuple[str, ...]:
    """Run npm's Windows ``quint.cmd`` shim as ``node cli.js``.

    ``cmd.exe`` would otherwise reinterpret ``|``, ``^`` and ``&`` in arguments such
    as the witness ``--match`` pattern.
    """
    if executable.suffix.lower() not in (".cmd", ".bat"):
        return ()
    cli = executable.parent.parent / "@informalsystems" / "quint" / "dist" / "src" / "cli.js"
    node = shutil.which("node")
    if not cli.is_file() or node is None:
        raise QuintError(
            f"{executable} is a cmd.exe shim and the Quint package beside it was not found; "
            "pass --quint the path of an executable that does not go through cmd.exe"
        )
    return (node, str(cli))


@dataclass
class Generation:
    """Generated or cache-restored traces for one contract, keyed by case id (``witness-NAME``, ``sample-N``)."""

    directory: Path
    traces: dict[str, Path]
    commands: list[list[str]] = field(default_factory=list)
    quint: QuintTool | None = None
    source: GenerationSource = "generated"
    cache_key: str | None = None
    answers: dict[str, dict[str, Any]] = field(default_factory=dict)


def question_command(contract: Contract, output: Path, tool: QuintTool) -> list[str]:
    """Evaluate the entire batch with the pinned npm package, even for Rust trace generation."""
    node = shutil.which("node")
    if node is None:
        raise QuintError("model questions require Node.js")
    # A global install may be a symlink to cli.js, or a Windows npm shim.
    cli = Path(tool.command[-1]).resolve()
    dist = cli.parent
    if not (dist / "quintAnalyzer.js").is_file():
        managed = _managed_install(tool.version, output, lambda _: None)
        dist = managed.parent.parent / "@informalsystems/quint/dist/src"
    request = output / "questions.json"
    queries = {name: {"setup": q.setup, "ask": q.ask} for name, q in contract.questions.items()}
    data = {
        "model": str(contract.model),
        "main": contract.module,
        "seed": str(contract.bounds.seed),
        "queries": queries,
    }
    request.write_text(json.dumps(data), encoding="utf-8")
    return [
        node,
        str(QUESTION_EVALUATOR),
        str(dist),
        str(request.resolve()),
        str(output.resolve() / "answers.json"),
    ]


def read_answers(contract: Contract, directory: Path) -> dict[str, dict[str, Any]]:
    raw = json.loads((directory / "answers.json").read_text(encoding="utf-8"))
    answers = {}
    for name, q in contract.questions.items():
        row = raw[name]
        if "error" not in row:
            value = decode(row["actual"])
            if isinstance(value, frozenset):
                # A set has no order of its own, so its answer always reads the same way.
                value = sorted(value, key=lambda item: (str(type(item)), item))
            elif isinstance(value, QList):
                value = list(value)
            row = {"actual": value} if is_answer(q.unit, value) else {"error": f"expected {q.unit}"}
        answers[name] = row
    return answers


def _shim(path: Path) -> Path:
    """On Windows, npm installs ``quint.cmd`` beside a POSIX ``quint`` script that cannot be executed."""
    if os.name == "nt" and path.suffix == "" and path.with_suffix(".cmd").is_file():
        return path.with_suffix(".cmd")
    return path


def _cache_root() -> Path:
    configured = os.environ.get("PYTEST_QUINT_CONNECT_CACHE")
    if configured:
        return Path(configured)
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "pytest-quint-connect"


def run(arguments: list[str], log: Path, *, cwd: Path | None = None, timeout: float = 300) -> str:
    """Run a command, keep its combined output in ``log``, and fail with the log's path on a nonzero exit."""
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            arguments,
            cwd=cwd,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
    except FileNotFoundError:
        log.write_text(f"executable not found: {arguments[0]}\n", encoding="utf-8")
        raise QuintError(f"executable not found: {arguments[0]}") from None
    except subprocess.TimeoutExpired as error:
        log.write_text(str(error.output or ""), encoding="utf-8")
        raise QuintError(f"timed out after {timeout}s; see {log}: {' '.join(arguments)}") from None
    log.write_text(result.stdout, encoding="utf-8")
    if result.returncode:
        # The tool's own words first: reports truncate long errors, and the command line says least.
        tail = "\n".join(result.stdout.strip().splitlines()[-40:])
        raise QuintError(
            f"{_violated(result.stdout)}{tail}\n{_rename_hint(result.stdout)}command failed ({result.returncode}); log: {log}\n"
            f"command: {' '.join(arguments)}"
        )
    return result.stdout


def _violated(output: str) -> str:
    """Name the violated invariants first: Quint names them after a whole trace, and reports truncate long errors."""
    names = _VIOLATED_INVARIANT.findall(output) if "error: Invariant violated" in output else []
    return f"invariant violated: {', '.join(names)}\n" if names else ""


def _rename_hint(output: str) -> str:
    """Say what to do about a reused built-in name: Quint's QNT101 says only that it is redefined."""
    names = list(dict.fromkeys(_BUILTIN_REDEFINED.findall(output)))
    if not names:
        return ""
    quoted = ", ".join(f"'{name}'" for name in names)
    verb = "is" if len(names) == 1 else "are"
    return (
        f"hint: rename this action, parameter or definition; {quoted} {verb} reserved in Quint (a built-in name). "
        "Names such as key, value, entry or amount are free.\n"
    )


def _managed_install(version: str, logs: Path, notify: Callable[[str], None]) -> Path:
    """Install the locked Quint toolchain shipped with this package into a per-user cache.

    ``notify`` hears one line: that the cached install is reused, or that a first install starts (it can take
    a minute), so a user can tell which Quint ran and where it lives.
    """
    lock = TOOLCHAIN / "package-lock.json"
    pinned = json.loads((TOOLCHAIN / "package.json").read_text(encoding="utf-8"))["dependencies"][
        "@informalsystems/quint"
    ]
    if pinned != version:
        raise QuintError(
            f"the contract needs Quint {version}, but this plugin bundles {pinned}; remove quint_version from the "
            f"manifest to use the bundled version, or install Quint {version} yourself and pass --quint PATH"
        )
    digest = hashlib.sha256(lock.read_bytes()).hexdigest()[:16]
    cache_root = _cache_root()
    target = cache_root / f"quint-{version}-{digest}"
    executable = _shim(target / "node_modules/.bin/quint")
    if executable.is_file():
        notify(f"using the bundled Quint {version} from {target}")
        return executable
    install_lock = cache_root / "locks" / f"install-{target.name}.lock"
    with file_lock(install_lock, timeout=660.0):
        executable = _shim(target / "node_modules/.bin/quint")
        if executable.is_file():
            notify(f"using the bundled Quint {version} from {target}")
            return executable
        npm = shutil.which("npm")
        if npm is None:
            raise QuintError(
                "Quint is not installed and npm was not found. Install Node.js 22+ with npm, "
                "or pass --quint PATH (or set QUINT) to an existing Quint executable."
            )
        notify(f"installing the bundled Quint {version} into {target} with npm ci (first use only)")
        staging = target.with_name(f".q-{uuid.uuid4().hex[:8]}")
        try:
            staging.mkdir(parents=True)
            for name in ("package.json", "package-lock.json"):
                shutil.copyfile(TOOLCHAIN / name, staging / name)
            run(
                [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--prefer-offline"],
                logs / "npm-ci.log",
                cwd=staging,
                timeout=600,
            )
            shutil.rmtree(target, ignore_errors=True)
            staging.rename(target)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
    return _shim(target / "node_modules/.bin/quint")


def resolve_quint(
    version: str, logs: Path, configured: str | None = None, notify: Callable[[str], None] = lambda line: None
) -> QuintTool:
    """Use ``configured`` (``--quint``/ini/``QUINT``) or the managed install, and require ``version``."""
    if configured:
        executable = _shim(Path(configured))
        if not executable.is_file():
            located = shutil.which(configured)
            if located is None:
                raise QuintError(f"configured Quint executable not found: {configured}")
            executable = Path(located)
    else:
        executable = _managed_install(version, logs, notify)
    prefix = _launcher(executable)
    tool = QuintTool(executable, "", prefix)
    reported = cached_quint_version(
        executable,
        _cache_root(),
        lambda: run([*tool.command, "--version"], logs / "quint-version.log", timeout=120).strip(),
    )
    if reported != version:
        raise QuintError(f"Quint version mismatch: the contract requires {version}, {executable} is {reported}")
    return QuintTool(executable, reported, prefix)


def _tool_identity(tool: QuintTool, cache_root: Path) -> str:
    """Share cache entries across bundled Quint installs; isolate custom --quint wrappers."""
    try:
        if tool.executable.resolve().is_relative_to(cache_root.resolve()):
            return f"bundled:{tool.version}"
    except OSError:
        pass
    try:
        digest = hashlib.sha256(tool.executable.read_bytes()).hexdigest()[:16]
    except OSError:
        digest = "unknown"
    return f"custom:{tool.version}:{digest}"


def generate(
    contract: Contract,
    output: Path,
    tool: QuintTool,
    *,
    timeout: float = 300,
    use_cache: bool = True,
    cache_root: Path | None = None,
    preserve_existing_output: bool = False,
    session_run_uid: str | None = None,
) -> Generation:
    """Typecheck the model, then write or restore witness and sample traces into ``output``.

    When ``use_cache`` is true, traces are keyed by Quint version, the transitive ``.qnt``
    import graph, and the manifest's generation settings. Under pytest-xdist, peer workers
    sharing ``session_run_uid`` reuse the first worker's generated ``output`` even when
    ``use_cache`` is false (``--quint-fresh``), preventing concurrent delete races.
    """
    contract.check_historical()
    root = cache_root if cache_root is not None else _cache_root()
    key = trace_cache_key(contract, tool.version, tool_id=_tool_identity(tool, root))
    lock_timeout = max(timeout, 60.0)
    output_lock = output.parent / f".{output.name}.lock"

    def _stamp(gen: Generation) -> Generation:
        if session_run_uid:
            write_session_stamp(output, gen, run_uid=session_run_uid)
        return gen

    def _fresh_into_output() -> Generation:
        if output.exists():
            shutil.rmtree(output)
        output.mkdir(parents=True)
        try:
            return _generate_fresh(contract, output, tool, key=key, timeout=timeout)
        except QuintError as error:
            # The batch is independent of the witnesses. Read only this attempt's output
            # under the generation lock, before another worker can replace it.
            if contract.questions and (output / "answers.json").is_file():
                error.answers = read_answers(contract, output)
            raise

    with file_lock(output_lock, timeout=lock_timeout):
        if preserve_existing_output and session_run_uid:
            existing = load_session_generation(output, contract, tool, run_uid=session_run_uid, key=key)
            if existing is not None:
                return existing
        if not use_cache:
            return _stamp(_fresh_into_output())
        cached = load_cached_generation(
            root,
            key,
            output,
            contract,
            tool,
            preserve_existing_output=preserve_existing_output,
        )
        if cached is not None:
            return _stamp(cached)
        # Serialize concurrent cache misses across sessions sharing PYTEST_QUINT_CONNECT_CACHE.
        cache_lock = root / "locks" / f"{key}.lock"
        with file_lock(cache_lock, timeout=lock_timeout):
            cached = load_cached_generation(
                root,
                key,
                output,
                contract,
                tool,
                preserve_existing_output=preserve_existing_output,
            )
            if cached is not None:
                return _stamp(cached)
            generation = _fresh_into_output()
            store_cached_generation(root, key, generation, replace=True)
            return _stamp(generation)


_EVALUATOR_PROBE = "module probe {\n  var n: int\n  action init = n' = 0\n  action step = n' = n\n}\n"
_EVALUATORS_READY: set[Path] = set()


def _prepare_rust_evaluator(tool: QuintTool, output: Path, *, timeout: float) -> None:
    """Let one Quint process download the Rust evaluator before several start.

    Quint fetches it on first use without a lock, so concurrent processes read each other's half-written archive.
    """
    if tool.executable in _EVALUATORS_READY:
        return
    probe = output / "rust-evaluator.qnt"
    probe.write_text(_EVALUATOR_PROBE, encoding="utf-8")
    arguments = ["run", str(probe), "--main", "probe", "--backend", "rust", "--max-samples", "1", "--max-steps", "1"]
    with file_lock(_cache_root() / "locks" / "rust-evaluator.lock", timeout=max(timeout, 60.0)):
        run([*tool.command, *arguments], output / "rust-evaluator.log", timeout=timeout)
    _EVALUATORS_READY.add(tool.executable)


def _declares_invariants(contract: Contract) -> bool:
    """Whether the model may hold ``invariant`` definitions, which ``--invariant`` keeps Quint from checking.

    Quint then samples the same histories once more without ``--invariant``: it alone knows which definitions the
    main module declares or imports. There is no extra run for a model whose only such definition is the manifest's.
    """
    declared = {
        name
        for path in model_files(contract.model)
        for name in _INVARIANT_DEFINITION.findall(_strip_quint_comments(path.read_text(encoding="utf-8")))
    }
    return bool(declared - {contract.invariant})


def _generate_fresh(
    contract: Contract,
    output: Path,
    tool: QuintTool,
    *,
    key: str,
    timeout: float,
) -> Generation:
    quint = tool.command
    model = str(contract.model)
    seed = str(contract.bounds.seed)
    # Verbosity 2: a failing witness names its assertion and line; a violated invariant prints the trace.
    common = ["--main", contract.module, "--backend", contract.backend, "--seed", seed, "--verbosity", "2"]
    generation = Generation(output, {}, quint=tool, source="generated", cache_key=key)

    if contract.backend == "rust":
        _prepare_rust_evaluator(tool, output, timeout=timeout)
    tasks: list[tuple[list[str], str]] = [([*quint, "typecheck", model], "typecheck.log")]
    if contract.witnesses:
        pattern = "^(" + "|".join(contract.witnesses) + ")$"
        tasks.append(
            (
                [
                    *quint,
                    "test",
                    model,
                    *common,
                    "--match",
                    pattern,
                    "--max-samples",
                    "1",
                    "--out-itf",
                    str(output / "witness-{test}-{seq}.itf.json"),
                ],
                "witnesses.log",
            )
        )
    if contract.bounds.n_traces:
        simulate = [
            *quint,
            "run",
            model,
            *common,
            "--init",
            contract.init,
            "--step",
            contract.step,
            "--max-samples",
            str(contract.bounds.max_samples),
            "--max-steps",
            str(contract.bounds.max_steps),
        ]
        arguments = [
            *simulate,
            "--invariant",
            contract.invariant,
            "--n-traces",
            str(contract.bounds.n_traces),
            "--out-itf",
            str(output / "sample-{seq}.itf.json"),
        ]
        if contract.mbt:
            arguments.append("--mbt")
        tasks.append((arguments, "simulation.log"))
        if _declares_invariants(contract):
            tasks.append((simulate, "declared-invariants.log"))

    if contract.questions:
        tasks.append((question_command(contract, output, tool), "questions.log"))

    # Overlap independent Quint invocations (disjoint logs and ITF files) while keeping
    # deterministic command ordering and raising the earliest failure (typecheck -> test -> run).
    generation.commands.extend(arguments for arguments, _ in tasks)
    if len(tasks) == 1:
        arguments, log = tasks[0]
        run(arguments, output / log, cwd=contract.directory, timeout=timeout)
    else:
        with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
            futures = [
                pool.submit(run, arguments, output / log, cwd=contract.directory, timeout=timeout)
                for arguments, log in tasks
            ]
            first_error: Exception | None = None
            for future in futures:
                try:
                    future.result()
                except Exception as error:
                    if first_error is None:
                        first_error = error
            if first_error is not None:
                raise first_error

    if contract.witnesses:
        for name in contract.witnesses:
            found = sorted(output.glob(f"witness-{name}-*.itf.json"))
            if len(found) != 1:
                raise QuintError(f"Quint generated {len(found)} traces for required witness {name!r}; expected 1")
            generation.traces[f"witness-{name}"] = found[0]
    if contract.bounds.n_traces:
        for index in range(contract.bounds.n_traces):
            path = output / f"sample-{index}.itf.json"
            if not path.is_file():
                emitted = len(list(output.glob("sample-*.itf.json")))
                raise QuintError(
                    f"Quint emitted {emitted} sampled traces; the contract requires {contract.bounds.n_traces}"
                )
            generation.traces[f"sample-{index}"] = path
    for case, path in generation.traces.items():
        try:
            trace = load_trace(path)
        except ItfError as error:
            raise QuintError(f"{case}: Quint wrote a malformed trace: {error}") from None
        if trace.status not in _ACCEPTED_STATUS:
            raise QuintError(f"{case}: trace status is {trace.status!r}, not a passing run: {path}")
    if contract.questions:
        generation.answers = read_answers(contract, output)
    return generation
