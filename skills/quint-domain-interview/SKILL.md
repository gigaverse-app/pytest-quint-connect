---
name: quint-domain-interview
description: Drive a human domain owner through (1) a structured discovery interview before writing a Quint contract and (2) a plain-English, interactive walkthrough of an existing Quint model — with zero Quint syntax required from the human. Use when scoping a new pytest-quint-connect contract, clarifying ambiguous domain rules, turning past incidents into witnesses and mutants, or explaining a `.qnt` specification to a reviewer.
license: Apache-2.0
---

# Drive the human: domain interview & Quint model walkthrough

Most engineers and founders know **what must never break** in their product far better than they
read Quint syntax. Your job is to **drive the conversation**: translate between code/Quint and
plain domain scenarios so the human makes crisp product decisions instead of squinting at formal
notation.

Use **Workflow 1** before writing a new contract (then hand off to the
[pytest-quint-connect setup skill](https://pytest-quint-connect.readthedocs.io/en/latest/agent-setup.md)).
Use **Workflow 2** when explaining an existing `.qnt` model during review (often paired with the
[contract review skill](https://pytest-quint-connect.readthedocs.io/en/latest/agent-review.md)).

## Rules for driving the human well

1. **Do your homework silently first.** Read the target code, tests, docs, and recent PRs before
   asking a single question. Never ask the human facts the repository already answers. Bring
   concrete hypotheses for them to confirm, reject, or sharpen.
2. **Ask 1–2 crisp questions per turn—never a 15-question questionnaire.** Keep momentum high.
   Use concrete A/B choices or a 3-step story:
   > *"Suppose Worker A's lease expires, nobody has reaped the row yet, and Worker A calls
   > `complete()`. Should that (A) still succeed until a reaper or successor takes over, or (B) be
   > rejected the moment the deadline passes?"*
3. **Zero Quint syntax in your questions.** Talk in product nouns—orders, leases, tokens, retries,
   shards, balances, receipts. Never ask the human to write Quint types, actions, or temporal
   operators.
4. **Mine real scars.** Past production bugs, near-misses, and "what would wake you up at 3 AM?"
   stories are pure gold: each one maps directly to a named `witness` and a real Python `mutant`.
5. **Force explicit rulings on grey zones.** When the code's current behavior looks accidental or
   underspecified, do *not* silently copy it into the model. Surface the fork and make the human
   pick the rule.

---

## Workflow 1: Domain discovery interview (before writing `model.qnt`)

After reading the target code, drive the human through these 6 beats in short turns (skip any beat
that is already completely unambiguous, and state your reading so they can correct it):

### Beat 1: Boundary & competing actors
- Propose the exact stateful unit to contract (one state machine, not the whole app) and list the
  competing actors you found in code (e.g., concurrent workers, reaper, user cancellation, webhook
  retry, pruner).
- Explicitly confirm where the contract **stops** at external library/SDK boundaries and what
  assumptions it makes about those dependencies.

### Beat 2: The "never" rules (safety invariants)
- Propose the 2–4 disasters that must *never* happen, in plain English (e.g., *"no stale worker
  can mutate a row after reclaim"*, *"a rejected shard never alters retained evidence"*, *"money is
  never double-charged"*).
- Ask: *"Which of these is non-negotiable, and what catastrophic rule did I miss?"*

### Beat 3: Grey-zone rulings
- Pick the 2–4 sharpest edge cases you spotted while reading the code—places where two reasonable
  engineers might disagree (expired-but-unreaped settlement, idempotent repeat calls, partial batch
  failure, incomplete run vs retired item, deletion + ID reuse).
- Present each as a short concrete scenario with options **(A)** vs **(B)** and record the human's
  ruling. If the existing code disagrees with their ruling, flag it immediately as a likely real bug
  to fix, not bend the model around.

### Beat 4: Scariest interleavings → `witnesses`
- Ask: *"What is the worst bug this subsystem ever had—or the multi-step sequence you're most afraid
  an optimization will break?"*
- Translate each answer into a concrete 3–6 step sequence that will become a named Quint witness
  (proving the model can actually reach that scenario).

### Beat 5: Plausible regressions → `mutants`
- Ask: *"If a teammate or an AI agent optimizes this code next month, what subtle guard or cleanup
  step are they most likely to accidentally drop?"*
- Confirm 3–5 concrete Python bugs that will become required `mutants` in `quint-connect.json`.

### Beat 6: Small bounds & honest `limits`
- Propose tiny bounds (2–3 keys/items, 2 actors, 6–10 steps) and state clearly what this contract
  will **not** prove (real wall-clock races, OS process kills, multi-row scaling) and what other
  suite covers those edges. Get explicit sign-off.

### Handoff deliverable: Domain Contract Brief

Before writing any `.qnt` file, summarize the agreed contract in ~20 lines and get a quick "yes":

```markdown
### Domain Contract Brief: `<name>`
- **Target API & actors:** <module/class + competing actors>
- **Boundary / SDK assumptions:** <what is modeled vs assumed>
- **Unbreakable rules (invariants):**
  1. <plain-English safety rule>
  2. <plain-English safety rule>
- **Grey-zone rulings:**
  - <scenario> -> <human decision>
- **Must-reach scenarios (`witnesses`):** <3–5 short named sequences>
- **Must-catch bugs (`mutants`):** <3–5 concrete Python bugs>
- **Bounds & explicit `limits`:** <small bounds + what is out of scope>
```

Once the human signs off, hand this brief directly into the
[pytest-quint-connect setup skill](https://pytest-quint-connect.readthedocs.io/en/latest/agent-setup.md)
to generate `model.qnt`, `quint-connect.json`, the typed driver, and the mutants.

---

## Workflow 2: Explain an existing Quint model interactively

When a human asks *"explain this Quint model to me"* or *"walk me through this contract PR"*, never
recite Quint line by line. Drive them through **5 progressive layers**, pausing for confirmation at
Layer 4:

### Layer 1: The 30-second board (state + diagram)
- Translate every Quint `var` and record field into a plain-English glossary (1 line each: what it
  represents in the real product).
- Draw a compact Mermaid `stateDiagram-v2` or `flowchart LR` showing the states and which actions
  move between them.

### Layer 2: The rules table (actions)
Translate every Quint action into a scannable table with zero Quint operators:

| Action (real API call) | When allowed | What changes | What the driver reads back |
| --- | --- | --- | --- |
| `claim` (`owner.claim()`) | Row is `READY` | Row becomes `CLAIMED` with a fresh token | `state`, `lease`, `accepted` |

### Layer 3: The guardrails (invariants)
List every invariant as a single plain-English sentence starting with **"Always…"** or **"Never…"**,
highlighting any rule that might surprise a product owner.

### Layer 4: Guided trace walkthroughs (interactive sanity checks!)
Pick **3 concrete 4–6 step histories** (ideally replayed from the contract's real witnesses and
mutants):
1. One normal lifecycle trace.
2. One adversarial witness (e.g., stale actor acting right after reclaim or supersession).
3. One mutant divergence trace showing the exact step where a broken implementation gets caught.

Walk through them as short numbered stories, and **actively test the human's agreement** on 2–3
pivotal steps:
> *"At step 3, the shard failed validation late, and the model requires the retained aggregate to
> stay byte-for-byte identical—even for the earlier compatible items in that same call. Does that
> match what you want, or should partial merges be allowed?"*

### Layer 5: Blind-spot stress test
Show the manifest's `limits` list and pitch **2–3 concrete "what if…" edge cases** that fall *just
outside* the current model (e.g., *"What if two rows share a batch and only one loses ownership?"*
or *"What if the clock advances mid-retry?"*). Ask the human whether each one should:
- **(A)** Stay an explicit documented limit (covered by another test suite), or
- **(B)** Be added to this contract as a new action, witness, or follow-up contract.

End with a crisp verdict: **Approved as-is** or **Changes to make before merge** (listed as exact
rule edits, new witnesses, and new mutants).