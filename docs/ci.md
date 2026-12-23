# Run contracts in CI

A contract earns its keep when every pull request must pass it. This page sets up a
required GitHub Actions check: what it runs, what makes it fail, and what it keeps
when it does. The [tutorial](tutorial.md) builds the contract it runs.

```text
pull request
   │
   ├─ codegen --check ───────────► the committed driver base still matches the model
   │
   ├─ pytest --quint-require-complete
   │     Quint regenerates the histories (fixed seed) ─► replay each against the code
   │     every witness, sample and coverage case passes
   │     every mutant is caught
   │     every contract in quint_required_contracts ran, unfiltered
   │
   ├─ report action (on failure too) ► one PR comment: what ran, what failed, how to reproduce it
   │                                ├► artifact: traces, mismatch reports, results.json
   │                                └► README block still matches the evidence
   │
   └─ required check in the branch ruleset ─► merge blocked unless all of the above passed
```

## 1. Name the required contracts

In the pytest configuration that collects the contracts:

```ini
[pytest]
quint_required_contracts =
    lru-cache
```

Without this line, a run that never collects a contract (a moved file, a renamed
test) could still finish green. With it, `--quint-require-complete` fails unless
each named contract was collected and ran every case.

## 2. Add the job

```yaml
name: Contracts
on:
  pull_request:
  push:
    branches: [main]
jobs:
  contracts:
    name: Quint contracts
    runs-on: ubuntu-latest
    permissions:
      contents: read
      pull-requests: write  # the report's PR comment
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v7
        with:
          python-version: '3.13'
      # Any Node.js 22+. pytest-quint-connect installs Quint 0.35.0 with npm on first use.
      - uses: actions/setup-node@v7
        with:
          node-version: '24'
      # Sets PYTEST_QUINT_CONNECT_CACHE and caches the bundled Quint toolchain separately from
      # generated traces and compiled IR so model edits never force a Quint reinstall.
      - uses: gigaverse-app/pytest-quint-connect/cache@v1
      # The contracts' own dependency set: pytest and pytest-quint-connect>=X.Y.Z,<2 (see below).
      - run: python -m pip install -e '.[contracts]'
      - name: Check the generated driver against the model
        run: pytest-quint-connect codegen --check contracts/cache/quint-connect.json
      - name: Replay the model's histories against the code
        # The JUnit file goes beside results.json, in the directory the report step uploads.
        # With pytest-xdist installed, add `-n auto --dist worksteal` to run cases in parallel.
        run: >-
          pytest -c contracts/quint.ini contracts --quint-require-complete
          --junitxml=contracts/.artifacts/quint-connect/junit.xml
      # Comments on the pull request, uploads every receipt's directory and checks the README block.
      - uses: gigaverse-app/pytest-quint-connect/report@v1
        if: ${{ !cancelled() }}
```

Adjust the install step and the paths to your project, and follow its conventions:

- **Its own job, on Python 3.11+.** pytest-quint-connect and the driver base it
  generates need Python 3.11+. Run the contracts as this separate job on one such
  Python, not as an entry in a test matrix, even when the matrix covers older versions.
- **No `needs:`.** Leave the job independent of your other jobs, so an unrelated
  failure never hides the contract's result. If you gate merges on one aggregate job,
  add this job to that gate's `needs` instead (section 3).
- **Action versions and runners.** Use the runner, and the versions or commit-SHA pins,
  your other workflows already use for `actions/checkout`, `setup-python` and `cache`,
  unless that major runs on Node.js 20 (`actions/checkout@v4`, `setup-python@v5`,
  `setup-node@v4`, `cache@v4` and older): GitHub deprecates those and warns on every
  run, so give this job the majors shown above instead. When you pin a SHA, add its
  `# vX.Y.Z` comment. Any Node.js 22+ works.
- **Cache action.** `gigaverse-app/pytest-quint-connect/cache@v1` sets
  `PYTEST_QUINT_CONNECT_CACHE` for later steps and keeps two caches: the bundled Quint
  toolchain (keyed by lock/project files, including `tox.ini`) and generated traces plus
  compiled IR (keyed by `**/*.qnt` and `**/quint-connect.json`, with `restore-keys:` fallback
  so editing one model still hits the cache for every other contract). Override
  `toolchain-key` or `artifacts-key` if your project stores pins or models elsewhere.
- **Triggers.** Use the triggers your other workflows use. With both `push` and
  `pull_request` on every branch, the job runs twice for each pull-request commit;
  the `push` filter above keeps it to `main`.
