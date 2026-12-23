# Reference

## Command-line options

Write options that take a path with `=`. pytest chooses `rootdir` and its configuration
file before it loads plugins, and reads the separate path in `--quint-artifacts PATH` as one
more test path if it exists, which can ignore your ini. The plugin refuses to run when that
moved `rootdir`, and prints the `=` form to use.

| Option | Meaning |
| --- | --- |
| `--quint=PATH` | Quint executable. Also `quint_executable` (ini) or `QUINT` (environment). Default: the locked install. |
| `--quint-artifacts=DIR` | Where traces, logs and `results.json` go. Default: `.artifacts/quint-connect` under rootdir (ini `quint_artifacts`). |
| `--quint-require-complete` | Fail the session unless every collected contract test ran every case and passed, and every contract in `quint_required_contracts` was collected. A replay or a `-k`-filtered run always fails it. Use it in CI. |
| `--quint-replay=TRACE` | Replay one saved `.itf.json` through exactly one selected contract test instead of generating. Never complete coverage. |
| `--quint-mutant NAME` | With `--quint-replay`: replay through that mutant. |
| `--quint-fresh` | Bypass the trace cache and `--quint-skip-unchanged`, regenerating every history from Quint. |
| `--quint-mutant-mode MODE` | Mutant replay strategy: `full` (default, audits every sample) or `fast` (stops at the first catching history). Also `quint_mutant_mode` (ini). |
| `--quint-contract NAME` | Select only the named contract(s); may be repeated for modular CI matrices. |
| `--quint-skip-unchanged=RECEIPT` | A prior passing `results.json`. Skips a contract only when its `proof_fingerprint` and every [runtime input](#runtime-inputs) the earlier run recorded are unchanged; otherwise runs it and says why in one line. |

## `pytest-quint-connect init`

```text
pytest-quint-connect init [NAME] [--list-templates] [-t TEMPLATE] [-d DIR]
    [--package PKG --source DIR] [--no-codegen] [--force] [--quint PATH]
```

Scaffolds a complete, runnable contract directory (`quint-connect.json`, `model.qnt`,
`conftest.py`, `test_<module>_contract.py`, `quint.ini`, and the generated typed driver
base `<module>_driver.py`) from a starter blueprint (`fenced-lease`,
`idempotent-outbox`, `bounded-cache`, `monotonic-merge`, or `quota-ledger`). Refuses
to overwrite existing files unless `--force` is given. When `--package` and `--source`
are supplied, writes a portable relative `attest` entry into `quint-connect.json` and
adds the source root to `pythonpath` in `quint.ini`.

## `pytest-quint-connect doctor`

```text
pytest-quint-connect doctor [PATH...] [--strict] [--typecheck] [--json] [--quint PATH]
```

Fast pre-flight auditor for one or more `quint-connect.json` manifests (or directories
scanned recursively). Exits `0` when all contracts pass, `1` on findings (errors, or
warnings under `--strict`), and `2` if no manifests are found or Quint cannot be
resolved.

| Code | Severity | Checks |
| --- | --- | --- |
| `E001` | error | Manifest schema or referenced files invalid (`load_contract`). |
| `E002` | error | `historical_sha256` does not match the historical model file. |
| `E003` | error | Generated typed driver base (`MODULE_driver.py`) is stale. |
| `E004` | error | Model redefines a Quint 0.35.0 built-in name (`QNT101`). |
| `E005` | error | Declared `module`, `init`, `step`, `invariant`, witness, action, `event`, or `observe` state variable missing from model. An action counts as present when an `action` has its name or an event is labelled with it. |
| `E006` | error | Quint typecheck failed (when `--typecheck` is passed). |
| `W001`–`W007` | warning | Zero witnesses (`W001`), zero mutants (`W002`), undescribed mutants (`W003`), weak bounds (`W004`), external `sources` without `attest` (`W005`), missing local `.qnt` import (`W006`), or missing generated driver (`W007`). |
| `W008` | warning | An action's label could not be followed to an event, so `doctor` cannot tell whether the model has it. |

A label may reach the event through a helper, as in `request("inspect", 0)`. When a declared
action matches no `action` and no event record but does appear as a string in the model,
`doctor` compiles the model with Quint and follows the helpers, as `codegen` does. No other
check runs Quint unless you pass `--typecheck`.

## `pytest-quint-connect typecheck`

```text
pytest-quint-connect typecheck MANIFEST [--quint PATH]
```

Typechecks the contract's model with its pinned Quint (the locked install, `--quint` or
`QUINT`), so `quint` need not be on `PATH`. Exit 2 shows Quint's diagnostic, with the
file and line. Run it while writing a model, before `codegen`.

