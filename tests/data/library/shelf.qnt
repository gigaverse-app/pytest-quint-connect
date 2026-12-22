// Which hold may have the library's only copy of the book.
module shelf {
  type Hold = { reader: int, status: str }

  // A copy waiting on the pickup shelf, or at home with a reader, is not free.
  pure def taken(holds: List[Hold]): bool =
    holds.indices().exists(i => holds[i].status == "ready_for_pickup" or holds[i].status == "borrowed")

  // The first reader still waiting gets a copy that came free.
  pure def passOn(holds: List[Hold]): List[Hold] = {
    val waiting = holds.indices().filter(i => holds[i].status == "waiting")
    if (taken(holds) or waiting == Set()) holds
    else {
      val first = waiting.fold(holds.length(), (least, i) => if (i < least) i else least)
      holds.replaceAt(first, { ...holds[first], status: "ready_for_pickup" })
    }
  }
}
