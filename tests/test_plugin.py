"""End-to-end plugin behavior: real Quint generation, real pytest sessions, the LRU example.

Quint comes from ``QUINT``/``--quint`` or the plugin's locked npm install. These
tests never skip when Quint is missing: they fail, like a required check would.
"""

import json
import shlex
import shutil
from pathlib import Path
from xml.etree import ElementTree

import pytest
from lru_support import EXAMPLE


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


def assert_output(result: pytest.RunResult, *snippets: str) -> None:
    text = result.stdout.str() + result.stderr.str()
    for snippet in snippets:
        assert snippet in text, f"missing from pytest output: {snippet!r}"


def receipt(root: Path) -> dict:
    return json.loads((root / ".artifacts/quint-connect/results.json").read_text(encoding="utf-8"))


# Test data only: the example's stale-read cache was never shipped, so its committed manifest lists no bug found.
STALE_READ_FOUND = {"summary": "reads did not refresh recency", "fixed_in": "example-only", "mutant": "stale-read"}


def edit_manifest(root: Path, **changes: object) -> None:
    path = root / "quint-connect.json"
    data = json.loads(path.read_text())
    data.update(changes)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_complete_run_passes_and_records_evidence(pytester: pytest.Pytester, example: Path) -> None:
    result = pytester.runpytest("--quint-require-complete", "--quint-fresh", "--junitxml=junit.xml")
    result.assert_outcomes(passed=34)
    assert_output(result, "test_lru_cache: 17/17 cases passed; 15 fresh histories; 1/1 mutants detected")
    evidence = receipt(example)
    assert evidence["status"] == "passed" and evidence["mode"] == "generate-and-replay"
    (contract,) = evidence["contracts"]
    assert contract["quint"] == "0.35.0" and len(contract["traces"]) == 15
    assert all(test["complete"] for test in contract["tests"])
    mutation = contract["tests"][0]["mutations"]["stale-read"]
    assert mutation["differences"] and mutation["detected_by"]
    # The default bounds' samples catch it too, so the run carries no witnesses-only warning.
    assert mutation["caught_by_sample"] is True
    assert "caught only by witnesses" not in result.stdout.str()
    # Every sample replays through the mutant, so the receipt and the summary say how many diverge.
    assert mutation["samples"] == 12 and 0 < mutation["samples_diverged"] <= 12
    assert_output(
        result,
        f"test_lru_cache: sampled histories that catch each mutant: stale-read {mutation['samples_diverged']}/12",
    )
    # An ordinary mutant stops at the first history that catches it.
    assert "diverged" not in mutation and "histories" not in mutation
    assert contract["mutants"] == ["stale-read"]
    assert contract["mutant_specs"] == [json.loads((EXAMPLE / "quint-connect.json").read_text())["mutants"][0]]
    assert contract["bugs_found"] == []
    assert set(contract["sha256"]) == {"quint-connect.json", "lru.qnt", "lru_cache.py"}
    cases = ElementTree.parse(example / "junit.xml").getroot().iter("testcase")
    properties = {p.get("name") for case in cases for p in case.iter("property")}
    assert {"quint_trace", "quint_seed", "quint_detected_by"} <= properties


def test_mutants_caught_only_by_witnesses_are_called_out(pytester: pytest.Pytester, example: Path) -> None:
    # One-step samples cannot reach the stale-read fault (store, store, fetch, store); only a witness can.
    # They do reach drops-writes, which any store exposes, so only stale-read is called out.
    manifest = json.loads((EXAMPLE / "quint-connect.json").read_text())
    drops = {"name": "drops-writes", "description": "put() stores nothing"}
    edit_manifest(
        example,
        bounds={"seed": 7, "max_samples": 200, "max_steps": 1, "n_traces": 6},
        mutants=[*manifest["mutants"], drops],
    )
    pytester.makeconftest(
        (EXAMPLE / "conftest.py").read_text()
        + "\n\nclass DropsWrites(IMPLEMENTATIONS['list']):\n"
        + "    def put(self, key, value):\n"
        + "        pass\n"
        + "\n\nIMPLEMENTATIONS['drops-writes'] = DropsWrites\n"
    )
    result = pytester.runpytest("-k", "test_lru_cache")
    result.assert_outcomes(passed=12, deselected=12)
    assert_output(result, "test_lru_cache: mutant 'stale-read' caught only by witnesses; no sampled history caught it")
    assert "mutant 'drops-writes' caught only" not in result.stdout.str()
    mutations = receipt(example)["contracts"][0]["tests"][0]["mutations"]
    stale, dropped = mutations["stale-read"], mutations["drops-writes"]
    assert stale["detected_by"].startswith("witness-") and stale["caught_by_sample"] is False
    assert (stale["samples_diverged"], stale["samples"]) == (0, 6)
    assert dropped["caught_by_sample"] is True and 0 < dropped["samples_diverged"] <= 6 and dropped["samples"] == 6
    assert_output(
        result,
        "test_lru_cache: sampled histories that catch each mutant: "
        f"stale-read 0/6, drops-writes {dropped['samples_diverged']}/6",
    )


