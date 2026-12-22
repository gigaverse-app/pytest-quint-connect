"""``pytest-quint-connect merge``: receipts of real split sessions, judged like one unsplit session.

The splitter here deselects cases round-robin, as pytest-split does by duration. Each session is a separate pytest
process on a copy of the LRU example, in its own checkout, as CI jobs are.
"""

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from lru_support import EXAMPLE

from pytest_quint_connect.cli import main
from pytest_quint_connect.report import load, render_comment

SPLITTER = """\
import os

def pytest_collection_modifyitems(config, items):
    index, count = map(int, os.environ["SHARD"].split("/"))
    config.hook.pytest_deselected(items=[item for i, item in enumerate(items) if i % count != index])
    items[:] = items[index::count]
"""
SHARDS = 3


def checkout(directory: Path) -> Path:
    shutil.copytree(EXAMPLE, directory, ignore=shutil.ignore_patterns(".artifacts", "__pycache__", "README.md"))
    (directory / "splitter.py").write_text(SPLITTER, encoding="utf-8")
    for command in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "example"]):
        git(directory, *command)
    return directory


def git(directory: Path, *arguments: str) -> None:
    dates = {"GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false"]
    signing = ["-c", "commit.gpgsign=false"]
    subprocess.run(["git", *identity, *signing, *arguments], cwd=directory, env=os.environ | dates, check=True)


def session(directory: Path, shard: str, *arguments: str) -> Path:
    """Run one job's pytest and return its receipt."""
    command = [sys.executable, "-m", "pytest", "-q", "-p", "splitter", "-p", "no:cacheprovider", *arguments]
    environment = {key: value for key, value in os.environ.items() if not key.startswith("PYTEST_XDIST")}
    subprocess.run(
        command, cwd=directory, env=environment | {"SHARD": shard}, capture_output=True, timeout=120, check=False
    )
    return directory / ".artifacts/quint-connect/results.json"


