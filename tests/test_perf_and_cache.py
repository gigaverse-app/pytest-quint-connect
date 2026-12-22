"""Tests for trace caching, transitive import hashing, fast mutants, xdist merging, and provable skipping."""

import json
import shutil
import sys
import types
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from lru_support import EXAMPLE

from pytest_quint_connect.cache import (
    model_files,
    prior_passing_contract,
    proof_fingerprint,
    trace_cache_key,
)
from pytest_quint_connect.cli import main as cli_main
from pytest_quint_connect.contract import DEFAULT_QUINT_VERSION, load_contract
from pytest_quint_connect.quint import resolve_quint
from pytest_quint_connect.replay import ImportEscape, imported_modules
from pytest_quint_connect.typed import codegen_fingerprint


@pytest.fixture
def example(pytester: pytest.Pytester) -> Path:
    for name in (
        "lru.qnt",
        "quint-connect.json",
        "lru_cache.py",
        "lru_cache_driver.py",
        "conftest.py",
        "test_lru_contract.py",
        "pytest.ini",
    ):
        shutil.copyfile(EXAMPLE / name, pytester.path / name)
    return pytester.path


def _receipt(root: Path) -> dict[str, Any]:
    return json.loads((root / ".artifacts/quint-connect/results.json").read_text(encoding="utf-8"))


def test_transitive_quint_imports_are_hashed(tmp_path: Path) -> None:
    (tmp_path / "leaf.qnt").write_text("module leaf { pure val X = 1 }\n", encoding="utf-8")
    (tmp_path / "mid.qnt").write_text(
        'module mid {\n  // import ignored from "./does_not_exist"\n  import leaf.* from "./leaf"\n}\n',
        encoding="utf-8",
    )
    (tmp_path / "root.qnt").write_text(
        'module root {\n  import mid.* from "./mid.qnt"\n  /* import nope from "./nope" */\n}\n',
        encoding="utf-8",
    )
    manifest = tmp_path / "quint-connect.json"
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "module": "root",
                "model": "root.qnt",
                "invariant": "inv",
                "actions": {"init": "init"},
                "bounds": {"seed": 1, "max_samples": 10, "max_steps": 4, "n_traces": 1},
            }
        ),
        encoding="utf-8",
    )
    contract = load_contract(manifest)
    files = model_files(contract.model)
    assert [p.name for p in files] == ["root.qnt", "leaf.qnt", "mid.qnt"]

    key_before = trace_cache_key(contract, "0.35.0")
    cg_before = codegen_fingerprint(contract)
    pf_before, pf_files = proof_fingerprint(contract)
    assert "leaf.qnt" in pf_files and "mid.qnt" in pf_files

    # Editing a transitively imported .qnt module must invalidate every hash.
    (tmp_path / "leaf.qnt").write_text("module leaf { pure val X = 2 }\n", encoding="utf-8")
    assert trace_cache_key(contract, "0.35.0") != key_before
    assert codegen_fingerprint(contract) != cg_before
    assert proof_fingerprint(contract)[0] != pf_before


def test_proof_fingerprint_tracks_nested_helpers_and_parent_conftest(tmp_path: Path) -> None:
    (tmp_path / "conftest.py").write_text("PARENT_VAL = 1\n", encoding="utf-8")
    contract_dir = tmp_path / "contracts" / "demo"
    helper_dir = contract_dir / "helpers"
    helper_dir.mkdir(parents=True)
    helper_file = helper_dir / "driver_util.py"
    helper_file.write_text("HELPER_VAL = 1\n", encoding="utf-8")
    (contract_dir / "m.qnt").write_text("module m {}\n", encoding="utf-8")
    manifest = contract_dir / "quint-connect.json"
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "root": "../..",
                "module": "m",
                "model": "m.qnt",
                "invariant": "ok",
                "actions": {"init": "init"},
                "bounds": {"seed": 1, "max_samples": 1, "max_steps": 1, "n_traces": 1},
            }
        ),
        encoding="utf-8",
    )
    contract = load_contract(manifest)
    fp0, files0 = proof_fingerprint(contract)
    assert "conftest.py" in files0
    assert "contracts/demo/helpers/driver_util.py" in files0

    helper_file.write_text("HELPER_VAL = 2\n", encoding="utf-8")
    fp1, _ = proof_fingerprint(contract)
    assert fp1 != fp0

    (tmp_path / "conftest.py").write_text("PARENT_VAL = 2\n", encoding="utf-8")
    fp2, _ = proof_fingerprint(contract)
    assert fp2 != fp1