def test_mutants_no_witness_catches_are_called_out(pytester: pytest.Pytester, example: Path) -> None:
    # A miss never touches recency, so the one witness left cannot catch stale-read; the samples still do.
    edit_manifest(example, witnesses=["missKeepsContentsTest"])
    result = pytester.runpytest("-k", "test_lru_cache")
    result.assert_outcomes(passed=15, deselected=15)
    stale = receipt(example)["contracts"][0]["tests"][0]["mutations"]["stale-read"]
    assert stale["detected_by"].startswith("sample-") and stale["caught_by_sample"] is True
    assert_output(result, "test_lru_cache: mutant 'stale-read' caught by no witness; only sampled histories caught it")
    # With the witness written for it, the same mutant carries no such line.
    edit_manifest(example, witnesses=["evictsLeastRecentlyUsedTest", "missKeepsContentsTest"])
    result = pytester.runpytest("-k", "test_lru_cache")
    assert "caught by no witness" not in result.stdout.str()


def test_receipt_records_what_the_contract_claims(pytester: pytest.Pytester, example: Path) -> None:
    pytester.runpytest("-k", "test_lru_cache and witness-evictsLeastRecentlyUsedTest").assert_outcomes(passed=1)
    (contract,) = receipt(example)["contracts"]
    manifest = json.loads((EXAMPLE / "quint-connect.json").read_text())
    assert contract["invariant"] == "withinCapacity" and contract["actions"] == manifest["actions"]
    # The first witness, read from the trace Quint generated: each step's action and what the model expects after it.
    illustrated = contract["illustrated"]
    assert illustrated["witness"] == "evictsLeastRecentlyUsedTest"
    # Each action's own arguments, as the generated driver declares them, not the event record's filler fields.
    assert [(step["state"], step["action"], step["arguments"]) for step in illustrated["steps"]] == [
        (0, "init", {}),
        (1, "store", {"key": "a", "value": 1}),
        (2, "store", {"key": "b", "value": 2}),
        (3, "fetch", {"key": "a"}),
        (4, "store", {"key": "c", "value": 0}),
        (5, "inspect", {}),
    ]
    assert not any("event_fields" in step for step in illustrated["steps"])
    assert illustrated["steps"][3]["observed"] == {
        "entries": [{"key": "b", "value": 2}, {"key": "a", "value": 1}],
        "lastRead": {"tag": "Hit", "value": 1},
    }


def test_collection_lists_selectable_cases(pytester: pytest.Pytester, example: Path) -> None:
    result = pytester.runpytest("--collect-only", "-q")
    result.stdout.fnmatch_lines(
        [
            "test_lru_contract.py::test_lru_cache[witness-evictsLeastRecentlyUsedTest]",
            "test_lru_contract.py::test_lru_cache[sample-11]",
            "test_lru_contract.py::test_lru_cache[mutant-stale-read]",
            "test_lru_contract.py::test_lru_cache[coverage]",
        ]
    )
    assert not (example / ".artifacts/quint-connect/lru-cache").exists(), "collection must not run Quint"


def test_behavioral_fault_fails_with_diff_reproduction_and_artifact(pytester: pytest.Pytester, example: Path) -> None:
    result = pytester.runpytest("--lru-implementation", "stale-read", "-k", "test_lru_cache")
    outcomes = result.parseoutcomes()
    assert outcomes["failed"] >= 1
    assert_output(
        result,
        "implementation state differs from the model",
        "state:  3 after action fetch(key='a')",
        "entries[0].key: values differ",
        "reproduce: pytest test_lru_contract.py::test_lru_cache --quint-replay",
    )
    saved = (
        example / ".artifacts/quint-connect/lru-cache/mismatch-test_lru_cache-witness-evictsLeastRecentlyUsedTest.json"
    )
    assert json.loads(saved.read_text())["state"] == 3
    evidence = receipt(example)
    assert evidence["status"] == "failed"
    assert evidence["root"] == example.as_posix()
    finding = evidence["contracts"][0]["tests"][0]["findings"]["witness-evictsLeastRecentlyUsedTest"]
    assert finding["state"] == 3 and finding["action"] == "fetch"
    assert finding["arguments"] == {"key": "a"} and finding["event_fields"] is False
    assert finding["differences"][0] == "entries[0].key: values differ; expected: 'b'; actual: 'a'"
    assert finding["difference_count"] == 4
    assert finding["mismatch"] == (
        ".artifacts/quint-connect/lru-cache/mismatch-test_lru_cache-witness-evictsLeastRecentlyUsedTest.json"
    )


