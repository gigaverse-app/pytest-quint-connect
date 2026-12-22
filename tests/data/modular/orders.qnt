// Orders: one of two domains the lifecycle composes. `Line` and `Status` also exist in inventory.qnt,
// with other shapes: generated code must keep the two apart.
module orders {
  type Status = Open | Paid(int) | Cancelled
  type Line = { sku: str, quantity: int }
  type Order = { line: Line, status: Status }

  pure def open(line: Line): Order = { line: line, status: Open }
  pure def pay(order: Order, amount: int): Order = { ...order, status: Paid(amount) }
  pure def cancel(order: Order): Order = { ...order, status: Cancelled }
}
