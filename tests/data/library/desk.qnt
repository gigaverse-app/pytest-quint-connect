// What the library desk does with one hold. Fines belong to the reader, not to the hold.
module desk {
  import shelf.* from "./shelf"

  type Library = { holds: List[Hold], fined: int -> bool, answer: str }

  pure val opening: Library = { holds: [], fined: Set(0, 1).mapBy(_ => false), answer: "" }

  pure def moved(l: Library, i: int, status: str): List[Hold] =
    passOn(l.holds.replaceAt(i, { ...l.holds[i], status: status }))

  pure def request(l: Library, reader: int): Library = {
    val status = if (taken(l.holds)) "waiting" else "ready_for_pickup"
    { ...l, holds: l.holds.append({ reader: reader, status: status }), answer: status }
  }

  pure def collect(l: Library, i: int): Library =
    if (l.holds[i].status != "ready_for_pickup") { ...l, answer: "not_ready" }
    else if (l.fined.get(l.holds[i].reader)) { ...l, answer: "pay_the_fine_first" }
    else { ...l, holds: moved(l, i, "borrowed"), answer: "handed_over" }

  // The night job gives up on a hold nobody collected. A second run, or a late one, changes nothing.
  pure def lapse(l: Library, i: int): Library =
    if (l.holds[i].status != "ready_for_pickup") { ...l, answer: "" }
    else { ...l, holds: moved(l, i, "lapsed"), answer: "" }

  pure def giveBack(l: Library, i: int, late: bool): Library =
    if (l.holds[i].status != "borrowed") { ...l, answer: "not_borrowed" }
    else {
      val reader = l.holds[i].reader
      { holds: moved(l, i, "returned"), fined: l.fined.set(reader, late or l.fined.get(reader)), answer: "thank_you" }
    }

  pure def payFine(l: Library, reader: int): Library = { ...l, fined: l.fined.set(reader, false), answer: "" }
}