- **Permissions.** The job-level block replaces the workflow-level `permissions:` for
  this job. If your workflow already has one, keep it, and give this job `contents: read`
  and `pull-requests: write`, plus anything else it needs from the workflow's block.
- **Its own dependency set.** The plugin loads in every pytest session of the environment
  it is installed in, so install it, with `pytest`, from a dependency group or extra the
  main suite does not use, named `contracts`, with the release you adopted as the floor:
  `pytest-quint-connect>=X.Y.Z,<2`. With uv or PEP 735 groups, `[dependency-groups]
  contracts = [...]` in `pyproject.toml` (not in `default-groups`) and
  `uv sync --locked --group contracts`; with extras, `[project.optional-dependencies]` and
  `pip install -e '.[contracts]'`; otherwise a `requirements-contracts.txt`.
- **The report action by its major tag.** `report@v1` upgrades with every 1.x release.
  It renders with its own copy of pytest-quint-connect, not the one your tests installed,
  and judges a README block another 1.x release wrote by the evidence the block records,
  so a newer action passes the check with a note to refresh the block's layout, never a
  failure. Pin a commit only when your tooling rejects tags (zizmor's `unpinned-uses`, or
  an all-SHA policy CI enforces): `uses: gigaverse-app/pytest-quint-connect/report@<sha>  # vX.Y.Z`,
  the release you installed or newer, with the SHA from
  `gh api repos/gigaverse-app/pytest-quint-connect/commits/vX.Y.Z --jq .sha`.
- **Updaters.** Dependabot and Renovate move `@v1` only to a new major; raise the package's
  `<2` with it. Your dependency updates move the package floor. A SHA pin moves with your
  action updater. If an updater rewrites tags to digests (Renovate's `pinGitHubActionDigests`,
  a custom workflow), that is your SHA policy: keep the pin at the package's release or newer.
