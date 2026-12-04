---
name: quint-domain-interview
description: Drive a human domain owner through (1) a structured discovery interview before writing a Quint contract and (2) a plain-English, interactive walkthrough of an existing Quint model — with zero Quint syntax or distributed-systems expertise required from the human. Use when scoping a new pytest-quint-connect contract, clarifying ambiguous domain rules, turning past incidents into witnesses and mutants, or explaining a `.qnt` specification to a reviewer.
license: Apache-2.0
---

# Drive the human: domain interview & Quint model walkthrough

Most product owners and maintainers know **what must never break** in their product far better than
they read Quint syntax—and in agent-written codebases, they often did not hand-write the low-level
code or memorize distributed-systems textbook jargon either. Your job is to **drive and coach the
conversation**: translate between code/Quint and vivid, plain-English stories so the human makes
confident product decisions instead of decoding formal notation or guessing engineering trade-offs.

Use **Workflow 1** before writing a new contract (then hand the signed-off brief to the
[pytest-quint-connect setup skill](https://pytest-quint-connect.readthedocs.io/en/latest/agent-setup.md),
paired with upstream [`quint-modeling`](https://github.com/quint-co/quint/tree/main/skills/quint-modeling)
and [`quint-lang`](https://github.com/quint-co/quint/tree/main/skills/quint-lang) from
[quint-co/quint](https://github.com/quint-co/quint/tree/main/skills) to author a clean, readable
`.qnt` specification—and [`quint-verification`](https://github.com/quint-co/quint/tree/main/skills/quint-verification)
if any unbreakable rule needs exhaustive model checking or a Lean proof beyond bounded replay).
Use **Workflow 2** when explaining an existing `.qnt` model during review (often paired with the
[contract review skill](https://pytest-quint-connect.readthedocs.io/en/latest/agent-review.md)).

## Rules for driving the human well

1. **Do your homework silently first.** Read `contracts/GLOSSARY.md` (if the repo has one), plus
   the target code, tests, docs, and recent PRs before asking a single question. Reuse the repo's
   established plain-English reviewer terms from `contracts/GLOSSARY.md`, never ask facts the
   repository already answers, and bring concrete hypotheses to confirm, reject, or sharpen.
2. **Coach and recommend—never quiz blindly.** Never assume the human wrote the code by hand or is
   a distributed-systems / formal-methods SME. Whenever you surface a design fork or grey zone:
   - State **what industry practice considers standard vs. a smell** and *why*.
   - Give a **clear recommendation** ("Recommended: A — standard crash-recovery lease…") and state
     the concrete situation where the other option would make sense.
   - Ask the human to **accept the standard or override it for their product**, never to guess in
     the dark.
3. **Show exact provenance on every code-inferred question.** Never ask *"should X behave like Y?"*
   without showing **where you got it** (`file:line`, function name, or doc/test reference) so the
   human never has to wonder whether you invented the question or spotted it in their code.
4. **Zero Quint syntax AND zero internal code jargon in human-facing turns.**
   - Translate testing terms on first use into everyday labels:
     - **Disaster Story** *(called a `witness`)* — a specific sequence of bad luck we force the
       test to replay on every PR.
     - **Fire-Alarm Test** *(called a `mutant`)* — a fake bug we temporarily break on purpose to
       prove the test screams when that bug happens.
     - **Unbreakable Rule** *(called an `invariant`)* — something that must never happen.
   - Keep internal column/method names (`fencing_token`, `desired_revision`, `rearm_count`,
     `WorkClaim._authority`) out of primary story text—put them in small provenance notes or the
     final engineering handoff brief. Talk in human nouns: *"Badge #1"*, *"Version 2"*, *"The
     Sweeper"*, *"Send Receipt #42"*.
   - **Never use compressed arrow-chip shorthand** (`A claims (t1) -> expire -> reap -> B(t2) -> A ✗`).
     Tell a step-by-step story anchored to **one concrete real-world example job** (e.g., *"Send
     Receipt #42"* or *"Sync User Profile"*).
5. **Pace by cognitive load: 1–2 questions or 1–2 stories per turn.**
   - Never dump a 15-question questionnaire or an 8-box wall of 4 witnesses + 4 mutants at once.
   - Present **at most 2 Disaster Stories per turn**, pairing each story **directly** with *"What
     MUST happen"* and its matching *"Fire-Alarm Test"* right underneath it so the cause-and-effect
     clicks in 15 seconds.
6. **Enforce a one-sitting reviewability budget—build modular contracts.** A contract may only be
   as big as a human can genuinely review—all of its Disaster Stories (`witnesses`) and Fire-Alarm
   Tests (`mutants`)—in **one sitting** (~5–15 minutes: 1 focused state machine, roughly 3–6
   actions and 3–5 paired stories + fire-alarm tests). When a subsystem has more axes (e.g.,
   external-effect reconciliation, batch coordination, reopen loops), **split them into modular
   sibling contracts** linked in `limits` rather than growing one mega-model that invites
   rubber-stamping.
7. **Mine real scars.** Past production bugs, near-misses, and *"what would wake you up at 3 AM?"*
   stories are pure gold: each one maps directly to a named `witness` and a real Python `mutant`.

## Visual & presentation craft

Humans grasp state machines and race conditions 5x faster visually than in prose—**if** each visual
has one clear job and low clutter. Use interactive inline HTML/SVG visuals when your host supports
them (and inspect/preview them before showing to catch clipped text or overlapping arrows); in plain
Markdown environments (PR comments, terminals), use clean Mermaid diagrams and short step tables.

Match the visual to the beat:
- **Scope & actors (Beat 1 / Layer 1):** One clean **state & competing-actors map** (color-coded by
  actor; interactive actor filters / clickable state notes when HTML is available, otherwise a
  compact Mermaid `stateDiagram-v2` or `flowchart LR`).
- **Grey-zone rulings (Beat 3):** A **two-timeline comparison**:
  1. *Timeline 1 — Where Options A and B actually differ* (concrete timestamps `t=0 -> t=10 -> t=12`
     with the outcome under A vs. B side by side).
  2. *Timeline 2 — What core safety guarantee holds under BOTH options* (so the human sees what is
     *not* at risk while weighing the trade-off).
  3. A compact **provenance strip** citing exact `file:line` locations.
- **Disaster Stories & Fire-Alarm Tests (Beats 4–5 / Layer 4):** **1–2 comic-strip storyboards per
  turn**—3 or 4 numbered step panels (*Step 1 -> Step 2 -> Step 3 -> Step 4: The Trap*) anchored to
  a concrete example job (*"Send Receipt #42"*), followed immediately by two boxes: **What MUST
  happen** and **Fire-Alarm Test (Fake Bug)**.

---

## Workflow 1: Domain discovery interview (before writing `model.qnt`)

After reading the target code, drive the human through these 6 beats in short visual turns (skip any
beat that is already unambiguous, stating your reading so they can correct it):

### Beat 1: Boundary, modular split & competing actors
- Propose one focused stateful unit small enough to review in **one sitting** (~3–6 actions, 3–5
  stories)—never the whole subsystem at once—with a clean **state & actor map** showing the
  competing actors you found in code (e.g., Worker 1, Worker 2, Cleanup Sweeper, User Edit).
- Offer 2–3 concrete scope options (**A: Recommended**, **B: Slightly wider**, **C: Minimal**),
  name which sibling behaviors belong in **separate modular contracts**, and state explicitly where
  the contract **stops** at external library/SDK boundaries.

### Beat 2: The "never" rules (unbreakable safety invariants)
- Propose the 2–4 disasters that must *never* happen, in plain English (e.g., *"a stale worker can
  never send a second receipt after another worker took over"*, *"a rejected shard never alters
  already-saved evidence"*).
- Ask: *"Are all of these non-negotiable, and did I miss any disaster you care about?"*

### Beat 3: Grey-zone rulings (with provenance, timelines & recommendation)
- Pick the 1–3 sharpest forks you spotted while reading the code—places where two reasonable
  designs diverge (e.g., expired-but-unreaped completion, idempotent repeat calls, partial batch
  failure, incomplete run vs. retired item).
- For **each** grey zone, show:
  1. **Where you got it** (`file:line` + any doc/test reference),
  2. **Timeline 1 (where A and B differ)** vs. **Timeline 2 (what stays safe either way)**,
  3. **Standard practice & your recommendation** (explicitly answering *"is the current code good
     design or a smell?"*), then ask the human to accept the recommendation or override it.
- If the existing code disagrees with their ruling, flag it immediately as a real bug to fix—never
  bend the model around an unwanted bug.

### Beats 4 & 5 (paired): Disaster Stories (`witnesses`) + Fire-Alarm Tests (`mutants`)
- Walk through **1–2 concrete stories per turn** as plain-English comic-strip storyboards anchored
  to a real-world example job (*"Send Receipt #42"*, *"Sync User Profile"*), with the tiny 2-line
  glossary on the first turn (*Disaster Story = Witness*, *Fire-Alarm Test = Mutant*).
- Pair **each** Disaster Story directly with its matching **Fire-Alarm Test** right underneath it
  (e.g., *"Temporarily delete the badge check -> Zombie Worker sneaks through -> test MUST turn
  red"*), so the human validates both the scenario and the planted regression together.
- Also ask once: *"Is there any past production scare or 3 AM bug not covered by these stories?"*
  Turn every answer into another paired story + fire-alarm test.

### Beat 6: Small bounds & honest `limits`
- Propose tiny bounds (1–2 jobs, 2 workers, 6–10 steps) in plain English and list clearly what this
  contract will **not** prove (real OS process kills, real wall-clock races, multi-row scale) and
  what other suite covers those edges. Get explicit sign-off.

### Handoff deliverables: Domain Contract Brief + `contracts/GLOSSARY.md`

1. **Repo reviewer glossary (`contracts/GLOSSARY.md`):** Create or update `contracts/GLOSSARY.md`
   in the repository where the contract will live, recording every technical term introduced in this
   contract and how to present it practically to human reviewers:

   ```markdown
   | Reviewer Term | Technical / Code Name | What it means in practice | How to present it in stories |
   | --- | --- | --- | --- |
   | **Worker Badge** | `fencing_token` (`WorkClaim.token`) | Unique ID proving which worker owns the job | *"Worker 1 gets Badge #1; Worker 2 gets Badge #2"* |
   | **Disaster Story** | `witness` (Quint `run ...Test`) | Bad-luck sequence replayed on every PR | 3–4 step comic storyboard on one real job |
   | **Fire-Alarm Test** | `mutant` (`quint-connect.json`) | Planted fake bug proving the test turns red | Paired directly underneath the story that catches it |
   ```

2. **Domain Contract Brief:** Before writing any `.qnt` file, summarize the agreed contract in ~20
   lines (keeping plain English paired with exact code symbol mappings for the implementing agent)
   and get a quick "yes":

```markdown
### Domain Contract Brief: `<name>`
- **Target API & actors:** <module/class + competing actors>
- **Boundary / SDK assumptions:** <what is modeled vs assumed>
- **Unbreakable rules (invariants):**
  1. <plain-English safety rule>
  2. <plain-English safety rule>
- **Grey-zone rulings:**
  - <scenario> -> <human decision + code provenance>
- **Disaster Stories (`witnesses`) & Fire-Alarm Tests (`mutants`):**
  1. <Story name>: <plain-English 3–4 step story> | Fire-alarm: <concrete Python bug>
  2. <Story name>: <plain-English 3–4 step story> | Fire-alarm: <concrete Python bug>
- **Bounds & explicit `limits`:** <small bounds + what is out of scope>
```

Once the human signs off, hand this brief directly into the
[pytest-quint-connect setup skill](https://pytest-quint-connect.readthedocs.io/en/latest/agent-setup.md)
to generate `model.qnt`, `quint-connect.json`, the typed driver, and the mutants.

---

## Workflow 2: Explain an existing Quint model interactively

Read `contracts/GLOSSARY.md` first (if present) and reuse its exact reviewer vocabulary throughout.
When a human asks *"explain this Quint model to me"* or *"walk me through this contract PR"*, never
recite Quint line by line and never dump internal syntax or 8 compressed boxes at once. Drive them
through **5 progressive layers**, using concrete example jobs and pausing for confirmation at Layer 4:

### Layer 1: The 30-second board (state + visual map)
- Translate every Quint `var` and record field into a plain-English glossary (1 line each: what it
  means in the real product—e.g., *"Badge number"* instead of `fencing_token`).
- Show a clean **state & actor map** (inline HTML/SVG if supported, else Mermaid `stateDiagram-v2`
  or `flowchart LR`) showing the states and which actor triggers each transition.

### Layer 2: The rules table (actions)
Translate every Quint action into a scannable table in plain English (with the real API method in
parentheses for reference):

| What happens (API call) | When allowed | What changes | What the test reads back |
| --- | --- | --- | --- |
| Worker grabs job (`claim_work()`) | Job is waiting | Job is assigned with a fresh badge | job status, badge, whether claim succeeded |

### Layer 3: The guardrails (unbreakable rules)
List every invariant as a single plain-English sentence starting with **"Always…"** or **"Never…"**,
highlighting any subtle design choice (with whether it is industry standard or a product-specific
rule).

### Layer 4: Guided comic-strip trace walkthroughs (interactive sanity checks!)
Pick **2–3 concrete 3–5 step histories** (replayed from the contract's real witnesses and mutants),
presented **1–2 per turn** as plain-English storyboards anchored to a concrete example job (never
compressed arrow-chip shorthand):
1. One normal lifecycle story.
2. One adversarial Disaster Story (e.g., *"The Zombie Worker"* waking up after another worker took
   over).
3. One Fire-Alarm divergence story showing the exact step where a planted bug gets caught.

**Actively test the human's agreement** on 1–2 pivotal steps (giving your recommendation and code
provenance when a step is a grey zone):
> *"At Step 3, Worker 1's timer expired, nobody swept the job yet, and the model still lets Worker 1
> finish. That is standard crash-recovery lease behavior (avoids wasting finished work while still
> blocking Zombie Workers once a backup exists). Does that match what you want for this product, or
> do you need a strict wall-clock cutoff?"*

### Layer 5: Blind-spot stress test
Show the manifest's `limits` list in plain English and pitch **2–3 concrete "what if…" stories**
that fall *just outside* the current model (e.g., *"What if two jobs share one batch and only one
loses its badge?"*). Give your recommendation on whether each one should:
- **(A)** Stay an explicit documented limit (covered by another test suite), or
- **(B)** Be added to this contract as a new action, Disaster Story, or follow-up contract.

End with a crisp verdict: **Approved as-is** or **Changes to make before merge** (listed as exact
rule edits, new witnesses, and new mutants).