@pytest.fixture(scope="module")
def full(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return session(checkout(tmp_path_factory.mktemp("full") / "repo"), "0/1", "--quint-require-complete")


@pytest.fixture(scope="module")
def split(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    base = tmp_path_factory.mktemp("split")
    with ThreadPoolExecutor(SHARDS) as jobs:
        return list(jobs.map(lambda i: session(checkout(base / f"job{i}"), f"{i}/{SHARDS}"), range(SHARDS)))


@pytest.fixture
def shards(split: list[Path], tmp_path: Path) -> list[Path]:
    """The split run's artifacts, as a final job downloads them; a test may edit its copy."""
    copies = []
    for index, receipt in enumerate(split):
        directory = tmp_path / "receipts" / f"shard-{index}"
        shutil.copytree(receipt.parent, directory, ignore=shutil.ignore_patterns("_work", "_workers"))
        copies.append(directory / "results.json")
    return copies


def read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def edit(path: Path, change: Callable[[dict[str, Any]], object]) -> None:
    data = read(path)
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def results_of(receipt: dict[str, Any]) -> list[dict[str, Any]]:
    """A receipt's test entries, with each caught mutant's trace by file name: its directory is the machine's."""
    tests = json.loads(json.dumps(receipt["contracts"][0]["tests"]))
    for test in tests:
        for mutation in test["mutations"].values():
            mutation["trace"] = Path(mutation["trace"]).name
    return tests


def merge(tmp_path: Path, receipts: list[Path], *options: str) -> tuple[int, dict[str, Any]]:
    output = tmp_path / "merged" / "results.json"
    code = main(["merge", *map(str, receipts), "--output", str(output), *options])
    return code, read(output) if output.is_file() else {}


def test_a_merged_three_way_split_equals_the_full_run(
    full: Path, shards: list[Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert [read(path)["status"] for path in shards] == ["partial"] * SHARDS
    code, merged = merge(tmp_path, shards, "--require-complete", "--expect", "3")
    assert code == 0, capsys.readouterr().out
    whole = read(full)
    assert merged["status"] == whole["status"] == "passed"
    machine = {"root", "contracts"}
    assert {key: merged[key] for key in whole if key not in machine} == {
        key: whole[key] for key in whole if key not in machine
    }
    (one,), (other,) = whole["contracts"], merged["contracts"]
    # Everything but this machine's paths and whether the shared trace cache was warm.
    local = {"manifest", "commands", "traces", "trace_source", "tests"}
    assert {key: other[key] for key in other if key not in local} == {key: one[key] for key in one if key not in local}
    assert set(other) == set(one) and set(other["traces"]) == set(one["traces"])
    assert results_of(merged) == results_of(whole)
    # The traces are the downloaded ones, not paths of the jobs' machines.
    caught = [mutation["trace"] for test in other["tests"] for mutation in test["mutations"].values()]
    traces = [Path(path) for path in [*other["traces"].values(), *caught]]
    assert all(path.is_relative_to(tmp_path) and path.is_file() for path in traces)

    evidence = load([tmp_path / "merged/results.json"])
    assert evidence.complete and [(row.passed, row.cases) for row in evidence.rows] == [(17, 17), (17, 17)]
    comment = render_comment(evidence, repository=tmp_path)
    assert "every contract passed" in comment
    assert comment == render_comment(load([full]), repository=tmp_path)


def test_a_missing_shard_is_partial_and_fails_what_asks_for_it(shards: list[Path], tmp_path: Path) -> None:
    code, merged = merge(tmp_path, shards[:2])
    assert (code, merged["status"]) == (0, "partial")
    assert "case(s) did not run or did not pass" in merged["incomplete_required"][0]
    assert merge(tmp_path, shards[:2], "--require-complete")[0] == 1
    code, merged = merge(tmp_path, shards[:2], "--expect", "3")
    assert code == 1
    assert "expected 3 receipts, found 2 usable: a job's receipt is missing" in merged["incomplete_required"]
    # Even when the others happen to cover every case, a job that left nothing is not a complete run.
    code, merged = merge(tmp_path, shards, "--expect", "4")
    assert (code, merged["status"]) == (1, "partial")


def test_a_failing_shard_fails_the_merge_and_keeps_its_findings(
    shards: list[Path], tmp_path: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    job = checkout(tmp_path_factory.mktemp("broken") / "repo")
    broken = session(job, f"0/{SHARDS}", "--lru-implementation", "stale-read")
    assert read(broken)["status"] == "failed"
    code, merged = merge(tmp_path, [broken, *shards[1:]])
    assert (code, merged["status"]) == (0, "failed"), "without --require-complete the report still gets its receipt"
    assert merge(tmp_path, [broken, *shards[1:]], "--require-complete")[0] == 1
    before, after = read(broken)["contracts"][0]["tests"], merged["contracts"][0]["tests"]
    assert before[0]["findings"]
    assert [test["findings"] for test in after] == [test["findings"] for test in before]
    assert after[0]["not_passed"] == sorted(before[0]["findings"], key=after[0]["not_passed"].index)
    # The healthy job's receipt for the same cases does not hide the failure.
    code, merged = merge(tmp_path, [*shards, broken], "--expect", "4")
    assert merged["status"] == "failed" and merged["contracts"][0]["tests"][0]["findings"] == before[0]["findings"]


def test_a_different_head_is_refused_and_leaves_no_earlier_success(
    shards: list[Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert merge(tmp_path, shards, "--require-complete")[0] == 0
    edit(shards[1], lambda data: data.update(head="0" * 40))
    code, merged = merge(tmp_path, shards)
    assert (code, merged) == (2, {})
    error = capsys.readouterr().err
    assert "not from one run: head is" in error and "shard-0" in error and "shard-1" in error


def test_a_different_seed_is_refused_by_name(
    shards: list[Path], tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    other = checkout(tmp_path_factory.mktemp("seed") / "repo")
    manifest = other / "quint-connect.json"
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(text.replace('"seed": 7', '"seed": 8'), encoding="utf-8")
    assert merge(tmp_path, [shards[0], session(other, "1/3")])[0] == 2
    assert "not from one run: lru-cache: bounds.seed is" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("change", "field"),
    [
        (lambda data: data["contracts"][0]["sha256"].update({"lru_cache.py": "0"}), "sha256.lru_cache.py"),
        (lambda data: data["contracts"][0].update(quint="0.0.1"), "quint"),
        (lambda data: data["contracts"][0].update(trace_cache_key="0"), "trace_cache_key"),
        (lambda data: data["contracts"][0].update(proof_fingerprint="0"), "proof_fingerprint"),
        (lambda data: data["contracts"][0].update(manifest="/elsewhere/quint-connect.json"), "manifest"),
        (lambda data: data.update(mutant_mode="fast"), "mutant_mode"),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_receipts_of_different_inputs_are_refused(
    shards: list[Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[dict[str, Any]], object],
    field: str,
) -> None:
    edit(shards[2], change)
    assert merge(tmp_path, shards)[0] == 2
    assert f"{field} is" in capsys.readouterr().err


def test_receipts_that_prove_nothing_are_named_and_never_counted(shards: list[Path], tmp_path: Path) -> None:
    edit(shards[0], lambda data: data.update(status="running"))
    edit(shards[1], lambda data: data.update(mode="replay-only"))
    shards[2].write_text('{"tool": "pytest-quint-', encoding="utf-8")
    malformed, absent = tmp_path / "malformed.json", tmp_path / "absent.json"
    whole = {"tool": "pytest-quint-connect", "status": "passed", "mode": "generate-and-replay"}
    malformed.write_text(json.dumps(whole | {"contracts": [{"name": "lru-cache"}]}), encoding="utf-8")
    code, merged = merge(tmp_path, [*shards, malformed, absent])
    assert (code, merged["status"], merged["contracts"]) == (1, "partial", [])
    reasons = " ".join(merged["merged"]["unusable"].values())
    for reason in ("still 'running'", "a replay of one saved trace", "not a readable receipt", "malformed", "missing"):
        assert reason in reasons


@pytest.mark.parametrize(
    "wrong",
    [{"traces": ["x"]}, {"illustrated": "x"}, {"illustrated": {"a": 1}}, {"illustrated": {"steps": [None]}}],
    ids=lambda wrong: json.dumps(wrong),
)
def test_a_corrupted_field_makes_a_receipt_malformed(shards: list[Path], tmp_path: Path, wrong: dict[str, Any]) -> None:
    edit(shards[0], lambda data: data["contracts"][0].update(wrong))
    code, merged = merge(tmp_path, shards, "--require-complete")
    assert (code, merged["status"]) == (1, "partial")
    assert list(merged["merged"]["unusable"].values()) == ["malformed receipt"]


def test_merging_a_merged_receipt_never_forgets_what_was_missing(shards: list[Path], tmp_path: Path) -> None:
    first = tmp_path / "first.json"
    assert main(["merge", *map(str, shards), str(tmp_path / "lost.json"), "--output", str(first)]) == 1
    assert read(first)["status"] == "partial"
    code, merged = merge(tmp_path, [first], "--require-complete")
    assert (code, merged["status"]) == (1, "partial")
    assert "itself a merged receipt" in merged["incomplete_required"][0]


def test_a_receipt_named_as_the_output_is_refused_even_when_missing(
    shards: list[Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lost = tmp_path / "merged" / "results.json"
    assert merge(tmp_path, [*shards, lost], "--require-complete") == (2, {})
    assert "is also one of the receipts to merge" in capsys.readouterr().err


def test_a_stale_running_receipt_beside_complete_ones_is_not_a_pass(shards: list[Path], tmp_path: Path) -> None:
    stale = tmp_path / "stale.json"
    shutil.copyfile(shards[0], stale)
    edit(stale, lambda data: data.update(status="running"))
    code, merged = merge(tmp_path, [*shards, stale], "--require-complete")
    assert (code, merged["status"]) == (1, "partial")
    assert "still 'running'" in merged["incomplete_required"][0]


@pytest.mark.parametrize("last", [False, True], ids=["failure-first", "failure-last"])
def test_overlapping_receipts_agree_or_the_failure_wins(
    full: Path, shards: list[Path], tmp_path: Path, last: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    repeated = tmp_path / "receipts" / ("z" if last else "a") / "results.json"
    repeated.parent.mkdir()
    shutil.copyfile(full, repeated)
    code, merged = merge(tmp_path, [*shards, repeated], "--require-complete")
    assert (code, merged["merged"]["disagreements"]) == (0, []), "duplicates count once"
    assert results_of(merged) == results_of(read(full))

    finding = {"survived": 15, "a_later_field": {"kept": [1, 2]}}

    def survive(data: dict[str, Any]) -> None:
        test = data["contracts"][0]["tests"][0]
        test["outcomes"]["mutant-stale-read"] = "failed"
        test["findings"]["mutant-stale-read"] = finding
        test["mutations"].pop("stale-read")
        data["status"] = "failed"

    edit(repeated, survive)
    code, merged = merge(tmp_path, [*shards, repeated], "--require-complete")
    assert (code, merged["status"]) == (1, "failed")
    test = merged["contracts"][0]["tests"][0]
    assert test["not_passed"] == ["mutant-stale-read"] and test["findings"] == {"mutant-stale-read": finding}
    assert test["mutations"] == {}, "a mutant one job saw survive is not also counted as caught"
    assert "[mutant-stale-read]:" in merged["merged"]["disagreements"][0]
    assert "DISAGREEMENT" in capsys.readouterr().out


def test_required_contracts_are_the_union_and_every_one_must_be_present(shards: list[Path], tmp_path: Path) -> None:
    edit(shards[1], lambda data: data.update(required=["ledger"]))
    code, merged = merge(tmp_path, shards, "--require-complete")
    assert (code, merged["status"], merged["required"]) == (1, "partial", ["lru-cache", "ledger"])
    assert merged["incomplete_required"] == ["ledger: required contract was not collected"]


def test_jobs_that_split_by_file_collect_different_tests(shards: list[Path], full: Path, tmp_path: Path) -> None:
    # A file-level splitter leaves each job knowing only its own tests, and hashing only its own test files.
    for index in (0, 1):
        shutil.copyfile(full, shards[index])
        edit(shards[index], lambda data, i=index: data["contracts"][0].update(proof_fingerprint=str(i)))
        edit(shards[index], lambda data, i=index: data["contracts"][0]["tests"].pop(i))
    code, merged = merge(tmp_path, shards[:2], "--require-complete", "--expect", "2")
    assert (code, merged["status"], len(merged["contracts"][0]["tests"])) == (0, "passed", 2)
    # Neither job's fingerprint covers both files, so --quint-skip-unchanged must not trust either.
    assert "proof_fingerprint" not in merged["contracts"][0]


def test_fields_a_later_release_adds_are_united_and_conflicts_refused(
    shards: list[Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    edit(shards[0], lambda data: data["contracts"][0].update(later_inputs={"a.py": "1", "b.py": "2"}))
    edit(shards[1], lambda data: data["contracts"][0].update(later_inputs={"b.py": "2", "c.py": "3"}))
    code, merged = merge(tmp_path, shards, "--require-complete")
    contract = merged["contracts"][0]
    assert code == 0 and contract["later_inputs"] == {"a.py": "1", "b.py": "2", "c.py": "3"}
    assert "proof_fingerprint" not in contract, "one job ran cases without recording this evidence"
    edit(shards[2], lambda data: data["contracts"][0].update(later_inputs={"c.py": "changed"}))
    assert merge(tmp_path, shards)[0] == 2
    assert 'lru-cache: later_inputs: c.py is "3" in' in capsys.readouterr().err


def test_a_glob_ignores_the_earlier_merge_and_never_overwrites_a_shard(
    shards: list[Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pattern = str(tmp_path / "**/results.json")
    output = tmp_path / "merged/results.json"
    for _ in range(2):
        assert main(["merge", pattern, "--output", str(output), "--require-complete", "--expect", "3"]) == 0
        assert len(read(output)["merged"]["receipts"]) == SHARDS
    before = shards[0].read_bytes()
    assert main(["merge", pattern, "--output", str(shards[0])]) == 2
    assert shards[0].read_bytes() == before
    assert "is also one of the receipts to merge" in capsys.readouterr().err