def test_reproduce_command_runs_as_printed_with_an_explicit_config_file(pytester: pytest.Pytester) -> None:
    # The layout of a repository whose contracts live apart from its main suite (docs/ci.md):
    # invoked from the repository root with -c, so rootdir is contracts/, not the invocation directory.
    nested = pytester.path / "contracts" / "lru"
    nested.mkdir(parents=True)
    for name in ("lru.qnt", "quint-connect.json", "lru_cache.py", "lru_cache_driver.py", "test_lru_contract.py"):
        shutil.copyfile(EXAMPLE / name, nested / name)
    shutil.copyfile(EXAMPLE / "conftest.py", pytester.path / "contracts" / "conftest.py")
    (pytester.path / "contracts" / "quint.ini").write_text("[pytest]\npythonpath = lru\n", encoding="utf-8")
    (pytester.path / "pytest.ini").write_text("[pytest]\ntestpaths = tests\n", encoding="utf-8")
    config = ["-c", "contracts/quint.ini", "--lru-implementation", "stale-read"]
    failed = pytester.runpytest(*config, "contracts", "-k", "test_lru_cache and evictsLeastRecentlyUsedTest")
    failed.assert_outcomes(failed=1, deselected=33)
    line = next(line for line in failed.outlines if line.strip().startswith("reproduce: "))
    words = shlex.split(line.strip().removeprefix("reproduce: "))
    trace = "contracts/.artifacts/quint-connect/lru-cache/witness-evictsLeastRecentlyUsedTest-0.itf.json"
    assert words == [
        "pytest",
        "-c",
        "contracts/quint.ini",
        "contracts/lru/test_lru_contract.py::test_lru_cache",
        "--quint-replay",
        trace,
    ]
    evidence = json.loads((pytester.path / "contracts" / ".artifacts/quint-connect/results.json").read_text())
    assert evidence["config_file"] == "quint.ini"
    # Exactly as printed, from the same directory: it selects the test and reaches the same mismatch.
    replayed = pytester.runpytest(*words[1:], "--lru-implementation", "stale-read")
    replayed.assert_outcomes(failed=1)
    assert_output(replayed, "state:  3 after action fetch(key='a')")


def test_saved_trace_replays_exactly_and_is_never_complete(pytester: pytest.Pytester, example: Path) -> None:
    pytester.runpytest("-k", "witness").assert_outcomes(passed=6)
    trace = example / ".artifacts/quint-connect/lru-cache/witness-evictsLeastRecentlyUsedTest-0.itf.json"
    kept = example / "kept.itf.json"
    shutil.copyfile(trace, kept)
    node = "test_lru_contract.py::test_lru_cache"
    replayed = pytester.runpytest(node, "--quint-replay", str(kept))
    replayed.assert_outcomes(passed=1)
    assert_output(replayed, f"{node}: replay of kept.itf.json: matched the model at all 6 states")
    evidence = receipt(example)
    assert evidence["mode"] == "replay-only" and evidence["source_trace"].endswith("kept.itf.json")
    # A replay generates no witness, so its receipt illustrates none; the manifest's claims are still recorded.
    (contract,) = evidence["contracts"]
    assert contract["actions"] and "illustrated" not in contract
    assert evidence["incomplete_required"] == [
        "replay-only session: replaying one saved trace is never complete coverage"
    ]
    assert pytester.runpytest(node, "--quint-replay", str(kept), "--quint-require-complete").ret == 1
    through = pytester.runpytest(node, "--quint-replay", str(kept), "--quint-mutant", "stale-read")
    through.assert_outcomes(failed=1)
    # What this one replay showed, not a session-wide mutant tally that would read "0/1 mutants detected".
    assert_output(
        through,
        f"{node}: replay of kept.itf.json through mutant 'stale-read': diverged from the model at state 3, "
        "after action fetch(key='a')",
    )
    assert "mutants detected" not in through.stdout.str()
    pytester.runpytest(node, "--quint-replay", str(kept), "--lru-implementation", "stale-read").assert_outcomes(
        failed=1
    )
    ambiguous = pytester.runpytest("--quint-replay", str(kept))
    assert ambiguous.ret == pytest.ExitCode.USAGE_ERROR
    assert_output(ambiguous, "needs exactly one selected contract test; 2 were collected")


def test_filtered_run_is_partial_and_fails_when_completeness_is_required(
    pytester: pytest.Pytester, example: Path
) -> None:
    filtered = pytester.runpytest("-k", "test_lru_cache and witness")
    filtered.assert_outcomes(passed=3)
    assert filtered.ret == 0
    assert receipt(example)["status"] == "partial"
    required = pytester.runpytest("-k", "test_lru_cache and witness", "--quint-require-complete")
    assert required.ret == pytest.ExitCode.TESTS_FAILED
    assert_output(required, "INCOMPLETE test_lru_contract.py::test_lru_cache: 14 case(s)")


def test_required_contract_that_is_not_collected_is_reported(pytester: pytest.Pytester, example: Path) -> None:
    (example / "pytest.ini").write_text(
        "[pytest]\npythonpath = .\nquint_required_contracts =\n    lru-cache\n    report-merge\n", encoding="utf-8"
    )
    result = pytester.runpytest("--quint-require-complete")
    result.assert_outcomes(passed=34)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert receipt(example)["incomplete_required"] == ["report-merge: required contract was not collected"]


