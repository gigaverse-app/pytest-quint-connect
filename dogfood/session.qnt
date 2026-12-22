// pytest-quint-connect checking itself: what a pytest session leaves behind.
//
// Each `session` step is one real pytest run of the LRU example project with the
// installed plugin. `observed` is what a CI job or a person sees afterwards: the
// status and mode in .artifacts/quint-connect/results.json, and pytest's exit code.
// The promise under test: the receipt always describes the latest session, and only
// a complete, green, generated run reads as "passed" (or exits 0 under
// --quint-require-complete). A session may reuse an earlier pass
// (--quint-skip-unchanged) only while the product is the one that passed.
module session_receipts {
  type Event = { op: str, kind: str, strict: bool }
  // reused: the outcomes come from the prior receipt; no history was replayed.
  type Receipt = { status: str, mode: str, exitCode: int, reused: bool }

  // full:     every case of both contract tests, correct cache
  // filtered: -k "test_lru_cache and witness"
  // faulty:   --lru-implementation stale-read (a real behavioral bug)
  // replay:   --quint-replay of a witness trace saved from an earlier run
  // noQuint:  --quint pointing at a missing executable
  // skip:     full, with --quint-skip-unchanged naming the receipt the last session left
  pure val KINDS = Set("full", "filtered", "faulty", "replay", "noQuint", "skip")
  pure val GENERATED = "generate-and-replay"

  var event: Event
  var observed: Receipt
  // A witness trace from an earlier session in this project is available to replay.
  var traceSaved: bool
  // The receipt on disk is a complete pass of the product as it is now.
  var proven: bool

  pure def outcome(kind: str, strict: bool, reusable: bool): Receipt =
    if (kind == "full") { status: "passed", mode: GENERATED, exitCode: 0, reused: false }
    else if (kind == "skip") { status: "passed", mode: GENERATED, exitCode: 0, reused: reusable }
    else if (kind == "filtered") { status: "partial", mode: GENERATED, exitCode: if (strict) 1 else 0, reused: false }
    else if (kind == "replay") { status: "partial", mode: "replay-only", exitCode: if (strict) 1 else 0, reused: false }
    else { status: "failed", mode: GENERATED, exitCode: 1, reused: false }

  action init = all {
    event' = { op: "init", kind: "", strict: false },
    observed' = { status: "none", mode: "none", exitCode: -1, reused: false },
    traceSaved' = false,
    proven' = false,
  }

  action session(kind: str, strict: bool): bool = all {
    or { kind != "replay", traceSaved },
    event' = { op: "session", kind: kind, strict: strict },
    observed' = outcome(kind, strict, proven),
    traceSaved' = or { traceSaved, kind == "full", kind == "filtered", kind == "faulty", kind == "skip" },
    proven' = or { kind == "full", kind == "skip" },
  }

  // Change a product module that the driver imports and the manifest's `sources` does not list.
  action edit = all {
    event' = { op: "edit", kind: "", strict: false },
    observed' = observed,
    traceSaved' = traceSaved,
    proven' = false,
  }

  action inspect = all {
    event' = { op: "inspect", kind: "", strict: false },
    observed' = observed,
    traceSaved' = traceSaved,
    proven' = proven,
  }

  action step = {
    nondet kind = KINDS.union(Set("edit")).oneOf()
    nondet strict = Set(true, false).oneOf()
    if (kind == "edit") edit else session(kind, strict)
  }

  // Never "passed" unless the latest session ran, or could reuse, every history and exited 0;
  // under --quint-require-complete, a nonzero exit for anything less.
  val honest = and {
    observed.status != "passed" or (observed.mode == GENERATED and observed.exitCode == 0),
    observed.status == "passed" or observed.status == "none" or observed.exitCode != 0
      or event.op != "session" or not(event.strict),
    observed.reused implies observed.status == "passed",
  }

  run staleSuccessIsReplacedTest = init.then(session("full", true)).then(session("noQuint", false))
    .then(all { assert(observed.status == "failed" and observed.exitCode == 1), inspect })

  run filteredRunIsNeverPassedTest = init.then(session("filtered", false)).then(session("filtered", true))
    .then(all { assert(observed.status == "partial" and observed.exitCode == 1), inspect })

  run replayIsNeverCompleteTest = init.then(session("full", false)).then(session("replay", true))
    .then(all { assert(observed.mode == "replay-only" and observed.exitCode == 1), inspect })

  run faultAfterSuccessFailsTest = init.then(session("full", false)).then(session("faulty", true))
    .then(all { assert(observed.status == "failed"), inspect })

  run unchangedProductIsReusedTest = init.then(session("full", true)).then(session("skip", true))
    .then(session("skip", true)).then(all { assert(observed.reused), inspect })

  run editedProductIsCheckedAgainTest = init.then(session("full", true)).then(edit).then(session("skip", true))
    .then(all { assert(not(observed.reused) and observed.status == "passed"), inspect })
}
