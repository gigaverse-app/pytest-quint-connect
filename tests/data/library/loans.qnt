// One copy of a book, two readers and up to three holds: what may happen, in what order.
module loans {
  import desk as at from "./desk"

  type Event = { op: str, hold: int, reader: int, late: bool }

  var event: Event
  var observed: at::Library

  pure val nothing: Event = { op: "init", hold: 0, reader: 0, late: false }

  action init = all { event' = nothing, observed' = at::opening }

  action request(reader: int): bool = all {
    observed.holds.length() < 3,
    event' = { ...nothing, op: "request", reader: reader },
    observed' = at::request(observed, reader),
  }

  action collect(hold: int): bool = all {
    observed.holds.indices().contains(hold),
    event' = { ...nothing, op: "collect", hold: hold },
    observed' = at::collect(observed, hold),
  }

  action lapse(hold: int): bool = all {
    observed.holds.indices().contains(hold),
    event' = { ...nothing, op: "lapse", hold: hold },
    observed' = at::lapse(observed, hold),
  }

  action giveBack(hold: int, late: bool): bool = all {
    observed.holds.indices().contains(hold),
    event' = { ...nothing, op: "giveBack", hold: hold, late: late },
    observed' = at::giveBack(observed, hold, late),
  }

  action payFine(reader: int): bool = all {
    event' = { ...nothing, op: "payFine", reader: reader },
    observed' = at::payFine(observed, reader),
  }

  action step = {
    nondet hold = Set(0, 1, 2).oneOf()
    nondet reader = Set(0, 1).oneOf()
    nondet late = Set(true, false).oneOf()
    any { request(reader), collect(hold), lapse(hold), giveBack(hold, late), payFine(reader) }
  }

  val oneCopy = observed.holds.indices()
    .filter(i => observed.holds[i].status == "ready_for_pickup" or observed.holds[i].status == "borrowed").size() <= 1

  run theNextReaderGetsItTest = init.then(request(0)).then(request(1)).then(collect(0)).then(giveBack(0, false))
    .then(all { assert(observed.holds[1].status == "ready_for_pickup"), collect(1) })

  run anUncollectedBookMovesOnTest = init.then(request(0)).then(request(1)).then(lapse(0))
    .then(all { assert(observed.holds[1].status == "ready_for_pickup"), collect(0) })

  run aFineBlocksTheNextLoanTest = init.then(request(0)).then(collect(0)).then(giveBack(0, true)).then(request(0))
    .then(collect(1)).then(payFine(0))
    .then(all { assert(observed.holds[1].status == "ready_for_pickup"), collect(1) })
}
