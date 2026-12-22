---
name: pytest-quint-connect
description: Add model-based tests to a Python repository with pytest-quint-connect. Writes a small Quint model of one stateful API, a typed driver, mutants that prove the check can fail, and a CI job that replays Quint-generated histories against the real code. Use to adopt pytest-quint-connect, add a contract, wire it into CI, or debug a replay mismatch.
license: Apache-2.0
---

# Set up pytest-quint-connect

You are adding a **contract** to this repository:

- a **model**: a small Quint file stating what one stateful API should do;
- a **driver**: Python that applies each model step to the real code and reads its state back;
- **mutants**: deliberately broken variants of the code that the contract must catch.

Quint generates **histories** (sequences of steps) from the model, and pytest replays each one
against the real code. The human reviews the model; you write everything else.

Companion skills that connect into this workflow:
- **Before writing a model, or to walk a human through an existing one**:
  [domain interview and interactive model walkthrough](https://pytest-quint-connect.readthedocs.io/en/latest/agent-interview.md)
  (drives the human through scope, grey zones, witnesses and mutants, or explains a `.qnt` file
  in plain English).
- **After writing a contract, or when reviewing a contract PR**:
  [contract review and hostile red-team audit](https://pytest-quint-connect.readthedocs.io/en/latest/agent-review.md)
  (adversarially audits the model, driver and mutants, and prepares a 5-minute plain-English
  review brief requiring zero Quint fluency).
- **Writing, structuring, and formally verifying `.qnt` specifications** — upstream
  [quint-co/quint skills](https://github.com/quint-co/quint/tree/main/skills)
  (`gh skill install quint-co/quint --all --pin main`, or Claude Code
  `/plugin marketplace add quint-co/quint` then `/plugin install quint@quint`):
  - [`quint-lang`](https://github.com/quint-co/quint/tree/main/skills/quint-lang): language
    reference, operators, CLI, and
    [specification patterns](https://github.com/quint-co/quint/blob/main/skills/quint-lang/guidelines/patterns.md)
    (State Type, Pure Functions, Thin Actions, Map Pre-population).
  - [`quint-modeling`](https://github.com/quint-co/quint/tree/main/skills/quint-modeling):
    building a `.qnt` model from requirements, code, or TLA+, plus the
    [spec review checklist](https://github.com/quint-co/quint/blob/main/skills/quint-modeling/guidelines/review.md).
  - [`quint-verification`](https://github.com/quint-co/quint/tree/main/skills/quint-verification):
    planning and running stronger verification (Apalache model checking, induction, or Lean/Veil
    proofs) when a property needs more than bounded replay.

Do the steps in order. Run each step's check and fix what fails before moving on. Stop and ask
the human only for a secret, a sign-in, a repository setting you cannot change, or a decision
about what the code is *supposed* to do. If you cannot get past a failure, stop and report the
exact command and its full error output.

Reference, when a step needs more: [manifest](https://pytest-quint-connect.readthedocs.io/en/latest/docs/manifest/),
[drivers](https://pytest-quint-connect.readthedocs.io/en/latest/docs/drivers/),
[CI](https://pytest-quint-connect.readthedocs.io/en/latest/docs/ci/),
[placement](https://pytest-quint-connect.readthedocs.io/en/latest/docs/placement/),
[limits](https://pytest-quint-connect.readthedocs.io/en/latest/docs/limits/), and the complete
[LRU cache example](https://github.com/gigaverse-app/pytest-quint-connect/tree/main/examples/lru_cache)
to copy the shape from. These links show the development version. Once you know the version you
installed (step 1), read the example and docs at that release, on GitHub:
`https://github.com/gigaverse-app/pytest-quint-connect/tree/v<version>/examples/lru_cache` and
`https://github.com/gigaverse-app/pytest-quint-connect/blob/v<version>/docs/<page>.md` (`manifest`,
`drivers`, `ci`, `limits`). Read the Docs serves only `latest` and `stable`; a version in its links is a 404.

## 1. Preflight

- **Read the repository's rules first**: `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING*`, `tox.ini`,
  `noxfile.py`, `pyproject.toml`/`setup.cfg`, `.pre-commit-config.yaml` and `.github/workflows/`.
  They override the commands below. Run tests the way the repository does (`tox -e …`,
  `nox -s …`, `uv run`, `make`), and match its formatter, line length, type checker, Action
  pinning (tags or commit SHAs) and commit conventions.
- **Check the tools**: Python 3.11+ and Node.js 22+ with npm (`python --version`, `node --version`,
  `npm --version`). The plugin and the driver base it generates need Python 3.11+. If the repository
  also supports older Pythons, that is fine: the contracts run in their own environment and CI job on
  3.11+ (step 6), never in the older entries of its test matrix.
- **Install the newest release, in its own dependency set.** The plugin loads in every pytest session
  of the environment it is installed in, so keep it out of the environments the main suite runs in:
  add a separate, non-default dependency group or extra named `contracts` holding `pytest` and
  `pytest-quint-connect>=<version>,<2`, in the file the repository already uses for dependencies:

  - uv or PEP 735 dependency groups: `[dependency-groups] contracts = [...]` in `pyproject.toml`; leave
    it out of uv's `default-groups`; install with `uv sync --locked --group contracts` (a plain
    `uv sync` does not install it). `uv add --group contracts …` may reformat `pyproject.toml`
    differently from the file's style: match the existing style and keep the diff to your lines.
  - extras: `[project.optional-dependencies] contracts = [...]`; install with `pip install -e '.[contracts]'`.
  - requirements files: a new `requirements-contracts.txt`.
  - tox: a `contracts` environment that installs that group or extra (step 6), never added to the
    default environment list (`env_list`, or `envlist` in a `tox.ini` written for tox 3).

  Install it into the environment the contracts run in, so no cache serves an older version:
  `pip install -U pytest-quint-connect`, or `uv pip install --refresh --upgrade pytest-quint-connect`
  (with a lock: `uv lock --upgrade-package pytest-quint-connect`). Print what you got and compare it
  with the newest release:

  ```bash
  python -c "import importlib.metadata as m; print(m.version('pytest-quint-connect'))"
  gh api repos/gigaverse-app/pytest-quint-connect/releases/latest --jq .tag_name
  ```

  If they differ (ignore the tag's leading `v`), reinstall with that version (`pytest-quint-connect==<version>`). A version
  tagged on GitHub but missing from PyPI was never published (1.2.0 is one): use the newest version
  PyPI has. That version is the floor in `>=<version>,<2`.
- **Quint** comes with the plugin: on first use it installs its pinned Quint 0.35.0 with npm into a
  user cache and prints `installing the bundled Quint …`. `quint` does not need to be on `PATH`. To see
  which Quint runs, use `pytest-quint-connect typecheck` (step 2): it prints `using the bundled Quint
  0.35.0 from <path>` on stderr for the plugin's copy, nothing extra for one you set with `QUINT`, and
  then the version it typechecked with. A pytest session's summary names the bundled copy on its
  `quint:` line.
- **Ignore the artifacts**: add `.artifacts/` to `.gitignore`. Traces, logs and receipts are written
  to `contracts/.artifacts/quint-connect/`; they are uploaded from CI, never committed.
- **Pick one stateful behavior (one-sitting reviewability budget):** choose one focused state
  machine with a public API—operations that change state and a way to read state back (a cache,
  queue, registry, lease lifecycle, session). Keep each contract small enough that a human can
  genuinely review every witness and mutant in **one sitting** (roughly 3–6 actions and 3–5
  witnesses/mutants). Build models **modularly**: split extra behaviors into sibling contracts
  rather than growing one mega-model that humans rubber-stamp. Read its code, docs, tests, and
  `contracts/GLOSSARY.md` (if present).
- **Choose small bounds**: two or three keys, small integers, tiny capacities; `max_steps` 6-10,
  `n_traces` 8-16. Small values find most bugs and keep the run fast.

## 2. Model and manifest

Put everything in `contracts/<name>/`, outside the repository's main test paths (step 6). Do not
name the directory after the package under test or any module it imports (`contracts/bidict/` for
bidict): wherever `contracts/` is on an import path (a `pythonpath` entry, a type checker's search
path), that directory can shadow the real package or be mistaken for it. Name the behavior instead
(`mutable_bidict`, `lru_cache`). In a larger codebase, mirror the modelled module's import path
instead (`contracts/<package>/<module>/<behavior>/`), never with `contracts/` itself on an import
path; [where contracts live](https://pytest-quint-connect.readthedocs.io/en/latest/docs/placement/) has both layouts, the docstring back-link,
the shared `contracts/GLOSSARY.md` (mapping technical/code terms to plain-English reviewer language),
and the README every contract should have. Create or update `contracts/GLOSSARY.md` when adding a
contract so reviewers and future agent sessions share one human vocabulary. For modelling advice
beyond this skill, read
[quint-llm-kit's skills](https://github.com/quint-co/quint-llm-kit/tree/main/quint-llm-kit-plugin/skills).

Write `<name>.qnt`, modeling the API boundary, not the implementation:

**Stop at external library and SDK boundaries.** Model the behavior and decisions of
the application we maintain. Represent an external dependency through its public
operations, results, events and documented failure behavior; state the assumptions
on which the application contract depends. Do not model internal state machines,
callbacks, retries or protocol machinery of a dependency we do not maintain merely
because the application uses it. Application-owned wrappers and
their handling of dependency outcomes remain in scope. A result established under
these assumptions is a conditional application guarantee, not proof of the SDK.

The only exception is an explicit human request to investigate a suspected defect
in that library or SDK. In that case, keep the dependency-internals diagnostic model
separate from the application contract and name the suspected defect and expanded
boundary. Do not infer this exception from a failed replay or an unfamiliar callback.
For example, a query-freshness contract can model subscription confirmation,
rejection and interruption at the SDK boundary without modelling SDK-owned socket
callbacks or ACK handling.

- an `event` record (`op` plus the arguments) and an `observed` record holding only what the
  public API exposes. Use one event record type for every action; give unused fields a fixed value;
- state the rules need but the API cannot show (recency order, an internal counter) in a separate
  model-only `var`, left out of `observe`. Check it through its effects: which entry an insert
  evicts, what `popitem()` returns. See [state the code cannot show](https://pytest-quint-connect.readthedocs.io/en/latest/docs/drivers/#state-the-code-cannot-show);
- an immutable or persistent value (an operation returns a new value instead of changing one):
  model each value the rules talk about as its own observed field (the latest result, an earlier
  snapshot, the original), so "later writes never change an earlier value" is a checked rule. See
  [values that never change](https://pytest-quint-connect.readthedocs.io/en/latest/docs/drivers/#values-that-never-change);
- behavior that depends on hashing: model a hash-ordered container as a `Map` or `Set`, never a
  `List`, because its iteration order is not part of the contract. Model no buckets or hashes. To
  exercise collisions and resizing, pick keys whose hashes collide in the code (a small non-negative
  `int` hashes to itself; never `str`, whose hash changes on every run) and say so in the manifest's
  `limits`. See
  [behavior that depends on hashing](https://pytest-quint-connect.readthedocs.io/en/latest/docs/drivers/#behavior-that-depends-on-hashing);
- `init`, one action per API operation, and a read-only `inspect` action. Every action sets both
  `event'` and `observed'`;
- a `step` action that picks arguments with `nondet x = Set(…).oneOf()` and chooses an action with
  `any { … }`, and an invariant (a `val`, or an `invariant` definition) that must hold in every state;
- two to four **witnesses** for the scenarios the user cares about, each ending in an assertion:
  `run evictsOldestTest = init.then(put("a", 1)).then(…).then(all { assert(…), inspect })`.

### Write `.qnt` files for human readers

A human reviewer has to read and trust `model.qnt`. Apply the structural patterns from upstream
[`quint-lang` (`patterns.md`)](https://github.com/quint-co/quint/blob/main/skills/quint-lang/guidelines/patterns.md)
and [`quint-modeling`](https://github.com/quint-co/quint/tree/main/skills/quint-modeling) together
with these readability rules so the spec reads cleanly without walls of prime-assignment boilerplate:

- **Top header block:** state what code (`file` and symbols) is modelled, why it matters, what is
  covered, what is **not** covered (naming sibling modular contracts), when to update it, and point
  to `contracts/GLOSSARY.md` if present.
- **Numbered section banners with generous blank lines:** follow Quint's definition order with
  clear visual sections (`1. TYPES`, `2. CONSTANTS`, `3. PURE TRANSITION LOGIC`, `4. STATE`,
  `5. ACTIONS`, `6. EXPLORATION (STEP) & INVARIANT`, `7. WITNESSES`) and blank lines between every
  declaration and logical block.
- **State Type + Pure Functions + Thin Actions:** group model-only bookkeeping into a single record
  (`type ModelState = { ... }` + `var model: ModelState`) instead of 5–8 loose top-level `var`s.
  Put transition logic in small `pure def apply<Action>(obs: View, st: ModelState, ...): Transition`
  helpers using record spreads (`{ ...obs, ... }`, `{ ...st, ... }`) so only changed fields appear.
  Keep each `action` thin (roughly 4–8 lines assigning `event'`, `observed'`, and `model'`) with no
  repeated unchanged-variable boilerplate.
- **Plain-English `///` doc comments:** document every type, state variable, pure helper, action
  (naming the exact Python call it drives), invariant (`// @invariant`), and witness using the
  everyday reviewer terms from `contracts/GLOSSARY.md`.
- **Narrated multi-line witnesses:** give each witness a `///` story summary naming its paired
  mutant, put blank lines and `// Step N: ...` narration comments between `.then(...)` calls, and
  format multi-clause `assert(and { ... })` blocks across lines.
- **One-sitting modular scope:** size each contract so a human can genuinely review all of its
  actions, witnesses, and mutants in one sitting (~3–6 actions, 3–5 paired witnesses + mutants);
  split extra subsystem concerns into separate modular contracts.

Do not reuse a Quint built-in name for a definition, an action or a parameter: `typecheck`
fails with `QNT101 Built-in name '…' is redefined` and a hint to rename it. Models reach most
often for `next`, `get`, `put`, `set`, `assign`, `keys`, `size`, `length`, `head`, `item`,
`field`, `map`, `filter`, `range`, `then` and `fail`. Use `key`, `value`, `amount`, `entry` and
the like. Quint keywords (`all`, `any`, `type`, `val`, `var`, `run`, `action`, `import`) fail
earlier, with a parse error (QNT000 or QNT008).

Every built-in name Quint 0.35.0 reserves: `not`, `and`, `or`, `iff`, `implies`, `exists`,
`forall`, `in`, `union`, `contains`, `fold`, `intersect`, `exclude`, `subseteq`, `map`,
`applyTo`, `filter`, `powerset`, `flatten`, `allLists`, `allListsUpTo`, `getOnlyElement`,
`chooseSome`, `oneOf`, `isFinite`, `size`, `get`, `put`, `keys`, `mapBy`, `setToMap`,
`setOfMaps`, `set`, `setBy`, `fields`, `with`, `tuples`, `append`, `concat`, `head`, `tail`,
`length`, `nth`, `indices`, `replaceAt`, `slice`, `select`, `foldl`, `foldr`, `to`, `always`,
`eventually`, `next`, `then`, `expect`, `reps`, `fail`, `assert`, `orKeep`, `mustChange`,
`enabled`, `weakFair`, `strongFair`, `leadsTo`, `Bool`, `Int`, `Nat`, `Set`, `Map`, `List`,
`Tup`, `Rec`, `range`, `igt`, `ilt`, `igte`, `ilte`, `iadd`, `isub`, `iuminus`, `imul`, `idiv`,
`imod`, `ipow`, `actionAll`, `actionAny`, `field`, `fieldNames`, `item`, `assign`, `of`, `eq`,
`neq`, `ite`, `cross`, `difference`, `matchVariant`, `variant`.

Write `quint-connect.json` beside it: every action mapped to the API it drives, the witnesses,
the mutants (step 4), seeded bounds, and the implementation files in `sources`. Paths in
`sources` are relative to the manifest, or to `root` when set. If an installed copy of the
package could shadow the checkout, add `attest`. This happens whenever the runner installs the
package non-editably (tox does by default, and so does `pip install .`): the installed copy, not
your checkout, would be under test. `source` is the directory that *contains* the package
directory (for a `src/` layout, `"src"`), relative to `root`. `attest` only checks where modules
were imported from, so the contract's config must also put that directory first on the import
path (`pythonpath = ../src` in `contracts/quint.ini`, step 3).

**Fast start with a blueprint:** If the behavior matches a common pattern (`fenced-lease`,
`idempotent-outbox`, `bounded-cache`, `monotonic-merge`, or `quota-ledger`), scaffold it in
one command — pass `--package <pkg> --source <src_dir>` to wire `attest` and `pythonpath`:

```bash
pytest-quint-connect init <name> --template <blueprint> --package <pkg> --source <src_dir>
```

**Pre-flight audit:** Run `pytest-quint-connect doctor contracts/<name>/quint-connect.json --strict --typecheck`
to catch schema mistakes, Quint 0.35.0 built-in collisions (`QNT101`), missing actions/witnesses,
stale generated drivers, and missing `attest` before spending time in `quint run`.

**Check:** `pytest-quint-connect typecheck contracts/<name>/quint-connect.json` prints
`… typechecks with Quint 0.35.0`. On an error, it shows Quint's diagnostic with the line.

## 3. Driver base, driver and test

Generate the typed base with the default output name (no `-o`), so the CI check compares the
same file:

```bash
pytest-quint-connect codegen contracts/<name>/quint-connect.json
```

It writes `<module>_driver.py` beside the manifest. **Rerun this command after every edit to the
`.qnt` file**, a witness or a comment included, and after changing the manifest's `actions`: the
base records a fingerprint of the whole model file, and until you regenerate, every history fails
with `… is stale`. Commit it and never edit it; it is already
exempt from your linters and formatters (ruff stable and preview, every rule, and Black), so add no
per-file ignore for it. If the repository requires a license or copyright header on every file,
copy that header into a file (or reuse one the repository has), set the manifest's
`"codegen_header"` to its path relative to the manifest, and rerun `codegen`: it writes those
comment lines first. Put the same header on the Python files you write yourself.

A model may be split into modules: the manifest's `module` can import the one that declares the
state (`import lifecycle.* from "./lifecycle"`), and `observe` and `event` keep the variables' own
names, without a qualifier. Put each label in the event record, or in the call to the helper that
builds it, as a string literal, and pass each action parameter to an event field unchanged: when
`codegen` cannot match a parameter to a field, it stops and names the action. Do not declare state
in a module you import with parameters (`import M(N = 3) as I`); `codegen` refuses it.

In `contracts/<name>/conftest.py`, subclass the generated base. Each method calls the real API
with its arguments; `observe()` reads the real state back as plain data shaped like `observed`.
**Never compute an expected value in the driver**: expectations come only from the model.
**Observing must not change state**: read through accessors with no side effects, never through
calls the code counts as uses. Check the target's docs. In cachetools, for example, `cache.items()`
and `cache[key]` count as uses and refresh recency, so an `observe()` built on them hides exactly
the recency bugs under test. Read the state without touching it (`len()`, `key in cache`, a
side-effect-free view), or observe less and check the rest through effects.

When operations return new values instead of changing one (a persistent map, a frozen builder),
the driver keeps each value the model observes in its own attribute and rebinds it in the action
(`self.snapshot = self.evolver.persistent()`); `observe()` reads every kept value, old ones
included. When the contents cannot be listed (no iteration, no `items()`), probe a fixed set of keys
that covers every key the model uses plus a few it never does, so a stray entry shows
(`{k: m[k] for k in range(8) if k in m}`), and name that projection in the manifest's `limits`. The
fixture returns a factory, so every history starts from fresh state:

```python
@pytest.fixture
def cache_driver():
    return lambda context: CacheDriver(MUTANTS.get(context.mutant, RealCache))
```

Declare the test in `contracts/<name>/test_<name>_contract.py`:

```python
from pytest_quint_connect import quint_contract

test_cache = quint_contract("quint-connect.json", driver="cache_driver")
```

When the code under test writes to a database, add `isolation="FIXTURE"`: one mutant case replays many
histories inside one test, so `db` alone lets rows from one history reach the next and can make a mutant
look caught. For Django, the fixture is `def rollback(db): return rolled_back`, with `rolled_back` from
`pytest_quint_connect.django`; `docs/drivers.md` ("Isolating each history") covers code that needs real commits.

Add `contracts/quint.ini` (a config used only with `-c`, so the main suite never loads it):

```ini
[pytest]
pythonpath = <paths that make the code and the generated base importable, relative to contracts/>
quint_required_contracts = <name>
```

## 4. Mutants

For each rule that matters, add a mutant: a plausible bug built in the factory from
`context.mutant` (a subclass that skips one update, a patched function undone in `close()`).
Declare each in the manifest as `{"name": "…", "description": "…"}`, so reports say what it
simulates. **Each one must be detected.** A surviving mutant means the
observation or the histories cannot see that fault: widen `observed` or add a witness (then rerun
`codegen`, step 3). Never delete the mutant, drop a witness or remove an observed field to make a
run pass.

**Check that the history you wrote for a mutant is the one that catches it.** The run names one
history per mutant (`detected_by` in the receipt, "Caught by" in the report): the *first* that
diverged. Witnesses replay in manifest order and stop at the first catch; samples replay after them.
So an earlier witness can take the credit, and a `sample-N` there means no witness caught it at all.
To learn whether a given witness catches a mutant, replay just that pair after a full run (step 5)
has written the witness's trace, `witness-<WitnessName>-<position>.itf.json`:

```bash
pytest -c contracts/quint.ini contracts/<name>/test_<name>_contract.py --quint-mutant <mutant> \
  --quint-replay contracts/.artifacts/quint-connect/<contract>/witness-<WitnessName>-<position>.itf.json
```

Its summary says `diverged from the model at state N, after action …` and the case fails: the
witness catches it. `matched the model at all N states` and a pass mean it does not. A witness
that matches the mutant does not exercise the rule you wrote it for: change its steps or its
assertion until it diverges. A mutant only samples catch needs a witness for its rule, because
samples change with the seed, the bounds and every model edit. Rerun the full command afterwards:
a replay rewrites the receipt as `replay-only`.

If the contract surfaces a real bug and it gets fixed, add a `bugs_found` entry to the manifest
(`summary`, `fixed_in`, and `found_by`, `regression_test` and a `mutant` that reintroduces it when
you have them). Never record an invented or planted fault as found.

## 5. Run it

```bash
pytest -c contracts/quint.ini contracts --quint-require-complete
```

Use the repository's runner around it (step 6). Expect a summary line per contract test with
equal numbers on both sides of each slash, then its mutants' sample counts (node ids are relative
to `contracts/`, the rootdir that `-c` sets):

```text
<name>/test_<name>_contract.py::test_cache: 17/17 cases passed; 15 fresh histories; 1/1 mutants detected
<name>/test_<name>_contract.py::test_cache: sampled histories that catch each mutant: stale-read 3/12
```

Cases are witnesses + `n_traces` samples + mutants + one coverage case.

The second line says how many sampled histories each mutant makes diverge; with two mutants it
reads like `stale-read 5/16, dropped-write 0/16`. Every sample
replays through every mutant, so you never need to replay histories by hand to learn this; the
receipt (`contracts/.artifacts/quint-connect/results.json`) holds the same counts as
`samples_diverged` of `samples`. A mutant at `0/N` also gets its own line,
`mutant 'dropped-write' caught only by witnesses; …`: only your named witnesses catch that bug.
Raise `n_traces` or `max_steps` until samples catch it too, or keep the bounds and say so in your
report.

- **A mismatch** prints the state, the action with its own arguments, and the differing fields,
  then a `reproduce:` command. Run it from the same directory. Decide whether the code or the model
  is wrong. If it is the code, report it to the human rather than bending the model to fit.
- **A replay** (`--quint-replay`, optionally with `--quint-mutant`) prints what that one history
  showed, such as `replay of sample-3.itf.json through mutant 'stale-read': diverged from the model
  at state 4, after action fetch(key='a')`. It rewrites `results.json` with status `replay-only`.
  Rerun the full command before you report results or refresh the README block.
- **An attestation failure** names the module, where Python imported it from, and the source
  directory `attest` expects. Do what it says: put that directory first on `pythonpath` in
  `contracts/quint.ini`, or install the package editable.
- **A setup error** means Quint could not generate histories. It shows Quint's own message, such
  as `Assertion failed` with the file and line of a witness. Fix the model.
- **`<Contract>Driver is stale`** in every history means the `.qnt` file or the manifest's actions
  changed after `codegen` ran. Rerun the `codegen` command it prints (step 3) and commit the result.
- **`mutant '…' caught by no witness`** means only sampled histories caught it. Write or fix a
  witness for that rule (step 4).

## 6. Wire it into the repository

- **Check that the main suite does not collect `contracts/`.** Run the repository's normal test
  command. If it does not collect `contracts/` (its `testpaths` lists only its own test directories,
  or the command names them), there is nothing to do. If it does, the contract tests fail to import
  there: a bare `pytest` with no pytest configuration collects everything under the rootdir. Then
  give the main suite `testpaths` (its existing test directories) in the configuration file the
  repository already uses: `[tool.pytest.ini_options]` in `pyproject.toml`, `[pytest]` in
  `pytest.ini` or `tox.ini`, or `[tool:pytest]` in `setup.cfg`. If none has a pytest section, add one
  to that file rather than a new `pytest.ini`, or add `--ignore=contracts` to its options. Run the
  command again and confirm.
- **Add a runner entry** if the repository uses one. For tox, copy
  [the contracts environment](https://pytest-quint-connect.readthedocs.io/en/latest/docs/ci/#run-through-tox-or-nox)
  that matches how its other environments install: `deps` for classic tox, or `dependency_groups`
  when they use `runner = uv-venv-lock-runner` (tox-uv). Either way it holds `pass_env` (tox hides
  the cache directory otherwise) and the JUnit path, and stays out of the default environment list.
  Spell keys the way the file already does: a `tox.ini` written for tox 3 says `envlist` and
  `passenv`, tox 4's documentation says `env_list` and `pass_env`; tox 4 reads both. nox passes the
  environment through unless a session restricts it.
- **Type checks.** If the repository type-checks its tests and `contracts/` falls in that scope,
  install `pytest` and `pytest-quint-connect` in the type-check environment too. The driver
  imports both, and the generated base is typed against them.
- **Add a CI job** from [Run contracts in CI](https://pytest-quint-connect.readthedocs.io/en/latest/docs/ci/),
  adapted to the existing workflows. Settle these the same way every time:
  - **A separate job**, not a matrix entry: it runs once per push on one Python 3.11+, even when
    the test matrix covers older ones.
  - **No `needs:`** on the existing jobs, so an unrelated failure never hides the contract's result.
    If the repository has one aggregate gate job, add this job to the gate's `needs` instead.
  - **Match the repository's runner and environment**: the same `runs-on`, triggers, concurrency,
    and the same major versions or SHA pins it already uses for `actions/checkout`, `setup-python`
    and `cache`, unless that major runs on Node.js 20: `actions/checkout@v4`, `setup-python@v5`,
    `setup-node@v4` and `cache@v4` and older. GitHub deprecates those and warns on every run, so the
    new job takes the page's major instead, pinned the way the repository pins; leave the other jobs
    alone and list their Node.js 20 Actions under "Pre-existing failures". For an Action the
    repository does not use yet (often `setup-node`), take the page's version. When you pin a SHA,
    add its `# vX.Y.Z` comment even if the repository's existing pins have none. Node.js:
    `node-version: '24'` (any 22+).
  - **Jobs that run inside a container or a Nix shell** (`container:`, `nix develop --command …`, a
    devcontainer): do what the other jobs do, and add Node.js 22+ to that environment instead of a
    `setup-node` step: `nodejs_24` in the flake's shell (a separate `contracts` dev shell if the
    default one should not grow), or Node.js in the image. Python comes from the same environment.
  - **Cache step**: use `uses: gigaverse-app/pytest-quint-connect/cache@v1` (sets
    `PYTEST_QUINT_CONNECT_CACHE` and caches the bundled Quint toolchain separately from generated
    traces and compiled IR; pass `toolchain-key` if the pin lives in a non-standard file).
  - Steps: checkout, Python, Node.js, `cache@v1`, install (the `contracts` group or extra from step 1),
    `codegen --check`, the contract run (add `-n auto --dist worksteal` when `pytest-xdist` is in the
    `contracts` group, and `--quint-mutant-mode=fast` if driver steps are slow on PRs), then the report
    step with `if: ${{ !cancelled() }}`. Write the JUnit file into the artifacts directory,
    `contracts/.artifacts/quint-connect/junit.xml`.
  - Give the job `permissions: {contents: read, pull-requests: write}`. A job-level block replaces
    the workflow-level one for that job, so add any other permission the workflow grants that the
    job needs.
- **Reference the report action by its major tag**: `uses: gigaverse-app/pytest-quint-connect/report@v1`,
  even in a repository that pins other actions by SHA, so it upgrades with every 1.x release. It
  judges a README block another 1.x release wrote by the evidence the block records, so a newer
  action never fails the check over layout alone. Pin a commit only when the repository's tooling
  rejects tags: a linter in CI (zizmor's `unpinned-uses`, say) or an all-SHA policy its CI enforces.
  Then use the release you installed, `gh api repos/gigaverse-app/pytest-quint-connect/commits/v<version> --jq .sha`,
  as `uses: gigaverse-app/pytest-quint-connect/report@<sha>  # v<version>`.
- **Action and dependency updaters** (Dependabot, Renovate, a custom `update_actions` workflow):
  with `@v1` there is nothing to keep in step but the package floor: an updater moves `@v1` only
  to a new major (then raise the package's `<2` with it), and the package's `>=<version>,<2` floor
  moves with the repository's usual dependency updates. With a SHA pin, let the updater move the
  action, at the installed package's release or newer. If an updater would rewrite `@v1` to a SHA
  (Renovate's `pinGitHubActionDigests`, a custom workflow), or you cannot tell what it will do, say
  so under "Needs a human".
- **Sharing totals is the human's decision.** The report action's `share-totals` input defaults to
  `true`: after merges to the default branch it sends each merged pull request's tallies (counts
  only, the repository identified by a SHA-256 of its numeric id) to pytest-quint-connect's public
  counter, and when it writes the README block it adds the repository's counter sign. Leave the
  default unless the repository's policy says otherwise, and put the choice under "Needs a human"
  in your report: keep it, or set `share-totals: 'false'`.
- **README block.** The report keeps a results table between
  `<!-- pytest-quint-connect:start -->` and `<!-- pytest-quint-connect:end -->` in a Markdown
  file. If the README is Markdown, add those two lines where the table belongs. Otherwise (a
  `README.rst`, for example), put them in `contracts/README.md`, set the report step's
  `readme: contracts/README.md`, and link that file from the README. Fill the block once and commit it.
  While `share-totals` is on, fill it with the repository's counter sign: the report step only checks
  the block and never writes it, so a sign you leave out now never appears. Name the repository the
  pull request targets (the upstream one, not a fork you work in):

  ```bash
  GITHUB_REPOSITORY=OWNER/REPO GITHUB_REPOSITORY_ID="$(gh api repos/OWNER/REPO --jq .id)" \
    pytest-quint-connect report '**/.artifacts/quint-connect/results.json' --readme <file> --counter-sign
  ```

  The block then opens with a `sign.svg` picture; confirm it is there. With `share-totals: 'false'`,
  drop both variables and `--counter-sign`. The report step checks the block's evidence; the sign
  never makes it stale.
- **Links in a PyPI long description.** If you edit a README that is also the package's PyPI page
  (`readme = "README.rst"` in `pyproject.toml`, or `long_description` in `setup.py`), write the link
  to `contracts/README.md` as an absolute GitHub URL at the repository's canonical URL, the one its
  `[project.urls]`, `setup.py` or README names, never a fork you happen to work in:
  `https://github.com/OWNER/REPO/blob/<default branch>/contracts/README.md`. Relative links break on PyPI.
- **Forks.** GitHub disables a fork's inherited workflows, even when its Actions settings say they
  are enabled. Check `gh api repos/OWNER/REPO/actions/workflows --jq '.workflows[]|{name,state}'`. If
  any state is `disabled_fork` or `disabled_manually`, no run will start: ask the human to enable them
  (`gh workflow enable "<name>" -R OWNER/REPO`, or the Actions tab), then close and reopen the pull
  request, or push a commit, to start the runs.
- **Making the check required** needs a repository admin: tell the human the job's check name.

## 7. Verify and report

Run, and keep the output: `codegen --check` (prints `… is up to date`), the contract run (the
summary line above), the repository's normal test command, and its lint and type checks.

If lint fails on files you did not touch (an unpinned linter that has moved on, say), leave those
files alone and list the failures in your report. `contracts/` itself must pass the repository's own
formatter and linter configuration: at its line length (88 columns is common), wrap long comments too.
The generated driver base is already exempt.

If you open a pull request, open it as a draft while CI has not run, and mark it ready for review
once its CI is green, including the contract job, and every mutant is detected. Before marking it
ready, run the [hostile contract audit](https://pytest-quint-connect.readthedocs.io/en/latest/agent-review.md)
(ideally in a fresh-context session) and include its plain-English review brief in the PR — a
Mermaid state diagram, a rules table, one concrete 4–8 step mutant counterexample trace, and
explicit out-of-scope gaps — so a human who does not read Quint syntax can review the specification
in 5 minutes. The human's review of the model happens on the ready pull request. Then report:

```text
Contract: <name> (contracts/<name>/)
Behavior: <the API and the rules, in two or three plain sentences>
Review this: contracts/<name>/<name>.qnt (<N> lines). It is the specification; the rest is plumbing.
Verified: <command> -> "<summary line>"; codegen --check -> up to date; <repository test command> -> passed
Mutants: <name>: <the bug it simulates> (detected by <case>; samples <k>/<n>)
Not covered: <behavior outside the model or the bounds>; see the limits page
Pre-existing failures: <lint or test failures on files you did not touch, or none>
Needs a human: review the model; make "<check name>" a required check; share-totals is on (sends merged
  pull requests' tallies to the public counter, and the README block shows the counter sign): keep it or
  set share-totals: 'false' and refresh the block without the sign; <workflows to enable, if any>;
  <an updater that would rewrite the report action's tag, if any>
```

An agent can write a wrong model, and a wrong model checks the wrong rules. The human's review
of the contract is the point of the exercise: say so in the report, and offer to walk through the
model interactively with the [domain interview & walkthrough skill](https://pytest-quint-connect.readthedocs.io/en/latest/agent-interview.md)
if the reviewer does not read Quint fluently.
