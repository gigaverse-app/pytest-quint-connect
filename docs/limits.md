# What a passing run shows

A passing contract run shows that, for every generated history, the implementation
reached the model's expected observation after every step, and that each declared
mutant produced at least one observed difference. That is executable drift detection
for the histories that were generated. It is not a proof.

- **Bounded exploration.** Quint samples `n_traces` histories of at most `max_steps`
  steps from a fixed seed, plus the named witnesses. Behavior outside those histories
  is unchecked. Raise bounds or add witnesses for paths that matter.
- **Trusted adapters.** The driver's step mapping and observation projection are
  trusted. A projection that omits a field cannot detect a bug in it. Mutants are the
  check on this: keep at least one for each property you rely on.
- **Declared bugs.** For a found bug with a `mutant`, the receipt proves how many of
  the generated histories diverge through that mutant under the manifest's seed and
  bounds. That the mutant is the bug fixed in `fixed_in`, and the rest of the entry,
  are the manifest author's account, not something the run checks.
- **First failure only.** Replay stops where a history first differs or raises. The states
  after it are not compared, and the reports say how many. Failures grouped under one
  symptom may still have more than one cause.
- **History isolation.** Each history gets a new driver, but the histories of one mutant
  case share pytest's fixtures. State that outlives a driver, such as database rows, leaks
  between them unless you declare an [isolation](drivers.md#isolating-each-history), and
  then only what that isolation undoes is fresh: a database rollback leaves caches,
  sequences and other connections alone.
- **Model questions.** Each question runs from an independent starting point
  with the configured seed. A nondeterministic choice gives one answer, not a
  guarantee about every possible path. The model author chooses the setup,
  expression and accepted value. Only replay checks the implementation.
- **Views show what happened.** The diagrams and tables of a manifest's `views` come from
  the generated histories. A step or an arrow that is missing was not generated; it is not
  shown to be impossible. The order in which elements are served is not shown.
- **Serial histories.** Each history replays one step at a time in one thread.
  Concurrency, interleavings, timing, crashes between steps and asynchronous
  interruption are not modeled unless your driver and model represent them explicitly.
- **Observations only.** Only the projected state is compared. Logs, side effects
  outside the projection, and performance are not.
- **Quint version.** The plugin requires an exact Quint version (0.35.0 by default) and
  ships the npm lock for it. Other versions are not supported until they are tested
  ([moving to 0.35](reference.md#moving-to-quint-035)). The plugin's own CI runs mostly the
  TypeScript backend. The Rust one is covered by one small contract, on Linux only.
- **Invariants.** The manifest's invariant and the model's `invariant` definitions are checked
  in sampled histories, not along witnesses.
- **xdist.** Contract tests support `pytest-xdist` (`-n auto`): workers share the
  lock-protected trace cache, persist per-worker state under `_workers/`, and the
  controller merges outcomes and checks `--quint-require-complete` globally. Drivers
  that spawn nested pytest sessions should strip `PYTEST_XDIST_WORKER` from child envs.
- **Split runs.** A merged receipt trusts that the receipts it is given come from the jobs of one
  run. It checks that they describe the same commit, inputs and histories, not who produced them.
- **Skipping unchanged contracts.** `--quint-skip-unchanged` compares the Python code the earlier
  run loaded into its own processes, not everything that can change its behavior. It cannot see
  data files, templates and schemas read at run time, code that runs in a child process, a
  database's contents, environment variables, or a package index that serves different content for
  the same version. List the files among these in the manifest's `sources`; run without the option,
  or with `--quint-fresh`, when something else matters. Three rarer changes also go unnoticed: a
  file edited during the run with its modification time preserved; a module imported only during
  replay that a changed `PYTHONPATH` now finds elsewhere; and code that repeated `pytest.main()`
  calls in one process keep loaded from an earlier call.
- **ITF ambiguity.** ITF encodes a variant as `{"tag": …, "value": …}`, the same shape
  as a record with exactly those two fields. Such objects always decode as variants.
  `#unserializable` values can never match an observation.

- **Generated drivers.** The fingerprint that marks a generated base stale covers the
  main model file, its local transitive `.qnt` imports, and the manifest's step mapping.
  Generated record types are `TypedDict`s, which are unhashable, so a `Set` of records
  cannot be returned as a Python set.
- **Modular models.** `codegen` follows every import form, but refuses state variables that live
  inside a parameterized instance (`import M(N = 3) as I`). It binds a parameter only to an event
  field that holds the parameter itself. In a one-module model, a parameter it cannot find in the
  event record is still read from the field with the same name, which is wrong if the model puts
  another value there. See [drivers](drivers.md#models-split-into-modules).

pytest-quint-connect does not use or require any proof tool. It complements, and does
not replace, ordinary unit and integration tests.
