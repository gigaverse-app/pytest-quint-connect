// The contract's main module: it owns no state, re-exports the lifecycle and adds sampling and witnesses.
module scenarios {
  import lifecycle.* from "./lifecycle"
  export lifecycle.*

  action step = {
    nondet id = Set(1, 2).oneOf()
    nondet amount = Set(1, 2).oneOf()
    any { reserve(id, amount), pay(id, amount), cancel(id) }
  }

  run cancelReleasesStockTest = init.then(reserve(1, 2)).then(cancel(1))
    .then(all { assert(shelf.onHand == 3 and shelf.held == 0), inspect })

  run paidOrderShipsTest = init.then(reserve(1, 2)).then(pay(1, 5))
    .then(all { assert(shelf.onHand == 1 and shelf.held == 0), inspect })
}
