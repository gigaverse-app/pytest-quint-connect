"""--quint-skip-unchanged skips only when everything the earlier passing run loaded is unchanged."""

import itertools
import json
import os
import shutil
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from lru_support import EXAMPLE

from pytest_quint_connect.cache import RuntimeInputs, installed_distributions, merge_runtime_inputs

CASES = 8  # one witness, one sample, one mutant and coverage, for each of the two contract tests


@pytest.fixture
def project(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The LRU contract in ``contracts/``, driving a product that also imports ``app/policy.py``.

    No manifest names ``app/policy.py``: it lies outside the contract directory and is not in ``sources``.
    """
    # lru_support loaded this checkout's example; in-process sessions must import the project's own copy.
    for name in ("lru_cache", "lru_cache_driver"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    root = pytester.path
    (root / ".git").mkdir()
    contracts = root / "contracts"
    contracts.mkdir()
    for name in ("lru.qnt", "lru_cache.py", "lru_cache_driver.py", "test_lru_contract.py"):
        shutil.copyfile(EXAMPLE / name, contracts / name)
    manifest = json.loads((EXAMPLE / "quint-connect.json").read_text(encoding="utf-8"))
    manifest["witnesses"] = manifest["witnesses"][:1]
    manifest["bounds"] = {"seed": 7, "max_samples": 40, "max_steps": 6, "n_traces": 1}
    (contracts / "quint-connect.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    app = root / "app"
    app.mkdir()
    (app / "__init__.py").write_text("", encoding="utf-8")
    (app / "policy.py").write_text("CAPACITY = 2\n", encoding="utf-8")
    (app / "lazy.py").write_text("LOADED = True\n", encoding="utf-8")
    conftest = (EXAMPLE / "conftest.py").read_text(encoding="utf-8")
    conftest = conftest.replace("import pytest\n", "import pytest\nfrom app import policy\n", 1)
    conftest = conftest.replace("cache_type(2)", "cache_type(policy.CAPACITY)")
    conftest = conftest.replace(
        "    def fetch(self, key: str) -> None:\n",
        "    def fetch(self, key: str) -> None:\n        import app.lazy  # noqa: F401\n\n",
    )
    assert conftest.count("policy.CAPACITY") == 2 and "import app.lazy" in conftest
    (contracts / "conftest.py").write_text(conftest, encoding="utf-8")
    (contracts / "pytest.ini").write_text(
        "[pytest]\npythonpath = . .. ../vendor/site-packages\nquint_required_contracts = lru-cache\n", encoding="utf-8"
    )
    return root


def _run(pytester: pytest.Pytester, *options: str) -> pytest.RunResult:
    return pytester.runpytest("-c", "contracts/pytest.ini", "contracts", "--quint-require-complete", *options)


def _skip(pytester: pytest.Pytester, *options: str) -> pytest.RunResult:
    return _run(pytester, f"--quint-skip-unchanged={_receipt_path(pytester.path)}", *options)


def _receipt_path(root: Path) -> Path:
    return root / "contracts/.artifacts/quint-connect/results.json"


def _receipt(root: Path) -> dict[str, Any]:
    return json.loads(_receipt_path(root).read_text(encoding="utf-8"))


def _refusal(result: pytest.RunResult) -> str:
    lines = [line for line in result.stdout.str().splitlines() if "not skipped" in line]
    assert len(lines) == 1, lines
    return lines[0]


def test_a_changed_product_module_no_manifest_names_runs_the_contract_again(
    pytester: pytest.Pytester, project: Path
) -> None:
    _run(pytester).assert_outcomes(passed=CASES)
    # Nothing changed: skipped, and the skipping session's own receipt still carries the evidence.
    for _ in range(2):
        unchanged = _skip(pytester)
        unchanged.assert_outcomes(skipped=CASES)
        assert unchanged.ret == pytest.ExitCode.OK and "not skipped" not in unchanged.stdout.str()

    # The product breaks. The earlier pass must not be read as this code's. The new text has another length: Python
    # keeps using compiled code when a source changes within one second and stays the same size.
    (project / "app/policy.py").write_text("CAPACITY = 1  # too small\n", encoding="utf-8")
    broken = _skip(pytester)
    assert broken.ret == pytest.ExitCode.TESTS_FAILED
    assert broken.parseoutcomes().get("skipped") is None
    assert "lru-cache: not skipped: app/policy.py changed" in _refusal(broken)


def test_a_module_loaded_only_while_replaying_counts(pytester: pytest.Pytester, project: Path) -> None:
    _run(pytester).assert_outcomes(passed=CASES)
    (project / "app/lazy.py").write_text("LOADED = 'differently'\n", encoding="utf-8")
    changed = _skip(pytester)
    changed.assert_outcomes(passed=CASES)
    assert "app/lazy.py changed" in _refusal(changed)

    (project / "app/lazy.py").unlink()
    missing = _skip(pytester)
    assert missing.ret == pytest.ExitCode.TESTS_FAILED
    assert "app/lazy.py is missing" in _refusal(missing)


def test_a_receipt_without_runtime_inputs_never_skips(pytester: pytest.Pytester, project: Path) -> None:
    _run(pytester).assert_outcomes(passed=CASES)
    receipt = _receipt(project)
    receipt.pop("runtime_inputs", None)
    for contract in receipt["contracts"]:
        contract.pop("runtime_inputs", None)
    _receipt_path(project).write_text(json.dumps(receipt), encoding="utf-8")

    older = _skip(pytester)
    older.assert_outcomes(passed=CASES)
    assert "records no runtime inputs" in _refusal(older)
    # That run recorded them, so the next one skips.
    _skip(pytester).assert_outcomes(skipped=CASES)


def test_xdist_workers_record_and_compare_runtime_inputs(pytester: pytest.Pytester, project: Path) -> None:
    _run(pytester, "-n", "2").assert_outcomes(passed=CASES)
    receipt = _receipt(project)
    [evidence] = receipt["runtime_inputs"].values()
    assert {"app/policy.py", "app/lazy.py", "contracts/conftest.py", "contracts/pytest.ini"} <= set(evidence["files"])
    _skip(pytester, "-n", "2").assert_outcomes(skipped=CASES)
    _skip(pytester).assert_outcomes(skipped=CASES)  # a serial session reads a parallel session's receipt

    (project / "app/lazy.py").write_text("LOADED = 'differently'\n", encoding="utf-8")
    changed = _skip(pytester, "-n", "2")
    changed.assert_outcomes(passed=CASES)
    assert "app/lazy.py changed" in _refusal(changed)


def test_a_changed_dependency_or_project_option_runs_the_contract_again(
    pytester: pytest.Pytester, project: Path
) -> None:
    metadata = project / "vendor/site-packages/demo_dep-1.0.dist-info/METADATA"
    metadata.parent.mkdir(parents=True)
    metadata.write_text("Metadata-Version: 2.1\nName: demo-dep\nVersion: 1.0\n", encoding="utf-8")
    _run(pytester).assert_outcomes(passed=CASES)
    _skip(pytester, "-q", "-p", "no:cacheprovider").assert_outcomes(skipped=CASES)

    # The project's own option picks another implementation: the receipt says nothing about that one.
    faulty = _skip(pytester, "--lru-implementation", "stale-read")
    assert faulty.ret == pytest.ExitCode.TESTS_FAILED
    assert "--lru-implementation" in _refusal(faulty) and "stale-read" not in _refusal(faulty)

    _run(pytester).assert_outcomes(passed=CASES)
    metadata.write_text("Metadata-Version: 2.1\nName: demo-dep\nVersion: 1.1\n", encoding="utf-8")
    upgraded = _skip(pytester)
    upgraded.assert_outcomes(passed=CASES)
    assert "installed distributions changed" in _refusal(upgraded)


@pytest.mark.parametrize(
    ("path", "reason"),
    [("app/policy_plugin.py", "the modules in app/ changed"), ("conftest.py", "conftest.py is new")],
)
def test_a_new_file_the_earlier_run_could_not_load_runs_the_contract_again(
    pytester: pytest.Pytester, project: Path, path: str, reason: str
) -> None:
    _run(pytester, "--confcutdir=.").assert_outcomes(passed=CASES)
    (project / path).write_text("ADDED = True\n", encoding="utf-8")
    added = _skip(pytester, "--confcutdir=.")
    added.assert_outcomes(passed=CASES)
    assert reason in _refusal(added)


@pytest.mark.parametrize("through", ["ini override", "PYTHONPATH"])
def test_another_copy_of_the_product_runs_the_contract_again(
    pytester: pytest.Pytester, project: Path, monkeypatch: pytest.MonkeyPatch, through: str
) -> None:
    """Every recorded file is unchanged, but this session imports the same modules from somewhere else."""
    _run(pytester).assert_outcomes(passed=CASES)
    other = project / "other"
    shutil.copytree(project / "app", other / "app", ignore=shutil.ignore_patterns("__pycache__"))
    (other / "app/policy.py").write_text("CAPACITY = 1\n", encoding="utf-8")
    if through == "PYTHONPATH":
        (project / "contracts/pytest.ini").write_text("[pytest]\npythonpath = .\n", encoding="utf-8")
        monkeypatch.syspath_prepend(str(project))
        _run(pytester).assert_outcomes(passed=CASES)
        monkeypatch.syspath_prepend(str(other))
        swapped = _skip(pytester)
        assert "other/app/__init__.py is new" in _refusal(swapped)
    else:
        swapped = _skip(pytester, "-o", "pythonpath=. ../other")
        assert "--override-ini changed" in _refusal(swapped)
    assert swapped.ret == pytest.ExitCode.TESTS_FAILED


def test_a_file_edited_while_the_run_used_it_is_never_evidence(pytester: pytest.Pytester, project: Path) -> None:
    conftest = project / "contracts/conftest.py"
    original = conftest.read_text(encoding="utf-8")
    edit = "        policy_file = __import__('pathlib').Path(policy.__file__)\n        policy_file.write_text('CAPACITY = 2  # edited\\n')\n"
    conftest.write_text(
        original.replace("    def inspect(self) -> None:\n", "    def inspect(self) -> None:\n" + edit),
        encoding="utf-8",
    )
    _run(pytester).assert_outcomes(passed=CASES)
    [evidence] = _receipt(project)["runtime_inputs"].values()
    assert evidence["files"]["app/policy.py"] is None
    assert evidence["files"]["app/lazy.py"]
    rerun = _skip(pytester)
    rerun.assert_outcomes(passed=CASES)
    assert "app/policy.py changed while the earlier run used it" in _refusal(rerun)


def test_shard_receipts_combine_by_uniting_their_evidence(pytester: pytest.Pytester, project: Path) -> None:
    """The union a merge writes: each contract keeps its own evidence, so shards never contradict each other."""
    contracts = project / "contracts"
    second = contracts / "second"
    second.mkdir()
    shutil.copyfile(contracts / "lru.qnt", second / "lru.qnt")
    manifest = json.loads((contracts / "quint-connect.json").read_text(encoding="utf-8"))
    (second / "quint-connect.json").write_text(
        json.dumps(manifest | {"name": "lru-second", "sources": []}), encoding="utf-8"
    )
    (second / "conftest.py").write_text(
        "import pytest\nfrom lru_cache_driver import LruCacheDriver\n\n\n@pytest.fixture\n"
        "def second_driver(lru_driver, monkeypatch):\n"
        '    monkeypatch.setattr(LruCacheDriver, "__quint_contract__", "lru-second")\n    return lru_driver\n',
        encoding="utf-8",
    )
    (second / "test_second.py").write_text(
        "from pytest_quint_connect import quint_contract\n"
        'test_second = quint_contract("quint-connect.json", driver="second_driver")\n',
        encoding="utf-8",
    )
    shards = []
    for name in ("lru-cache", "lru-second"):
        assert _run(pytester, "--quint-contract", name).ret == pytest.ExitCode.OK
        shards.append(_receipt(project))
    merged = shards[0] | {
        "contracts": [entry for shard in shards for entry in shard["contracts"]],
        "runtime_inputs": {key: value for shard in shards for key, value in shard["runtime_inputs"].items()},
    }
    _receipt_path(project).write_text(json.dumps(merged), encoding="utf-8")
    _skip(pytester).assert_outcomes(skipped=CASES + CASES // 2)


def _evidence(files: dict[str, str | None], **environment: Any) -> dict[str, Any]:
    base = {"schema": 1, "python": "3", "platform": "p", "distributions": "d", "options": {}}
    return base | environment | {"files": files, "folders": {}}


def test_merging_workers_unites_files_and_never_picks_a_side() -> None:
    one = _evidence({"a.py": "1", "b.py": "1", "c.py": None})
    two = _evidence({"b.py": "2", "c.py": "3", "d.py": "4"})
    assert merge_runtime_inputs([one, two]) == [_evidence({"a.py": "1", "b.py": None, "c.py": None, "d.py": "4"})]
    other = _evidence({"a.py": "1"}, python="4")
    assert merge_runtime_inputs([one, other, one]) == [one, other]


def test_evidence_covers_code_outside_the_repository_but_not_installed_packages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, shared = tmp_path / "repo", tmp_path / "shared/lib.py"
    (repository / ".git").mkdir(parents=True)
    shared.parent.mkdir()
    shared.write_text("X = 1\n", encoding="utf-8")
    installed = repository / ".venv/lib/python3/site-packages/dep.py"
    installed.parent.mkdir(parents=True)
    installed.write_text("X = 1\n", encoding="utf-8")
    generated = repository / ".artifacts/work/copy.py"
    generated.parent.mkdir(parents=True)
    generated.write_text("X = 1\n", encoding="utf-8")
    # Settings-style modules replace themselves with an instance, which has no __file__.
    settings = repository / "settings.py"
    settings.write_text("class Settings:\n    def get(self): return 1\n", encoding="utf-8")
    scope: dict[str, Any] = {}
    exec(compile(settings.read_text(encoding="utf-8"), str(settings), "exec"), scope)
    for name, path in (("t_shared", shared), ("t_dep", installed), ("t_generated", generated)):
        module = types.ModuleType(name)
        module.__file__ = str(path)
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setitem(sys.modules, "t_settings", scope["Settings"]())

    inputs = RuntimeInputs(repository / "contracts", repository / ".artifacts", started_ns=2**63, options={})
    inputs.observe(sys.modules.values())
    files = inputs.evidence()["files"]
    assert files["settings.py"] and files[shared.resolve().as_posix()]
    assert not [name for name in files if name.endswith(("dep.py", "copy.py"))]
    assert not [name for name in files if "json/__init__.py" in name or "_pytest" in name]


def test_installed_distributions_tracks_local_builds_by_content_and_ignores_editable_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    environments = itertools.count()

    def install(name: str, version: str, record: str = "", direct: dict[str, Any] | None = None) -> str:
        # A fresh directory each time: importlib.metadata caches a directory's listing by its modification time.
        site = tmp_path / str(next(environments)) / "site-packages"
        monkeypatch.setattr(sys, "path", [str(site)])
        info = site / f"{name}-{version}.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8")
        (info / "RECORD").write_text(record, encoding="utf-8")
        if direct is not None:
            (info / "direct_url.json").write_text(json.dumps(direct), encoding="utf-8")
        return installed_distributions()

    assert install("dep", "1.0", "dep.py,sha256=a,1\n") != install("dep", "1.1", "dep.py,sha256=a,1\n")
    # `pip install .` and tox put the product itself in site-packages, usually without a version bump.
    local = {"url": "file:///src/product", "dir_info": {}}
    built = install("product", "1.0", "product.py,sha256=a,1\n../bin/run,sha256=x,1\n", local)
    assert install("product", "1.0", "product.py,sha256=b,1\n../bin/run,sha256=x,1\n", local) != built
    assert install("product", "1.0", "product.py,sha256=a,1\n../bin/run,sha256=y,1\n", local) == built
    # An editable install's code is read from its checkout, file by file; its version often names the commit.
    editable = {"url": "file:///src/product", "dir_info": {"editable": True}}
    assert install("product", "1.0.dev1", "", editable) == install("product", "1.0.dev2", "", editable)


@pytest.mark.parametrize("option", ["--quint-skip-unchanged", "--quint-artifacts", "--quint"])
def test_a_spaced_path_that_moves_the_rootdir_is_an_error(
    pytester: pytest.Pytester, project: Path, tmp_path_factory: pytest.TempPathFactory, option: str
) -> None:
    """pytest reads options it does not know yet as test paths, so an existing PATH moves rootdir and hides the ini."""
    elsewhere = tmp_path_factory.mktemp("elsewhere") / "existing"
    elsewhere.mkdir()
    os.chdir(project / "contracts")
    spaced = pytester.runpytest(option, str(elsewhere), "--collect-only")
    assert spaced.ret == pytest.ExitCode.USAGE_ERROR
    assert f"write {option}=" in spaced.stderr.str()
    # The same path is harmless joined with "=", or beside an explicit configuration.
    assert pytester.runpytest(f"{option}={elsewhere}", "--collect-only").ret == pytest.ExitCode.OK
    assert pytester.runpytest("-c", "pytest.ini", option, str(elsewhere), "--collect-only").ret == pytest.ExitCode.OK


def test_a_spaced_path_that_keeps_the_rootdir_is_accepted(pytester: pytest.Pytester, project: Path) -> None:
    artifacts = project / "artifacts"
    artifacts.mkdir()
    (project / "pytest.ini").write_text("[pytest]\npythonpath = contracts .\n", encoding="utf-8")
    (project / "contracts/pytest.ini").unlink()
    os.chdir(project / "contracts")
    assert pytester.runpytest("--quint-artifacts", str(artifacts), "--collect-only").ret == pytest.ExitCode.OK
