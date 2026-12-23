# Contract manifest

A contract is a JSON file, conventionally `quint-connect.json` beside the model. A
test module declares it with `quint_contract(path, driver="fixture_name")`; the path
is relative to that module. Unknown fields are rejected, so a typo fails collection
instead of silently weakening a check.

```json
{
  "version": 1,
  "name": "lru-cache",
  "module": "lru_cache",
  "model": "lru.qnt",
  "invariant": "withinCapacity",
  "actions": {"init": "new cache", "store": "cache.put", "fetch": "cache.get", "inspect": "read only"},
  "witnesses": ["evictsLeastRecentlyUsedTest"],
  "mutants": [
    {"name": "stale-read", "description": "get() returns the value but does not refresh recency"}
  ],
  "bounds": {"seed": 7, "max_samples": 200, "max_steps": 8, "n_traces": 12},
  "sources": ["lru_cache.py"]
}
```

| Field | Required | Meaning |
| --- | --- | --- |
| `version` | yes | Always `1`. |
| `name` | no | Contract name used in `quint_required_contracts`, artifact paths and reports. Default: the manifest's directory name. |
| `module` | yes | Quint module passed as `--main`. |
| `model` | yes | `.qnt` file, relative to the manifest. |
| `invariant` | yes | Invariant checked while sampling (`quint run --invariant`): a `val` or an `invariant` definition. The other [`invariant` definitions](reference.md#declared-invariants) of the main module are checked too. |
| `invariant_meaning` | no | What the invariant promises, in one plain sentence for someone who does not read Quint: `"No book is lent to two readers at once."` Reports show it beside the invariant's name. It is your wording, and nothing checks it against the model. |
| `actions` | yes | Every action name a trace may contain, mapped to the implementation boundary it drives. An undeclared action in a trace fails; a declared action no history reaches fails the `coverage` case. |
| `bounds` | yes | `seed`, `max_samples`, `max_steps` and `n_traces` for `quint run`. `n_traces` sampled histories become `sample-0` … `sample-N-1`. The seed is also passed to `quint test`. |
| `witnesses` | no | Names of `run …Test` definitions. Each must produce exactly one trace and becomes a `witness-NAME` case. |
| `mutants` | no | Planted fake bugs: deliberate faults your driver factory builds from `context.mutant`. Each becomes a `mutant-NAME` case that must be caught. An entry is a name, or an object with a `description`; see [mutants](#mutants). |
| `bugs_found` | no | Real bugs this contract found and that were fixed, each optionally re-checked by a mutant; see [bugs found](#bugs-found). |
| `convention` | no | `event` (default) or `mbt`; see [drivers](drivers.md#step-conventions). |
| `event`, `action_field` | no | For the event convention: the state variable holding the step record (default `event`) and its action-name field (default `op`). |
| `observe` | no | State variable the driver's observation is compared with (default `observed`), or a list of variable names compared as one record. |
| `mbt` | no | Pass `--mbt` to `quint run` (default `true`). Set it to `false` when an event's label differs from its action's name; see [step conventions](drivers.md#step-conventions). |
| `init`, `step` | no | Initial and step action names for `quint run` (default `init`, `step`). |
| `backend` | no | Quint simulator backend (default `typescript`, which needs no download). |
| `quint_version` | no | Exact Quint version required (default `0.35.0`). |
| `historical`, `historical_sha256` | no | A frozen model kept as evidence (for example the model of a fixed bug) and its SHA-256. Any edit fails every case of the contract. |
| `root` | no | Directory, relative to the manifest, that `sources` and `attest.source` are relative to. Default: the manifest's directory. |
| `sources` | no | Implementation files whose hashes go into the receipt. A missing file fails collection. |
| `attest` | no | `{"package": "name", "source": "dir"}`: after every step, every imported module of `package` must come from `source`, so a stale installed copy cannot stand in for the checkout under test. `source` is the directory that *contains* the package directory, relative to `root`: `"src"` for `src/name/`, `"."` for `name/` at the root. Use it when a runner installs the package non-editably (tox does by default), and put `source` first on the contract config's `pythonpath` so the checkout is what gets imported. |
| `questions` | no | Ask about specific model decisions and keep the answers the author accepts. See [questions](#questions). |
| `views` | no | What reports show a reviewer of the model itself: a few facts by name, and which to follow from state to state; see [views](#views). |
| `description` | no | What this contract is about, in one short line: `"One seat, two buyers"`. The PR comment shows it under the contract's name, so a reader can pick the right one from the list. |
| `limits` | no | Documentation, copied into the receipt. |
| `codegen_header` | no | A file, relative to the manifest, whose lines `codegen` writes at the top of the generated driver base, before its tool directives: a license or copyright notice your repository requires on every file. Only comment (`#`) and blank lines are allowed. It is not part of the base's fingerprint, so adding or editing it never makes a replay stale; `codegen --check` compares it like the rest of the file. |

## Questions

Start with a decision a reviewer can judge. In the [library example](../tests/data/library/quint-connect.json),
a reader who returns a book late must pay a fine before collecting another copy.
Ask about the fine and the next pickup separately. Here is the first question.

```json
{
  "questions": {
    "lateFine": {
      "state": "Returned",
      "story": "aFineBlocksTheNextLoanTest",
      "question": "Does a late return fine the reader who borrowed the book?",
      "setup": "init.then(request(0)).then(collect(0)).then(giveBack(0, true))",
      "ask": "observed.fined.get(0)",
      "accepted": true
    }
  }
}
```

Keep the key (`lateFine`) stable across wording edits. Write one plain `question`,
a Quint `setup` expression that reaches the situation, and an `ask` expression that
reads the answer in that state. Both expressions use the manifest's main module.
Use deterministic actions or name a run in `setup` to check a story's ending.
If an action may be disabled, put it in `ask` to ask whether the model allows it.
A disabled action in `setup` means the model cannot reach the case.

`state` and `context` are optional descriptions. `story` optionally names a related
witness. To check that specific witness's outcome, also use its name for `setup`
and read the expected fact in `ask`. A story link alone adds no assertion.

Choose an optional `kind` for each question. The default, `rule`, states a
product decision. Use `simplification` for a limit the model deliberately
imposes and `gap` for behavior it leaves out. Use `author` for questions about
the generator or the model’s own validation checks. Those appear in the last fold.
**File order matters.** The report keeps the order within each kind and shows
the first 14 rules first when the decisions are opened. Put the most consequential decisions first.
Use `context` to explain the situation and leave the answer to the model.

The JSON type of `accepted` determines the answer type. Use `true` or `false`
for a yes/no question, an integer for a count, a string for text, and an array
for a set or list of those. Write a set's members in sorted order, such as
`["test_one", "test_two"]`. A variant without a payload is its name. Only
money needs `"unit": "cents"`. With that unit, `"accepted": 404` means $4.04.

For money, ask how much the model returns after a $4.47 charge and 43¢ in costs.
Read the amount from the model. Checking only whether it equals $4.04 would hide
the actual amount when the answer changes.

Pytest adds one `questions` case to each contract test that declares questions.
It fails on a different answer, a refused setup, a wrong unit or an evaluation
error. Run `pytest -k questions` to inspect just these checks. That is a partial
run. The receipt stores the question, kind, unit, accepted value, optional labels
and the actual value or error under `contracts[].questions`. A failing story
can stop generation. The receipt still includes completed answers and pytest
shows changes beside the error. A failed run cannot populate the trace cache.

When the new rule is intentional, run the following from the manifest directory.

```bash
pytest-quint-connect accept quint-connect.json
git diff -- quint-connect.json
pytest
```

The command asks Quint afresh and changes only the `accepted` values. It leaves
the file untouched if any answer is unavailable. Check each change against the
product rule. The model supplies the answers and the author accepts them. Both
can be wrong.

Generation asks the questions in one Node.js process using Quint 0.35.0's
TypeScript evaluator, even for contracts that generate Rust traces. A custom
CLI without the npm package beside it needs the plugin's locked npm install.
Answers are cached with the histories. Editing just the accepted value rechecks
the comparison against the cached answer. Contracts without questions keep their
existing cases and cache keys.

## Views

`views` asks reports to show a reviewer what the model claims, in words they already use:
a small diagram, a table of what each step did, and your witnesses as numbered steps. You
name the few facts that matter and say where the model keeps them. The plugin reads the
rest from the histories Quint generated.

```json
"views": {
  "facts": {
    "Hold": "observed.holds[].status",
    "Fined": "observed.fined[observed.holds[].reader]",
    "Desk": "observed.answer"
  },
  "lifecycles": {"Hold": ["Fined"]},
  "answer": "Desk"
}
```

| Field | Required | Meaning |
| --- | --- | --- |
| `facts` | yes | Each fact's name, as a reader would say it, and its path in the model's state. |
| `lifecycles` | no | A fact to follow from state to state, and the facts shown beside it. Not the fact itself, and not the `answer`. Without any, reports show only the scenarios. |
| `answer` | no | The fact that is only the reply to the latest call, such as `"accepted"`. It is shown as an answer, not as a change. |

A path starts at a state variable. `[]` reads every element of a list or map, `[0]` one
position, and `[other.path]` looks up what another path holds: `observed.fined[observed.holds[].reader]`
is whether each hold's reader owes a fine.

This is what the manifest above gives for a [library with one copy of a
book](https://github.com/gigaverse-app/pytest-quint-connect/tree/main/tests/data/library),
a model split over three files:

```mermaid
flowchart TB
  s0("<b>Ready for pickup</b>")
  s1("<b>Waiting</b><br>Fined: no")
  s2("<b>Borrowed</b><br>Fined: no")
  s3("<b>Returned</b>")
  s4("<b>Lapsed</b><br>Fined: no")
  b0(( )) -->|"Request"| s0
  b1(( )) -->|"Request"| s1
  s0 -->|"Collect, if not Fined"| s2
  s2 -->|"Give back"| s3
  s1 -->|"Give back (another#160;Hold)<br>or Lapse (another#160;Hold)"| s0
  s0 -->|"Lapse"| s4
```

| While Hold is | Step | What followed |
| :-- | :-- | :-- |
| **Ready for pickup** | **Collect** | if Fined → nothing changes, Desk: Pay the fine first<br>if not Fined → **Borrowed**, Desk: Handed over |
|  | **Lapse** | → **Lapsed**<br>*never tried while Fined* |

(The report has the other states too, then the scenarios.)

### Read it as what happened, not as the rules

Everything shown is something at least one generated history did. An arrow that is missing
was never taken; that is not proof that it cannot happen. "if Fined" is what told those
calls from the others, not a condition copied from the model. A reason is always a named fact
or a simple argument with one or two values, and a fact is preferred. A whole record or list, or
a long list of values, is never offered as a reason: almost every call has its own, so it would
fit by accident. When nothing simple tells the outcomes apart, each says "in 3 of 12 calls".

*never tried* marks what no history attempted, on the row of the step it is about.
"*never tried while Fined*" beside **Lapse** means that `lapse` was tried in this state, but never
on a hold whose reader owes a fine. A step with "*never tried here*" was not tried in this state
at all. The order of elements, such as which of two waiting readers is
served first, is not shown: write a witness for it, and its scenario tells the story.

Views never change a verdict. A path that no history has a value for is named in the report.
Adding or upgrading them does not make a committed README block fail `--check`, except when
the block was written by the same plugin version with other views.

### What makes a good view

- **Follow a fact with a few named states**, such as a status with two to seven values. Name
  it after the thing that moves: "Hold", not `status`.
- **Beside it, show only facts that decide or follow from a step**: a fine, a reply sent.
  Name a yes/no fact so that "if Fined" and "if not Fined" both read well.
- **One lifecycle per question.** Two small diagrams are better than one that combines
  them. Give a second thing its own lifecycle.

A poor choice follows something with no lifecycle:

```json
"views": {"facts": {"Holds": "observed.holds"}, "lifecycles": {"Holds": []}}
```

The whole list has a new value after almost every step. The report then says "it took 90
different values. A lifecycle needs a fact with a few named states" and draws nothing. A
counter or a balance is the same. For a ledger or a calculation, name the facts and leave
`lifecycles` out: the scenarios show before and after, which is what a reader needs.

A diagram is drawn only while it can be read in a pull-request comment: at most seven states and
twelve arrows, no more than two arrows for each state, short labels, and at most about 1,000
pixels wide. Past that, the report says why it is not drawn and keeps the table.

## Mutants

A mutant is a planted fake bug: a deliberately broken copy of the code, used only during
the test run. Each must make some history diverge, which proves the tests are meaningful.
Reports say "mutants" and explain the term on hover. A `mutants` entry is
a bare name or an object:

```json
"mutants": [
  "drops-newest",
  {"name": "stale-read", "description": "get() returns the value but does not refresh recency"}
]
```

| Field | Required | Meaning |
| --- | --- | --- |
| `name` | yes | What `HistoryContext.mutant` carries and the case id uses. |
| `description` | yes | What the fault does, in one line. The PR comment and README block show it beside where it was caught. |

Unknown fields are rejected. A bare name stays valid and has no description. A mutant
stops at the first history that catches it, unless a found bug names it.

## Bugs found

When adopting a contract surfaces a real bug (a witness or a historical model shows
the code doing the wrong thing, you write a regression test and fix the code), record
it. Reports lead with these:

```json
"bugs_found": [
  {
    "summary": "A rejected report shard leaked its earlier cases and new suites into the combined report",
    "fixed_in": "#210",
    "found_by": "the historical audit model pinned to 389c5bb",
    "regression_test": "package/tests/core/test_profile_coverage.py::test_rejected_shard_cannot_promote_or_mutate_any_prior_evidence",
    "mutant": "shard-leaks-before-rejection"
  }
]
```

| Field | Required | Meaning |
| --- | --- | --- |
| `summary` | yes | What was wrong, in one sentence. |
| `fixed_in` | yes | The fix: a commit, PR (`#210`) or URL. |
| `found_by` | no | How the contract found it: a witness, a sampled history, a historical model. |
| `regression_test` | no | The pytest node id of the test added with the fix. |
| `mutant` | no | A declared mutant that reintroduces the bug. Every history is replayed through it, and the receipt records which diverged. |

Unknown fields are rejected, `mutant` must name a declared mutant, and two bugs cannot
name the same one. The report then says, for example, "mutant
`shard-leaks-before-rejection` reintroduces it: 16 of 21 histories diverge". The count is what the run
proves; the rest of the entry is your account, shown as written. Record only bugs that
were really fixed. Without a `mutant` the report says no mutant re-checks it.

Model and historical paths are relative to the manifest. Edit the model, manifest
and driver together when behavior changes; review an intended weakening openly
rather than dropping a witness, mutant or observed field to make a run pass.