def test_missing_quint_is_a_setup_error_that_replaces_a_stale_success(pytester: pytest.Pytester, example: Path) -> None:
    pytester.runpytest("-k", "test_lru_cache and witness").assert_outcomes(passed=3)
    stale = example / ".artifacts/quint-connect/results.json"
    stale.write_text(json.dumps({"status": "passed"}), encoding="utf-8")
    result = pytester.runpytest("--quint", str(example / "missing-quint"))
    result.assert_outcomes(errors=34)
    assert_output(result, "configured Quint executable not found")
    evidence = receipt(example)
    assert evidence["status"] == "failed"
    assert "QuintError" in evidence["contracts"][0]["generation_failure"]


def test_required_witness_that_quint_does_not_produce_is_an_error(pytester: pytest.Pytester, example: Path) -> None:
    edit_manifest(example, witnesses=["evictsLeastRecentlyUsedTest", "noSuchWitnessTest"])
    result = pytester.runpytest("-k", "test_lru_cache")
    result.assert_outcomes(errors=16)
    assert_output(result, "Quint generated 0 traces for required witness 'noSuchWitnessTest'")


@pytest.mark.parametrize("imported", [False, True], ids=["main-module", "imported-module"])
def test_an_invariant_the_model_declares_is_checked_beside_the_manifests(
    pytester: pytest.Pytester, example: Path, imported: bool
) -> None:
    # Quint checks a model's `invariant` definitions unless --invariant is given, and the plugin gives it.
    model = example / "lru.qnt"
    text = model.read_text(encoding="utf-8")
    declared = (
        "  // `invariant` in a comment declares nothing.\n  invariant neverFull = observed.entries.length() < 2\n}\n"
    )
    text = text.rstrip().removesuffix("}")
    if imported:
        (example / "rules.qnt").write_text('module rules {\n  import lru_cache.* from "./lru"\n' + declared)
        model.write_text(text + "}\n", encoding="utf-8")
        (example / "main.qnt").write_text(
            'module lru_main {\n  import lru_cache.* from "./lru"\n  import rules.*\n    from "./rules"\n}\n'
        )
        edit_manifest(example, module="lru_main", model="main.qnt", witnesses=[])
    else:
        model.write_text(text + declared, encoding="utf-8")
    result = pytester.runpytest("-k", "test_lru_cache and sample-0")
    result.assert_outcomes(errors=1)
    assert_output(result, "invariant violated: neverFull")
    evidence = receipt(example)["contracts"][0]
    assert "neverFull" in evidence["generation_failure"][:400], "the report shows the first 400 characters"


def test_a_manifest_invariant_that_is_the_only_declared_one_is_sampled_once(
    pytester: pytest.Pytester, example: Path
) -> None:
    model = example / "lru.qnt"
    text = model.read_text(encoding="utf-8")
    assert text.count("val withinCapacity") == 1
    model.write_text(text.replace("val withinCapacity", "invariant withinCapacity"), encoding="utf-8")
    pytester.runpytest("-k", "test_lru_cache and sample-0", "--quint-fresh")
    runs = [command for command in receipt(example)["contracts"][0]["commands"] if "run" in command]
    assert len(runs) == 1, "--invariant already checks the only definition"


def test_failing_witness_reports_quints_assertion_and_line(pytester: pytest.Pytester, example: Path) -> None:
    model = example / "lru.qnt"
    wrong = '{ key: "a", value: 1 }, { key: "c", value: 9 }'
    model.write_text(model.read_text().replace('{ key: "a", value: 1 }, { key: "c", value: 0 }', wrong, 1))
    result = pytester.runpytest("-k", "test_lru_cache and witness-evicts")
    result.assert_outcomes(errors=1)
    # Quint's own explanation, not only "evictsLeastRecentlyUsedTest failed after 1 test(s)".
    assert_output(result, "Error [QNT508]: Assertion failed", "lru.qnt:53:", wrong)
    failure = receipt(example)["contracts"][0]["generation_failure"]
    assert "Assertion failed" in failure[:400], "the report shows the first 400 characters"


def test_changed_historical_model_is_an_error(pytester: pytest.Pytester, example: Path) -> None:
    (example / "audit.qnt").write_bytes(b"// historical evidence\n")
    edit_manifest(example, historical="audit.qnt", historical_sha256="0" * 64)
    result = pytester.runpytest("-k", "test_lru_cache")
    result.assert_outcomes(errors=17)
    assert_output(result, "historical model changed")


