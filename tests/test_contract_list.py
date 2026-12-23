"""One comment for many models: a list of contracts, each holding its own questions, pictures and tests."""

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from pytest_quint_connect.cli import main
from pytest_quint_connect.report import COMMENT_BUDGET, Evidence, load, render_comment, render_readme

RECEIPT = Path(__file__).parent / "data" / "receipts" / "library-passed.json"
RUN = "https://github.com/acme/shop/actions/runs/1"
QUESTION = "How long can a reader keep a book?"


def shop(tmp_path: Path, count: int = 10, *, padding: int = 0, edit: Any = None) -> Evidence:
    """``count`` contracts with the library's histories, each under its own name and with its own questions."""
    receipt = json.loads(RECEIPT.read_text(encoding="utf-8"))
    original = receipt["contracts"][0]
    receipt["contracts"] = []
    for number in range(count):
        contract = copy.deepcopy(original)
        contract.update(name=f"model-{number}", description=f"What model {number} is about")
        contract["questions"] = {
            f"q{index}": {
                "question": f"{QUESTION} ({number}.{index})",
                "kind": "rule",
                "actual": index,
                "accepted": index,
                "unit": "count",
                "context": "x" * padding,
            }
            for index in range(30)
        }
        contract["tests"][0]["outcomes"]["questions"] = "passed"
        receipt["contracts"].append(contract)
    if edit:
        edit(receipt["contracts"])
    path = tmp_path / f"results-{count}-{padding}-{bool(edit)}.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    return load([path])


def rendered(evidence: Evidence, **options: Any) -> str:
    return render_comment(evidence, repository=Path("/repo"), run_url=RUN, **options)


def outer(comment: str) -> list[tuple[bool, str, str]]:
    """Each outermost ``<details>``: whether it starts open, its summary, and its body."""
    found, depth, start = [], 0, 0
    for tag in re.finditer(r"<details( open)?>|</details>", comment):
        if tag[0] == "</details>":
            depth -= 1
            if depth == 0:
                text = comment[start : tag.start()]
                opening, _, body = text.partition("</summary>")
                found.append(("open" in opening.splitlines()[0], opening.partition("<summary>")[2], body))
        else:
            start = tag.start() if depth == 0 else start
            depth += 1
    return found


def model(comment: str, number: int) -> tuple[bool, str, str]:
    return next(each for each in outer(comment) if f"<b>model-{number}</b>" in each[1])


def test_the_contracts_are_the_top_list(tmp_path: Path) -> None:
    folds = outer(rendered(shop(tmp_path)))
    assert [re.search(r"<b>(.*?)</b>", summary)[1] for _, summary, _ in folds[:-1]] == [  # type: ignore[index]
        f"model-{number}" for number in range(10)
    ]
    assert "What do these words" in folds[-1][1]
    assert not any(opened for opened, _, _ in folds)
    summary = folds[3][1]
    assert summary.startswith("✅") and "What model 3 is about" in summary
    assert "cases" in summary and "30 rules" in summary


def test_opening_a_contract_shows_its_questions_and_nothing_of_another(tmp_path: Path) -> None:
    comment = rendered(shop(tmp_path, 2))
    _, _, body = model(comment, 1)
    before_any_fold = body[: body.index("<details")]
    assert f"{QUESTION} (1.0)" in before_any_fold
    assert "(0.0)" not in body and "model-0" not in body
    for part in ("The model in pictures", "Each contract test", "What <code>model-1</code> says"):
        assert part in body
    assert body.count("<details") == body.count("</details>")


def test_every_model_keeps_its_first_questions_when_all_of_them_do_not_fit(tmp_path: Path) -> None:
    evidence = shop(tmp_path, padding=40)
    comment = rendered(evidence)
    assert len(comment) <= COMMENT_BUDGET and "truncated" not in comment
    for number in range(10):
        _, _, body = model(comment, number)
        assert f"{QUESTION} ({number}.0)" in body
        left = body[body.index("Left out to fit") :]
        assert f"[everything is in the run's summary]({RUN})" in left
    everything = rendered(evidence, budget=1_000_000)
    assert "Left out" not in everything
    assert everything.count("stories on one map") == 10


def test_even_a_long_list_names_every_contract(tmp_path: Path) -> None:
    comment = rendered(shop(tmp_path, 80, padding=40))
    assert len(comment) <= COMMENT_BUDGET and "truncated" not in comment
    assert all(f"<b>model-{number}</b>" in comment for number in range(80))


def test_a_contract_with_a_failure_or_a_changed_answer_comes_first_and_only_changes_open(tmp_path: Path) -> None:
    def fail(contracts: list[dict[str, Any]]) -> None:
        contracts[7]["tests"][0]["outcomes"]["coverage"] = "failed"
        contracts[4]["questions"]["q2"].update(actual=99, accepted=99)

    comment = rendered(shop(tmp_path, edit=fail), base=shop(tmp_path))
    folds = outer(comment)
    names = [found[1] for _, summary, _ in folds if (found := re.search(r"<b>(model-\d+)</b>", summary))]
    assert names[:3] == ["model-7", "model-4", "model-0"]
    opened, summary, body = model(comment, 4)
    assert opened and "1 answer to review" in summary
    assert body.index("was 2") < body.index("Decisions to check")
    assert [name for name in names if model(comment, int(name[6:]))[0]] == ["model-4"]


@pytest.mark.parametrize("count", [1, 3])
def test_the_run_summary_gets_the_whole_report(tmp_path: Path, count: int) -> None:
    shop(tmp_path, count, padding=400)
    comment, full = tmp_path / "comment.md", tmp_path / "full.md"
    receipt = tmp_path / f"results-{count}-400-False.json"
    assert main(["report", str(receipt), "--comment", str(comment), "--full", str(full), "--run-url", RUN]) == 0
    assert "Left out" not in full.read_text(encoding="utf-8")
    assert len(full.read_text(encoding="utf-8")) >= len(comment.read_text(encoding="utf-8"))


BUG = RECEIPT.with_name("lru-bug-found.json")


def test_a_shared_table_names_the_contract_and_a_contracts_own_table_does_not(tmp_path: Path) -> None:
    receipt = json.loads(BUG.read_text(encoding="utf-8"))
    twin = copy.deepcopy(receipt["contracts"][0])
    twin["name"] = "second-cache"
    receipt["contracts"].append(twin)
    path = tmp_path / "two.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    shared = render_readme(load([path]))
    assert "| `second-cache` | `stale-read`" in shared and "| `lru-cache` | `stale-read`" in shared
    comment = rendered(load([path]))
    assert "| `second-cache` | `stale-read`" not in comment and comment.count("| `stale-read`") == 2


def test_a_mutant_caught_on_an_event_record_names_the_action_only(tmp_path: Path) -> None:
    receipt = json.loads(BUG.read_text(encoding="utf-8"))
    for test in receipt["contracts"][0]["tests"]:
        test["mutations"]["stale-read"]["event_fields"] = {"op": "fetch", "key": "a", "value": 0, "unused": ""}
    path = tmp_path / "event.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    comment = rendered(load([path]))
    assert "after `fetch`<br><sub>`entries[0].key`: expected" in comment
