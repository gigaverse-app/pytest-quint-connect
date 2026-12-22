// What the driver reads back, built from both domains' own types.
module projections {
  import orders as sales from "./orders"
  import inventory as stock from "./inventory"

  type Observation = {
    orders: int -> sales::Order,
    shelf: stock::Line,
    shelfStatus: stock::Status,
  }

  pure def project(orders: int -> sales::Order, shelf: stock::Line): Observation =
    { orders: orders, shelf: shelf, shelfStatus: stock::status(shelf) }
}
