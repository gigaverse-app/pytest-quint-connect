"""Typed driver generation from real ``quint compile`` output, and dispatch through generated bases."""

import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from lru_support import EXAMPLE, MANIFEST

from pytest_quint_connect import ContractError, ReplayMismatch, Step, replay_trace
from pytest_quint_connect.cli import main
from pytest_quint_connect.codegen import CodegenError, compile_ir, generate_module
from pytest_quint_connect.contract import load_contract
from pytest_quint_connect.itf import Record, State
from pytest_quint_connect.quint import QuintError, generate, resolve_quint, run
from pytest_quint_connect.typed import ActionDriver, codegen_fingerprint

DATA = Path(__file__).parent / "data"
DOGFOOD = Path(__file__).resolve().parents[1] / "dogfood"
SKILL = Path(__file__).resolve().parents[1] / "skills/pytest-quint-connect/SKILL.md"


@pytest.fixture(scope="module")
def quint(tmp_path_factory: pytest.TempPathFactory):
    import os

    contract = load_contract(MANIFEST)
    return resolve_quint(contract.quint_version, tmp_path_factory.mktemp("quint"), os.environ.get("QUINT"))


def copy_example(destination: Path) -> Path:
    for name in ("lru.qnt", "quint-connect.json", "lru_cache.py"):
        shutil.copyfile(EXAMPLE / name, destination / name)
    return destination / "quint-connect.json"


def load_module(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"generated_{abs(hash(path))}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("manifest", "generated"),
    [
        (MANIFEST, EXAMPLE / "lru_cache_driver.py"),
        (DOGFOOD / "quint-connect.json", DOGFOOD / "session_driver.py"),
    ],
    ids=["example", "dogfood"],
)
def test_committed_generated_drivers_are_current(
    quint, capsys: pytest.CaptureFixture[str], manifest: Path, generated: Path
) -> None:
    arguments = [str(manifest), "-o", str(generated), "--quint", str(quint.executable)]
    assert main(["codegen", *arguments, "--check"]) == 0, capsys.readouterr().out


def test_check_reports_a_stale_module_and_write_refreshes_it(tmp_path: Path, quint) -> None:
    manifest = copy_example(tmp_path)
    output = tmp_path / "lru_cache_driver.py"
    flags = ["-o", str(output), "--quint", str(quint.executable)]
    assert main(["codegen", str(manifest), *flags, "--check"]) == 1
    assert main(["codegen", str(manifest), *flags]) == 0
    assert main(["codegen", str(manifest), *flags, "--check"]) == 0
    model = tmp_path / "lru.qnt"
    model.write_text(model.read_text().replace("pure val CAPACITY = 2", "pure val CAPACITY = 3"), encoding="utf-8")
    assert main(["codegen", str(manifest), *flags, "--check"]) == 1


