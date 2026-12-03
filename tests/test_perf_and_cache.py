"""Tests for trace caching, transitive import hashing, fast mutants, xdist merging, and provable skipping."""

import json
import shutil
import sys
import types
from pathlib import Path

import pytest
from lru_support import EXAMPLE

from pytest_quint_connect.cache import (
    model_files,
    prior_passing_contract,
    proof_fingerprint,
    trace_cache_key,
)
from pytest_quint_connect.cli import main as cli_main
from pytest_quint_connect.contract import load_contract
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


def _receipt(root: Path) -> dict:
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

    key_before = trace_cache_key(contract, "0.33.1")
    cg_before = codegen_fingerprint(contract)
    pf_before, pf_files = proof_fingerprint(contract)
    assert "leaf.qnt" in pf_files and "mid.qnt" in pf_files

    # Editing a transitively imported .qnt module must invalidate every hash.
    (tmp_path / "leaf.qnt").write_text("module leaf { pure val X = 2 }\n", encoding="utf-8")
    assert trace_cache_key(contract, "0.33.1") != key_before
    assert codegen_fingerprint(contract) != cg_before
    assert proof_fingerprint(contract)[0] != pf_before


def test_trace_cache_hit_miss_and_fresh(
    pytester: pytest.Pytester, example: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache_dir = tmp_path / "isolated-cache"
    # Reuse the real bundled Quint if already installed, by copying or keeping QUINT_CACHE separate for traces.
    monkeypatch.setenv("PYTEST_QUINT_CONNECT_CACHE", str(cache_dir))

    # First run: cache miss -> fresh generation.
    first = pytester.runpytest("--quint-require-complete")
    first.assert_outcomes(passed=34)
    assert "15 fresh histories" in first.stdout.str()
    ev1 = _receipt(example)
    assert ev1["contracts"][0]["trace_source"] == "generated"
    key1 = ev1["contracts"][0]["trace_cache_key"]
    assert key1

    # Second run: cache hit -> cached histories, same key, still complete and passing.
    second = pytester.runpytest("--quint-require-complete")
    second.assert_outcomes(passed=34)
    assert "15 cached histories" in second.stdout.str()
    ev2 = _receipt(example)
    assert ev2["status"] == "passed" and ev2["mode"] == "generate-and-replay"
    assert ev2["contracts"][0]["trace_source"] == "cached"
    assert ev2["contracts"][0]["trace_cache_key"] == key1

    # --quint-fresh bypasses the trace cache.
    fresh = pytester.runpytest("--quint-require-complete", "--quint-fresh")
    fresh.assert_outcomes(passed=34)
    assert "15 fresh histories" in fresh.stdout.str()
    assert _receipt(example)["contracts"][0]["trace_source"] == "generated"

    # Even with a warm trace cache, a missing --quint executable MUST still fail.
    broken = pytester.runpytest("--quint", "missing-quint-executable")
    assert broken.ret != pytest.ExitCode.OK
    assert _receipt(example)["status"] == "failed"


def test_fast_mutant_mode_stops_at_first_catch(pytester: pytest.Pytester, example: Path, tmp_path: Path) -> None:
    counter = tmp_path / "mutant_calls.txt"
    conftest = (example / "conftest.py").read_text(encoding="utf-8")
    patched = conftest.replace(
        "return CacheDriver(IMPLEMENTATIONS[context.mutant] if context.mutant else chosen)",
        f"if context.mutant:\n"
        f"            with open({str(counter)!r}, 'a', encoding='utf-8') as _fh:\n"
        f"                _fh.write(context.mutant + '\\n')\n"
        f"        return CacheDriver(IMPLEMENTATIONS[context.mutant] if context.mutant else chosen)",
    ).replace(
        'return lambda context: CacheDriver(IMPLEMENTATIONS[context.mutant or "ordered"])',
        f"def _ordered(context: HistoryContext) -> CacheDriver:\n"
        f"        if context.mutant:\n"
        f"            with open({str(counter)!r}, 'a', encoding='utf-8') as _fh:\n"
        f"                _fh.write(context.mutant + '\\n')\n"
        f"        return CacheDriver(IMPLEMENTATIONS[context.mutant or 'ordered'])\n"
        f"    return _ordered",
    )
    (example / "conftest.py").write_text(patched, encoding="utf-8")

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


def test_skip_unchanged_and_invalidation(pytester: pytest.Pytester, example: Path) -> None:
    prior = example / ".artifacts/quint-connect/results.json"

    # Run 1: establish verified passing receipt.
    run1 = pytester.runpytest("--quint-require-complete")
    run1.assert_outcomes(passed=34)
    fp1 = _receipt(example)["contracts"][0]["proof_fingerprint"]
    assert fp1

    # Run 2: pointing --quint-skip-unchanged directly at results.json skips cleanly and stays complete!
    run2 = pytester.runpytest("--quint-require-complete", "--quint-skip-unchanged", str(prior))
    run2.assert_outcomes(skipped=34)
    assert run2.ret == pytest.ExitCode.OK
    assert "skipped (unchanged; verified by prior receipt" in run2.stdout.str()
    ev2 = _receipt(example)
    assert ev2["status"] == "passed"
    assert ev2["contracts"][0]["skipped_unchanged"] is True
    assert ev2["contracts"][0]["proof_fingerprint"] == fp1
    assert all(t["complete"] and t["skipped_unchanged"] for t in ev2["contracts"][0]["tests"])

    # Run 3: --quint-fresh overrides --quint-skip-unchanged.
    run3 = pytester.runpytest("--quint-require-complete", "--quint-fresh", "--quint-skip-unchanged", str(prior))
    run3.assert_outcomes(passed=34)
    assert _receipt(example)["contracts"][0].get("skipped_unchanged") is None

    # Run 4: editing a tracked source file invalidates the proof fingerprint and forces execution.
    src = example / "lru_cache.py"
    src.write_text(src.read_text(encoding="utf-8") + "\n# touch\n", encoding="utf-8")
    run4 = pytester.runpytest("--quint-require-complete", "--quint-skip-unchanged", str(prior))
    run4.assert_outcomes(passed=34)
    assert _receipt(example)["contracts"][0]["proof_fingerprint"] != fp1


def test_skip_unchanged_never_trusts_partial_or_failed_receipt(tmp_path: Path) -> None:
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


def test_quint_contract_flag_selects_modularly(pytester: pytest.Pytester, example: Path) -> None:
    res = pytester.runpytest("--quint-contract", "other-contract")
    res.assert_outcomes()  # all lru-cache cases deselected
    res_req = pytester.runpytest("--quint-contract", "other-contract", "--quint-require-complete")
    assert res_req.ret != pytest.ExitCode.OK
    assert _receipt(example)["status"] == "partial"


def test_fingerprint_cli_outputs_json_and_text(example: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_main(["fingerprint", str(example / "quint-connect.json")]) == 0
    out = capsys.readouterr().out
    assert "proof_fingerprint:" in out and "lru.qnt" in out

    assert cli_main(["fingerprint", str(example / "quint-connect.json"), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["contract"] == "lru-cache"
    assert len(payload["proof_fingerprint"]) == 64
    assert "lru.qnt" in payload["files"] and "lru_cache.py" in payload["files"]


def test_xdist_worker_state_persists_and_merges_on_controller(
    pytester: pytest.Pytester, example: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Simulate two xdist workers splitting the contract cases, followed by controller merge.
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw0")
    w0 = pytester.runpytest("-k", "witness or coverage")
    assert w0.ret == pytest.ExitCode.OK
    workers_dir = example / ".artifacts/quint-connect/_workers"
    assert (workers_dir / "gw0.json").is_file()
    # Workers do not write final results.json.
    assert not (example / ".artifacts/quint-connect/results.json").is_file()

    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw1")
    w1 = pytester.runpytest("-k", "sample or mutant")
    assert w1.ret == pytest.ExitCode.OK
    assert (workers_dir / "gw1.json").is_file()

    # Controller merges both worker files cleanly and verifies global completeness!
    monkeypatch.delenv("PYTEST_XDIST_WORKER")
    from pytest_quint_connect.plugin import _Session

    class _DummyConfig:
        rootpath = example
        inipath = None

        class _Inv:
            dir = example

        invocation_params = _Inv()

        class _Opt:
            numprocesses = 2

        option = _Opt()

        def getoption(self, name: str, default: object = None) -> object:
            return {"quint_require_complete": True, "quint_mutant_mode": "full"}.get(name, default)

        def getini(self, name: str) -> object:
            return {
                "quint_artifacts": ".artifacts/quint-connect",
                "quint_required_contracts": ["lru-cache"],
                "quint_timeout": "300",
                "quint_trace_cache": True,
                "quint_mutant_mode": "full",
            }[name]

    session = _Session(_DummyConfig())  # type: ignore[arg-type]
    assert session.merge_worker_states() is True
    session.check_required()
    assert session.incomplete == []
    merged_receipt = session.receipt("passed")
    assert merged_receipt["status"] == "passed"
    assert len(merged_receipt["contracts"][0]["tests"]) == 2
    assert all(t["complete"] for t in merged_receipt["contracts"][0]["tests"])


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