## `pytest-quint-connect accept`

```text
pytest-quint-connect accept MANIFEST [--quint PATH]
```

Ask the model every [question](manifest.md#questions) again and update only the
accepted values that changed. The command prints the changes and exits 0.
If the model cannot answer a question or the answer has the wrong type, the
command exits 2 and preserves the original file. Review the diff before committing.

## `pytest-quint-connect fingerprint`

```text
pytest-quint-connect fingerprint MANIFEST [--mutant-mode full|fast] [--json]
```

Prints a contract's deterministic `proof_fingerprint` (SHA-256 over the manifest, model and
transitive `.qnt` imports, `historical`, `sources`, and contract directory Python files),
its `trace_cache_key`, and every tracked input file. Use `--json` for CI planners and
selective-test routing. The fingerprint covers declared files only: an equal fingerprint alone
does not show that the product code is unchanged ([runtime inputs](#runtime-inputs) do).

## `pytest-quint-connect codegen`

```text
pytest-quint-connect codegen MANIFEST [-o OUTPUT] [--class-name NAME] [--quint PATH] [--check]
```

Writes a typed driver base for the contract (default output: `MODULE_driver.py` beside
the manifest, where `MODULE` is the manifest's `module`). Prefer the default: then
`codegen --check MANIFEST` in CI compares the same file without repeating `-o`.
`--check` writes nothing and exits 1 with a diff if the file differs from what would be
generated, or with the path it looked for when that file does not exist. Exit 2 means
the manifest, model or Quint could not be used. See [drivers](drivers.md#generated-typed-drivers).

## `pytest-quint-connect report`

```text
pytest-quint-connect report RECEIPT... [--comment PATH] [--readme PATH [--check]]
    [--title TEXT] [--head SHA] [--run-url URL] [--pull NUMBER] [--repository-root DIR]
    [--status-file PATH] [--artifact-dir DIR] [--ledger FILE] [--assets URL]
```

Reads `results.json` receipts (files or quoted recursive globs, such as
`'**/.artifacts/quint-connect/results.json'`) and renders them. It only reads receipts;
it never runs Quint or imports the project. Receipts under a plugin `_work` directory are
skipped: they belong to sessions a driver ran inside one history.

- **Comment**: ordered by what a person must do. A headline gives the verdict (every
  contract passed, or each test's status, worst first); an alert, when the run needs a
  person, gives the one command to run; a header gives the key numbers once, each with
  what it counts; the failures follow; then what this pull
  request changed. Every other detail is folded, each under its own summary: one table row
  per contract test (histories, cases passed, mutants caught, actions covered), failing
  rows first, under a summary line of the totals; the bugs the contracts found (summary,
  how found, fix, regression test, and how many histories diverge when its mutant
  reintroduces it); every mutant (planted fake bug) with what it breaks and the case and
  step that first caught it; and what each contract claims. Tables span the comment's
  width. "Mutants" links to an explanation that shows on hover. Under "What `NAME` says",
  each contract's claims let a reviewer judge the model
  itself: each declared action and the code it drives, the invariant and its [meaning](manifest.md), the witnesses, the
  bounds, and what the model does. With [`views`](manifest.md#views) in the manifest that is a small
  diagram and table for each lifecycle and every witness as numbered steps, read from every
  generated history. Without them it is the first witness step by step, read from its generated
  trace: the observation the model starts from, then for each action only the fields it is
  expected to change (`path: before → after`, at most six per step, or `unchanged`), for at
  most 20 states. Receipts from
  earlier plugin versions lack these fields and show no such block. When the comment would exceed
  GitHub's limit, these blocks are left out first. Failures are
  [grouped by symptom](#how-failures-are-grouped): each group shows its earliest failure with
  its state, action and differences (or exception), and a
  `pytest 'NODE[CASE]'` command that reproduces it. The command regenerates the same
  histories from the manifest's seed. Statuses stay distinct: `failed`, `interrupted`
  (the session never finished), `partial` (filtered), `not run` (collected, nothing
  selected), `replay-only` and `passed`.
- **README block**: the same tables and claims and a badge, between the lines
  `<!-- pytest-quint-connect:start -->` and `<!-- pytest-quint-connect:end -->`, which the
  document must already contain. Here the claims stay open, and the contract table is
  collapsed only when every contract passed every case and caught every mutant; the
  mutants table opens when one was not caught. Text outside them is never touched. The block holds no
  commit, run or failure detail, so it changes only when the evidence changes.
  `--readme` writes it; `--readme --check` writes nothing and exits 1 with a diff and the
  command that refreshes it. When this run lacks the evidence to judge the block (a
  contract it lists did not run, or a session was not complete), the check says it was
  not checked and exits 0.

Exit 2 means a file is not a receipt or the document's markers are malformed.

## `pytest-quint-connect merge`

```text
pytest-quint-connect merge RECEIPT... --output results.json [--require-complete] [--expect N]
```

### Merging split receipts

Unions the `partial` receipts of one run that any splitter spread over several jobs, so `report`
shows each contract once. [The CI recipe](ci.md#split-one-contract-across-jobs) uses it.

| Option | Meaning |
| --- | --- |
| `RECEIPT...` | `results.json` files, or quoted recursive globs. A glob skips the command's own earlier output. |
| `--output FILE` | Where to write the merged receipt. |
| `--require-complete` | Exit 1 unless the merged status is `passed`. |
| `--expect N` | Exit 1, and never `passed`, when fewer than `N` usable receipts were found. |

- **Status.** `passed` needs every declared case of every collected test to have passed, and every
  contract in any receipt's `required` to be present: the rules of an unsplit session, from the same
  code. Any failure, or a receipt that is itself `failed`, makes it `failed`; anything else is `partial`.
- **Overlap.** The same case may appear in several receipts and counts once. When they disagree, the
  failure wins with its finding, and the case is listed in `merged.disagreements`.
- **Refused (exit 2, nothing written).** Receipts that differ in git head, configuration file, mutant
  mode, manifest path, bounds or seed, Quint version, or in a hash of the manifest, model, sources or
  generated traces. The message names the field, both values and both receipts.
- **Never counted.** A missing, unreadable, `running` or `replay-only` receipt, or one this command
  wrote, is listed under `merged.unusable` with the reason, and the merged run is not `passed`. A
  glob cannot report a file that is not there: use `--expect`.
- **Which tests exist.** A merge knows only the tests some job collected. List each contract in
  `quint_required_contracts`, so one that no job collected is noticed.
- **Paths.** Trace paths point at the copies beside the receipts that were read; where there is none,
  the path the job recorded stays. `root` is the first receipt's.
- **Fingerprint.** `proof_fingerprint` is kept only when every job collected the same tests and
  recorded the same kinds of evidence, so `--quint-skip-unchanged` never trusts half a proof.

The merged receipt has every field of a session's and adds `merged`: `receipts` (`path`, `status` and
`root` of each), `unusable`, `expected` and `disagreements`.

## GitHub Action

Add one step after the step that runs pytest:

```yaml
permissions:
  contents: read
  pull-requests: write
steps:
  # ... checkout, Node.js 22+, Python, then:
  - run: pytest --quint-require-complete
  - uses: gigaverse-app/pytest-quint-connect/report@v1
    if: ${{ !cancelled() }}
```

It finds every receipt in the workspace, writes the comment to the job summary, uploads
each receipt's directory (traces, logs, mismatches) as the `quint-connect-KEY-ATTEMPT`
artifact, creates or updates one comment on same-repository pull requests, and fails the
step when `README.md`'s block is stale. When the `readme` file does not exist or has no
markers, the step adds a warning annotation naming the file and leaves it alone. The
block is Markdown and HTML: next to a `README.rst`, keep it in a Markdown file such as
`contracts/README.md` and set `readme` to it.

Reference the action by its major tag, `@v1`, so it upgrades with every 1.x release. It
renders with its own copy of the code, so a newer version can lay the README block out
differently. The block's `<!-- pytest-quint-connect:evidence FINGERPRINT renderer VERSION -->`
line records what it shows and which version wrote it: when the text differs and the
versions differ, the check compares fingerprints, so a new layout of the same evidence is
`current` (with a note to refresh) and only changed evidence is `stale`. A block written
before that line existed is `unverifiable` until refreshed once. Where tooling rejects tags
(zizmor's `unpinned-uses`, an all-SHA policy CI enforces), write `report@<sha>  # vX.Y.Z`
for the release your tests install or a newer one.
The block's links to these docs point at the tag of the version that rendered it
(`blob/vX.Y.Z/docs/...`).

| Input | Default | |
| --- | --- | --- |
| `receipts` | `**/.artifacts/quint-connect/results.json` | files or globs, one per line |
| `readme` | `README.md` | document holding the block |
| `readme-mode` | `check` | `check`, `write` (rewrite in the workspace; commit it yourself) or `off` |
| `post-comment` | `true` | comment on same-repository pull requests |
| `sticky-key` | `quint-connect` | one comment per key; use distinct keys for separate reporting jobs |
| `title` | | names the job in its comment |
| `share-totals` | `true` | on the default branch, add merged pull requests' tallies to [the global counter](#the-global-counter); `false` opts out |

Outputs: `status` (the worst contract status, or `none`), `markdown-path`, and `readme`
(`current`, `stale`, `unverifiable`, `written`, `absent` or `off`).

The comment belongs to the `github-actions[bot]` comment that ends with this key's
marker. A report for an older run or attempt, or for a commit the pull request has moved
past, never replaces it. A fork pull request's token cannot comment, so it keeps the job
summary and the artifact.

Under the headline and any alert, a full-width header gives the run's key numbers once,
each over its name and what it counts: contracts, cases passed, mutants caught, the real bugs
the manifests record (left out when they record none), and the failures this pull request fixed. With the action's assets the numbers are
large colored digits (red only for a failure, amber for what did not run, green for what
passed or was caught); from the command line they are bold text. The rest of the comment
names items (failures, fixed histories, bugs, mutants) without restating the counts.

A run that needs a person opens with one GitHub alert. A failed run gets a caution naming
the failure to start with (the earliest of the symptom most cases share) and the
command that reruns it; an incomplete one gets a warning saying why it is not evidence.
Under "What failed", each [group of failures](#how-failures-are-grouped) shows its earliest
one in full, with every differing field beside the model's expectation (the alert already
gave its command), and folds the names of the cases that share the symptom. Bugs the contracts found earlier are
credited as a tip, one line each, as history rather than current failures: right under the
headline on a green run, after the failures on a red one. When a bug's `fixed_in` names
the pull request the comment is for (`--pull`, which the action passes), the tip says this
pull request fixes it, and that it is counted apart from the failures the
pull request's own pushes caught, while a found bug is pinned by its mutant. The tip and the
folded sections name items; only the header counts them. A collapsed glossary at the
bottom explains the words and statuses.

The header's last number counts the pull request's **failures** across its pushes, as
`fixed/caught`, and the comment names the histories it fixed. A failure is a history
where the code reached a different state than the model or something raised, or a mutant that
no history caught. Failing to set up or clean up a history's isolation is not one. A failure is *caught* on the
first push that reports it and *fixed* once a later push runs that case and it passes; a
case that later fails again is open again. An open case the latest push did not run is
reported as not run, neither fixed nor still failing. A test whose file is renamed or
moved keeps its failures when its contract and function name stay the same. The tally lives in the comment as hidden JSON
(`<!-- pytest-quint-connect-ledger ... -->`). Before rendering, the action reads it back
from the bot-owned comment with this key, so every push extends it. From the command
line, pass the previous comment as `report --ledger FILE`; an empty or missing file
starts a new tally.

### The global counter

On a push to the default branch, the action sends each recently merged pull request's final tally to
pytest-quint-connect's public counter, a [Cloudflare Worker](../counter) at `https://pytest-quint-connect-counter.gigaverse-oss.workers.dev`, which
adds it to the [sign in the README](../README.md#impact). A contribution holds the repository's counter key, the pull
request number, the disagreements it caught, how many were fixed before merge, how many were still failing when it
merged, its pushes, and the plugin version: no code, names, paths or people.

- **Pseudonymous, not anonymous.** The counter key is the SHA-256 of the repository's numeric GitHub id
  (`GITHUB_REPOSITORY_ID`), never of its name. It ties the repository's pull requests together, but a name does not
  lead to it, and the counter refuses to look a repository up by name. The default-branch run prints the key.
- **Counted once.** The counter keys contributions on the repository's key and pull request number, so each run can
  resend the 30 most recently merged pull requests: a resend changes nothing, and a failed send is caught up by the
  next run. Sending never fails the job.
- **The repository's own sign.** While it shares its totals, the README block can open with the repository's sign:
  what its own contracts caught. `report --counter-sign` adds it when it writes the block, keyed from
  `GITHUB_REPOSITORY_ID` and named from `GITHUB_REPOSITORY` (the action passes the flag and has both). The check never
  requires the sign: a block filled locally without it stays current, and one that shows it keeps it. To add it
  locally, run the refresh command with both variables set and `--counter-sign`.
- **Opt out** with `share-totals: "false"`. Nothing is sent, and the action adds no sign.

The send needs the job to run on pushes to the default branch, and a token that can read pull requests.

## ini options

| Option | Meaning |
| --- | --- |
| `quint_required_contracts` | Contract names a complete run must include (one per line). |
| `quint_timeout` | Seconds allowed for each Quint command (default 300). |
| `quint_mutant_mode` | Default for `--quint-mutant-mode`: `full` or `fast`. |
| `quint_executable`, `quint_artifacts` | As the command-line options. |

## Beside a parallel test suite

Contract tests support `pytest-xdist` (`-n auto --dist worksteal`, [limits](limits.md)):
workers coordinate through a shared session stamp so Quint generates traces once per
contract and the controller merges worker outcomes into one `results.json`. Even so, in a
repository whose main suite runs with `-n`, keeping contracts in their own directory,
outside the main `testpaths`, and running them as their own CI job keeps failures isolated:

```bash
pytest -c contracts/quint.ini contracts -n auto --dist worksteal --quint-require-complete
```

A config passed with `-c` holds the contract's `pythonpath` and
`quint_required_contracts` without adding a `pytest.ini` that collection of the main
suite could pick up. Tools that fingerprint every conventional pytest config file,
such as pytest-selective's collection policy, then see no new policy input.

## Quint installation

Without a configured executable, the plugin copies its bundled `package.json` and
`package-lock.json` (Quint 0.35.0) into a per-user cache and runs
`npm ci --ignore-scripts --prefer-offline` once. The same cache root also stores
content-addressed ITF traces under `traces/` and compiled `codegen` IR under `ir/`, both
keyed by Quint version and the transitive `.qnt` import closure. In GitHub Actions,
`uses: gigaverse-app/pytest-quint-connect/cache@v1` sets `PYTEST_QUINT_CONNECT_CACHE` and
caches `quint-*` separately from `traces/` and `ir/`. The cache is `PYTEST_QUINT_CONNECT_CACHE`, else
`%LOCALAPPDATA%\pytest-quint-connect` on Windows or
`$XDG_CACHE_HOME/pytest-quint-connect` (`~/.cache/…`) elsewhere. The reported
`quint --version` must equal the contract's `quint_version`. On Windows, npm's
`quint.cmd` shim is run as `node cli.js`, because `cmd.exe` would reinterpret `|`
and `^` in arguments.

Quint's Rust backend (`"backend": "rust"` in the manifest) downloads its evaluator from Quint's
GitHub releases into `~/.quint` (`QUINT_HOME`) on first use. The plugin lets one process do that
before it starts several. The download uses GitHub's anonymous API, whose rate limit shared CI
runners (macOS ones above all) can exceed: the run then fails with `Failed to fetch from GitHub: rate
limit exceeded`. In CI, cache that directory with `actions/cache`.

### Declared invariants

Quint 0.34 added `invariant NAME = …` definitions, which `quint run` checks by itself, but only when
no `--invariant` is given. The plugin passes the manifest's `invariant`, so for a model that declares
others it samples the same histories a second time without that flag (same seed, `max_samples` and
`max_steps`; log `declared-invariants.log`). Quint then checks every `invariant` that the main module
declares or imports unqualified, and a violated one fails generation, by name. Like the manifest's
invariant, they are checked while sampling: a contract with `n_traces: 0` checks none, and
`quint test` does not check them along a witness. `observation` definitions are allowed and are not
reported.

### Moving to Quint 0.35

This release bundles Quint 0.35.0 in place of 0.33.1. Quint 0.34 fixed the Rust backend treating
equal sets as different (`Set(1.to(3), Set(1, 2, 3)).size()` was 2), which could make a model's own
verdict wrong.

- **The manifest has no `quint_version`** (the default): nothing to change. The next run installs
  0.35.0 and regenerates the traces once.
- **The manifest pins `"quint_version": "0.33.1"`**: the run stops with

    ```text
    the contract needs Quint 0.33.1, but this plugin bundles 0.35.0; remove quint_version from the manifest to use the bundled version, or install Quint 0.33.1 yourself and pass --quint PATH
    ```

    Remove the field, or set it to `0.35.0`.
- **`--quint`, `quint_executable` or `QUINT` points at 0.33.1**: the run stops with `Quint version
  mismatch: the contract requires 0.35.0, … is 0.33.1`. Upgrade that Quint, or unset it to use the
  bundled one.
- **The Rust backend with `setOfMaps(…).oneOf()`**: the same seed can sample different histories. If a
  mutant is no longer caught, raise the bounds or write a witness for it.

Generated drivers stay current: the fingerprint does not depend on the Quint version.

## Cases

| Case id | Passes when |
| --- | --- |
| `witness-NAME` | Every state of that witness's trace matches. |
| `sample-N` | Every state of sampled trace `N` matches. |
| `mutant-NAME` | Some generated trace, replayed through the mutant, mismatches. A mutant named by a `bugs_found` entry replays every trace and records each that diverged. |
| `coverage` | Every declared action occurs in some generated trace. |
| `questions` | When declared, each question can be answered and the model returns the accepted value with the expected type. |
| `replay-FILE` | (replay mode only) Every state of the saved trace matches. |

## How failures are grouped

One bug usually fails many histories. The session summary and the PR comment group a contract
test's failures by **symptom**:

- a mismatch by its action and the fields that differ, ignoring positions in a list
  (`entries[0].key` and `entries[3].key` are both `entries[].key`; so are integer map keys);
- an exception from the driver by its type, its action, and whether it came from applying
  the step or from observing the state;
- an exception from the [isolation](drivers.md#isolating-each-history) by its type, and whether
  it was starting or ending;
- each mutant that survived, or that raised, on its own; and cases with no recorded cause
  (a fixture or a factory that failed) together.

Each group names how many cases it holds, its earliest failure (fewest steps, then a named
witness before a sample) with the command that replays it, and the other cases. The largest
group comes first.

```text
test_lru_cache: 27 failed case(s) in 5 group(s); a group shares one symptom, which more than one bug can cause
  12 x mismatch: lastRead, after fetch
      earliest: sample-13, at state 1
      reproduce: pytest test_lru_contract.py::test_lru_cache --quint-replay …/sample-13.itf.json
      same symptom: sample-0, sample-2, sample-3, sample-4, sample-15, sample-17, sample-20, sample-23 and 3 more
  8 x exception: TypeError while applying store
      earliest: sample-14, at state 3
      …
  not checked: 103 of 231 model states in these histories; replay stops where a history first fails, …
```

Grouping is presentation only. One group may hold more than one bug, one bug may show as
several groups, and every case still fails on its own in the receipt. Replay stops where a
history first fails, so **not checked** counts the model states after that point that were
never compared: another bug there would not show until the first is fixed. Rerun the whole
contract after a fix.

## Artifacts

`results.json` is rewritten with `status: running` when a session that will run
contracts starts, and finalized at the end:

| `status` | Meaning |
| --- | --- |
| `passed` | Every collected contract test ran every case and passed, and every required contract was collected. |
| `partial` | Nothing failed, but cases were filtered out or a required contract is missing. |
| `failed` | A case failed or errored, or generation failed. |
| `running` | The session did not finish. |

For a contract with [questions](manifest.md#questions), the contract entry includes
a `questions` object keyed by stable question ID. Each row carries the wording,
kind, inferred or explicit unit, accepted answer and any optional labels.
The question batch adds `actual` or `error` to each row, even if a witness fails. Look at the test's `outcomes.questions` to see whether
the comparison ran in a filtered session.

Each contract entry records the manifest, bounds, Quint version, `mutants` (names) and
`mutant_specs` (each mutant as the manifest's object form, with its `description` when
given), `bugs_found` (as the manifest declares them), the exact Quint commands, trace paths, SHA-256 of the manifest, model, historical model and sources,
and per test: outcomes, completeness, steps replayed, imported modules (with
`attest`), each mutant's detecting trace with its differences, and
[`findings`](#findings): why each failed case failed. A detected mutant's entry in
`mutations` says where it was first caught: `detected_by` (the case id of the trace),
`state`, `action`, `arguments` and the differences, then `samples_diverged` of `samples`: how many
sampled histories diverge through it, and `caught_by_sample`, whether any did. Witnesses replay
first, in the manifest's order, until one catches the mutant; every sample then replays, so the count is exact.
`detected_by` is therefore the first witness that catches it, which need not be the one written for it, or
a sample when no witness does; replay one witness through the mutant (`--quint-replay` with
`--quint-mutant`) to see whether that witness catches it. The session
summary lists each mutant's count (`sampled histories that catch each mutant: stale-read 3/12`), and
it and the PR comment name every mutant that only witnesses catch. The session summary also names every
mutant no witness catches (`mutant 'stale-read' caught by no witness`). `arguments` are the action's own
parameters when a generated driver declares them; with a hand-written driver in the event
convention they are the whole event record, and `event_fields: true` says so (reports show
`fetch(event: key='a', value=0)`). The entry of a mutant named by a found bug adds
`histories` (how many were replayed) and `diverged` (the case ids that mismatched, in
generation order). `root` is the session's rootdir, and
the mismatch paths are relative to it. `config_file` is the configuration file given
with `-c`, relative to `root` (`null` when pytest found its configuration itself); the
PR comment's reproduce command repeats it. A `--quint-replay` session rewrites
`results.json` with mode `replay-only`; rerun the full contract to restore complete
evidence. Its summary says what the one replay showed (`replay of sample-3.itf.json through
mutant 'stale-read': diverged from the model at state 4, after action fetch(key='a')`), never a
session-wide mutant tally. Beside it, each
contract's directory holds the ITF traces, Quint logs and a `mismatch-TEST-CASE.json`
for every failed history. Upload the whole directory from CI, including on failure.

### Findings

`tests[].findings` maps the id of a failed case to why it failed. A case that failed outside
`step()`, `observe()` and the isolation, such as in a fixture or the driver factory, has no entry.

| Field | Kinds | Meaning |
| --- | --- | --- |
| `kind` | all | `mismatch`, `exception` or `survived`. Only `mismatch` and `survived` say something about the model and the code. |
| `states` | mismatch, exception | States in the history. |
| `unchecked_states` | mismatch, exception | States never compared: those after a mismatch; for an exception, its own state too. |
| `state`, `action`, `arguments`, `event_fields` | mismatch | Where the code left the model. |
| `differences`, `difference_count` | mismatch | The first three differences as text, and how many there are. |
| `fields` | mismatch | Every differing field once, sorted, list positions written `[]` (at most 100). |
| `mismatch` | mismatch | The mismatch file, relative to `root`. |
| `exception` | exception | `type` (with its module unless built in), `message` (one line, at most 300 characters), `during` (`step`, `observe`, `isolation-start` or `isolation-end`) and, for `step` and `observe` only, `state`, `action`, `arguments`, `event_fields`. |
| `mutant`, `history` | exception, in a mutant case only | The mutant, and the case id of the history it raised in. |
| `survived` | survived | How many histories the mutant survived. |

Receipts written by 1.5 and earlier have no `kind`, `states`, `unchecked_states`, `fields` or
exception findings. Reports still read them: a `state` means a mismatch, and the differing
fields come from `differences`.

An exception's message is the program's own text. It appears in the receipt and the PR
comment as it does in the job log, so do not raise errors that carry secrets.

JUnit cases carry `quint_trace`, `quint_seed` and `quint_detected_by` properties.

### Runtime inputs

Every finished session that generated its histories records what it ran with, and
`--quint-skip-unchanged` compares all of it before it skips. The receipt's top-level
`runtime_inputs` maps an id to one record, and each contract's `runtime_inputs` lists the ids
that stand behind its outcomes:

```json
{
  "contracts": [{"name": "cache", "runtime_inputs": ["5d0c2a4be1f7a903"]}],
  "runtime_inputs": {
    "5d0c2a4be1f7a903": {
      "schema": 1,
      "python": "CPython 3.13.2",
      "platform": "linux-x86_64",
      "distributions": "<sha256>",
      "options": {"backend": "<digest>"},
      "files": {"src/shop/pricing.py": "<sha256>", "contracts/quint.ini": "<sha256>"},
      "folders": {"src/shop": "<sha256>"}
    }
  }
}
```

| Field | Meaning |
| --- | --- |
| id | The first 16 hex digits of the SHA-256 of the record's JSON with sorted keys. |
| `python`, `platform` | The interpreter's version and `sysconfig.get_platform()`. |
| `distributions` | A digest of every installed distribution's name and version. One installed from a directory, archive or repository (`pip install .`, tox) counts by the hashes of its files. An editable one is left to `files`. |
| `options` | A digest of the value of each command-line option your conftest files declare, and of `-o`. |
| `files` | Every file loaded as a module, conftest or plugin that is neither installed nor inside the artifact directory, plus the pytest configuration file and the contract's test modules. Paths are relative to the Git checkout (to `rootdir` without one), and absolute outside it. Line endings do not affect the hash of a text file. |
| `folders` | For each directory in `files`, a digest of the names importable from it, so that an added module counts. |

Python loads modules once per process, so contracts that run in the same session share one record,
and so does any other test that runs beside them. Run contracts on their own to skip more often.

A `null` hash means that no single content was tested: the file changed while the run used
it, could not be read, or differed between xdist workers. It never matches. To combine receipts,
unite the top-level maps and each contract's list of ids. A contract is skipped only when every
record it lists still matches.
