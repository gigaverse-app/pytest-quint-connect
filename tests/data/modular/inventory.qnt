// Inventory: `Line` and `Status` here are not the ones in orders.qnt.
module inventory {
  type Status = { available: bool }
  type Line = { onHand: int, held: int }

  pure def hold(line: Line, quantity: int): Line = { onHand: line.onHand - quantity, held: line.held + quantity }
  pure def release(line: Line, quantity: int): Line = { onHand: line.onHand + quantity, held: line.held - quantity }
  pure def ship(line: Line, quantity: int): Line = { ...line, held: line.held - quantity }
  pure def status(line: Line): Status = { available: line.onHand > 0 }
}