- **uv.** Install with `uv sync --locked --group contracts` and prefix both commands with `uv run`.
- **Containers and Nix.** If your jobs run inside a `container:` or a Nix shell
  (`nix develop --command …`), run this job the same way and add Node.js 22+ to that
  environment (`nodejs_24` in the flake's dev shell, or in the image) instead of
  `setup-node`; Python then comes from the same environment, so drop `setup-python` too:

  ```yaml
      steps:
        - uses: actions/checkout@v7
        - uses: cachix/install-nix-action@v31
        - run: nix develop .#contracts --command uv sync --locked --group contracts
        - run: nix develop .#contracts --command uv run pytest-quint-connect codegen --check contracts/cache/quint-connect.json
        - run: >-
            nix develop .#contracts --command uv run pytest -c contracts/quint.ini contracts
            --quint-require-complete --junitxml=contracts/.artifacts/quint-connect/junit.xml
        - uses: gigaverse-app/pytest-quint-connect/report@v1
          if: ${{ !cancelled() }}
  ```
- **Sharing totals.** The report step's `share-totals` input defaults to `true`: on the
  default branch it sends merged pull requests' tallies to the
  [global counter](reference.md#the-global-counter). Set `share-totals: 'false'` to opt out.
- **Forks.** GitHub disables a fork's inherited workflows even when its Actions settings
  allow them. `gh api repos/OWNER/REPO/actions/workflows --jq '.workflows[]|{name,state}'`
  shows `disabled_fork` for each; enable them with `gh workflow enable "<name>" -R OWNER/REPO`
  (or the Actions tab), then close and reopen the pull request to start its runs.

### Run through tox or nox

If tests run through tox, run the contracts as their own tox environment, left out of
the default environment list (`env_list`, or `envlist` in a `tox.ini` written for
tox 3), and have the CI job call `tox -e contracts`. tox hides the environment from
tests, so pass the cache directory through. Spell keys the way your `tox.ini` already
does: tox 4 reads both `pass_env` and tox 3's `passenv`. With classic tox:

```ini
[testenv:contracts]
deps =
    pytest
    pytest-quint-connect>=X.Y.Z,<2
pass_env = PYTEST_QUINT_CONNECT_CACHE, QUINT
commands =
    pytest-quint-connect codegen --check contracts/cache/quint-connect.json
    pytest -c contracts/quint.ini contracts --quint-require-complete --junitxml=contracts/.artifacts/quint-connect/junit.xml
```

When the other environments use tox-uv's `runner = uv-venv-lock-runner`, install the
`contracts` dependency group from the lock instead of `deps`:

```ini
[testenv:contracts]
runner = uv-venv-lock-runner
dependency_groups = contracts
pass_env = PYTEST_QUINT_CONNECT_CACHE, QUINT
commands =
    pytest-quint-connect codegen --check contracts/cache/quint-connect.json
    pytest -c contracts/quint.ini contracts --quint-require-complete --junitxml=contracts/.artifacts/quint-connect/junit.xml
```

tox installs your package non-editably, so the tests import the installed copy unless
`contracts/quint.ini` puts the source directory first on `pythonpath`. Add the
manifest's [`attest`](manifest.md) to prove which copy ran. nox passes the environment
through unless a session restricts it.

Without the cache, each run installs Quint with `npm ci` once. The plugin keeps each
Quint pin in its own directory under the cache, so a stale cache costs one install,
never a wrong Quint.

### Keep contracts out of the main suite

The layout above keeps each contract in `contracts/NAME/` with one `contracts/quint.ini`
that is used only through `-c`. Make sure your main test command does not collect
`contracts/`: set `testpaths` in its configuration (for example `testpaths = tests`),
or add `--ignore=contracts`. Otherwise the main run collects the contract tests
without their configuration, and they fail to import. A repository with no pytest
configuration at all collects everything, so give it one in the file it already uses
for tool settings, such as `[tool.pytest.ini_options]` in `pyproject.toml`, `[pytest]`
in `tox.ini`, or `[tool:pytest]` in `setup.cfg`. Add `.artifacts/` to `.gitignore`.
If the repository type-checks its tests, install `pytest` and `pytest-quint-connect`
where the type checker runs, because the driver imports both. `-c` also makes `contracts/`
the rootdir: node ids, the artifacts directory and the printed `reproduce:` commands
are relative to it or say so.

## 3. Make it required

In the repository's branch ruleset (**Settings > Rules > Rulesets**), add the job's
check name, `Quint contracts`, to the required status checks. If your repository
already has one aggregate gate job, add `contracts` to its `needs` instead and keep
the gate as the only required check.

## 4. Show results on the pull request and in the README

The report step needs no inputs. On a same-repository pull request it keeps one
comment up to date: the banner, a verdict, a header of the key numbers (contracts, cases passed,
mutants caught, recorded real bugs, failures this pull request fixed), and, for each
failure, the state and action where the code diverged, the differing fields and the
command that reproduces it locally:

```text
### ❌ Quint contracts: 1 test failed, 1 passed
1 contracts · 30/34 cases passed · 2/2 mutants caught · 0/4 failures fixed
lru-cache · witness-evictsLeastRecentlyUsedTest: observed state differs from the model at
state 3, after fetch(key='a')
- entries[0].key: values differ; expected: 'b'; actual: 'a'

cd examples/lru_cache
pytest 'test_lru_contract.py::test_lru_cache[witness-evictsLeastRecentlyUsedTest]'
```

### Several contracts in one comment

One report step covers every contract its receipts name. The comment then lists the contracts,
one closed line each, and everything about a model opens under its own line: its questions,
pictures, tests and mutants. Give each manifest a one-line
[`description`](manifest.md), so a reader knows which line to open. When there are too many
models for one GitHub comment, each keeps its first questions, and the job summary holds
the whole report.

### Compare model answers across revisions

To show what changed even after the author accepts a new answer, download the
trusted base revision’s receipts into a separate directory and pass their paths
to the report action. Keep the two sets of files separate.

```yaml
with:
  receipts: contracts/.artifacts/quint-connect/results.json
  base-receipts: base-results/**/results.json
```

The action reads those files locally. It does not download a base build or run
the other revision. Give one path or glob per line. A missing base produces a
notice. The author’s accepted answers still apply.

### Update the README

To show the contracts in your README, add the two marker lines where the block
belongs, fill it once from a local run, and commit it:

```bash
printf '<!-- pytest-quint-connect:start -->
<!-- pytest-quint-connect:end -->
' >> README.md
pytest -c contracts/quint.ini contracts --quint-require-complete
pytest-quint-connect report '**/.artifacts/quint-connect/results.json' --readme README.md
```

While the step shares totals (`share-totals`, on by default), fill the block with your
repository's [counter sign](reference.md#the-global-counter) instead. The step only checks
the block and never writes it, so a block filled without the sign keeps passing without one:

```bash
GITHUB_REPOSITORY=OWNER/REPO GITHUB_REPOSITORY_ID="$(gh api repos/OWNER/REPO --jq .id)" \
  pytest-quint-connect report '**/.artifacts/quint-connect/results.json' --readme README.md --counter-sign
```

The block is Markdown and HTML. In a `README.rst` or another format the markers would
show as text, so keep the block in a Markdown file such as `contracts/README.md`, link
it from your README, and point the step at it with `readme: contracts/README.md`. When
the README is also your PyPI description, make that link an absolute GitHub URL:
relative links break on PyPI. When the file is missing or has no markers, the step
leaves it alone and adds a warning annotation naming it.

From then on the step fails when the block no longer matches the receipts, and
prints the same command to refresh it, pinned to the renderer version that ran. A run
that skipped a contract the block lists cannot judge it, and says so instead of failing.
The block records a fingerprint of the evidence it shows, so a release that only lays
the same evidence out differently passes with a note to refresh, never a failure. Fork pull requests cannot be
commented on with their own token; their report is in the job summary and the
artifact. See [the action's inputs](reference.md#github-action).

When CI also runs a teaching example or a smoke-test contract, report only your real
contracts: set the step's `receipts` input to their receipts, one per line, and refresh
the block from the same receipts. This repository reports its dogfood contract and not
the LRU example it runs as a smoke test:

```yaml
- uses: gigaverse-app/pytest-quint-connect/report@v1
  if: ${{ !cancelled() }}
  with:
    receipts: dogfood/.artifacts/quint-connect/results.json
```

## What fails the check

| Situation | Result |
| --- | --- |
| The code reaches a different state than the model after some step | the case fails with a field-level diff and a `--quint-replay` command |
| A declared mutant is not caught by any history | its `mutant-NAME` case fails: the contract has a blind spot |
| A declared action is never reached by the generated histories | the `coverage` case fails |
| The model changed and the committed driver base was not regenerated | `codegen --check` exits 1 with a diff |
| Quint cannot typecheck the model or generate traces | every case of that contract errors at setup |
| A required contract was not collected, or the run was filtered with `-k` | `--quint-require-complete` fails the session; the receipt says `partial` |
| The README contract block no longer matches complete receipts | the report step fails with a diff and the refresh command |

None of these can turn into a skip or a pass. A run that crashes mid-way leaves the
receipt at `running`, never an earlier `passed`.

## What a failed run leaves behind

The uploaded artifact holds what you need to reproduce a failure without rerunning
CI:

- `results.json`, the receipt: status, Quint version and commands, seeds, the
  SHA-256 of the manifest, model and `sources`, each mutant's detecting history, and
  the manifest's actions and invariant with the first witness step by step, and what
  the manifest's `views` ask to show;
- every generated history as an `.itf.json` trace, plus the Quint logs;
- a `mismatch-TEST-CASE.json` for each failed history;
- `junit.xml`, whose cases carry `quint_trace`, `quint_seed` and `quint_detected_by`.

Download the trace and replay it locally:

```bash
pytest -c contracts/quint.ini contracts/cache/test_cache_contract.py::test_cache --quint-replay=path/to/sample-5.itf.json
```

A replay rewrites `results.json` with status `replay-only`. Rerun the whole contract
before you refresh the README block or trust the receipt again.

## Speeding up contract jobs (parallelism, caching, and fast mutants)

Contract tests run natively under `pytest-xdist` ([limits](limits.md)): workers share a
session stamp so Quint generates traces once per contract and merge their outcomes into one
atomic `results.json`.

- **Run cases in parallel:** install `pytest-xdist` in the `contracts` group and run
  `pytest -c contracts/quint.ini contracts -n auto --dist worksteal --quint-require-complete`.
  `--dist worksteal` keeps slower `mutant-*` cases from bunching onto a single worker.
- **Keep contracts isolated from the main suite:** even with xdist supported, keeping
  contracts in `contracts/` with `-c contracts/quint.ini` (or deselecting them with
  `-m "not quint_contract"`) keeps contract runs independent and avoids touching your main
  suite's collection policy ([details](reference.md#beside-a-parallel-test-suite)).
- **Split toolchain and artifact caches:** `gigaverse-app/pytest-quint-connect/cache@v1`
  caches the bundled Quint install separately from generated ITF traces (`traces/`) and
  compiled driver IR (`ir/`), making warm `codegen --check` and trace loading nearly instant.
- **Fast mutant mode for slow drivers:** when each history step is expensive (for example,
  spawning subprocesses or real Git commits), pass `--quint-mutant-mode=fast` on pull
  requests so each mutant stops on its first catching history, while keeping the default
  `full` audit on `main`.
- **Skip unchanged contracts:** when a previous passing `results.json` is
  available (for example, downloaded from the default branch), pass
  `--quint-skip-unchanged=path/to/results.json`. A contract is skipped only when its models,
  manifest, `sources` and test files are unchanged, and so are every module the earlier run
  loaded, the Python version, platform, installed packages and your own command-line options
  ([what is compared](reference.md#runtime-inputs)). Otherwise it runs, and the summary says
  why: `cache: not skipped: src/shop/pricing.py changed`. A receipt written before this record
  existed never skips. List data files and code that runs in child processes in `sources`
  ([limits](limits.md)).

## Split one contract across jobs

**For now, prefer one job.** After a model or manifest changes, each part generates every history of
the contract again and only then replays its share. For one contract we measured, a single job took
200 s and its two parts 152 s and 164 s: the result came 36 s sooner, and total machine time grew by
more than half. Split only when replaying the histories clearly takes most of the job;
the [fast loop above](#speeding-up-contract-jobs-parallelism-caching-and-fast-mutants) helps every
contract first.

If you do split, the recipe below is a starting point: the merge command is tested, but this
workflow as a whole has not been run on GitHub Actions.

A splitter such as [pytest-split](https://github.com/jerry-git/pytest-split), or a file-level
selector, gives each job some of a contract's cases. No job then ran the whole contract: each
`results.json` says `partial`, and `--quint-require-complete` would fail every one of them.
`pytest-quint-connect merge` unions the receipts into one, judges it by the rules an unsplit
session uses, and the report shows one contract:

```text
shard 1 ─► results.json (partial) ─┐
shard 2 ─► results.json (partial) ─┼─► merge --require-complete --expect 3 ─► results.json (passed)
shard 3 ─► results.json (partial) ─┘                                            └─► report action
```

Run the shards **without** `--quint-require-complete`, upload every receipt even when the job
fails, and make the final job the required check:

```yaml
  contracts:
    name: Quint contracts (${{ matrix.shard }}/3)
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        shard: [1, 2, 3]
    steps:
      # The checkout, Python, Node.js, cache and install steps of section 2, then:
      - run: pytest -c contracts/quint.ini contracts --splits 3 --group ${{ matrix.shard }}
      - uses: actions/upload-artifact@v7
        if: ${{ !cancelled() }}
        with:
          name: quint-shard-${{ matrix.shard }}
          path: contracts/.artifacts/quint-connect
          include-hidden-files: true  # .artifacts is a dot-directory

  contracts-complete:
    name: Quint contracts
    if: ${{ always() }}  # a failed shard must still be merged and reported
    needs: contracts
    runs-on: ubuntu-latest
    permissions:
      contents: read
      pull-requests: write  # the report's PR comment
    steps:
      - uses: actions/checkout@v7
      - uses: astral-sh/setup-uv@v7
      - uses: actions/download-artifact@v8
        with:
          pattern: quint-shard-*
          path: receipts
      - name: Merge the shards' receipts
        run: >-
          uvx --from 'pytest-quint-connect>=X.Y.Z,<2' pytest-quint-connect merge 'receipts/*/results.json'
          --output contracts/.artifacts/quint-connect/results.json --require-complete --expect 3
      - uses: gigaverse-app/pytest-quint-connect/report@v1
        if: ${{ !cancelled() }}
        with:
          receipts: contracts/.artifacts/quint-connect/results.json
```

- **Require the final job, not the shards.** A shard passes when its own cases pass. Only the
  merge knows whether every case ran.
- **`--expect N`** is the number of jobs. It fails the merge when a job left no usable receipt, so
  a lost artifact cannot go unnoticed.
- **Keep `quint_required_contracts`.** With it, a job that collected no contract still writes a
  receipt, which `--expect` counts, and a contract that no job collected fails the merge.
- **The traces stay in the shards' artifacts.** The report action keeps the merged receipt, and
  the receipt points at the downloaded traces.
- **What the cache can and cannot save.** Traces are cached by content, not by path or job, so with
  `gigaverse-app/pytest-quint-connect/cache@v1` in each shard every job reuses them unless a model
  or manifest changed. After such a change, each shard generates them again, because GitHub saves a
  cache when a job ends. If that takes longer than starting a job, add a job with the same setup
  steps that runs `pytest -c contracts/quint.ini contracts -k coverage`, which generates every
  contract's traces and replays none, and have the shards `needs:` it.
- **`--quint-skip-unchanged`** never skips a contract that a shard collected only partly.

[What the merge accepts and refuses](reference.md#merging-split-receipts).

## A real example

[pytest-selective's selection contract](https://github.com/gigaverse-app/pytest-selective/tree/main/contracts/selection)
runs as its own job, `Selection contract (Quint)`, feeding that repository's
required gate. Each step in its histories is a real Git commit, and the contract
checks which tests the selector picks. It runs `codegen --check`, then
`pytest -c contracts/selection/quint.ini contracts/selection --quint-require-complete`,
and uploads `contracts/selection/.artifacts/quint-connect/` on every run.
