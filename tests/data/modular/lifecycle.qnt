// The state machine. Its event records go through helpers: `request` builds one, `write` assigns it.
module lifecycle {
  import orders as sales from "./orders"
  import inventory as stock from "./inventory"
  import projections as view from "./projections"

  type Event = { op: str, id: int, quantity: int, amount: int }

  var orders: int -> sales::Order
  var shelf: stock::Line
  var event: Event
  var observed: view::Observation

  pure def request(op: str, id: int): Event = { op: op, id: id, quantity: 0, amount: 0 }

  action write(e: Event, nextOrders: int -> sales::Order, nextShelf: stock::Line): bool = all {
    orders' = nextOrders,
    shelf' = nextShelf,
    observed' = view::project(nextOrders, nextShelf),
    event' = e,
  }

  action init = write(request("init", 0), Map(), { onHand: 3, held: 0 })

  action reserve(id: int, quantity: int): bool = all {
    not(orders.keys().contains(id)),
    quantity <= shelf.onHand,
    write(
      { ...request("reserve", id), quantity: quantity },
      orders.put(id, sales::open({ sku: "book", quantity: quantity })),
      stock::hold(shelf, quantity)
    ),
  }

  action pay(orderId: int, paid: int): bool = all {
    orders.keys().contains(orderId),
    orders.get(orderId).status == sales::Open,
    write(
      { ...request("pay", orderId), amount: paid },
      orders.set(orderId, sales::pay(orders.get(orderId), paid)),
      stock::ship(shelf, orders.get(orderId).line.quantity)
    ),
  }

  action cancel(id: int): bool = all {
    orders.keys().contains(id),
    orders.get(id).status == sales::Open,
    write(
      request("cancel", id),
      orders.set(id, sales::cancel(orders.get(id))),
      stock::release(shelf, orders.get(id).line.quantity)
    ),
  }

  action inspect = write(request("inspect", 0), orders, shelf)

  val conserved = shelf.onHand >= 0 and shelf.held >= 0
}
