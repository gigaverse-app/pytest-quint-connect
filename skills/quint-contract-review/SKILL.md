---
name: quint-contract-review
description: Audit and review a pytest-quint-connect contract without requiring the human to read Quint syntax fluently. Runs an independent hostile red-team audit of the model, manifest, Python driver, witnesses and mutants to catch vacuous specs, lying adapters and surviving bugs, and prepares a 5-minute human review brief with diagrams, plain-English storyboards, provenance and recommendations. Use when reviewing a Quint contract PR, red-teaming an agent-written model, or checking whether a contract actually has teeth.
license: Apache-2.0
---

# Review and red-team a pytest-quint-connect contract

A passing `pytest-quint-connect` run proves that **the Python implementation agrees with `model.qnt`
on the sampled histories, as observed through the driver**. It does **not** prove the model
captures the right rules, that the driver tells the truth, or that the mutants test real bugs.

Never rubber-stamp an agent-written contract, and never ask a human who does not read Quint
fluently (or did not hand-write the underlying code) to "just review `model.qnt`."

This skill has two modes. Run **Mode A** first (ideally in a fresh session or with a different
model family than the author), then present **Mode B** to drive the human's review.

Reference: [manifest](https://pytest-quint-connect.readthedocs.io/en/latest/docs/manifest/),
[drivers](https://pytest-quint-connect.readthedocs.io/en/latest/docs/drivers/),
[limits](https://pytest-quint-connect.readthedocs.io/en/latest/docs/limits/),
[agent setup skill](https://pytest-quint-connect.readthedocs.io/en/latest/agent-setup.md),
and the [domain interview and walkthrough skill](https://pytest-quint-connect.readthedocs.io/en/latest/agent-interview.md).

Companion upstream [quint-co/quint skills](https://github.com/quint-co/quint/tree/main/skills)
(`gh skill install quint-co/quint --all --pin main`): pair Mode A's `.qnt` audit with
[`quint-modeling`'s review checklist](https://github.com/quint-co/quint/blob/main/skills/quint-modeling/guidelines/review.md)
and [`quint-lang`'s specification patterns](https://github.com/quint-co/quint/blob/main/skills/quint-lang/guidelines/patterns.md),
and escalate to [`quint-verification`](https://github.com/quint-co/quint/tree/main/skills/quint-verification)
when a safety rule needs exhaustive model checking or a Lean proof beyond bounded trace replay.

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
- **One-sitting reviewability (modular sizing):** Check whether a human can genuinely review all of
  this contract's witnesses and mutants in one sitting (~5–15 minutes: roughly 3–6 actions and 3–5
  paired stories + mutants). If a single model tries to swallow an entire subsystem and invites
  rubber-stamping, flag it as an audit finding and propose an explicit split into modular sibling
  contracts.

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
- **Human readability & Quint structural hygiene:** Flag `.qnt` files that are unreadable walls of
  boilerplate—missing top header or numbered section dividers, cramped layout with few blank lines,
  many loose top-level `var`s copied verbatim as unchanged primes in every action instead of a
  grouped `ModelState` record + `pure def` transition helpers + thin actions (see
  [`quint-lang/guidelines/patterns.md`](https://github.com/quint-co/quint/blob/main/skills/quint-lang/guidelines/patterns.md)),
  terse signature-only comments instead of plain-English `///` docs aligned with
  `contracts/GLOSSARY.md`, or dense un-narrated witness chains.
- **Shared misconceptions:** Compare `model.qnt` against the domain intent and standard engineering
  practice, not just the current Python implementation. Flag any rule where the model appears to
  mirror an accidental quirk or existing bug in the code rather than what the API *should* do—and
  note exact `file:line` provenance for every grey-zone rule you surface.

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
- **Clean isolation and teardown:** Every history must start from fresh state (a database-backed driver needs
  `quint_contract(..., isolation=...)`, because one mutant case replays many histories), and mutant patches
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

Read `contracts/GLOSSARY.md` first (if present) and use the repository's established plain-English
reviewer terms consistently throughout the brief—flagging any new or undocumented technical terms to
add to `contracts/GLOSSARY.md`. Do **not** dump raw `.qnt` code, internal column names, or an 8-box
wall of compressed arrow shorthand on the human. Present a clear, visual review brief anchored to
concrete real-world examples, and **coach the human with explicit recommendations** on any grey-zone
rule (never assume they hand-wrote the code or are a distributed-systems SME).

Use inline HTML/SVG diagrams and comic-strip storyboards when your host supports them (previewing
first to avoid clipped labels); in PR bodies or plain Markdown, use compact Mermaid diagrams and
short plain-English step lists.

```markdown
### Contract review brief: `<name>` (`contracts/<name>/`)

**1. What this contract guards (plain English)**
- 2–3 sentences stating what real-world job/resource is protected, who the competing actors are,
  and the 2–3 unbreakable rules—using everyday nouns first, with code symbols in parentheses only
  where needed.

**2. State & actor map**
(Include a compact Mermaid `stateDiagram-v2` / `flowchart LR`—or an interactive SVG diagram when
rendering inline—showing the states and which actor triggers each arrow.)

**3. Scope & honest limits**
- **Covered actions:** <plain-English action -> real API call mapped in `quint-connect.json`>
- **Not covered (`limits`):** <bullets calling out anything a human might assume IS covered>

**4. Proof the contract has teeth (Disaster Stories & Fire-Alarm Tests)**
Translate each mutant into a short plain-English 3–5 step story anchored to one concrete example
(e.g., *"Send Receipt #42"*)—never compressed `A(t1) -> exp -> reap` shorthand. In interactive chat,
walk through at most 2 stories per turn; in a PR brief, keep each story to 3–4 crisp numbered lines
paired directly with the planted bug it catches:
- **Story: `<plain title>`** (Fire-alarm test `<mutant-name>`, caught by `<case>`, samples `<k>/<n>`):
  1. <Step 1 in plain English>
  2. <Step 2 in plain English>
  3. <Step 3: the trap>
  - **What MUST happen:** <expected product outcome>
  - **What the planted bug broke:** <what happened when `<guard>` was removed -> test turned red>

**5. Driver honesty (`conftest.py`)**
- Real production API & infra? (Yes/No + note)
- Independent, side-effect-free `observe()`? (Yes/No + note)
- Any masking or expected-value logic? (None / exact lines)

**6. Red-team findings**
- Surviving bugs discovered (if any) + recommended new mutants / model tightening.
- Any vacuous preconditions, `0/N` sample-only mutants, or suspected shared misconceptions.

**7. Decisions for you (with provenance & recommendations)**
Ask 1–2 sharp, coached questions—never quiz blindly:
1. **Grey zone (`<file:line>`):** Explain in 2 lines where Option A and Option B actually differ vs.
   what core safety rule stays intact under both, state **which option is standard practice and
   recommended (and why)**, and ask whether to accept the standard or override it for this product.
2. **Blind spot check:** Does any limit in section 3 exclude a 3 AM failure mode you care about
   right now?
```

Every new failure mode the human names in section 7 becomes a new **Disaster Story (`witness`)**
and a new **Fire-Alarm Test (`mutant`)** before the PR is marked ready. If the human wants a deeper
interactive walkthrough of how the model works step by step, switch to the
[domain interview and walkthrough skill](https://pytest-quint-connect.readthedocs.io/en/latest/agent-interview.md).