def test_unreached_declared_action_fails_coverage(pytester: pytest.Pytester, example: Path) -> None:
    data = json.loads((example / "quint-connect.json").read_text())
    data["actions"]["evict"] = "never emitted by the model"
    (example / "quint-connect.json").write_text(json.dumps(data), encoding="utf-8")
    result = pytester.runpytest("-k", "test_lru_cache and coverage")
    result.assert_outcomes(failed=1)
    assert_output(result, "declared actions never reached by any generated history: ['evict']")


@pytest.mark.parametrize("found", [[], [STALE_READ_FOUND]], ids=["ordinary", "reintroduces-found-bug"])
def test_surviving_mutant_fails(pytester: pytest.Pytester, example: Path, found: list) -> None:
    edit_manifest(example, bugs_found=found)
    pytester.makeconftest(
        (EXAMPLE / "conftest.py").read_text()
        + "\n\n@pytest.fixture\ndef lru_driver():\n    return lambda context: CacheDriver(IMPLEMENTATIONS['list'])\n"
    )
    result = pytester.runpytest("-k", "test_lru_cache and mutant")
    result.assert_outcomes(failed=1)
    assert_output(result, "mutant 'stale-read' survived all 15 generated histories")
    assert receipt(example)["contracts"][0]["tests"][0]["findings"] == {
        "mutant-stale-read": {"kind": "survived", "survived": 15}
    }


def test_mutant_that_reintroduces_a_found_bug_replays_every_history(pytester: pytest.Pytester, example: Path) -> None:
    edit_manifest(example, bugs_found=[STALE_READ_FOUND])
    result = pytester.runpytest("-k", "test_lru_cache and mutant")
    result.assert_outcomes(passed=1)
    (contract,) = receipt(example)["contracts"]
    assert contract["bugs_found"] == [STALE_READ_FOUND]
    mutation = contract["tests"][0]["mutations"]["stale-read"]
    # Every history ran: the diverging ones are exactly the cases the buggy cache fails when it is the
    # implementation under test, and the first of them is where the mutant was caught.
    pytester.runpytest("-k", "test_lru_cache and not mutant and not coverage", "--lru-implementation", "stale-read")
    failing = [
        case
        for case, outcome in receipt(example)["contracts"][0]["tests"][0]["outcomes"].items()
        if outcome == "failed"
    ]
    assert mutation["histories"] == 15
    assert sorted(mutation["diverged"]) == sorted(failing) and len(failing) == 4
    assert mutation["detected_by"] == mutation["diverged"][0] == "witness-evictsLeastRecentlyUsedTest"
    assert (mutation["state"], mutation["action"]) == (3, "fetch")


@pytest.mark.parametrize("found", [[], [STALE_READ_FOUND]], ids=["ordinary", "reintroduces-found-bug"])
def test_mutant_setup_error_is_not_detection(pytester: pytest.Pytester, example: Path, found: list) -> None:
    edit_manifest(example, bugs_found=found)
    pytester.makeconftest(
        (EXAMPLE / "conftest.py").read_text()
        + "\n\n@pytest.fixture\ndef lru_driver():\n"
        + "    def start(context):\n"
        + "        if context.mutant:\n"
        + "            raise RuntimeError('deliberate mutation setup failure')\n"
        + "        return CacheDriver(IMPLEMENTATIONS['list'])\n"
        + "    return start\n"
    )
    result = pytester.runpytest("-k", "test_lru_cache and mutant")
    result.assert_outcomes(failed=1)
    assert_output(result, "deliberate mutation setup failure")
    assert receipt(example)["contracts"][0]["tests"][0]["mutations"] == {}
    # A mutant that cannot be built reached no state, so there is nothing to record beyond the failed case.
    assert receipt(example)["contracts"][0]["tests"][0]["findings"] == {}


def test_a_driver_error_reports_where_it_happened_and_how_to_replay_it(
    pytester: pytest.Pytester, example: Path
) -> None:
    pytester.makeconftest(
        (EXAMPLE / "conftest.py").read_text()
        + "\n\nclass Crashing(CacheDriver):\n"
        + "    def fetch(self, key):\n"
        + "        raise RuntimeError('implementation crashed')\n"
        + "\n\n@pytest.fixture\ndef lru_driver():\n"
        + "    return lambda context: Crashing(IMPLEMENTATIONS['list'])\n"
    )
    result = pytester.runpytest("-k", "test_lru_cache and witness-evictsLeastRecentlyUsedTest")
    result.assert_outcomes(failed=1)
    assert_output(
        result,
        "RuntimeError: implementation crashed",
        "Quint contract 'lru-cache': the driver raised during this history",
        "witness-evictsLeastRecentlyUsedTest-0.itf.json",
        "state:  3, applying action fetch(key='a')",
        "seed:   7",
        "reproduce: pytest",
        "--quint-replay",
    )


FAULTY = """


class Faulty(IMPLEMENTATIONS["stale-read"]):
    def put(self, key, value):
        if value == 2 and len(self.items()) == self.capacity:
            raise TypeError("cannot store " + key)
        super().put(key, value)


class Crashing(IMPLEMENTATIONS["list"]):
    def get(self, key):
        raise ConnectionError("read refused")


@pytest.fixture
def lru_driver():
    caches = {None: Faulty, "stale-read": Crashing}
    return lambda context: CacheDriver(caches[context.mutant])
"""


