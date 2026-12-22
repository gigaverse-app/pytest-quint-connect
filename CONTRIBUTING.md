# Contributing to pytest-quint-connect

Use Python 3.11+, [uv](https://docs.astral.sh/uv/) and Node.js 22+ with npm.

```bash
uv sync --locked
uv run pre-commit install
uv run pre-commit run --all-files
uv run pytest
uv build
uv run twine check --strict dist/*
uv run python scripts/smoke_distribution.py dist/pytest_quint_connect-*.whl
```

The first test run installs the plugin's locked Quint into your user cache with
`npm ci`. To use an existing Quint 0.35.0, set `QUINT=/path/to/quint`.

## Tests

| Suite | What it covers | Runs Quint |
| --- | --- | --- |
| `tests/test_itf.py` | ITF decoding, type collisions, real Quint fixtures | no |
| `tests/test_compare.py` | type-directed comparison and difference paths | no |
| `tests/test_contract.py` | manifest validation, historical hash | no |
| `tests/test_replay.py` | engine: mismatches, malformed traces, fresh drivers, cleanup, attestation | no |
| `tests/test_plugin.py` | pytest sessions on the LRU example: cases, JUnit, replay, filtering, receipts, mutants, teardown | yes |
| `tests/test_django.py` | history isolation on a real Django project with SQLite | yes |
| `tests/test_skip_unchanged.py` | what `--quint-skip-unchanged` compares before it skips a contract | yes |
| `tests/test_codegen.py` | typed driver generation from real `quint compile` IR, argument binding, staleness, mypy drift checks | yes |
| `tests/test_report.py` | PR comment and README block rendered from real receipts; the `report` CLI | no |
| `tests/test_views.py` | lifecycles and scenarios read from the histories of a model split over three files | yes |
| `tests/test_drawing.py` | how reports draw those views, and the limits past which they draw nothing | no |
| `tests/test_merge.py` | receipts of real split sessions merged, compared with a full run, and refused when they differ | yes |
| `report/publish.test.cjs` | sticky comment ownership, ordering and fork handling (`node --test`) | no |
| `tests/test_release.py` | version agreement across pyproject, package, manifest and lock | no |
| `scripts/smoke_distribution.py` | built wheel in a fresh environment, run from outside the checkout | yes |
| `dogfood/` | the plugin's own receipts and exit codes, through real pytest sessions | yes |
| `ci_tests/test_routing.py` | which CI lanes and test files a change selects, on real Git snapshots | no |

### Declare what tests read

CI runs only the CI jobs and test files a change can affect ([how CI runs here](docs/ci-toolkit.md)).
A test that reads a file it does not import (an ITF fixture, the example project, a
manifest) must declare it in [tests/.gv-dependencies.yaml](tests/.gv-dependencies.yaml),
or a change to that file will not select the test. Tests outside `tests/` (the dogfood and
example contracts, `ci_tests/`) declare their reads next to them, in a
`<test>.gv-dependency.yaml` file, and a script a CI job runs declares the files it reads by
path with `# gv:test-dependency: PATH` comments, as `scripts/smoke_distribution.py` does.
Check after adding tests or fixtures:

```bash
SEL="pytest-selective[audit] @ git+https://github.com/gigaverse-app/pytest-selective.git@v1"
ESTA="$(python scripts/ci/selector_requirement.py)"
# One process per file: a contract session hashes every module its process has loaded, other test files' included.
for file in tests/test_*.py; do
  uv run --with "$SEL" pytest "$file" --no-selective -p pytest_selective.impact_audit_plugin --impact-audit-dir .impact-audit
done
uv run --no-project --with "$ESTA" python scripts/ci_file_config.py .impact-config.json
uv run --no-project --with "$SEL" pytest-selective --config .impact-config.json --records .impact-audit audit
uv run --no-project --python 3.14 --with "$ESTA" python -m unittest discover -s ci_tests -v  # needs Bun
uv run --no-project --python 3.14 --with "$ESTA" ci-esta lanes --config .github/test-lanes.json --base origin/main
```

The audit must report `0 undeclared`. The last command shows which lanes your change runs and why.
Add a routing case to `ci_tests/test_routing.py` when you add a declaration, a rule or a new
kind of fixture.

pytest loads the plugin in every session, so every module that `plugin.py` imports
(directly or through the package `__init__.py`) reaches every test file. That set is the
startup floor, and `graph.floor_budget` in [.github/test-lanes.json](.github/test-lanes.json)
caps it: CI fails a PR that grows it. Put code that only `report` or `codegen` needs in
modules the plugin does not import. `views.py` is the one module counted there that most
sessions never load: the plugin imports it only for a contract with `views`, but what it reads
from the traces is part of the receipt, so a change to it must run every test. The selector treats a `conftest.py` that defines a
`pytest_*` hook as loaded by every session. `graph.scoped_hooks` records that
`examples/lru_cache/conftest.py` applies only when pytest runs in that directory, and pins
the reviewed file. After editing that conftest, check that its hooks still apply only
there, then update its entry to the output of `git hash-object examples/lru_cache/conftest.py`.

For a bug, first add a failing test at the boundary where it appears: a decoder
collision in `test_itf.py`, a session behavior with `pytester` in `test_plugin.py`.
ITF fixtures in `tests/data` are real Quint 0.35.0 output; regenerate them with Quint
rather than writing them by hand.

## Changing the Quint version

Update `src/pytest_quint_connect/toolchain/package.json`, run
`npm install --package-lock-only --ignore-scripts` in that directory, update
`DEFAULT_QUINT_VERSION` in `contract.py`, the README badge, the docs and the reserved-names
paragraph of `skills/pytest-quint-connect/SKILL.md` (its version, and the names
`tests/test_codegen.py::test_the_skill_lists_every_name_quint_reserves` reports), and run the
whole suite and the smoke script. One version is supported at a time.

## Pull requests

Explain the user-visible problem and resulting behavior, list the commands you ran
and their results, and state remaining limits. Use
[Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) for commits
and the PR title (`fix(itf): keep map key types`); the squash commit uses the title.
Release Please turns merged titles into a release PR; see [RELEASING.md](RELEASING.md).

## Duplication

`uv run pre-commit install` installs both the staged dry-lint check and the
`prepare-commit-msg` trailer hook, alongside Ruff and documentation checks.
Put a TypeSafe key in `TYPESAFE_AI_API_KEY`, in the shell or the ignored `.env`. The hook uses
the `agent` preset (TypeSafe's Jev judge), Python 3.13 and the same accepted baseline as CI. Missing judge credentials
fail strict checking. The trailer records duplicates fixed before the first push,
so the PR sticky includes that local prevention credit.

The required judged `dry-lint` check rejects new blocking duplicates, incomplete
judgments and baseline widening. Forks detect candidates without secrets; the
trusted judge workflow assesses their artifacts. CI does not run pre-commit, so the
dedicated required job is where judging and its credentials live.

When a finding appears, inspect both functions. Reuse the existing owner when they
implement one concept, keep the contract's evidence guarantees (generation,
completeness, mutant detection) intact and run the affected tests. For genuinely
distinct concepts, add a narrow `distinct-from` comment and its reason. Do not weaken
thresholds or use blanket ignores to make CI pass.

The PR sticky tracks findings and fixes across pushes. Every default-branch push
can finish folding merged PRs into the repository ledger. The README sign shows
new duplicates prevented separately from old debt cleaned and remaining. Counts
are pairs, not lines or estimated time savings; dismissals never count as cleanup.
The cache-backed ledger starts a new accounting period if evicted.

The weekly/manual **dry-lint audit** retains its reports, then opens or updates one
`dry-lint/ratchet` PR with only the baseline, progress JSON and README metadata.
The inherited `GV_CI_CROSS_REPO_TOKEN` lets that PR run ordinary CI. New debt,
incomplete judging or missing authentication fails visibly. Humans and agents
choose refactors; the audit never edits application code or merges its own PR.

```bash
uv tool install --no-config --python 3.13 'dry-lint>=1,<2'
dry-lint sweep --budget-usd 5 --report audit.json --output audit.md
# Review both sides, refactor and test before recording progress.
dry-lint sweep --update --budget-usd 5 --readme README.md --repository gigaverse-app/pytest-quint-connect --repository-id 1449617982
```

Commit the generated metadata with a cleanup, or dispatch the audit after the
cleanup merges. A manual run of the **dry-lint** workflow also calls the same
reusable audit. Ratchet PRs target the selected branch. Never delete and
reinitialize the baseline. No-change audits produce no metadata diff. Keep raw
reports and verdict caches outside Git. The scope uses dry-lint's default
exclusions; changes to detection policy require an explicitly reviewed migration.

See the [full adoption playbook](https://github.com/gigaverse-app/dry-lint/blob/main/docs/adoption-playbook.md)
and [sweep semantics](https://github.com/gigaverse-app/dry-lint/blob/main/docs/sweeps.md).
