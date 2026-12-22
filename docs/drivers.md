# Drivers

A driver applies model steps to the real implementation and reads its state back.
It never computes the expected state: expectations come only from the trace.

```python
from pytest_quint_connect import Step


class Driver:
    def step(self, step: Step) -> None: ...  # required
    def observe(self) -> object: ...  # required: plain data, compared with the model
    def close(self) -> None: ...  # optional: called when the history ends, even on failure
```

The `driver=` fixture returns a **factory**: `(HistoryContext) -> Driver`. The plugin
calls it once per history, so each history starts with a fresh driver, and closes the
driver when that history ends. A mutant case calls it once per trace. The fixture
itself is an ordinary pytest fixture: it can depend on `tmp_path`, a database or
any other fixture, and its teardown runs after the case, pass or fail. State that
outlives the driver, such as rows in a database, needs
[isolation](#isolating-each-history).

`HistoryContext` carries `contract`, `trace` (the `.itf.json` path), `work_dir` (an
empty directory, deleted after the history) and `mutant` (`None`, or the mutant name
to build).

An exception from `step()` or `observe()` fails the case as itself. The plugin adds a
note naming the trace, the state and action being applied, the mutant, the seed and
the command that replays that trace, as it does for a mismatch.

Some exceptions refuse new attributes: a frozen dataclass is the common one. They fail the
case as themselves too. Where pytest itself could not carry such an exception, the case raises
`DriverRaised`, which names the exception's type and message and has the original as its cause.

## Isolating each history

A pytest fixture lasts one test case. A witness or a sample is one case with one history,
but a **mutant case replays many histories**, so a function-scoped fixture such as
pytest-django's `db` is shared by all of them. Rows the first history wrote are still
there in the second, and a mutant can look caught only because of what leaked, or crash.

Name an isolation fixture to give every history its own:

```python
import pytest
from pytest_quint_connect import quint_contract
from pytest_quint_connect.django import rolled_back


@pytest.fixture
def rollback(db):
    return rolled_back


test_orders = quint_contract("quint-connect.json", driver="orders_driver", isolation="rollback")
```

The fixture returns a callable that takes no arguments and gives a context manager. The
plugin calls it for every history: each witness, each sample, each history of each mutant,
and a `--quint-replay`. It enters the context before the driver factory runs and leaves it
after `driver.close()`, whether the history matched, mismatched or raised.

- If the isolation raises while starting or ending, the case fails. For a mutant that is
  never a detection, even when the same or an earlier history diverged. The report says that
  the isolation raised, and whether it was starting or ending. An isolation that calls `pytest.skip()` skips the case, which leaves the run `partial`, not passed.
- The history's own mismatch or exception is always the one reported. An isolation that
  also failed to end is added to it, and one that swallows exceptions changes nothing.

### A database rollback is often not enough

A rollback undoes rows. A test usually also has state in memory, and in a mutant case that
state passes from one history to the next just as rows would:

- **In-memory fakes** built by a function-scoped fixture: a fake mail server still holds what
  the previous history sent.
- **Process-wide singletons**: a service object the code creates once, a cache, a registry.

Build the fakes in the driver factory, which is called for every history. Reset the singletons
in the isolation, before the transaction starts:

```python
from contextlib import contextmanager


@pytest.fixture
def orders_driver():
    def factory(context):
        return OrdersDriver(outbox=FakeOutbox())  # a new fake for each history

    return factory


@pytest.fixture
def isolated(db):
    @contextmanager
    def isolation():
        get_order_service.cache_clear()  # drop the singleton the previous history used
        cache.clear()
        with rolled_back():
            yield

    return isolation
```

### Django

`rolled_back()` opens a transaction, or a savepoint inside pytest-django's `db`, and always
rolls it back. It covers the `default` database; return
`lambda: rolled_back("default", "replica")` to cover others. Django is imported only when a
history starts, and the plugin does not depend on it.

A rollback undoes rows. It does **not** undo or cover:

- **Caches, files, queues and module globals.** Clear them in your own context manager.
- **Sequences and auto-increment counters** (on PostgreSQL, for example). Observe what a row
  says, not its primary key.
- **`on_commit` callbacks.** They never run, because nothing commits, and are dropped with
  the history. A contract about what they do needs real commits.
- **Other connections.** Code under test that opens its own, in another thread or process,
  neither sees the uncommitted rows nor is rolled back.

When the code needs real commits, use `transactional_db` and flush after each history.
It is much slower: every history empties every table.

```python
from contextlib import contextmanager
from django.core.management import call_command


@pytest.fixture
def flushed(transactional_db):
    @contextmanager
    def isolation():
        try:
            yield
        finally:
            call_command("flush", interactive=False, verbosity=0)

    return isolation
```

A flush also deletes rows a data migration or another fixture inserted before the history;
create those in the driver. Without a `try`/`finally`, a failing history skips the cleanup.

## Generated typed drivers

```bash
pytest-quint-connect codegen quint-connect.json  # writes lru_cache_driver.py
```

`codegen` runs `quint compile --target json` on the model and writes a module with:

- a `TypedDict` for each record type and for each variant of each sum type (unit
  variants may omit `value`), and a union alias for each sum type;
- `<Contract>Driver`, an abstract subclass of `pytest_quint_connect.typed.ActionDriver`
  with one abstract method per manifest action, taking the Quint action's
  parameters with their types, plus `observe()` returning the observed state's type.
  Python names are snake_case: action `fetchEntry(lookupKey)` becomes
  `fetch_entry(self, lookup_key)`. The base maps them back to the Quint names, so
  traces bind unchanged; two names that would collide stop generation.

Subclass it and implement each method against the real code. The base's `step()`
calls the method for each model step, taking each argument from the event field the
Quint action assigns it to. In report-merge, `reject(kind, location)` writes
`mismatch: kind`, so `kind` is read from `mismatch`. An event label can also differ
from the Quint action's name, as when `inspection` emits `op: "inspect"`. Under the
mbt convention, arguments come from the nondeterministic picks of the same name.

Generation stops with an error when a parameter is not carried by any event field,
or one label is emitted by two actions with different arguments.

### Models split into modules

The manifest's `module` may import the state machine instead of declaring it. Here
`scenarios` holds only sampling and witnesses, and the types come from the domain modules:

```quint
module scenarios {
  import lifecycle.* from "./lifecycle"
  export lifecycle.*
  action step = { nondet id = Set(1, 2).oneOf() reserve(id, 1) }
}

module lifecycle {
  import projections as view from "./projections"
  type Event = { op: str, id: int, amount: int }
  var observed: view::Observation
  var event: Event

  pure def request(op: str, id: int): Event = { op: op, id: id, amount: 0 }
  action write(e: Event, seen: view::Observation): bool = all { event' = e, observed' = seen }
  action reserve(id: int, amount: int): bool =
    write({ ...request("reserve", id), amount: amount }, view::reserved(observed, id, amount))
}
```

- **Imports.** `import M.*`, `import M as N`, `import M.name` and `import M` all work, with or
  without `from`, re-exported and through several modules. In the manifest, `observe` and
  `event` take the variable's own name (`observed`, not `lifecycle::observed`), because that
  is what traces call it.
- **Types.** `codegen` uses the declaration Quint resolved each name to. When two modules'
  different types share a name and the driver needs both, each class gets its module in front:
  `OrdersLine` and `InventoryLine`. Otherwise the name stays as written.
- **Event labels.** The label and the arguments are followed through helper definitions, helper
  actions, `val`s, record spreads and both branches of an `if`. The label belongs to the action
  that supplies it: `reserve` above, not `write`, and not a `step` that calls `reserve`.

In a model of several modules, `codegen` stops when it cannot tell which event field carries a
parameter, for example when the field holds `id + 1`, and names the action, the parameter and
what to change. In a one-module model, such a parameter is read from the event field with its own name.

**Instances.** `import M(SIZE = 3) as I` works for types and definitions. State declared inside an
instance is refused, and the error quotes the import: each instance has its own copy, and the
name a trace gives it depends on how the instance is imported and exported (`main::I::observed`,
for example). Keep the state in a module imported without parameters, or write that driver by hand.

What this catches, and where:

| Drift | Caught by |
| --- | --- |
| An action added or renamed in the model | the regenerated base has a new abstract method; instantiating an incomplete driver raises `TypeError` |
| A parameter's or an observed field's type changes | mypy or pyright on the driver |
| The model or the manifest's actions/observe edited without regenerating | every history fails: the base records a fingerprint of both, and names the command to rerun. The fingerprint covers the whole `.qnt` file and every local file it imports, so editing a witness or a comment needs a rerun too |
| A committed generated module is out of date | `pytest-quint-connect codegen … --check` exits 1 with a diff |

The generated module is deterministic and fingerprinted. It starts with these lines:

```python
# ruff: noqa: PGH004, RUF102, RUF105
# ruff: noqa
# fmt: off
```

so ruff (at any line length and rule selection, stable or `preview = true`) and Black leave
it alone; you need no exclusion or per-file ignore for it. The first line exempts the blanket
`noqa` from the rules that flag it: PGH004, preview's RUF105, and RUF102 for a ruff too old
to know RUF105 (such a ruff prints a warning about the unknown code and still passes). If your
repository requires a license or copyright notice on every file, name a file holding it in the
manifest's [`codegen_header`](manifest.md); `codegen` writes it above these lines. Generate it under its default name, commit it,
and run `codegen --check MANIFEST` in CI. It contains no behavior. Which real API each action calls, and how
state is read back, stay in your subclass. That code is the trusted part of the
contract, and mutants are what check it.

## Step

| Attribute | Meaning |
| --- | --- |
| `action` | Model action name. Always one of the manifest's `actions`. |
| `args` | Arguments: the event record without its action field (event convention), or the nondeterministic picks that were made (mbt convention). |
| `picks` | Every `mbt::nondetPicks` entry when the trace has them, with `None` for unpicked names. |
| `index`, `state` | Position in the trace and the full decoded state. |

## Observations

Return plain Python data. The model fixes each value's type, and only the shapes
below match it:

| Quint | Python observation |
| --- | --- |
| `int` | `int` (never `bool`) |
| `bool`, `str` | `bool`, `str` |
| record | mapping with exactly the record's string keys |
| `a -> b` map | mapping; keys are matched by these same rules, so `1` and `"1"` differ |
| `Set[T]` | `set` or `frozenset` |
| `List[T]`, tuple | `list` or `tuple` |
| variant `Hit(3)`, unit `Miss` | `{"tag": "Hit", "value": 3}`, `{"tag": "Miss"}`, or a `Variant` |

Project only what the model specifies. The projection is trusted code: keep it
small and obviously correct, because a projection that hides a field also hides
the bugs in it.

**Observing must not change state.** `observe()` runs after every step, so a read that
the code counts as a use changes the state under test. In cachetools, `cache.items()`
and `cache[key]` count as uses and refresh recency, so an `observe()` built on them
would make every entry look recently used and hide the recency bugs the contract
exists to catch. Read state only through accessors with no side effects (`len()`,
`key in cache`, a view the library documents as passive). Check the target's
documentation for reads that count as uses.

### State the code cannot show

A model often needs state the public API does not expose, such as recency order or a
counter. Keep it in its own model-only variable, outside `observe`, and let the
observed variables show its effects: which entry a full cache evicts, which item
`popitem()` returns.

```quint
var order: List[str]                        // model-only: least recently used first
var observed: { keys: Set[str], popped: str }

action put(key: str): bool = {
  val kept = order.select(k => k != key)
  val room = if (kept.length() >= CAPACITY) kept.slice(1, kept.length()) else kept
  all {
    order' = room.append(key),
    observed' = { keys: room.append(key).toSet(), popped: "" },
    event' = { op: "put", key: key },
  }
}
```

The manifest's `observe` stays `observed`, so the driver never reads the order. A
recency bug still shows, as the wrong key missing from `keys` after an eviction, or the
wrong `popped`.

### Values that never change

An immutable or persistent structure does not change: each operation returns a new
value (`m2 = m.set(k, v)`, `snapshot = evolver.persistent()`). Its main rule is about
the values you no longer hold the newest of: an earlier version must not change when
a later one is built. So the model observes every value its rules talk about, each as
its own field, and the driver keeps each one in an attribute that the action rebinds:

```quint
var observed: { latest: int -> int, snapshot: int -> int, original: int -> int }
```

```python
def persist(self) -> None:
    self.snapshot = self.evolver.persistent()  # keep it; later steps must not change it


def observe(self) -> View:
    return {"latest": project(self.evolver), "snapshot": project(self.snapshot), "original": project(self.original)}
```

A step that writes then shows a broken structure as a changed `snapshot` or
`original`. A mutant that edits shared storage in place, rather than copying it,
checks that the observation sees this.

When the contents cannot be listed (an evolver or a builder without iteration or
`items()`), probe a fixed set of keys: every key the model uses, plus a few it never
does, so a stray entry shows. Such a projection is trusted code that hides whatever
lies outside the probe set; name the probe set in the manifest's
[`limits`](manifest.md):

```python
PROBED = range(8)  # the model uses 0, 1, 2 and 4


def project(m) -> dict[int, int]:
    return {key: m[key] for key in PROBED if key in m}
```

### Behavior that depends on hashing

Hash-based containers make some behavior depend on the hash function, not on the
contract: iteration order, and which keys collide in a bucket.

- **Iteration order** is not part of a hash-ordered container's contract. Model it as
  a `Map` or a `Set`, and observe a `dict` or a `set`, which compare by content. Model a
  `List` only when the API documents an order (insertion order for `dict`, recency for
  an LRU cache).
- **Collisions and resizing** are implementation detail, so the model has no buckets
  and computes no hashes. It states only what the API promises, and the keys it picks
  decide which code paths run. Choose keys whose hashes the code places predictably:
  a small non-negative `int` hashes to itself, so with two buckets the keys 0, 2 and 4 share one, and
  a fourth key can force a resize. A key class with a fixed `__hash__` and `__eq__` in
  the driver collides on purpose. Never rely on `str` or `bytes` hashes: Python
  randomizes them per process (`PYTHONHASHSEED`), so a history would take different
  paths on every run.
- **Say what the keys exercise** in the manifest's `limits` (for example, "keys 0, 1, 2
  and 4 in a two-bucket map"), and leave out of the contract any behavior that only
  other hash values would reach.

## Step conventions

**Event (default).** The model keeps a state variable, usually `event`, holding a
record whose `op` field names the action and whose other fields are its arguments,
and a variable, usually `observed`, holding what the driver must read back. Every
action sets both. Named witnesses need this convention: in Quint 0.35.0,
`quint test --out-itf` writes no `mbt::` metadata. End a witness assertion with a
read-only `inspect` action so the last step is not a silent repeat of a mutation.

**MBT metadata.** `quint run --mbt` adds `mbt::actionTaken` and `mbt::nondetPicks`
to each state. With `"convention": "mbt"` the action name and arguments come from
that metadata, and `observe` lists the state variables to compare. It suits contracts
that only sample, and its `step` must choose actions with `any { … }`: a step that
calls one action directly is recorded as `mbt::actionTaken = "step"`, which names no
action. When a sampled trace carries both an event and the metadata, the plugin
requires them to agree, which catches a model action that labels itself with the
wrong event. A step recorded under the `init` or `step` name is accepted, because it
carries no action of its own to compare.

**When a label differs from its action's name, set `"mbt": false`.** An action `inspection`
may label its event `inspect`, often through a helper such as `request("inspect", 0)`. The two
then never agree, and every sampled history that reaches the step fails with

```text
event says 'inspect' but Quint took action 'inspection'
```

Either rename one of them, or put `"mbt": false` in the manifest. Quint then records no metadata
for sampled traces, so there is nothing to compare: the event's label alone names the step. What
you give up is the check for an action that labels itself wrongly.

## Mutants

Mutation controls prove that the observation can see the faults that matter. Build
each one in the factory from `context.mutant`: a deliberately wrong implementation,
a compiled source mutation, or a post-call corruption of state. Keep them in the
consumer's code; the plugin only knows their names and, from the manifest, a one-line
`description`, and whether a [found bug](manifest.md#bugs-found) names it. A mutant counts as detected only
when some generated history produces an observed-state mismatch. If building or
running it raises any other exception, the mutant case fails.

To mutate the real code rather than substitute a fake, patch it in the factory and
undo the patch in `close()`. The patch then lasts exactly one history, also when that
history fails:

```python
from contextlib import ExitStack
from unittest import mock

MUTANTS = {"one-hop": ("mypkg.graph.reachable", lambda edges, starts: starts)}


class Driver(GeneratedBase):
    def __init__(self, context: HistoryContext) -> None:
        self._undo = ExitStack()
        if context.mutant:
            self._undo.enter_context(mock.patch(*MUTANTS[context.mutant]))

    def close(self) -> None:
        self._undo.close()
```

Patch the name where the code under test looks it up (`mypkg.selection.reachable`
if `selection` did `from .graph import reachable`), or the mutant changes nothing
and its case fails as undetected.