@pytest.mark.parametrize("workers", [[], ["-n", "2"]], ids=["serial", "xdist"])
def test_failures_are_grouped_by_symptom_and_exceptions_are_not_mismatches(
    pytester: pytest.Pytester, example: Path, workers: list[str]
) -> None:
    pytester.makeconftest((EXAMPLE / "conftest.py").read_text() + FAULTY)
    result = pytester.runpytest("-k", "test_lru_cache", *workers)
    (test,) = [test for test in receipt(example)["contracts"][0]["tests"] if test["outcomes"]]
    findings = test["findings"]
    kinds = {case: finding["kind"] for case, finding in findings.items()}
    assert set(kinds) == {case for case, outcome in test["outcomes"].items() if outcome == "failed"}
    raised = [case for case, kind in kinds.items() if kind == "exception" and case != "mutant-stale-read"]
    diverged = [case for case, kind in kinds.items() if kind == "mismatch"]
    assert len(raised) > 1 and len(diverged) > 1 and "witness-evictsLeastRecentlyUsedTest" in diverged
    for case in raised:
        finding = findings[case]
        assert finding["exception"]["type"] == "TypeError" and finding["exception"]["action"] == "store"
        assert finding["exception"]["message"].startswith("cannot store ") and finding["exception"]["during"] == "step"
        # The state being applied was not compared either.
        assert finding["unchecked_states"] == finding["states"] - finding["exception"]["state"]
        # A reader that knows only mismatches finds none here.
        assert "state" not in finding
    # A crash never detects a mutant, and its finding names the mutant and the history.
    assert test["mutations"] == {}
    crashed = findings["mutant-stale-read"]
    assert (crashed["kind"], crashed["mutant"], crashed["exception"]["type"]) == (
        "exception",
        "stale-read",
        "ConnectionError",
    )
    assert crashed["history"].startswith("witness-")
    own = [findings[case] for case in raised + diverged]
    skipped, states = sum(f["unchecked_states"] for f in own), sum(f["states"] for f in own)
    assert_output(
        result,
        f"test_lru_cache: {len(findings)} failed case(s) in ",
        f"  {len(raised)} x exception: TypeError while applying store",
        "      message: cannot store ",
        "      earliest: witness-evictsLeastRecentlyUsedTest, at state 3",
        "  1 x exception: ConnectionError while applying fetch through mutant stale-read",
        "--quint-mutant stale-read",
        f"  not checked: {skipped} of {states} model states in these histories; replay stops",
    )


def test_a_mutant_that_crashes_after_it_was_caught_is_not_detected(pytester: pytest.Pytester, example: Path) -> None:
    pytester.makeconftest(
        (EXAMPLE / "conftest.py").read_text()
        + "\n\nCRASH = ConnectionError('gone')\n"
        + "\n\n@pytest.fixture\ndef lru_driver():\n"
        + "    class Gone(CacheDriver):\n"
        + "        def step(self, step):\n"
        + "            raise CRASH\n\n"
        + "    def start(context):\n"
        + "        if context.mutant and context.trace.name == 'sample-0.itf.json':\n"
        + "            return Gone(IMPLEMENTATIONS['list'])\n"
        + "        if not context.mutant and context.trace.name == 'sample-1.itf.json':\n"
        + "            return Gone(IMPLEMENTATIONS['list'])\n"
        + "        if not context.mutant and context.trace.name == 'sample-2.itf.json':\n"
        + "            raise CRASH\n"
        + "        return CacheDriver(IMPLEMENTATIONS[context.mutant or 'list'])\n\n"
        + "    return start\n"
    )
    result = pytester.runpytest("-k", "test_lru_cache")
    result.assert_outcomes(failed=3, passed=14, deselected=17)
    assert_output(result, "0/1 mutants detected")
    test = receipt(example)["contracts"][0]["tests"][0]
    assert test["mutations"] == {}
    assert test["findings"]["mutant-stale-read"]["history"] == "sample-0"
    # The factory raised the exception object a step had raised before: that is not a failure at that step.
    assert set(test["findings"]) == {"sample-1", "mutant-stale-read"}


def test_a_passing_session_reports_no_failure_groups(pytester: pytest.Pytester, example: Path) -> None:
    result = pytester.runpytest("-k", "test_lru_cache and witness")
    assert "failed case(s)" not in result.stdout.str() and "not checked" not in result.stdout.str()