def test_trace_cache_hit_miss_fresh_and_sha256_corruption_recovery(
    pytester: pytest.Pytester, example: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Resolve the already-installed Quint binary first so isolating PYTEST_QUINT_CONNECT_CACHE
    # tests a fresh trace cache without repeating `npm ci` inside tmp_path.
    tool = resolve_quint(DEFAULT_QUINT_VERSION, tmp_path / "resolve-logs")
    cache_dir = tmp_path / "isolated-cache"
    monkeypatch.setenv("PYTEST_QUINT_CONNECT_CACHE", str(cache_dir))
    monkeypatch.setenv("QUINT", str(tool.executable))

    # Keep all 3 witnesses and 2 sampled histories (5 histories, 14 items across 2 tests)
    # so the 3 fresh Quint generations in this test stay fast while testing every cache transition.
    manifest_path = example / "quint-connect.json"
    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_data["bounds"] = {"seed": 7, "max_samples": 40, "max_steps": 6, "n_traces": 2}
    manifest_path.write_text(json.dumps(manifest_data, indent=2) + "\n", encoding="utf-8")

    # First run: cache miss -> fresh generation.
    first = pytester.runpytest("--quint-require-complete")
    first.assert_outcomes(passed=14)
    assert "5 fresh histories" in first.stdout.str()
    ev1 = _receipt(example)
    assert ev1["contracts"][0]["trace_source"] == "generated"
    key1 = ev1["contracts"][0]["trace_cache_key"]
    assert key1

    # Second run: cache hit -> cached histories, same key, still complete and passing.
    second = pytester.runpytest("--quint-require-complete")
    second.assert_outcomes(passed=14)
    assert "5 cached histories" in second.stdout.str()
    ev2 = _receipt(example)
    assert ev2["status"] == "passed" and ev2["mode"] == "generate-and-replay"
    assert ev2["contracts"][0]["trace_source"] == "cached"
    assert ev2["contracts"][0]["trace_cache_key"] == key1

    # Corrupting a cached trace file must fail SHA-256 verification and fall back to fresh generation.
    cached_sample = cache_dir / "traces" / key1 / "sample-0.itf.json"
    cached_sample.write_text("{corrupted", encoding="utf-8")
    recovered = pytester.runpytest("--quint-require-complete")
    recovered.assert_outcomes(passed=14)
    assert "5 fresh histories" in recovered.stdout.str()
    assert _receipt(example)["contracts"][0]["trace_source"] == "generated"

    # The regenerated traces must replace the poisoned cache entry so the very next run hits cache.
    healed = pytester.runpytest("--quint-require-complete")
    healed.assert_outcomes(passed=14)
    assert "5 cached histories" in healed.stdout.str()
    assert _receipt(example)["contracts"][0]["trace_source"] == "cached"

    # --quint-fresh bypasses the trace cache.
    fresh = pytester.runpytest("--quint-require-complete", "--quint-fresh")
    fresh.assert_outcomes(passed=14)
    assert "5 fresh histories" in fresh.stdout.str()
    assert _receipt(example)["contracts"][0]["trace_source"] == "generated"

    # Even with a warm trace cache, a missing --quint executable MUST still fail.
    broken = pytester.runpytest("--quint", "missing-quint-executable")
    assert broken.ret != pytest.ExitCode.OK
    assert _receipt(example)["status"] == "failed"


def test_fast_mutant_mode_stops_at_first_catch(pytester: pytest.Pytester, example: Path, tmp_path: Path) -> None:
    counter = tmp_path / "mutant_calls.txt"
    # Replace conftest with an explicit counting fixture rather than fragile string patching.
    (example / "conftest.py").write_text(
        f"""\
from collections.abc import Callable
from pathlib import Path

import pytest
from lru_cache import IMPLEMENTATIONS
from lru_cache_driver import LruCacheDriver, Read, View

from pytest_quint_connect import HistoryContext

COUNTER = Path({str(counter)!r})


class CacheDriver(LruCacheDriver):
    def __init__(self, cache_type: type) -> None:
        self.cache_type = cache_type
        self.cache = cache_type(2)
        self.last_read: Read = {{"tag": "NoRead"}}

    def init(self) -> None:
        self.cache = self.cache_type(2)
        self.last_read = {{"tag": "NoRead"}}

    def store(self, key: str, value: int) -> None:
        self.cache.put(key, value)
        self.last_read = {{"tag": "NoRead"}}

    def fetch(self, key: str) -> None:
        value = self.cache.get(key)
        self.last_read = {{"tag": "Miss"}} if value is None else {{"tag": "Hit", "value": value}}

    def inspect(self) -> None:
        pass

    def observe(self) -> View:
        return {{
            "entries": [{{"key": key, "value": value}} for key, value in self.cache.items()],
            "lastRead": self.last_read,
        }}


def _counted_factory(default_key: str) -> Callable[[HistoryContext], CacheDriver]:
    def make(context: HistoryContext) -> CacheDriver:
        if context.mutant:
            with COUNTER.open("a", encoding="utf-8") as fh:
                fh.write(f"{{context.mutant}}\\n")
            return CacheDriver(IMPLEMENTATIONS[context.mutant])
        return CacheDriver(IMPLEMENTATIONS[default_key])

    return make


@pytest.fixture
def lru_driver() -> Callable[[HistoryContext], CacheDriver]:
    return _counted_factory("list")


@pytest.fixture
def ordered_driver() -> Callable[[HistoryContext], CacheDriver]:
    return _counted_factory("ordered")
""",
        encoding="utf-8",
    )

    full_res = pytester.runpytest("-k", "test_lru_cache and mutant", "--quint-mutant-mode=full")
    full_res.assert_outcomes(passed=1)
    full_calls = len(counter.read_text(encoding="utf-8").splitlines())
    assert full_calls > 1  # full mode replays witness + all 12 samples

    counter.unlink()
    fast_res = pytester.runpytest("--quint-require-complete", "--quint-mutant-mode=fast")
    fast_res.assert_outcomes(passed=34)
    fast_calls = len(counter.read_text(encoding="utf-8").splitlines())
    # 2 test functions x 1 mutant x 1 catching witness = 2 calls (vs 2 x 13 = 26 in full mode!)
    assert fast_calls == 2
    ev = _receipt(example)
    assert ev["mutant_mode"] == "fast"
    assert "caught only by witnesses" not in fast_res.stdout.str()


def test_skip_unchanged_preserves_outcomes_chains_and_invalidates(pytester: pytest.Pytester, example: Path) -> None:
    prior = example / ".artifacts/quint-connect/results.json"

    # Run 1: establish verified passing receipt.
    run1 = pytester.runpytest("--quint-require-complete")
    run1.assert_outcomes(passed=34)
    ev1 = _receipt(example)
    fp1 = ev1["contracts"][0]["proof_fingerprint"]
    assert fp1

    # Run 2: pointing --quint-skip-unchanged directly at results.json skips cleanly, stays complete,
    # and preserves verified outcomes, commands, and mutations for downstream reports and chained runs.
    run2 = pytester.runpytest("--quint-require-complete", "--quint-skip-unchanged", str(prior))
    run2.assert_outcomes(skipped=34)
    assert run2.ret == pytest.ExitCode.OK
    assert "skipped (unchanged; verified by prior receipt" in run2.stdout.str()
    ev2 = _receipt(example)
    assert ev2["status"] == "passed"
    assert ev2["contracts"][0]["skipped_unchanged"] is True
    assert ev2["contracts"][0]["proof_fingerprint"] == fp1
    assert ev2["contracts"][0].get("commands") == ev1["contracts"][0]["commands"]
    assert all(
        t["complete"]
        and t["skipped_unchanged"]
        and t["outcomes"]
        and all(v == "passed" for v in t["outcomes"].values())
        for t in ev2["contracts"][0]["tests"]
    )

    # Run 2b: chaining --quint-skip-unchanged on Run 2's receipt also skips cleanly.
    run2b = pytester.runpytest("--quint-require-complete", "--quint-skip-unchanged", str(prior))
    run2b.assert_outcomes(skipped=34)
    assert _receipt(example)["status"] == "passed"

    # Run 3: --quint-fresh overrides --quint-skip-unchanged.
    run3 = pytester.runpytest("--quint-require-complete", "--quint-fresh", "--quint-skip-unchanged", str(prior))
    run3.assert_outcomes(passed=34)
    assert _receipt(example)["contracts"][0].get("skipped_unchanged") is None

    # Run 4: adding a new test function targeting the same contract must NOT be falsely skipped.
    test_mod = example / "test_lru_contract.py"
    original_test_mod = test_mod.read_text(encoding="utf-8")
    test_mod.write_text(
        original_test_mod + '\ntest_lru_extra = quint_contract("quint-connect.json", driver="lru_driver")\n',
        encoding="utf-8",
    )
    run4 = pytester.runpytest("--quint-require-complete", "--quint-skip-unchanged", str(prior))
    run4.assert_outcomes(passed=51)
    assert _receipt(example)["contracts"][0].get("skipped_unchanged") is None
    test_mod.write_text(original_test_mod, encoding="utf-8")

    # Run 5: editing a tracked source file invalidates the proof fingerprint and forces execution.
    src = example / "lru_cache.py"
    src.write_text(src.read_text(encoding="utf-8") + "\n# touch\n", encoding="utf-8")
    run5 = pytester.runpytest("--quint-require-complete", "--quint-skip-unchanged", str(prior))
    run5.assert_outcomes(passed=34)
    assert _receipt(example)["contracts"][0]["proof_fingerprint"] != fp1


def test_skip_unchanged_never_trusts_partial_failed_or_missing_test_receipt(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    for status, mode in (
        ("partial", "generate-and-replay"),
        ("failed", "generate-and-replay"),
        ("passed", "replay-only"),
    ):
        bad.write_text(
            json.dumps(
                {
                    "status": status,
                    "mode": mode,
                    "contracts": [
                        {
                            "name": "c",
                            "proof_fingerprint": "abc",
                            "tests": [{"test": "t", "complete": True, "not_passed": []}],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        assert prior_passing_contract(bad, "c", "abc") is None

    good = {
        "status": "passed",
        "mode": "generate-and-replay",
        "contracts": [
            {
                "name": "c",
                "proof_fingerprint": "abc",
                "tests": [{"test": "test_a.py::test_one", "complete": True, "not_passed": []}],
            }
        ],
    }
    assert prior_passing_contract(good, "c", "abc", required_tests=("test_a.py::test_one",)) is not None
    assert (
        prior_passing_contract(good, "c", "abc", required_tests=("test_a.py::test_one", "test_a.py::test_renamed"))
        is None
    )


def test_quint_contract_flag_selects_modularly(pytester: pytest.Pytester, example: Path) -> None:
    # Unknown contract name fails fast with UsageError naming discovered contracts.
    typo = pytester.runpytest("--quint-contract", "other-contract")
    assert typo.ret == pytest.ExitCode.USAGE_ERROR
    assert "lru-cache" in typo.stderr.str()

    # Add a second contract manifest and require both in pytest.ini; sharding one must pass cleanly.
    second_dir = example / "second"
    second_dir.mkdir()
    for name in ("lru.qnt", "quint-connect.json", "lru_cache.py"):
        shutil.copyfile(example / name, second_dir / name)
    manifest2 = json.loads((second_dir / "quint-connect.json").read_text(encoding="utf-8"))
    manifest2["name"] = "lru-second"
    (second_dir / "quint-connect.json").write_text(json.dumps(manifest2, indent=2), encoding="utf-8")
    (example / "pytest.ini").write_text(
        "[pytest]\nquint_required_contracts =\n    lru-cache\n    lru-second\n", encoding="utf-8"
    )
    (example / "test_second_contract.py").write_text(
        'from pytest_quint_connect import quint_contract\ntest_second = quint_contract("second/quint-connect.json", driver="lru_driver")\n',
        encoding="utf-8",
    )

    sharded = pytester.runpytest("--quint-contract", "lru-cache", "--quint-require-complete")
    sharded.assert_outcomes(passed=34, deselected=17)
    ev = _receipt(example)
    assert ev["status"] == "passed"
    assert [c["name"] for c in ev["contracts"]] == ["lru-cache"]


def test_fingerprint_cli_outputs_json_and_text(example: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_main(["fingerprint", str(example / "quint-connect.json")]) == 0
    out = capsys.readouterr().out
    assert "proof_fingerprint:" in out and "lru.qnt" in out

    assert cli_main(["fingerprint", str(example / "quint-connect.json"), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["contract"] == "lru-cache"
    assert len(payload["proof_fingerprint"]) == 64
    assert "lru.qnt" in payload["files"] and "lru_cache.py" in payload["files"]

    # Directory path resolves <dir>/quint-connect.json cleanly without crashing.
    assert cli_main(["fingerprint", str(example), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == payload


def test_xdist_worker_state_persists_merges_and_shares_fresh_session_stamp(
    pytester: pytest.Pytester, example: Path
) -> None:
    # Real pytest-xdist with 2 workers under --quint-fresh --quint-require-complete:
    # the first worker generates once and stamps .quint-session.json, the second reuses
    # the traces without deleting them, and the controller merges both workers cleanly.
    result = pytester.runpytest("-n", "2", "--quint-fresh", "--quint-require-complete")
    result.assert_outcomes(passed=34)

    workers_dir = example / ".artifacts/quint-connect/_workers"
    assert not workers_dir.exists()
    stamp_file = example / ".artifacts/quint-connect/lru-cache/.quint-session.json"
    assert stamp_file.is_file()
    stamp = json.loads(stamp_file.read_text(encoding="utf-8"))
    assert stamp.get("run_uid")

    receipt = json.loads((example / ".artifacts/quint-connect/results.json").read_text(encoding="utf-8"))
    assert receipt["status"] == "passed"
    assert len(receipt["contracts"][0]["tests"]) == 2
    assert all(t["complete"] for t in receipt["contracts"][0]["tests"])


def test_incremental_attest_caches_and_still_catches_escape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "src"
    pkg = src / "demo_pkg"
    pkg.mkdir(parents=True)
    good_file = pkg / "__init__.py"
    good_file.write_text("X = 1\n", encoding="utf-8")
    (tmp_path / "m.qnt").write_text("module m {}\n", encoding="utf-8")
    manifest = tmp_path / "quint-connect.json"
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "module": "m",
                "model": "m.qnt",
                "invariant": "ok",
                "actions": {"init": "init"},
                "bounds": {"seed": 1, "max_samples": 1, "max_steps": 1, "n_traces": 1},
                "attest": {"package": "demo_pkg", "source": "src"},
            }
        ),
        encoding="utf-8",
    )
    contract = load_contract(manifest)

    mod = types.ModuleType("demo_pkg")
    mod.__file__ = str(good_file)
    monkeypatch.setitem(sys.modules, "demo_pkg", mod)

    verified: dict[str, tuple[str, str]] = {}
    first = imported_modules(contract, verified=verified)
    assert first == {"demo_pkg": "src/demo_pkg/__init__.py"}
    assert "demo_pkg" in verified

    # Second step reuses cache cleanly.
    assert imported_modules(contract, verified=verified) == first

    # A newly imported submodule from outside attest.source MUST still raise ImportEscape!
    escaped_file = tmp_path / "site_packages" / "sub.py"
    escaped_file.parent.mkdir()
    escaped_file.write_text("Y = 2\n", encoding="utf-8")
    bad_mod = types.ModuleType("demo_pkg.sub")
    bad_mod.__file__ = str(escaped_file)
    monkeypatch.setitem(sys.modules, "demo_pkg.sub", bad_mod)
    with pytest.raises(ImportEscape):
        imported_modules(contract, verified=verified)


def test_filtered_k_with_skip_unchanged_does_not_certify_complete(
    pytester: pytest.Pytester, example: Path, tmp_path: Path
) -> None:
    art1 = tmp_path / "art1"
    full = pytester.runpytest(f"--quint-artifacts={art1}", "--quint-require-complete")
    full.assert_outcomes(passed=34)

    art2 = tmp_path / "art2"
    filtered = pytester.runpytest(
        "-k",
        "witness",
        f"--quint-artifacts={art2}",
        f"--quint-skip-unchanged={art1 / 'results.json'}",
        "--quint-require-complete",
    )
    assert filtered.ret == pytest.ExitCode.TESTS_FAILED
    receipt2 = json.loads((art2 / "results.json").read_text(encoding="utf-8"))
    assert receipt2["status"] == "partial"


def test_xdist_controller_snapshots_prior_receipt_for_in_place_skip(tmp_path: Path) -> None:
    from pytest_quint_connect.plugin import _PRIOR_RECEIPT, _WORKERS_DIR, _Session, pytest_configure

    artifacts = tmp_path / "art"
    artifacts.mkdir()
    prior_payload = {"tool": "pytest-quint-connect", "status": "passed", "mode": "generate-and-replay", "contracts": []}
    receipt_path = artifacts / "results.json"
    receipt_path.write_text(json.dumps(prior_payload), encoding="utf-8")

    class _Cfg:
        def __init__(self, *, worker: bool) -> None:
            self.rootpath = tmp_path
            self.inipath = None
            self.stash: dict[object, object] = {}
            self.option = types.SimpleNamespace(numprocesses=None if worker else 2)
            self.workerinput = {"workerid": "gw0", "testrunuid": "uid-1"} if worker else None

        def addinivalue_line(self, name: str, line: str) -> None:
            pass

        def getoption(self, name: str, default: object = None) -> object:
            return {
                "quint_artifacts": str(artifacts),
                "quint_replay": None,
                "quint_mutant": None,
                "quint_require_complete": True,
                "quint_fresh": False,
                "quint_mutant_mode": "full",
                "quint_contracts": None,
                "quint_skip_unchanged": str(receipt_path),
                "inifilename": None,
            }.get(name, default)

        def getini(self, name: str) -> object:
            return {
                "quint_artifacts": str(artifacts),
                "quint_required_contracts": [],
                "quint_timeout": "300",
                "quint_trace_cache": True,
                "quint_mutant_mode": "full",
            }[name]

    controller_cfg = _Cfg(worker=False)
    pytest_configure(controller_cfg)  # type: ignore[arg-type]
    # Controller overwrote results.json with "running", but snapshotted prior receipt for workers!
    assert json.loads(receipt_path.read_text(encoding="utf-8"))["status"] == "running"
    assert (artifacts / _WORKERS_DIR / _PRIOR_RECEIPT).is_file()

    worker_session = _Session(_Cfg(worker=True))  # type: ignore[arg-type]
    assert worker_session.prior_receipt_data == prior_payload


def test_cached_setup_error_does_not_accumulate_quadratic_tracebacks(example: Path, pytester: pytest.Pytester) -> None:
    """Re-raising a cached contract setup failure must keep O(1) traceback depth per item."""
    _ = example
    result = pytester.runpytest("--quint", "missing-quint-executable")
    result.assert_outcomes(errors=34)
    out = result.stdout.str()
    # Before the fresh-exception fix, 34 items accumulated ~29,000 lines of repeated traceback frames.
    assert len(out.splitlines()) < 2500
    assert "configured Quint executable not found" in out


def test_compile_ir_cache_hit_miss_invalidation_and_corruption_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """compile_ir caches JSON IR by transitive model hashes and self-heals corrupted entries."""
    import pytest_quint_connect.codegen as codegen_mod

    quint = resolve_quint(DEFAULT_QUINT_VERSION, tmp_path / "logs")
    from pytest_quint_connect.cache import ir_cache_key
    from pytest_quint_connect.codegen import compile_ir
    from pytest_quint_connect.quint import _tool_identity

    helper = tmp_path / "helper.qnt"
    helper.write_text("module helper { pure def bump(x: int): int = x + 1 }\n", encoding="utf-8")
    model = tmp_path / "demo.qnt"
    model.write_text(
        'module demo {\n  import helper.* from "./helper"\n  var n: int\n'
        "  action init = { n' = 0 }\n  action step = { n' = bump(n) }\n  val inv = n >= 0\n}\n",
        encoding="utf-8",
    )
    manifest = tmp_path / "quint-connect.json"
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "name": "ir-demo",
                "module": "demo",
                "model": "demo.qnt",
                "invariant": "inv",
                "actions": {"init": "init", "step": "step"},
                "bounds": {"seed": 1, "max_samples": 1, "max_steps": 1, "n_traces": 1},
            }
        ),
        encoding="utf-8",
    )
    contract = load_contract(manifest)
    cache_root = tmp_path / "cache"

    calls = 0
    real_run = codegen_mod.run

    def counting_run(*args, **kwargs):
        nonlocal calls
        calls += 1
        return real_run(*args, **kwargs)

    monkeypatch.setattr(codegen_mod, "run", counting_run)

    ir1 = compile_ir(contract, quint, cache_root=cache_root)
    assert calls == 1
    assert "modules" in ir1

    # Second call with unchanged files hits cache without invoking Quint.
    ir2 = compile_ir(contract, quint, cache_root=cache_root)
    assert calls == 1
    assert ir2 == ir1

    # Corrupting the cached IR entry triggers self-healing recompilation.
    key = ir_cache_key(contract, quint.version, tool_id=_tool_identity(quint, cache_root))
    entry = cache_root / "ir" / f"{key}.json"
    assert entry.is_file()
    entry.write_text('{"schema": 1, "sha256": "bad", "ir": {}}', encoding="utf-8")
    ir3 = compile_ir(contract, quint, cache_root=cache_root)
    assert calls == 2
    assert ir3 == ir1

    # Editing a transitive import changes the cache key and recompiles.
    helper.write_text("module helper { pure def bump(x: int): int = x + 2 }\n", encoding="utf-8")
    key2 = ir_cache_key(contract, quint.version, tool_id=_tool_identity(quint, cache_root))
    assert key2 != key
    compile_ir(contract, quint, cache_root=cache_root)
    assert calls == 3


def test_the_rust_evaluator_is_fetched_once_before_quint_runs_in_parallel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quint processes that download the evaluator at the same time read each other's half-written archive."""
    import pytest_quint_connect.quint as quint_mod
    from pytest_quint_connect.quint import QuintError, QuintTool, _generate_fresh

    monkeypatch.setenv("PYTEST_QUINT_CONNECT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(quint_mod, "_EVALUATORS_READY", set())
    calls: list[str] = []

    def fake_run(arguments: list[str], log: Path, *, cwd: Path | None = None, timeout: float = 300) -> str:
        calls.append(log.name)
        if log.name != "rust-evaluator.log":
            raise QuintError(f"failed in {arguments[1]}")
        assert (tmp_path / "cache" / "locks" / "rust-evaluator.lock").is_file(), "other sessions wait for the download"
        assert arguments[arguments.index("--backend") + 1] == "rust"
        return ""

    monkeypatch.setattr(quint_mod, "run", fake_run)
    contract = load_contract(EXAMPLE / "quint-connect.json")
    tool = QuintTool(tmp_path / "quint", "0.35.0", (str(tmp_path / "quint"),))
    for name, backend in (("first", "rust"), ("second", "rust"), ("other", "typescript")):
        (tmp_path / name).mkdir()
        with pytest.raises(QuintError, match="failed in typecheck"):
            _generate_fresh(replace(contract, backend=backend), tmp_path / name, tool, key="k", timeout=30)
    assert calls[0] == "rust-evaluator.log" and calls.count("rust-evaluator.log") == 1


def test_generate_fresh_preserves_deterministic_command_order_and_typecheck_error_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrent Quint execution still records [typecheck, test, run] and surfaces typecheck first."""
    import threading

    import pytest_quint_connect.quint as quint_mod
    from pytest_quint_connect.quint import QuintError, QuintTool, _generate_fresh

    contract = load_contract(EXAMPLE / "quint-connect.json")
    tool = QuintTool(tmp_path / "quint", "0.35.0", [str(tmp_path / "quint")])
    output = tmp_path / "out"
    output.mkdir()

    barrier = threading.Barrier(3, timeout=5)

    def fake_run(arguments: list[str], log: Path, *, cwd: Path | None = None, timeout: float = 300) -> str:
        subcommand = arguments[1]
        barrier.wait()
        raise QuintError(f"failed in {subcommand}")

    monkeypatch.setattr(quint_mod, "run", fake_run)
    with pytest.raises(QuintError, match="failed in typecheck"):
        _generate_fresh(contract, output, tool, key="k", timeout=30)
