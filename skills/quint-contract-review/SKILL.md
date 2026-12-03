---
name: quint-contract-review
description: Audit and review a pytest-quint-connect contract without requiring the human to read Quint syntax fluently. Runs an independent hostile red-team audit of the model, manifest, Python driver, witnesses and mutants to catch vacuous specs, lying adapters and surviving bugs, and prepares a 5-minute human review brief with diagrams and counterexample traces. Use when reviewing a Quint contract PR, red-teaming an agent-written model, or checking whether a contract actually has teeth.
license: Apache-2.0
---

# Review and red-team a pytest-quint-connect contract

An agent can write a wrong model, a vacuous invariant, or a driver that quietly papers over a bug.
Never let the authoring session rubber-stamp its own contract, and never tell a human who does not
read Quint fluently to "just review `model.qnt`."

This skill has two modes. Run **Mode A** first (ideally in a fresh session or with a different
model family than the author), then present **Mode B** to drive the human's review.

Reference: [manifest](https://pytest-quint-connect.readthedocs.io/en/latest/docs/manifest/),
[drivers](https://pytest-quint-connect.readthedocs.io/en/latest/docs/drivers/),
[limits](https://pytest-quint-connect.readthedocs.io/en/latest/docs/limits/),
[agent setup skill](https://pytest-quint-connect.readthedocs.io/en/latest/agent-setup.md),
and the [domain interview and walkthrough skill](https://pytest-quint-connect.readthedocs.io/en/latest/agent-interview.md).

## Mode A: Hostile red-team audit (agent as adversary)

Read four things side by side: the real production source named in `quint-connect.json` (`sources`),
`quint-connect.json`, the `.qnt` model, and the Python driver (`conftest.py` or adapter). Your job
is to **break the contract**, not confirm it looks tidy.

### 1. Audit scope, entry points and limits (`quint-connect.json`)

- **Missing entry points or fast paths:** Compare `actions` against every public mutator, recovery
  path, and optimized fast path in `sources`. Flag any state-mutating code path that is absent from
  `actions` (for example, a fused SQL fast path, a supersede/rearm method, or a reaper).
- **External boundary discipline:** Verify the model stops at external library/SDK boundaries rather
  than re-modeling third-party internals, and states its assumptions on those dependencies.
- **Honest `limits`:** Read every bullet in `limits` skeptically. Ask whether any stated exclusion
  (single row, fixed clock, serial execution, omitted actor) quietly hides the exact failure mode
  the contract claims to protect.
- **Real `attest`:** Confirm `attest` points to the real package and source directory so CI cannot
  silently run against an installed wheel or stale copy.

### 2. Audit the model for vacuity and shared misconceptions (`*.qnt`)

Check specifically for the bugs that make a `.qnt` file look green while proving nothing:

- **Properties true by construction:** Does an invariant hold only because the action preconditions
  forbid trying the bad call? Stale-token, duplicate-delivery, and rejected-input paths must be
  *attempted* in the model and explicitly refused, not guarded out of existence.
- **Forgotten intermediate windows:** Look at every transition between two states (for example,
  between `reclaim` and the next `claim`, or between validation failure and cleanup). Can an older
  actor still act during that window?
- **Overwritten snapshots or dropped history:** If the model tracks stale actors or tokens, check
  that issuing a new token does not overwrite the only variable remembering an older token before
  the stale actor gets a chance to use it.
- **Missing next-state assignments / dead branches:** Confirm every state variable updates cleanly
  on every branch and no witness is trivially short or unreachable.
- **Shared misconceptions:** Compare `model.qnt` against the domain intent, not just the current
  Python implementation. Flag any rule where the model appears to mirror an accidental quirk or
  existing bug in the code rather than what the API *should* do.

### 3. Audit driver honesty (`conftest.py`)

Most contract "cheating" happens in the Python glue, not in Quint. Inspect `conftest.py` line by
line for these red flags:

- **Real code on real infrastructure:** Does every step call the actual production API (not a
  trimmed fake, not bypassing fast paths or transactions)?
- **Independent, side-effect-free `observe()`:** Does `observe()` read real state back from the
  system under test (database rows, public read-only accessors, independent side-effect logs)?
  Flag any `observe()` that reads cached variables stored in the driver itself or calls a method
  that mutates state (such as refreshing LRU recency or advancing a cursor).
- **Zero "helpful" masking:** Flag any `try/except` that swallows an unexpected exception, any
  re-sorting or normalization that hides ordering bugs, or any conditional logic that computes an
  expected answer inside the driver. Expectations must come only from Quint traces.
- **Clean isolation and teardown:** Every history must start from fresh state, and mutant patches
  must be undone cleanly in `close()`.

### 4. Attack the contract with real Python bugs (mutant teeth check)

1. Check existing `mutants` in `quint-connect.json`:
   - Every mutant must mutate the **real Python implementation**, never the model.
   - Every mutant must fail via an **observed state mismatch**, never a setup error or unhandled
     exception during construction.
   - Check the per-mutant sample counts (`samples_diverged` of `samples` in `results.json` or the
     pytest summary line). Flag any mutant caught at `0/N` samples (caught only by a hand-written
     witness): either widen `n_traces` / `max_steps` or call out the gap explicitly.
2. **Try to sneak 1–3 realistic Python bugs past the contract.**
   Think like a careless refactorer or an aggressive optimizing agent touching `sources`:
   - Drop one fence, guard, lock check, or revision predicate.
   - Skip clearing stale ownership or partial progress on retry/reclaim/error.
   - Mutate retained state *before* raising on a late validation failure.
   - Reuse an identifier after deletion, or mistake an incomplete run for a retired entry.
   Temporarily test those bugs (or trace them against `observed` and `actions`). Any realistic bug
   that **survives** the current contract is a concrete audit finding: report the exact line, why
   the contract missed it, and recommend adding it as a permanent mutant + tightening `observed`,
   `model.qnt`, or `witnesses`.

---

## Mode B: 5-minute human review brief (zero Quint syntax required)

After Mode A, do **not** dump raw `.qnt` code on the human. Present a structured review brief that
drives the human to approve or challenge the real domain rules:

```markdown
### Contract review brief: `<name>` (`contracts/<name>/`)

**1. What this contract guards (plain English)**
- 2–3 sentences stating the real API, competing actors, and core rules.

**2. State & transition map**
(Include a compact Mermaid `stateDiagram-v2` or `flowchart LR` generated directly from the model's
actions and states.)

**3. Scope & honest limits**
- **Covered actions:** <list of real API calls mapped in `quint-connect.json`>
- **Not covered (`limits`):** <bullets calling out anything a human might assume IS covered>

**4. Proof the contract has teeth (mutant counterexample traces)**
For each mutant, print the 4–8 step trace from `--quint-replay <trace> --quint-mutant <mutant>`:
- **`<mutant-name>`** (*<bug simulated>* — caught by `<case>`, samples `<k>/<n>`):
  `1. <action> -> 2. <action> -> 3. <action> => Model expected <X>, mutated code returned <Y>`

**5. Driver honesty (`conftest.py`)**
- Real production API & infra? (Yes/No + note)
- Independent, side-effect-free `observe()`? (Yes/No + note)
- Any masking or expected-value logic? (None / exact lines)

**6. Red-team findings**
- Surviving bugs discovered (if any) + recommended new mutants / model tightening.
- Any vacuous preconditions, `0/N` sample-only mutants, or suspected shared misconceptions.

**7. Questions for you (domain owner)**
Ask 2–3 sharp, concrete questions:
1. Is `<specific grey-zone rule in the model>` actually the behavior you want?
2. Does any limit in section 3 exclude a failure mode you care about right now?
3. What is the nastiest bug you have seen (or fear) in this area that is not listed in section 4?
```

Every new failure mode the human names in section 7 becomes a new **witness** and a new **Python
mutant** before the PR is marked ready. If the human wants a deeper interactive walkthrough of how
the model works step by step, switch to the
[domain interview and walkthrough skill](https://pytest-quint-connect.readthedocs.io/en/latest/agent-interview.md).