def test_an_installed_copy_shadowing_the_source_fails_with_a_fix_not_a_traceback(
    pytester: pytest.Pytester, example: Path
) -> None:
    # The manifest attests the cache must come from src/, but this process already imported another copy
    # (the repository's example, through lru_support): exactly what an installed copy does under tox.
    (example / "src").mkdir()
    edit_manifest(example, attest={"package": "lru_cache", "source": "src"})
    result = pytester.runpytest("-k", "test_lru_cache and witness-evictsLeastRecentlyUsedTest")
    result.assert_outcomes(failed=1)
    assert_output(
        result,
        "Quint contract 'lru-cache': the code under test did not come from the attested source",
        "state:  0, after action init()",
        "lru_cache was imported from ",
        f"lru_cache.py, outside the attested source directory {(example / 'src').resolve()}",
        "set `pythonpath` to that directory",
        "reproduce: pytest",
    )
    assert "Traceback" not in result.stdout.str() and "replay.py:" not in result.stdout.str()


def test_driver_fixture_teardown_runs_when_a_history_fails(
    pytester: pytest.Pytester, example: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = example / "teardowns.txt"
    monkeypatch.setenv("TEARDOWN_LOG", str(marker))
    pytester.makeconftest(
        (EXAMPLE / "conftest.py").read_text()
        + "\n\n@pytest.fixture\ndef lru_driver():\n"
        + "    import os\n"
        + "    yield lambda context: CacheDriver(IMPLEMENTATIONS['stale-read'])\n"
        + "    with open(os.environ['TEARDOWN_LOG'], 'a') as handle:\n"
        + "        handle.write('down\\n')\n"
    )
    result = pytester.runpytest("-k", "test_lru_cache and witness")
    result.assert_outcomes(failed=1, passed=2)
    assert marker.read_text().count("down") == 3


# An isolation that logs each start and end, and a driver factory that logs which history it drives.
ISOLATED = """

import os
from contextlib import contextmanager


def log(line):
    with open(os.environ["ISOLATION_LOG"], "a") as handle:
        handle.write(line + "\\n")


@pytest.fixture
def isolated():
    @contextmanager
    def isolation():
        log("enter")
        try:
            yield
        finally:
            log("exit")
            BREAK
    return isolation


@pytest.fixture
def lru_driver(request):
    chosen = request.config.getoption("--lru-implementation")

    def start(context):
        log(f"{context.mutant or 'code'} {context.trace.name}")
        return CacheDriver(IMPLEMENTATIONS[context.mutant or chosen])

    return start
"""


def isolate_the_example(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, broken: str = "pass") -> Path:
    marker = pytester.path / "isolation.txt"
    monkeypatch.setenv("ISOLATION_LOG", str(marker))
    pytester.makeconftest((EXAMPLE / "conftest.py").read_text() + ISOLATED.replace("BREAK", broken))
    pytester.makepyfile(
        test_lru_contract="from pytest_quint_connect import quint_contract\n\n"
        'test_lru_cache = quint_contract("quint-connect.json", driver="lru_driver", isolation="isolated")\n'
    )
    return marker


def test_every_history_runs_inside_its_own_isolation(
    pytester: pytest.Pytester, example: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = isolate_the_example(pytester, monkeypatch)
    pytester.runpytest("--quint-require-complete").assert_outcomes(passed=17)
    lines = marker.read_text().splitlines()
    # Each factory call has an enter just before it and an exit just after: 3 witnesses, 12 samples, and the
    # mutant's witness that caught it plus every sample.
    assert lines[0::3] == ["enter"] * 28 and lines[2::3] == ["exit"] * 28
    assert [line.split()[0] for line in lines[1::3]] == ["code"] * 15 + ["stale-read"] * 13
    trace = example / ".artifacts/quint-connect/lru-cache/witness-evictsLeastRecentlyUsedTest-0.itf.json"
    shutil.copyfile(trace, example / "kept.itf.json")
    marker.unlink()
    node = "test_lru_contract.py::test_lru_cache"
    replayed = pytester.runpytest(node, "--quint-replay", "kept.itf.json", "--quint-mutant", "stale-read")
    replayed.assert_outcomes(failed=1)
    assert marker.read_text().splitlines() == ["enter", "stale-read kept.itf.json", "exit"]


def test_a_broken_isolation_fails_the_mutant_instead_of_detecting_it(
    pytester: pytest.Pytester, example: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    isolate_the_example(pytester, monkeypatch, 'raise OSError("rollback refused")')
    result = pytester.runpytest("-k", "mutant or evictsLeastRecentlyUsedTest")
    result.assert_outcomes(failed=2, deselected=15)
    # The mutant did diverge, and that stays visible, but a history that was not isolated proves nothing.
    assert_output(result, "state:  3 after action fetch(key='a')", "isolation also failed to end: OSError")
    assert_output(result, "0/1 mutants detected")
    assert receipt(example)["contracts"][0]["tests"][0]["mutations"] == {}


def test_an_isolation_that_cannot_end_is_the_recorded_cause(
    pytester: pytest.Pytester, example: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    isolate_the_example(pytester, monkeypatch, 'raise OSError("rollback refused")')
    result = pytester.runpytest("-k", "sample")
    result.assert_outcomes(failed=12, deselected=5)
    assert_output(result, "12 x exception: OSError while ending the history's isolation")
    assert "no recorded cause" not in result.stdout.str()
    finding = receipt(example)["contracts"][0]["tests"][0]["findings"]["sample-0"]
    assert finding["exception"] == {"type": "OSError", "message": "rollback refused", "during": "isolation-end"}


def test_the_receipt_keeps_the_invariants_meaning_only_when_given(pytester: pytest.Pytester, example: Path) -> None:
    pytester.runpytest("-k", "coverage")
    assert "invariant_meaning" not in receipt(example)["contracts"][0]
    manifest = example / "quint-connect.json"
    manifest.write_text(json.dumps(json.loads(manifest.read_text()) | {"invariant_meaning": "It fits."}))
    pytester.runpytest("-k", "coverage")
    assert receipt(example)["contracts"][0]["invariant_meaning"] == "It fits."


def test_a_frozen_dataclass_exception_is_reported_as_itself(pytester: pytest.Pytester, example: Path) -> None:
    pytester.makeconftest(
        (EXAMPLE / "conftest.py").read_text()
        + """

from dataclasses import dataclass


@dataclass(frozen=True)
class Refused(Exception):
    reason: str


class Refusing(CacheDriver):
    def step(self, step):
        raise Refused("quota")


@pytest.fixture
def lru_driver():
    return lambda context: Refusing(IMPLEMENTATIONS["list"])
"""
    )
    result = pytester.runpytest("-k", "sample")
    result.assert_outcomes(failed=12, passed=12, deselected=10)
    assert_output(result, "12 x exception: conftest.Refused while applying init")
    # The program's exception, its message and the step are in the output, and nothing hides them.
    assert_output(result, "DriverRaised: conftest.Refused: quota", "state:  0, applying action init(")
    assert "FrozenInstanceError" not in result.stdout.str()
    finding = receipt(example)["contracts"][0]["tests"][0]["findings"]["sample-0"]
    assert (finding["exception"]["during"], finding["exception"]["state"]) == ("step", 0)


def test_a_later_failure_takes_back_an_earlier_detection(
    pytester: pytest.Pytester, example: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The witness catches the mutant with a working isolation; a later sample's isolation fails to end.
    broken = 'if open(os.environ["ISOLATION_LOG"]).read().count("exit") == 5: raise OSError("rollback refused")'
    isolate_the_example(pytester, monkeypatch, broken)
    result = pytester.runpytest("-k", "mutant")
    result.assert_outcomes(failed=1, deselected=16)
    assert_output(result, "rollback refused", "0/1 mutants detected")
    assert receipt(example)["contracts"][0]["tests"][0]["mutations"] == {}


def test_an_isolation_fixture_must_return_a_callable(pytester: pytest.Pytester, example: Path) -> None:
    pytester.makepyfile(
        test_lru_contract="from pytest_quint_connect import quint_contract\n\n"
        'test_lru_cache = quint_contract("quint-connect.json", driver="lru_driver", isolation="tmp_path")\n'
    )
    result = pytester.runpytest("-k", "coverage")
    result.assert_outcomes(failed=1, deselected=16)
    assert_output(result, "fixture 'tmp_path' must return a callable that gives a context manager, got")


def test_require_complete_fails_a_filtered_run_without_any_required_list(
    pytester: pytest.Pytester, example: Path
) -> None:
    (example / "pytest.ini").write_text("[pytest]\npythonpath = .\n", encoding="utf-8")
    result = pytester.runpytest("-k", "test_lru_cache and witness", "--quint-require-complete")
    result.assert_outcomes(passed=3)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert receipt(example)["status"] == "partial"


def test_contract_cases_carry_a_deselectable_marker(pytester: pytest.Pytester, example: Path) -> None:
    pytester.makepyfile(test_plain="def test_plain():\n    pass\n")
    result = pytester.runpytest("-m", "not quint_contract")
    result.assert_outcomes(passed=1)


def test_contract_tests_support_xdist_workers(
    pytester: pytest.Pytester, example: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A real xdist run distributes cases across workers and merges them into one receipt.
    result = pytester.runpytest("-n", "2", "-k", "test_lru_cache and witness")
    result.assert_outcomes(passed=3)
    assert not (example / ".artifacts/quint-connect/_workers").exists()
    receipt = json.loads((example / ".artifacts/quint-connect/results.json").read_text(encoding="utf-8"))
    assert len(receipt["contracts"][0]["tests"][0]["outcomes"]) == 3

    # Inheriting PYTEST_XDIST_WORKER without config.workerinput (e.g. a nested pytester run)
    # must still write results.json normally rather than treating the session as a worker.
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw0")
    nested = pytester.runpytest("-k", "test_lru_cache and witness")
    nested.assert_outcomes(passed=3)
    assert (example / ".artifacts/quint-connect/results.json").is_file()
    assert not (example / ".artifacts/quint-connect/_workers").exists()