def test_first_run_says_it_installs_the_bundled_quint_and_later_runs_say_they_reuse_it(
    tmp_path: Path, quint, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Exercise the full managed-install path (lock, staging copy, npm ci args, atomic rename,
    # real Quint typecheck, and second-run reuse) without repeating a 60s network `npm ci` on Windows.
    import pytest_quint_connect.quint as quint_mod

    manifest = copy_example(tmp_path)
    cache = tmp_path / "cache"
    monkeypatch.setenv("PYTEST_QUINT_CONNECT_CACHE", str(cache))
    monkeypatch.delenv("QUINT", raising=False)

    real_run = quint_mod.run
    npm_calls: list[list[str]] = []

    def fake_run(arguments: list[str], log: Path, *, cwd: Path | None = None, timeout: float = 300) -> str:
        if len(arguments) >= 2 and arguments[1] == "ci":
            npm_calls.append(arguments)
            assert cwd is not None
            assert (cwd / "package.json").is_file() and (cwd / "package-lock.json").is_file()
            assert "--ignore-scripts" in arguments and "--no-audit" in arguments and "--no-fund" in arguments
            bin_dir = cwd / "node_modules" / ".bin"
            bin_dir.mkdir(parents=True, exist_ok=True)
            if os.name == "nt":
                (bin_dir / "quint.cmd").write_text("@echo off\r\n", encoding="utf-8")
                cli_target = quint.executable.parent.parent / "@informalsystems" / "quint" / "dist" / "src" / "cli.js"
                cli_shim = cwd / "node_modules" / "@informalsystems" / "quint" / "dist" / "src" / "cli.js"
                cli_shim.parent.mkdir(parents=True, exist_ok=True)
                cli_shim.write_text(f"require({json.dumps(str(cli_target))});\n", encoding="utf-8")
            else:
                shim = bin_dir / "quint"
                shim.write_text(f'#!/bin/sh\nexec {shlex.quote(str(quint.executable))} "$@"\n', encoding="utf-8")
                shim.chmod(0o755)
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("added 1 package\n", encoding="utf-8")
            return ""
        return real_run(arguments, log, cwd=cwd, timeout=timeout)

    monkeypatch.setattr(quint_mod, "run", fake_run)
    assert main(["typecheck", str(manifest)]) == 0
    first = capsys.readouterr()
    assert len(npm_calls) == 1
    assert f"installing the bundled Quint 0.35.0 into {cache}" in first.err
    assert "with npm ci (first use only)" in first.err
    assert "lru.qnt typechecks with Quint 0.35.0" in first.out
    assert main(["typecheck", str(manifest)]) == 0
    second = capsys.readouterr()
    assert len(npm_calls) == 1
    assert f"using the bundled Quint 0.35.0 from {cache}" in second.err and "installing" not in second.err


def test_a_manifest_that_pins_another_quint_version_says_how_to_move(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = copy_example(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8")) | {"quint_version": "0.33.1"}
    manifest.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.delenv("QUINT", raising=False)
    assert main(["typecheck", str(manifest)]) == 2
    assert (
        "the contract needs Quint 0.33.1, but this plugin bundles 0.35.0; remove quint_version from the manifest "
        "to use the bundled version, or install Quint 0.33.1 yourself and pass --quint PATH"
    ) in capsys.readouterr().err


def test_check_names_the_default_module_it_could_not_find(
    tmp_path: Path, quint, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = copy_example(tmp_path)
    assert main(["codegen", str(manifest), "--quint", str(quint.executable), "--check"]) == 1
    error = capsys.readouterr().err
    assert str(tmp_path / "lru_cache_driver.py") in error
    assert "does not exist, the default output for module lru_cache" in error
    assert "pass the -o it was generated with" in error


def test_header_command_regenerates_the_same_file(tmp_path: Path, quint) -> None:
    manifest = copy_example(tmp_path)
    contract = load_contract(manifest)
    ir = compile_ir(contract, quint)
    default = generate_module(contract, ir, output=tmp_path / "lru_cache_driver.py")
    assert "    pytest-quint-connect codegen quint-connect.json\n" in default
    elsewhere = generate_module(contract, ir, output=tmp_path / "drivers" / "cache_base.py")
    assert "    pytest-quint-connect codegen ../quint-connect.json -o cache_base.py\n" in elsewhere


def test_generated_module_is_stable_under_any_consumer_ruff_config(tmp_path: Path, quint) -> None:
    manifest = copy_example(tmp_path)
    output = tmp_path / "lru_cache_driver.py"
    contract = load_contract(manifest)
    output.write_text(generate_module(contract, compile_ir(contract, quint), output=output), encoding="utf-8")
    assert_left_alone_by_ruff(output, tmp_path)


MPL_HEADER = """# Copyright 2009-2026 Example Author. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.
"""


def with_header(directory: Path, header: str) -> Path:
    """The LRU example whose manifest asks codegen for ``header`` (the fourth trial's repository wanted MPL notices)."""
    manifest = copy_example(directory)
    (directory / "LICENSE_HEADER").write_bytes(header.encode("utf-8"))
    document = json.loads(manifest.read_text())
    manifest.write_text(json.dumps(document | {"codegen_header": "LICENSE_HEADER"}), encoding="utf-8")
    return manifest


def test_a_license_header_comes_first_and_leaves_the_fingerprint_alone(tmp_path: Path, quint) -> None:
    plain_contract = load_contract(copy_example(tmp_path))
    plain = generate_module(plain_contract, compile_ir(plain_contract, quint), output=tmp_path / "lru_cache_driver.py")
    # A header file with Windows line endings still yields LF output.
    manifest = with_header(tmp_path, MPL_HEADER.replace("\n", "\r\n"))
    output = tmp_path / "lru_cache_driver.py"
    flags = ["--quint", str(quint.executable)]
    assert main(["codegen", str(manifest), *flags]) == 0
    source = output.read_text(encoding="utf-8")
    assert source.startswith(MPL_HEADER + "# ruff: noqa: PGH004")
    # Only the header differs: the fingerprint (model and mapping) and everything after it are unchanged.
    assert source.removeprefix(MPL_HEADER) == plain
    assert main(["codegen", str(manifest), *flags, "--check"]) == 0
    assert_left_alone_by_ruff(output, tmp_path)
    module = load_module(output)
    assert module.LruCacheDriver.__quint_fingerprint__ == codegen_fingerprint(load_contract(MANIFEST))


def test_a_header_with_code_is_refused(tmp_path: Path, quint, capsys: pytest.CaptureFixture[str]) -> None:
    manifest = with_header(tmp_path, "# License: MIT\nimport os\n")
    assert main(["codegen", str(manifest), "--quint", str(quint.executable)]) == 2
    error = capsys.readouterr().err
    assert "LICENSE_HEADER:2: codegen_header may hold only comment lines" in error and "'import os'" in error
    assert not (tmp_path / "lru_cache_driver.py").exists()


def assert_left_alone_by_ruff(module: Path, configs: Path) -> None:
    """Every rule, stable and preview (the fourth trial's `preview = true` flagged RUF105), at any line length."""
    ruff = [sys.executable, "-m", "ruff"]
    for line_length in (40, 79, 88, 200):
        for preview in ("false", "true"):
            for lint in ('select = ["ALL"]', 'extend-select = ["RUF", "PGH"]', ""):
                config = configs / f"ruff-{line_length}-{preview}-{len(lint)}.toml"
                config.write_text(
                    f"line-length = {line_length}\npreview = {preview}\n[lint]\n{lint}\n", encoding="utf-8"
                )
                for command in (["format", "--check"], ["check"]):
                    arguments = [*ruff, *command, "--no-cache", "--config", str(config), str(module)]
                    result = subprocess.run(arguments, capture_output=True)
                    assert result.returncode == 0, (config.read_text(), command, result.stdout, result.stderr)


def test_generated_module_is_typed_and_ruff_clean(tmp_path: Path, quint) -> None:
    manifest = copy_example(tmp_path)
    output = tmp_path / "lru_cache_driver.py"
    contract = load_contract(manifest)
    source = generate_module(contract, compile_ir(contract, quint), output=output)
    output.write_text(source, encoding="utf-8")
    assert "    def store(self, key: str, value: int) -> None:" in source
    assert "    def fetch(self, key: str) -> None:" in source
    assert "    def observe(self) -> View:" in source
    assert "Read = ReadHit | ReadMiss | ReadNoRead" in source
    ruff = [sys.executable, "-m", "ruff"]
    assert subprocess.run([*ruff, "format", "--check", str(output)], capture_output=True).returncode == 0
    assert subprocess.run([*ruff, "check", str(output)], capture_output=True).returncode == 0
    module = load_module(output)
    assert module.LruCacheDriver.__quint_actions__["store"] == ("store", (("key", "key"), ("value", "value")))


def test_sets_maps_tuples_and_observation_records(tmp_path: Path, quint) -> None:
    shutil.copyfile(DATA / "mbt" / "probe.qnt", tmp_path / "probe.qnt")
    manifest = tmp_path / "quint-connect.json"
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "name": "probe",
                "module": "lru_cache",
                "model": "probe.qnt",
                "invariant": "bounded",
                "convention": "mbt",
                "observe": ["entries", "lastRead", "tags", "index", "pair"],
                "actions": {"init": "", "store": "", "fetch": ""},
                "bounds": {"seed": 1, "max_samples": 1, "max_steps": 1, "n_traces": 1},
            }
        ),
        encoding="utf-8",
    )
    contract = load_contract(manifest)
    source = generate_module(contract, compile_ir(contract, quint), output=tmp_path / "probe_driver.py")
    assert "    tags: AbstractSet[str]" in source
    assert "    index: Mapping[str, int]" in source
    assert "    pair: tuple[int, str]" in source
    assert "    entries: list[Entry]" in source
    assert "    def observe(self) -> Observation:" in source
    compile(source, "probe_driver.py", "exec")


def rename_fetch_parameter(model: Path, carried: str) -> None:
    model.write_text(
        model.read_text()
        .replace("action fetch(key: str): bool = {", "action fetch(name: str): bool = {")
        .replace("e => e.key == key)", "e => e.key == name)")
        .replace("without(observed.entries, key).append", "without(observed.entries, name).append")
        .replace(
            'event\' = { op: "fetch", key: key, value: 0 }', f'event\' = {{ op: "fetch", key: {carried}, value: 0 }}'
        ),
        encoding="utf-8",
    )


def test_parameter_is_bound_to_the_event_field_the_action_assigns_it_to(tmp_path: Path, quint) -> None:
    manifest = copy_example(tmp_path)
    rename_fetch_parameter(tmp_path / "lru.qnt", carried="name")
    contract = load_contract(manifest)
    source = generate_module(contract, compile_ir(contract, quint), output=tmp_path / "x.py")
    assert "    def fetch(self, name: str) -> None:" in source
    assert '"fetch": ("fetch", (("name", "key"),)),' in source


def test_a_model_error_is_reported_with_quints_diagnostic_and_an_existing_log(
    tmp_path: Path, quint, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = copy_example(tmp_path)
    model = tmp_path / "lru.qnt"
    # `next` is a Quint built-in; `quint compile` alone exits 1 and prints nothing.
    model.write_text(model.read_text().replace("pure val CAPACITY = 2", "pure val next = 2\n  pure val CAPACITY = 2"))
    assert main(["codegen", str(manifest), "--quint", str(quint.executable)]) == 2
    error = capsys.readouterr().err
    assert "QNT101" in error and "Built-in name 'next' is redefined" in error
    assert error.index("QNT101") < error.index("command failed"), "Quint's diagnostic leads the error"
    log = Path(error.split("log: ", 1)[1].splitlines()[0])
    assert log.name == "typecheck.log" and "QNT101" in log.read_text(encoding="utf-8")
    assert not (tmp_path / "lru_cache_driver.py").exists()


def test_typecheck_uses_the_pinned_quint_and_reports_its_diagnostic(
    tmp_path: Path, quint, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = copy_example(tmp_path)
    flags = ["--quint", str(quint.executable)]
    assert main(["typecheck", str(manifest), *flags]) == 0
    assert "lru.qnt typechecks with Quint 0.35.0" in capsys.readouterr().out
    model = tmp_path / "lru.qnt"
    # A parameter named after a Quint built-in, the trial agent's first error.
    model.write_text(model.read_text().replace("action fetch(key: str)", "action fetch(next: str)"))
    assert main(["typecheck", str(manifest), *flags]) == 2
    assert "Built-in name 'next' is redefined" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["assign", "head"])
def test_a_reused_built_in_name_says_to_rename_it(tmp_path: Path, quint, capsys: pytest.CaptureFixture[str], name: str):
    # The fourth trial named a parameter `assign`; Quint's QNT101 says only that the name is redefined.
    manifest = copy_example(tmp_path)
    model = tmp_path / "lru.qnt"
    model.write_text(model.read_text().replace("action fetch(key: str)", f"action fetch({name}: str)"))
    assert main(["typecheck", str(manifest), "--quint", str(quint.executable)]) == 2
    error = capsys.readouterr().err
    hint = f"hint: rename this action, parameter or definition; '{name}' is reserved in Quint (a built-in name)."
    assert hint in error
    assert error.index(f"Built-in name '{name}' is redefined") < error.index(hint) < error.index("command failed")


def test_the_skill_lists_every_name_quint_reserves(tmp_path: Path) -> None:
    # The bundled Quint's own list, so a Quint upgrade that reserves a new name fails here until the skill says so.
    # Always the managed install, never QUINT: its node_modules layout is where Quint's names module is found.
    tool = resolve_quint(load_contract(MANIFEST).quint_version, tmp_path, None)
    names_module = tool.executable.parent.parent / "@informalsystems/quint/dist/src/names/base.js"
    script = "console.log(JSON.stringify(require(process.argv[1]).builtinNames))"
    output = subprocess.run(["node", "-e", script, str(names_module)], capture_output=True, text=True, check=True)
    # `q::test` and the like are not identifiers, so no model can reuse them.
    reserved = {name for name in json.loads(output.stdout) if name.isidentifier()}
    paragraph = SKILL.read_text(encoding="utf-8").split("Every built-in name Quint", 1)[1].split("\n\n", 1)[0]
    assert set(re.findall(r"`([A-Za-z_]\w*)`", paragraph)) == reserved
    # Each one really is refused as a definition name, in one typecheck of a model that reuses them all.
    model = tmp_path / "reserved.qnt"
    model.write_text("module m {\n" + "".join(f"  pure val {name} = 1\n" for name in sorted(reserved)) + "}\n")
    with pytest.raises(QuintError) as refused:
        run([*tool.command, "typecheck", str(model)], tmp_path / "typecheck.log", cwd=tmp_path)
    refused_names = set(re.findall(r"Built-in name '(\w+)' is redefined", (tmp_path / "typecheck.log").read_text()))
    assert refused_names == reserved, refused.value


def test_parameter_that_no_event_field_carries_is_rejected(tmp_path: Path, quint) -> None:
    manifest = copy_example(tmp_path)
    rename_fetch_parameter(tmp_path / "lru.qnt", carried='"constant"')
    contract = load_contract(manifest)
    with pytest.raises(CodegenError, match="parameter 'name' is not carried by any field of the event record"):
        generate_module(contract, compile_ir(contract, quint), output=tmp_path / "x.py")


def camel_case_fetch(directory: Path, *extra_actions: str) -> Path:
    """The LRU example with `fetch(key)` renamed to `fetchEntry(lookupKey)`; the event field stays `key`."""
    manifest = copy_example(directory)
    model = directory / "lru.qnt"
    model.write_text(
        model.read_text()
        .replace("action fetch(key: str): bool = {", "action fetchEntry(lookupKey: str): bool = {")
        .replace("e => e.key == key)", "e => e.key == lookupKey)")
        .replace("without(observed.entries, key).append", "without(observed.entries, lookupKey).append")
        .replace(
            'event\' = { op: "fetch", key: key, value: 0 }', 'event\' = { op: "fetchEntry", key: lookupKey, value: 0 }'
        )
        .replace("fetch(", "fetchEntry("),
        encoding="utf-8",
    )
    document = json.loads(manifest.read_text())
    document["actions"] = {
        ("fetchEntry" if name == "fetch" else name): boundary for name, boundary in document["actions"].items()
    } | dict.fromkeys(extra_actions, "")
    manifest.write_text(json.dumps(document), encoding="utf-8")
    return manifest


def test_camel_case_actions_and_parameters_get_python_names(tmp_path: Path, quint) -> None:
    contract = load_contract(camel_case_fetch(tmp_path))
    output = tmp_path / "camel_driver.py"
    source = generate_module(contract, compile_ir(contract, quint), output=output)
    assert "    def fetch_entry(self, lookup_key: str) -> None:" in source
    # The trace still names the Quint action and event field; only the Python side is renamed.
    assert '"fetchEntry": ("fetch_entry", (("lookup_key", "key"),)),' in source
    output.write_text(source, encoding="utf-8")
    calls = []

    class Driver(load_module(output).LruCacheDriver):
        def init(self) -> None: ...
        def store(self, key: str, value: int) -> None: ...
        def inspect(self) -> None: ...
        def observe(self) -> dict:
            return {}

        def fetch_entry(self, lookup_key: str) -> None:
            calls.append(lookup_key)

    Driver().step(step("fetchEntry", {"key": "a", "value": 0}, None))
    assert calls == ["a"]


def test_actions_whose_python_names_collide_are_rejected(tmp_path: Path, quint) -> None:
    contract = load_contract(camel_case_fetch(tmp_path, "fetch_entry"))
    with pytest.raises(CodegenError, match="'fetch_entry' maps to the reserved or duplicate method name 'fetch_entry'"):
        generate_module(contract, compile_ir(contract, quint), output=tmp_path / "x.py")


@pytest.fixture
def generated(tmp_path: Path, quint) -> tuple[ModuleType, Path]:
    manifest = copy_example(tmp_path)
    output = tmp_path / "lru_cache_driver.py"
    assert main(["codegen", str(manifest), "-o", str(output), "--quint", str(quint.executable)]) == 0
    return load_module(output), manifest


def cache_driver(base: type) -> type:
    sys.path.insert(0, str(EXAMPLE))
    from lru_cache import LRUCache

    class Driver(base):  # type: ignore[misc, valid-type]
        def __init__(self) -> None:
            self.cache = LRUCache(2)
            self.last: dict = {"tag": "NoRead"}

        def init(self) -> None:
            self.cache = LRUCache(2)

        def store(self, key: str, value: int) -> None:
            self.cache.put(key, value)
            self.last = {"tag": "NoRead"}

        def fetch(self, key: str) -> None:
            value = self.cache.get(key)
            self.last = {"tag": "Miss"} if value is None else {"tag": "Hit", "value": value}

        def inspect(self) -> None:
            pass

        def observe(self) -> dict:
            return {"entries": [{"key": k, "value": v} for k, v in self.cache.items()], "lastRead": self.last}

    return Driver


def test_generated_base_drives_real_traces(generated: tuple[ModuleType, Path]) -> None:
    module, manifest = generated
    driver = cache_driver(module.LruCacheDriver)
    contract = load_contract(manifest)
    for trace in (DATA / "lru" / "sample-5.itf.json", DATA / "lru" / "witness-evicts.itf.json"):
        replay_trace(trace, contract, lambda context: driver())


def test_missing_action_method_cannot_be_instantiated(generated: tuple[ModuleType, Path]) -> None:
    module, _ = generated

    class Incomplete(module.LruCacheDriver):  # type: ignore[misc, name-defined]
        def observe(self) -> dict:
            return {}

    with pytest.raises(TypeError, match="abstract"):
        Incomplete()


def test_stale_generated_base_fails_the_replay(generated: tuple[ModuleType, Path], tmp_path: Path) -> None:
    module, manifest = generated
    driver = cache_driver(module.LruCacheDriver)
    model = tmp_path / "lru.qnt"
    model.write_text(model.read_text() + "\n// a later edit to the model\n", encoding="utf-8")
    # A comment is enough: the fingerprint covers the whole model file, and the message says so.
    with pytest.raises(ContractError, match="is stale.*a witness or a comment included.*codegen quint-connect.json"):
        replay_trace(DATA / "lru" / "witness-evicts.itf.json", load_contract(manifest), lambda context: driver())


def test_generated_base_for_another_contract_is_refused(generated: tuple[ModuleType, Path], tmp_path: Path) -> None:
    module, manifest = generated
    data = json.loads(manifest.read_text())
    data["name"] = "other"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ContractError, match="generated for contract 'lru-cache', not 'other'"):
        cache_driver(module.LruCacheDriver)().check_contract(load_contract(manifest))


def step(action: str, args: dict, picks: dict | None) -> Step:
    return Step(0, action, Record(args), Record(picks) if picks is not None else None, State(0, {}, {}))


def test_dispatch_takes_event_fields_then_picks_and_names_what_is_missing() -> None:
    calls = []

    class Driver(ActionDriver):
        __quint_contract__ = "c"
        __quint_fingerprint__ = ""
        __quint_codegen_command__ = ""
        __quint_actions__ = {"put": ("put", (("key", "key"), ("value", "value")))}

        def put(self, key: str, value: int) -> None:
            calls.append((key, value))

        def observe(self) -> dict:
            return {}

    Driver().step(step("put", {"key": "a", "value": 1}, None))
    Driver().step(step("put", {"key": "b"}, {"value": 2, "key": "ignored"}))
    assert calls == [("a", 1), ("b", 2)]
    with pytest.raises(ContractError, match="needs argument 'value'"):
        Driver().step(step("put", {"key": "c"}, {"value": None}))
    with pytest.raises(ContractError, match="no method for action 'get'"):
        Driver().step(step("get", {}, None))


MYPY_DRIVER = """
from lru_cache_driver import LruCacheDriver, View

class Driver(LruCacheDriver):
    def init(self) -> None: ...
    def store(self, key: str, value: {value_type}) -> None: ...
    def fetch(self, key: str) -> None: ...
    def inspect(self) -> None: ...
    def observe(self) -> View:
        return {{"entries": [{{"key": "a", "value": {entry_value}}}], "lastRead": {{"tag": "Miss"}}}}
"""


@pytest.mark.parametrize(
    ("value_type", "entry_value", "expected"),
    [
        ("int", "1", None),
        ("str", "1", "incompatible with supertype"),
        ("int", '"1"', 'TypedDict item "value" has type "int"'),
    ],
)
def test_type_checker_catches_a_driver_that_drifts_from_the_model(
    generated: tuple[ModuleType, Path], tmp_path: Path, value_type: str, entry_value: str, expected: str | None
) -> None:
    (tmp_path / "driver.py").write_text(
        MYPY_DRIVER.format(value_type=value_type, entry_value=entry_value), encoding="utf-8"
    )
    result = subprocess.run(
        [sys.executable, "-m", "mypy", "--strict", "--no-incremental", "driver.py"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    if expected is None:
        assert result.returncode == 0, result.stdout
    else:
        assert result.returncode == 1 and expected in result.stdout, result.stdout


# Specs split into modules. tests/data/modular composes orders, inventory and projections in a lifecycle, and its main
# module, scenarios, owns nothing but the witnesses.

MODULAR = DATA / "modular"


def copy_modular(directory: Path, **changes: object) -> Path:
    for source in MODULAR.iterdir():
        shutil.copyfile(source, directory / source.name)
    manifest = directory / "quint-connect.json"
    manifest.write_text(json.dumps(json.loads(manifest.read_text()) | changes), encoding="utf-8")
    return manifest


def generate_source(manifest: Path, quint, name: str = "base.py") -> str:
    contract = load_contract(manifest)
    return generate_module(contract, compile_ir(contract, quint), output=manifest.parent / name)


def write_spec(directory: Path, modules: dict[str, str], actions: tuple[str, ...], **manifest: object) -> Path:
    """A contract on the last of ``modules`` (name -> body), one file each."""
    for name, body in modules.items():
        (directory / f"{name}.qnt").write_text(f"module {name} {{\n{body}\n}}\n", encoding="utf-8")
    main_module = list(modules)[-1]
    path = directory / "quint-connect.json"
    document = {
        "version": 1,
        "name": "spec",
        "module": main_module,
        "model": f"{main_module}.qnt",
        "invariant": "ok",
        "actions": dict.fromkeys(actions, ""),
        "bounds": {"seed": 1, "max_samples": 1, "max_steps": 3, "n_traces": 1},
    }
    path.write_text(json.dumps(document | manifest), encoding="utf-8")
    return path


def test_a_main_module_that_only_reexports_the_model_gets_a_typed_driver(tmp_path: Path, quint) -> None:
    source = generate_source(copy_modular(tmp_path), quint)
    # `observed` and every action live in lifecycle; the records are built by `request` and assigned by `write`.
    assert '"reserve": ("reserve", (("id", "id"), ("quantity", "quantity"))),' in source
    assert "    def reserve(self, id: int, quantity: int) -> None:" in source
    assert '"pay": ("pay", (("order_id", "id"), ("paid", "amount"))),' in source
    assert '"inspect": ("inspect", ()),' in source
    assert "    def observe(self) -> Observation:" in source


def test_qualified_and_same_named_types_each_resolve_to_their_own_module(tmp_path: Path, quint) -> None:
    # The second reported form: the main module itself declares `var observed: view::Observation`.
    manifest = copy_modular(tmp_path, module="lifecycle", model="lifecycle.qnt", witnesses=[])
    source = generate_source(manifest, quint)
    assert "class OrdersLine(TypedDict):\n    sku: str\n    quantity: int\n" in source
    assert "class InventoryLine(TypedDict):\n    onHand: int\n    held: int\n" in source
    assert "class InventoryStatus(TypedDict):\n    available: bool\n" in source
    assert "OrdersStatus = OrdersStatusOpen | OrdersStatusPaid | OrdersStatusCancelled" in source
    assert "class Order(TypedDict):\n    line: OrdersLine\n    status: OrdersStatus\n" in source
    assert "    orders: Mapping[int, Order]\n    shelf: InventoryLine\n    shelfStatus: InventoryStatus\n" in source


class Shop:
    """The implementation under test: hand-written, so the model is not checking itself."""

    def __init__(self, *, loses_released_stock: bool = False) -> None:
        self.orders: dict[int, dict] = {}
        self.on_hand, self.held = 3, 0
        self.loses_released_stock = loses_released_stock

    def reserve(self, order: int, quantity: int) -> None:
        self.orders[order] = {"quantity": quantity, "status": "Open", "paid": None}
        self.on_hand, self.held = self.on_hand - quantity, self.held + quantity

    def pay(self, order: int, amount: int) -> None:
        self.orders[order] |= {"status": "Paid", "paid": amount}
        self.held -= self.orders[order]["quantity"]

    def cancel(self, order: int) -> None:
        self.orders[order]["status"] = "Cancelled"
        self.held -= self.orders[order]["quantity"]
        if not self.loses_released_stock:
            self.on_hand += self.orders[order]["quantity"]


def shop_driver(base: type, **faults: bool) -> type:
    def status(order: dict) -> dict:
        return {"tag": order["status"]} | ({"value": order["paid"]} if order["status"] == "Paid" else {})

    class Driver(base):  # type: ignore[misc, valid-type]
        def init(self) -> None:
            self.shop = Shop(**faults)

        def reserve(self, id: int, quantity: int) -> None:
            self.shop.reserve(id, quantity)

        def pay(self, order_id: int, paid: int) -> None:
            self.shop.pay(order_id, paid)

        def cancel(self, id: int) -> None:
            self.shop.cancel(id)

        def inspect(self) -> None:
            pass

        def observe(self) -> dict:
            orders = {
                number: {"line": {"sku": "book", "quantity": order["quantity"]}, "status": status(order)}
                for number, order in self.shop.orders.items()
            }
            shelf = {"onHand": self.shop.on_hand, "held": self.shop.held}
            return {"orders": orders, "shelf": shelf, "shelfStatus": {"available": self.shop.on_hand > 0}}

    return Driver


def test_a_modular_driver_replays_real_histories_and_catches_a_wrong_implementation(tmp_path: Path, quint) -> None:
    manifest = copy_modular(tmp_path)
    output = tmp_path / "scenarios_driver.py"
    assert main(["codegen", str(manifest), "--quint", str(quint.executable)]) == 0
    base = load_module(output).OrderLifecycleDriver
    contract = load_contract(manifest)
    traces = generate(contract, tmp_path / "traces", quint, use_cache=False).traces
    assert len(traces) == 6
    correct, faulty = shop_driver(base), shop_driver(base, loses_released_stock=True)
    taken = {
        action for trace in traces.values() for action in replay_trace(trace, contract, lambda _: correct()).actions
    }
    assert taken == set(contract.actions)
    with pytest.raises(ReplayMismatch, match="onHand"):
        replay_trace(traces["witness-cancelReleasesStockTest"], contract, lambda _: faulty())


def test_editing_an_imported_module_makes_the_driver_stale(
    tmp_path: Path, quint, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = copy_modular(tmp_path)
    flags = ["--quint", str(quint.executable)]
    assert main(["codegen", str(manifest), *flags]) == 0
    assert main(["codegen", str(manifest), *flags, "--check"]) == 0
    # Two imports away from the main module.
    inventory = tmp_path / "inventory.qnt"
    inventory.write_text(
        inventory.read_text().replace("available: bool", "inStock: bool").replace("available:", "inStock:")
    )
    capsys.readouterr()
    assert main(["codegen", str(manifest), *flags, "--check"]) == 1
    printed = capsys.readouterr()
    assert "+    inStock: bool" in printed.out + printed.err


MODULAR_MYPY_DRIVER = """
from scenarios_driver import InventoryLine, Observation, OrderLifecycleDriver, OrdersLine

class Driver(OrderLifecycleDriver):
    def init(self) -> None: ...
    def reserve(self, id: int, quantity: int) -> None: ...
    def pay(self, order_id: int, paid: int) -> None: ...
    def cancel(self, id: int) -> None: ...
    def inspect(self) -> None: ...
    def observe(self) -> Observation:
        line: OrdersLine = {"sku": "book", "quantity": 1}
        shelf: InventoryLine = {"onHand": 2, "held": 1}
        return {
            "orders": {1: {"line": LINE, "status": {"tag": "Paid", "value": 5}}},
            "shelf": shelf,
            "shelfStatus": {"available": True},
        }
"""


def test_mypy_keeps_same_named_types_of_two_modules_apart(tmp_path: Path, quint) -> None:
    (tmp_path / "scenarios_driver.py").write_text(
        generate_source(copy_modular(tmp_path), quint, "scenarios_driver.py"), encoding="utf-8"
    )
    (tmp_path / "right.py").write_text(MODULAR_MYPY_DRIVER.replace("LINE,", "line,"), encoding="utf-8")
    (tmp_path / "wrong.py").write_text(MODULAR_MYPY_DRIVER.replace("LINE,", "shelf,"), encoding="utf-8")
    command = [sys.executable, "-m", "mypy", "--strict", "--no-incremental", "right.py", "wrong.py"]
    result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True)
    errors = [line for line in result.stdout.splitlines() if ": error:" in line]
    assert len(errors) == 1 and errors[0].startswith("wrong.py:"), result.stdout
    assert 'has type "InventoryLine", TypedDict item "line" has type "OrdersLine"' in errors[0]


COUNTER = """
  type Count = { total: int }
  type Event = { op: str, by: int }
  var observed: Count
  var event: Event
  val ok = observed.total >= 0
  action write(e: Event, total: int): bool = all { observed' = { total: total }, event' = e }
  action init = write({ op: "init", by: 0 }, 0)
  action bump(amount: int): bool = write({ op: "bump", by: amount }, observed.total + amount)
"""
REEXPORT = 'import counter.* from "./counter"\nexport counter.*'
WRAPPED = """
  import counter as c from "./counter"
  export c
"""


@pytest.mark.parametrize(
    "modules",
    [
        {"main": 'import counter.* from "./counter"\naction step = bump(1)'},
        {
            "main": 'import counter as c from "./counter"\naction init = c::init\naction step = c::bump(1)\n'
            "val ok = c::ok"
        },
        {
            "main": 'import counter from "./counter"\naction init = counter::init\naction step = counter::bump(1)\n'
            "val ok = counter::ok"
        },
        {
            "main": 'import counter.init from "./counter"\nimport counter.bump from "./counter"\n'
            'import counter.ok from "./counter"\naction step = bump(1)'
        },
        {"middle": REEXPORT, "main": 'import middle.* from "./middle"\naction step = bump(1)'},
        {
            "middle": WRAPPED,
            "main": 'import middle as m from "./middle"\naction init = m::c::init\naction step = m::c::bump(1)\n'
            "val ok = m::c::ok",
        },
    ],
    ids=["star", "alias", "module", "names", "reexport", "nested-alias"],
)
def test_every_import_form_generates_a_driver_that_real_traces_drive(
    tmp_path: Path, quint, modules: dict[str, str]
) -> None:
    manifest = write_spec(tmp_path, {"counter": COUNTER} | modules, ("init", "bump"))
    output = tmp_path / "main_driver.py"
    output.write_text(generate_source(manifest, quint, output.name), encoding="utf-8")

    class Driver(load_module(output).SpecDriver):  # type: ignore[misc, name-defined]
        def init(self) -> None:
            self.total = 0

        def bump(self, amount: int) -> None:
            self.total += amount

        def observe(self) -> dict:
            return {"total": self.total}

    contract = load_contract(manifest)
    (trace,) = generate(contract, tmp_path / "traces", quint, use_cache=False).traces.values()
    assert replay_trace(trace, contract, lambda _: Driver()).actions == ["init", "bump", "bump", "bump"]


def test_mbt_actions_of_an_imported_module_keep_their_parameters(tmp_path: Path, quint) -> None:
    step = "action step = { nondet amount = Set(1, 2).oneOf()\n any { c::bump(amount), c::bump(amount) } }"
    body = f'import counter as c from "./counter"\naction init = c::init\nval ok = c::ok\n{step}'
    manifest = write_spec(tmp_path, {"counter": COUNTER, "main": body}, ("init", "bump"), convention="mbt")
    source = generate_source(manifest, quint)
    assert "    def bump(self, amount: int) -> None:" in source


PARAMETRIC = COUNTER.replace("type Count", "const START: int\n  type Count").replace("by: 0 }, 0)", "by: 0 }, START)")


@pytest.mark.parametrize(
    ("instance", "action_prefix"),
    [("import counter(START = 5) as c", "c::"), ("import counter(START = 5).*", "")],
    ids=["alias", "star"],
)
def test_state_inside_an_instance_is_refused_by_name(tmp_path: Path, quint, instance: str, action_prefix: str) -> None:
    # Quint names such a variable main::c::observed, and another instance would have its own.
    names = "".join(f"action {n} = {action_prefix}{v}\n" for n, v in [("start", "init"), ("step", "bump(1)")])
    manifest = write_spec(
        tmp_path, {"counter": PARAMETRIC, "main": f'{instance} from "./counter"\n{names}'}, ("bump",), init="start"
    )
    with pytest.raises(CodegenError) as refused:
        generate_source(manifest, quint)
    assert "observed variable 'observed' is not a state variable of main: module 'counter' declares it" in str(
        refused.value
    )
    assert f"main instantiates that module with `{instance}`" in str(refused.value)


@pytest.mark.parametrize("convention", ["event", "mbt"])
def test_state_inside_a_reexported_instance_is_refused_too(tmp_path: Path, quint, convention: str) -> None:
    middle = 'import counter(START = 5).* from "./counter"\nexport counter.*'
    modules = {
        "counter": PARAMETRIC,
        "middle": middle,
        "main": 'import middle.* from "./middle"\naction step = bump(1)',
    }
    manifest = write_spec(tmp_path, modules, ("init", "bump"), convention=convention)
    with pytest.raises(CodegenError, match=r"middle instantiates that module with `import counter\(START = 5\)\.\*`"):
        generate_source(manifest, quint)


def test_an_instance_without_state_is_supported(tmp_path: Path, quint) -> None:
    limits = "const MAX: int\n  type Room = { left: int }\n  pure def room(used: int): Room = { left: MAX - used }"
    main_body = """
      import limits(MAX = 9) as l from "./limits"
      var observed: l::Room
      var event: { op: str, used: int }
      val ok = true
      action init = all { observed' = l::room(0), event' = { op: "init", used: 0 } }
      action use(used: int): bool = all { observed' = l::room(used), event' = { op: "use", used: used } }
      action step = use(1)
    """
    source = generate_source(write_spec(tmp_path, {"limits": limits, "main": main_body}, ("init", "use")), quint)
    assert "class Room(TypedDict):\n    left: int\n" in source and "    def observe(self) -> Room:" in source
    assert "    def use(self, used: int) -> None:" in source


def counter_with(tmp_path: Path, actions: str, *labels: str, **manifest: object) -> Path:
    """The counter plus ``actions``, imported by a main module."""
    main_body = 'import counter.* from "./counter"\naction step = bump(1)'
    return write_spec(
        tmp_path, {"counter": COUNTER + actions, "main": main_body}, ("init", "bump", *labels), **manifest
    )


@pytest.mark.parametrize(
    ("actions", "label", "expected"),
    [
        (
            'action twice(by: int): bool = write({ op: "twice", by: by + by }, observed.total + by + by)',
            "twice",
            r"action twice\(by\) labelled 'twice': parameter 'by' is not carried by any field of the event record "
            r"\['by'\]. Field 'by' is given another value there.",
        ),
        (
            "action relabel(name: str): bool = write({ op: name, by: 1 }, 1)",
            "custom",
            r"no action was found that labels its event 'custom', and the label set by .*'relabel' \(module counter\)",
        ),
        (
            "action quiet(by: int): bool = all { observed' = observed, event' = event }",
            "quiet",
            r"no event record labelled 'quiet' was found, so the parameters of action 'quiet' \(module counter\)",
        ),
        (
            'action other(by: int): bool = write({ op: "same", by: by }, 1)\n'
            'action another(n: int): bool = write({ op: "same", by: n }, 1)',
            "same",
            r"event label 'same' is emitted by actions 'other' \(module counter\) and 'another' \(module counter\)",
        ),
        (
            'action pick(a: int, b: int): bool = write({ op: "pick", by: if (a > b) a else b }, 1)',
            "pick",
            r"parameter 'a' is not carried by any field",
        ),
    ],
    ids=["computed", "dynamic-label", "unlabelled", "shared-label", "conditional-field"],
)
def test_a_binding_that_cannot_be_proved_is_an_error_that_names_the_action(
    tmp_path: Path, quint, actions: str, label: str, expected: str
) -> None:
    manifest = counter_with(tmp_path, actions, label)
    with pytest.raises(CodegenError, match=expected):
        generate_source(manifest, quint)


def test_labels_are_followed_through_nested_helpers_locals_and_conditionals(tmp_path: Path, quint) -> None:
    actions = """
      pure def named(op: str): Event = { op: op, by: 0 }
      pure def sized(op: str, amount: int): Event = named(op).with("by", amount)
      action record(op: str, amount: int): bool = write(sized(op, amount), 1)
      action nested(first: int): bool = record("nested", first)
      action local(second: int): bool = {
        val base = named("draft")
        def finish(e) = { ...e, by: second }
        write({ ...finish(base), op: "local" }, 1)
      }
      action either(third: int): bool =
        write(if (third > 1) sized("large", third) else { op: "small", by: third }, 1)
    """
    labels = ("nested", "local", "large", "small")
    source = generate_source(counter_with(tmp_path, actions, *labels), quint)
    assert '"nested": ("nested", (("first", "by"),)),' in source
    assert '"local": ("local", (("second", "by"),)),' in source
    assert '"large": ("large", (("third", "by"),)),' in source
    assert '"small": ("small", (("third", "by"),)),' in source


def test_a_helper_built_record_is_followed_in_a_one_module_spec_too(tmp_path: Path, quint) -> None:
    body = COUNTER + 'action raise(points: int): bool = write({ op: "score", by: points }, 1)\naction step = bump(1)'
    source = generate_source(write_spec(tmp_path, {"counter": body}, ("init", "bump", "score")), quint)
    # Before helpers were followed, this was `score(self)` with "event label with no Quint action".
    assert '"score": ("score", (("points", "by"),)),' in source
    assert "    def score(self, points: int) -> None:" in source
    assert '"""  (Quint action raise)"""' in source


def test_a_variable_name_that_traces_would_not_use_is_explained(tmp_path: Path, quint) -> None:
    manifest = counter_with(tmp_path, "", observe="counter::observed")
    with pytest.raises(CodegenError, match="traces name it 'observed', without the import's qualifier"):
        generate_source(manifest, quint)


def test_an_unrelated_modules_variable_of_the_same_name_is_ignored(tmp_path: Path, quint) -> None:
    # `other` is imported for its type only, so its own `observed` never reaches a trace.
    other = "type Note = { text: str }\n  var observed: Note"
    main_body = """
      import other as o from "./other"
      import counter.* from "./counter"
      action step = bump(1)
    """
    manifest = write_spec(tmp_path, {"other": other, "counter": COUNTER, "main": main_body}, ("init", "bump"))
    assert "    def observe(self) -> Count:" in generate_source(manifest, quint)


def test_a_label_that_no_action_emits_does_not_blame_the_helper_that_assigns_events(tmp_path: Path, quint) -> None:
    with pytest.raises(CodegenError, match="no action was found that labels its event 'bmp'") as refused:
        generate_source(counter_with(tmp_path, "", "bmp"), quint)
    # Every caller of `write` gives it a label, so `write` is not the problem.
    assert "write" not in str(refused.value)
    assert "remove it from the manifest's actions" in str(refused.value)
