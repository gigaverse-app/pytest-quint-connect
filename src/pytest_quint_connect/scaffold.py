"""Guided contract scaffolding: battle-tested Quint + Python blueprints for `pytest-quint-connect init`."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .codegen import _pascal, compile_ir, default_output, generate_module
from .contract import ContractError, load_contract
from .quint import QuintTool

__all__ = ["BLUEPRINTS", "Blueprint", "ScaffoldError", "ScaffoldResult", "scaffold_contract"]


class ScaffoldError(ValueError):
    """Invalid template, contract name, or existing file conflict during ``init``."""


@dataclass(frozen=True)
class Blueprint:
    name: str
    summary: str
    invariant: str
    actions: dict[str, str]
    witnesses: tuple[str, ...]
    mutants: tuple[dict[str, str], ...]
    bounds: dict[str, int]
    limits: tuple[str, ...]
    model_qnt: str
    conftest_py: str


@dataclass(frozen=True)
class ScaffoldResult:
    directory: Path
    manifest: Path
    files_written: tuple[Path, ...]
    driver_path: Path | None
    ini_path: Path | None


_SLUG_RE = re.compile(r"^[a-z][a-z0-9_-]*$")


def _slug_to_module(name: str) -> str:
    return name.replace("-", "_")


# ---------------------------------------------------------------------------
# Blueprint 1: fenced-lease
# ---------------------------------------------------------------------------
_FENCED_LEASE_QNT = """\
// Starter blueprint: fenced lease / worker ownership state machine.
// Catches stale-token writes and post-reap windows (e.g. a reaped owner still holding a valid token).
module {module} {{
  type Event = {{ op: str, usePrev: bool }}
  type View = {{
    status: str,
    ownerToken: int,
    leaseLive: bool,
    writes: int,
    lastAccepted: bool,
  }}

  var event: Event
  var observed: View
  var lastToken: int
  var prevToken: int

  pure def pickToken(usePrev: bool, lastTok: int, prevTok: int): int =
    if (usePrev) prevTok else lastTok

  action init = all {{
    event' = {{ op: "init", usePrev: false }},
    observed' = {{
      status: "READY",
      ownerToken: 0,
      leaseLive: false,
      writes: 0,
      lastAccepted: true,
    }},
    lastToken' = 0,
    prevToken' = 0,
  }}

  action claim = {{
    val issued = lastToken + 1
    if (observed.status == "READY") all {{
      event' = {{ op: "claim", usePrev: false }},
      observed' = {{
        status: "CLAIMED",
        ownerToken: issued,
        leaseLive: true,
        writes: observed.writes,
        lastAccepted: true,
      }},
      lastToken' = issued,
      prevToken' = lastToken,
    }} else all {{
      event' = {{ op: "claim", usePrev: false }},
      observed' = {{ ...observed, lastAccepted: false }},
      lastToken' = lastToken,
      prevToken' = prevToken,
    }}
  }}

  action expire =
    if (observed.status == "CLAIMED" and observed.leaseLive) all {{
      event' = {{ op: "expire", usePrev: false }},
      observed' = {{ ...observed, leaseLive: false, lastAccepted: true }},
      lastToken' = lastToken,
      prevToken' = prevToken,
    }} else all {{
      event' = {{ op: "expire", usePrev: false }},
      observed' = {{ ...observed, lastAccepted: false }},
      lastToken' = lastToken,
      prevToken' = prevToken,
    }}

  action reclaim =
    if (observed.status == "CLAIMED" and not(observed.leaseLive)) all {{
      event' = {{ op: "reclaim", usePrev: false }},
      observed' = {{
        status: "READY",
        ownerToken: 0,
        leaseLive: false,
        writes: observed.writes,
        lastAccepted: true,
      }},
      lastToken' = lastToken,
      prevToken' = prevToken,
    }} else all {{
      event' = {{ op: "reclaim", usePrev: false }},
      observed' = {{ ...observed, lastAccepted: false }},
      lastToken' = lastToken,
      prevToken' = prevToken,
    }}

  action commit(usePrev: bool): bool = {{
    val token = pickToken(usePrev, lastToken, prevToken)
    if (observed.status == "CLAIMED" and token != 0 and token == observed.ownerToken) all {{
      event' = {{ op: "commit", usePrev: usePrev }},
      observed' = {{
        status: "DONE",
        ownerToken: 0,
        leaseLive: false,
        writes: observed.writes + 1,
        lastAccepted: true,
      }},
      lastToken' = lastToken,
      prevToken' = prevToken,
    }} else all {{
      event' = {{ op: "commit", usePrev: usePrev }},
      observed' = {{ ...observed, lastAccepted: false }},
      lastToken' = lastToken,
      prevToken' = prevToken,
    }}
  }}

  action renew(usePrev: bool): bool = {{
    val token = pickToken(usePrev, lastToken, prevToken)
    if (observed.status == "CLAIMED" and token != 0 and token == observed.ownerToken) all {{
      event' = {{ op: "renew", usePrev: usePrev }},
      observed' = {{ ...observed, leaseLive: true, lastAccepted: true }},
      lastToken' = lastToken,
      prevToken' = prevToken,
    }} else all {{
      event' = {{ op: "renew", usePrev: usePrev }},
      observed' = {{ ...observed, lastAccepted: false }},
      lastToken' = lastToken,
      prevToken' = prevToken,
    }}
  }}

  action inspect = all {{
    event' = {{ op: "inspect", usePrev: false }},
    observed' = observed,
    lastToken' = lastToken,
    prevToken' = prevToken,
  }}

  action step = {{
    nondet usePrev = Set(false, true).oneOf()
    any {{
      claim,
      expire,
      reclaim,
      commit(usePrev),
      renew(usePrev),
      inspect,
    }}
  }}

  val fencedAuthority = and {{
    observed.writes <= 1,
    observed.status != "READY" or (observed.ownerToken == 0 and not(observed.leaseLive)),
    observed.status != "DONE" or (observed.writes == 1 and observed.ownerToken == 0),
  }}

  run currentOwnerCommitsTest =
    init.then(claim).then(commit(false))
      .then(all {{ assert(observed.status == "DONE" and observed.writes == 1), inspect }})

  run reapedOwnerCannotCommitTest =
    init.then(claim).then(expire).then(reclaim).then(commit(false))
      .then(all {{ assert(observed.status == "READY" and observed.writes == 0 and not(observed.lastAccepted)), inspect }})

  run supersededOwnerCannotCommitTest =
    init.then(claim).then(expire).then(reclaim).then(claim).then(commit(true))
      .then(all {{ assert(observed.status == "CLAIMED" and observed.writes == 0 and not(observed.lastAccepted)), inspect }})

  run liveLeaseBlocksReclaimTest =
    init.then(claim).then(reclaim)
      .then(all {{ assert(observed.status == "CLAIMED" and not(observed.lastAccepted)), inspect }})
}}
"""

_FENCED_LEASE_CONFTEST = """\
\"\"\"Driver for {contract_name}.

TODO: Replace ``LeaseRow`` below with imports from your real ownership/lease module,
and update ``sources`` (and ``attest``) in ``quint-connect.json`` to point at it.
\"\"\"

from collections.abc import Callable

import pytest
from {driver_module} import {class_name}, View

from pytest_quint_connect import HistoryContext


class LeaseRow:
    \"\"\"Minimal reference implementation — swap this for your production owner/store.\"\"\"

    def __init__(self, mutant: str | None = None) -> None:
        self.mutant = mutant
        self.status = "READY"
        self.owner_token = 0
        self.lease_live = False
        self.writes = 0
        self.last_accepted = True
        self._issued = 0

    def claim(self) -> int | None:
        if self.status != "READY":
            self.last_accepted = False
            return None
        self._issued += 1
        self.status = "CLAIMED"
        self.owner_token = self._issued
        self.lease_live = True
        self.last_accepted = True
        return self._issued

    def expire(self) -> None:
        if self.status == "CLAIMED" and self.lease_live:
            self.lease_live = False
            self.last_accepted = True
        else:
            self.last_accepted = False

    def reclaim(self) -> None:
        can_reap = self.status == "CLAIMED" and (
            True if self.mutant == "reaper-ignores-live-lease" else not self.lease_live
        )
        if not can_reap:
            self.last_accepted = False
            return
        self.status = "READY"
        self.lease_live = False
        if self.mutant != "reap-keeps-token":
            self.owner_token = 0
        self.last_accepted = True

    def commit(self, token: int) -> None:
        if self.mutant == "unfenced-commit":
            authorized = self.status == "CLAIMED"
        elif self.mutant == "reap-keeps-token":
            authorized = token != 0 and token == self.owner_token and self.status in ("CLAIMED", "READY")
        else:
            authorized = self.status == "CLAIMED" and token != 0 and token == self.owner_token
        if not authorized:
            self.last_accepted = False
            return
        self.status = "DONE"
        self.owner_token = 0
        self.lease_live = False
        self.writes += 1
        self.last_accepted = True

    def renew(self, token: int) -> None:
        if self.status == "CLAIMED" and token != 0 and token == self.owner_token:
            self.lease_live = True
            self.last_accepted = True
        else:
            self.last_accepted = False


class StarterDriver({class_name}):
    def __init__(self, context: HistoryContext) -> None:
        self.mutant = context.mutant
        self.row = LeaseRow(mutant=self.mutant)
        self.last_token = 0
        self.prev_token = 0

    def _token(self, use_prev: bool) -> int:
        return self.prev_token if use_prev else self.last_token

    def init(self) -> None:
        self.row = LeaseRow(mutant=self.mutant)
        self.last_token = 0
        self.prev_token = 0

    def claim(self) -> None:
        issued = self.row.claim()
        if issued is not None:
            self.prev_token = self.last_token
            self.last_token = issued

    def expire(self) -> None:
        self.row.expire()

    def reclaim(self) -> None:
        self.row.reclaim()

    def commit(self, use_prev: bool) -> None:
        self.row.commit(self._token(use_prev))

    def renew(self, use_prev: bool) -> None:
        self.row.renew(self._token(use_prev))

    def inspect(self) -> None:
        pass

    def observe(self) -> View:
        return {{
            "status": self.row.status,
            "ownerToken": self.row.owner_token,
            "leaseLive": self.row.lease_live,
            "writes": self.row.writes,
            "lastAccepted": self.row.last_accepted,
        }}


@pytest.fixture
def quint_driver() -> Callable[[HistoryContext], StarterDriver]:
    return StarterDriver
"""

# ---------------------------------------------------------------------------
# Blueprint 2: idempotent-outbox
# ---------------------------------------------------------------------------
_OUTBOX_QNT = """\
// Starter blueprint: idempotent outbox / deferred delivery with observable external effect count.
module {module} {{
  type Event = {{ op: str }}
  type View = {{
    status: str,
    attempts: int,
    effects: int,
    lastAccepted: bool,
  }}

  pure val MAX_ATTEMPTS = 2
  var event: Event
  var observed: View

  action init = all {{
    event' = {{ op: "init" }},
    observed' = {{ status: "EMPTY", attempts: 0, effects: 0, lastAccepted: true }},
  }}

  action enqueue =
    if (observed.status == "EMPTY") all {{
      event' = {{ op: "enqueue" }},
      observed' = {{ status: "PENDING", attempts: 0, effects: 0, lastAccepted: true }},
    }} else all {{
      event' = {{ op: "enqueue" }},
      observed' = {{ ...observed, lastAccepted: false }},
    }}

  action dispatch =
    if (observed.status == "PENDING" and observed.attempts < MAX_ATTEMPTS) all {{
      event' = {{ op: "dispatch" }},
      observed' = {{
        status: "IN_FLIGHT",
        attempts: observed.attempts + 1,
        effects: observed.effects,
        lastAccepted: true,
      }},
    }} else all {{
      event' = {{ op: "dispatch" }},
      observed' = {{ ...observed, lastAccepted: false }},
    }}

  action ack =
    if (observed.status == "IN_FLIGHT") all {{
      event' = {{ op: "ack" }},
      observed' = {{
        status: "DELIVERED",
        attempts: observed.attempts,
        effects: if (observed.effects == 0) 1 else observed.effects,
        lastAccepted: true,
      }},
    }} else all {{
      event' = {{ op: "ack" }},
      observed' = {{ ...observed, lastAccepted: false }},
    }}

  action timeout =
    if (observed.status == "IN_FLIGHT") all {{
      event' = {{ op: "timeout" }},
      observed' = {{
        status: if (observed.attempts >= MAX_ATTEMPTS) "DEAD" else "PENDING",
        attempts: observed.attempts,
        effects: observed.effects,
        lastAccepted: true,
      }},
    }} else all {{
      event' = {{ op: "timeout" }},
      observed' = {{ ...observed, lastAccepted: false }},
    }}

  action inspect = all {{
    event' = {{ op: "inspect" }},
    observed' = observed,
  }}

  action step = any {{
    enqueue,
    dispatch,
    ack,
    timeout,
    inspect,
  }}

  val atMostOnceEffect = and {{
    observed.effects <= 1,
    observed.attempts <= MAX_ATTEMPTS,
    observed.status != "DELIVERED" or observed.effects == 1,
  }}

  run enqueueDispatchAckTest =
    init.then(enqueue).then(dispatch).then(ack)
      .then(all {{ assert(observed.status == "DELIVERED" and observed.effects == 1), inspect }})

  run retryAfterTimeoutDeliversOnceTest =
    init.then(enqueue).then(dispatch).then(timeout).then(dispatch).then(ack)
      .then(all {{ assert(observed.status == "DELIVERED" and observed.attempts == 2 and observed.effects == 1), inspect }})

  run duplicateAckRejectedTest =
    init.then(enqueue).then(dispatch).then(ack).then(ack)
      .then(all {{ assert(observed.status == "DELIVERED" and observed.effects == 1 and not(observed.lastAccepted)), inspect }})

  run exhaustedRetriesDeadLetterTest =
    init.then(enqueue).then(dispatch).then(timeout).then(dispatch).then(timeout)
      .then(all {{ assert(observed.status == "DEAD" and observed.effects == 0), inspect }})
}}
"""

_OUTBOX_CONFTEST = """\
\"\"\"Driver for {contract_name}.

TODO: Replace ``OutboxItem`` below with imports from your real outbox/worker code,
and update ``sources`` (and ``attest``) in ``quint-connect.json``.
\"\"\"

from collections.abc import Callable

import pytest
from {driver_module} import {class_name}, View

from pytest_quint_connect import HistoryContext


class OutboxItem:
    \"\"\"Minimal reference implementation — swap this for your production outbox.\"\"\"

    MAX_ATTEMPTS = 2

    def __init__(self, mutant: str | None = None) -> None:
        self.mutant = mutant
        self.status = "EMPTY"
        self.attempts = 0
        self.effects = 0
        self.last_accepted = True

    def enqueue(self) -> None:
        if self.status != "EMPTY":
            self.last_accepted = False
            return
        self.status = "PENDING"
        self.last_accepted = True

    def dispatch(self) -> None:
        if self.status != "PENDING" or self.attempts >= self.MAX_ATTEMPTS:
            self.last_accepted = False
            return
        self.status = "IN_FLIGHT"
        self.attempts += 1
        self.last_accepted = True

    def ack(self) -> None:
        if self.mutant == "duplicate-effect-on-ack" and self.status == "DELIVERED":
            self.effects += 1
            self.last_accepted = True
            return
        if self.status != "IN_FLIGHT":
            self.last_accepted = False
            return
        self.status = "DELIVERED"
        if self.mutant != "ack-skips-effect" and self.effects == 0:
            self.effects = 1
        self.last_accepted = True

    def timeout(self) -> None:
        if self.status != "IN_FLIGHT":
            self.last_accepted = False
            return
        self.status = "DEAD" if self.attempts >= self.MAX_ATTEMPTS else "PENDING"
        self.last_accepted = True


class StarterDriver({class_name}):
    def __init__(self, context: HistoryContext) -> None:
        self.mutant = context.mutant
        self.item = OutboxItem(mutant=self.mutant)

    def init(self) -> None:
        self.item = OutboxItem(mutant=self.mutant)

    def enqueue(self) -> None:
        self.item.enqueue()

    def dispatch(self) -> None:
        self.item.dispatch()

    def ack(self) -> None:
        self.item.ack()

    def timeout(self) -> None:
        self.item.timeout()

    def inspect(self) -> None:
        pass

    def observe(self) -> View:
        return {{
            "status": self.item.status,
            "attempts": self.item.attempts,
            "effects": self.item.effects,
            "lastAccepted": self.item.last_accepted,
        }}


@pytest.fixture
def quint_driver() -> Callable[[HistoryContext], StarterDriver]:
    return StarterDriver
"""

# ---------------------------------------------------------------------------
# Blueprint 3: bounded-cache
# ---------------------------------------------------------------------------
_CACHE_QNT = """\
// Starter blueprint: capacity-2 LRU cache with recency refresh and eviction.
module {module} {{
  type Entry = {{ key: str, value: int }}
  type Read = NoRead | Miss | Hit(int)
  type Event = {{ op: str, key: str, value: int }}
  type View = {{ entries: List[Entry], lastRead: Read }}

  pure val CAPACITY = 2
  pure val KEYS = Set("a", "b", "c")
  pure val VALUES = Set(1, 2)

  var event: Event
  var observed: View

  pure def withoutKey(items: List[Entry], target: str): List[Entry] =
    items.select(e => e.key != target)

  pure def lookup(items: List[Entry], target: str): List[Entry] =
    items.select(e => e.key == target)

  action init = all {{
    event' = {{ op: "init", key: "", value: 0 }},
    observed' = {{ entries: List(), lastRead: NoRead }},
  }}

  action store(key: str, value: int): bool = {{
    val kept = withoutKey(observed.entries, key)
    val trimmed = if (kept.length() >= CAPACITY) kept.tail() else kept
    all {{
      event' = {{ op: "store", key: key, value: value }},
      observed' = {{ entries: trimmed.append({{ key: key, value: value }}), lastRead: NoRead }},
    }}
  }}

  action fetch(key: str): bool = {{
    val found = lookup(observed.entries, key)
    if (found.length() == 0) all {{
      event' = {{ op: "fetch", key: key, value: 0 }},
      observed' = {{ entries: observed.entries, lastRead: Miss }},
    }} else {{
      val chosen = found.head()
      all {{
        event' = {{ op: "fetch", key: key, value: 0 }},
        observed' = {{
          entries: withoutKey(observed.entries, key).append(chosen),
          lastRead: Hit(chosen.value),
        }},
      }}
    }}
  }}

  action inspect = all {{
    event' = {{ op: "inspect", key: "", value: 0 }},
    observed' = observed,
  }}

  action step = {{
    nondet key = KEYS.oneOf()
    nondet value = VALUES.oneOf()
    any {{
      store(key, value),
      fetch(key),
      inspect,
    }}
  }}

  val withinCapacity = observed.entries.length() <= CAPACITY

  run evictsLeastRecentlyUsedTest =
    init.then(store("a", 1)).then(store("b", 2)).then(fetch("a")).then(store("c", 1))
      .then(all {{ assert(lookup(observed.entries, "b").length() == 0), inspect }})

  run missPreservesOrderTest =
    init.then(store("a", 1)).then(fetch("c"))
      .then(all {{ assert(observed.lastRead == Miss and observed.entries.length() == 1), inspect }})
}}
"""

_CACHE_CONFTEST = """\
\"\"\"Driver for {contract_name}.

TODO: Replace ``BoundedCache`` below with imports from your real cache implementation,
and update ``sources`` (and ``attest``) in ``quint-connect.json``.
\"\"\"

from collections import OrderedDict
from collections.abc import Callable

import pytest
from {driver_module} import {class_name}, Read, View

from pytest_quint_connect import HistoryContext


class BoundedCache:
    \"\"\"Minimal reference implementation — swap this for your production cache.\"\"\"

    def __init__(self, capacity: int, mutant: str | None = None) -> None:
        self.capacity = capacity
        self.mutant = mutant
        self.store: OrderedDict[str, int] = OrderedDict()

    def put_entry(self, key: str, value: int) -> None:
        if key in self.store:
            self.store.move_to_end(key)
        elif len(self.store) >= self.capacity:
            self.store.popitem(last=(self.mutant == "evicts-newest"))
        self.store[key] = value

    def fetch_entry(self, key: str) -> int | None:
        if key not in self.store:
            return None
        if self.mutant != "stale-read":
            self.store.move_to_end(key)
        return self.store[key]


class StarterDriver({class_name}):
    def __init__(self, context: HistoryContext) -> None:
        self.mutant = context.mutant
        self.cache = BoundedCache(2, mutant=self.mutant)
        self.last_read: Read = {{"tag": "NoRead"}}

    def init(self) -> None:
        self.cache = BoundedCache(2, mutant=self.mutant)
        self.last_read = {{"tag": "NoRead"}}

    def store(self, key: str, value: int) -> None:
        self.cache.put_entry(key, value)
        self.last_read = {{"tag": "NoRead"}}

    def fetch(self, key: str) -> None:
        found = self.cache.fetch_entry(key)
        self.last_read = {{"tag": "Miss"}} if found is None else {{"tag": "Hit", "value": found}}

    def inspect(self) -> None:
        pass

    def observe(self) -> View:
        return {{
            "entries": [{{"key": k, "value": v}} for k, v in self.cache.store.items()],
            "lastRead": self.last_read,
        }}


@pytest.fixture
def quint_driver() -> Callable[[HistoryContext], StarterDriver]:
    return StarterDriver
"""

# ---------------------------------------------------------------------------
# Blueprint 4: monotonic-merge
# ---------------------------------------------------------------------------
_MERGE_QNT = """\
// Starter blueprint: monotonic shard merge with atomic rejection on incompatible shards.
module {module} {{
  type Event = {{ op: str, suite: str, count: int, compatible: bool }}
  type View = {{
    suites: Set[str],
    totalCases: int,
    lastAccepted: bool,
  }}

  pure val SUITES = Set("alpha", "beta")
  pure val COUNTS = Set(1, 2)

  var event: Event
  var observed: View

  action init = all {{
    event' = {{ op: "init", suite: "", count: 0, compatible: true }},
    observed' = {{ suites: Set(), totalCases: 0, lastAccepted: true }},
  }}

  action mergeShard(suite: str, count: int, compatible: bool): bool =
    if (compatible) all {{
      event' = {{ op: "mergeShard", suite: suite, count: count, compatible: true }},
      observed' = {{
        suites: observed.suites.union(Set(suite)),
        totalCases: observed.totalCases + count,
        lastAccepted: true,
      }},
    }} else all {{
      event' = {{ op: "mergeShard", suite: suite, count: count, compatible: false }},
      observed' = {{ ...observed, lastAccepted: false }},
    }}

  action inspect = all {{
    event' = {{ op: "inspect", suite: "", count: 0, compatible: true }},
    observed' = observed,
  }}

  action step = {{
    nondet suite = SUITES.oneOf()
    nondet count = COUNTS.oneOf()
    nondet compatible = Set(true, false).oneOf()
    any {{
      mergeShard(suite, count, compatible),
      inspect,
    }}
  }}

  val atomicMerge = observed.totalCases >= observed.suites.size()

  run compatibleShardsMergeTest =
    init.then(mergeShard("alpha", 1, true)).then(mergeShard("beta", 2, true))
      .then(all {{ assert(observed.totalCases == 3 and observed.suites == Set("alpha", "beta")), inspect }})

  run incompatibleShardLeavesAggregateUntouchedTest =
    init.then(mergeShard("alpha", 1, true)).then(mergeShard("beta", 2, false))
      .then(all {{
        assert(observed.suites == Set("alpha") and observed.totalCases == 1 and not(observed.lastAccepted)),
        inspect,
      }})
}}
"""

_MERGE_CONFTEST = """\
\"\"\"Driver for {contract_name}.

TODO: Replace ``ReportAggregate`` below with imports from your real merge/reducer module,
and update ``sources`` (and ``attest``) in ``quint-connect.json``.
\"\"\"

from collections.abc import Callable

import pytest
from {driver_module} import {class_name}, View

from pytest_quint_connect import HistoryContext


class ReportAggregate:
    \"\"\"Minimal reference implementation — swap this for your production merger.\"\"\"

    def __init__(self, mutant: str | None = None) -> None:
        self.mutant = mutant
        self.suites: set[str] = set()
        self.total_cases = 0
        self.last_accepted = True

    def merge_shard(self, suite: str, count: int, compatible: bool) -> None:
        if not compatible:
            if self.mutant == "leaks-before-reject":
                self.suites.add(suite)
            self.last_accepted = False
            return
        if self.mutant == "drops-repeat-count" and suite in self.suites:
            self.last_accepted = True
            return
        self.suites.add(suite)
        self.total_cases += count
        self.last_accepted = True


class StarterDriver({class_name}):
    def __init__(self, context: HistoryContext) -> None:
        self.mutant = context.mutant
        self.aggregate = ReportAggregate(mutant=self.mutant)

    def init(self) -> None:
        self.aggregate = ReportAggregate(mutant=self.mutant)

    def merge_shard(self, suite: str, count: int, compatible: bool) -> None:
        self.aggregate.merge_shard(suite, count, compatible)

    def inspect(self) -> None:
        pass

    def observe(self) -> View:
        return {{
            "suites": set(self.aggregate.suites),
            "totalCases": self.aggregate.total_cases,
            "lastAccepted": self.aggregate.last_accepted,
        }}


@pytest.fixture
def quint_driver() -> Callable[[HistoryContext], StarterDriver]:
    return StarterDriver
"""

# ---------------------------------------------------------------------------
# Blueprint 5: quota-ledger
# ---------------------------------------------------------------------------
_QUOTA_QNT = """\
// Starter blueprint: quota / budget ledger with reserve, commit, release, and conservation invariant.
module {module} {{
  type Event = {{ op: str, amount: int }}
  type View = {{
    available: int,
    reserved: int,
    spent: int,
    lastAccepted: bool,
  }}

  pure val TOTAL_BUDGET = 5
  pure val AMOUNTS = Set(1, 2, 3)

  var event: Event
  var observed: View

  action init = all {{
    event' = {{ op: "init", amount: 0 }},
    observed' = {{ available: TOTAL_BUDGET, reserved: 0, spent: 0, lastAccepted: true }},
  }}

  action reserve(amount: int): bool =
    if (amount > 0 and observed.available >= amount) all {{
      event' = {{ op: "reserve", amount: amount }},
      observed' = {{
        available: observed.available - amount,
        reserved: observed.reserved + amount,
        spent: observed.spent,
        lastAccepted: true,
      }},
    }} else all {{
      event' = {{ op: "reserve", amount: amount }},
      observed' = {{ ...observed, lastAccepted: false }},
    }}

  action commit(amount: int): bool =
    if (amount > 0 and observed.reserved >= amount) all {{
      event' = {{ op: "commit", amount: amount }},
      observed' = {{
        available: observed.available,
        reserved: observed.reserved - amount,
        spent: observed.spent + amount,
        lastAccepted: true,
      }},
    }} else all {{
      event' = {{ op: "commit", amount: amount }},
      observed' = {{ ...observed, lastAccepted: false }},
    }}

  action release(amount: int): bool =
    if (amount > 0 and observed.reserved >= amount) all {{
      event' = {{ op: "release", amount: amount }},
      observed' = {{
        available: observed.available + amount,
        reserved: observed.reserved - amount,
        spent: observed.spent,
        lastAccepted: true,
      }},
    }} else all {{
      event' = {{ op: "release", amount: amount }},
      observed' = {{ ...observed, lastAccepted: false }},
    }}

  action inspect = all {{
    event' = {{ op: "inspect", amount: 0 }},
    observed' = observed,
  }}

  action step = {{
    nondet amount = AMOUNTS.oneOf()
    any {{
      reserve(amount),
      commit(amount),
      release(amount),
      inspect,
    }}
  }}

  val budgetConserved = and {{
    observed.available >= 0,
    observed.reserved >= 0,
    observed.spent >= 0,
    observed.available + observed.reserved + observed.spent == TOTAL_BUDGET,
  }}

  run reserveAndCommitTest =
    init.then(reserve(3)).then(commit(2))
      .then(all {{ assert(observed.available == 2 and observed.reserved == 1 and observed.spent == 2), inspect }})

  run releaseRestoresBudgetTest =
    init.then(reserve(3)).then(release(2))
      .then(all {{ assert(observed.available == 4 and observed.reserved == 1), inspect }})

  run overdraftRejectedTest =
    init.then(reserve(3)).then(reserve(3))
      .then(all {{ assert(observed.available == 2 and not(observed.lastAccepted)), inspect }})
}}
"""

_QUOTA_CONFTEST = """\
\"\"\"Driver for {contract_name}.

TODO: Replace ``QuotaLedger`` below with imports from your real quota/billing module,
and update ``sources`` (and ``attest``) in ``quint-connect.json``.
\"\"\"

from collections.abc import Callable

import pytest
from {driver_module} import {class_name}, View

from pytest_quint_connect import HistoryContext


class QuotaLedger:
    \"\"\"Minimal reference implementation — swap this for your production ledger.\"\"\"

    def __init__(self, total: int = 5, mutant: str | None = None) -> None:
        self.mutant = mutant
        self.available = total
        self.reserved = 0
        self.spent = 0
        self.last_accepted = True

    def reserve(self, amount: int) -> None:
        if amount <= 0 or (self.mutant != "allows-overdraft" and self.available < amount):
            self.last_accepted = False
            return
        self.available -= amount
        self.reserved += amount
        self.last_accepted = True

    def commit(self, amount: int) -> None:
        if amount <= 0 or self.reserved < amount:
            self.last_accepted = False
            return
        if self.mutant != "commit-forgets-reserved":
            self.reserved -= amount
        self.spent += amount
        self.last_accepted = True

    def release(self, amount: int) -> None:
        if amount <= 0 or self.reserved < amount:
            self.last_accepted = False
            return
        self.reserved -= amount
        self.available += amount
        self.last_accepted = True


class StarterDriver({class_name}):
    def __init__(self, context: HistoryContext) -> None:
        self.mutant = context.mutant
        self.ledger = QuotaLedger(mutant=self.mutant)

    def init(self) -> None:
        self.ledger = QuotaLedger(mutant=self.mutant)

    def reserve(self, amount: int) -> None:
        self.ledger.reserve(amount)

    def commit(self, amount: int) -> None:
        self.ledger.commit(amount)

    def release(self, amount: int) -> None:
        self.ledger.release(amount)

    def inspect(self) -> None:
        pass

    def observe(self) -> View:
        return {{
            "available": self.ledger.available,
            "reserved": self.ledger.reserved,
            "spent": self.ledger.spent,
            "lastAccepted": self.ledger.last_accepted,
        }}


@pytest.fixture
def quint_driver() -> Callable[[HistoryContext], StarterDriver]:
    return StarterDriver
"""


BLUEPRINTS: dict[str, Blueprint] = {
    "fenced-lease": Blueprint(
        name="fenced-lease",
        summary="Worker claim, lease expiry, reaper reclaim, and fenced commit/renew",
        invariant="fencedAuthority",
        actions={
            "init": "Fresh claimable row with no owner",
            "claim": "Acquire row and issue a monotonic fencing token",
            "expire": "Mark the current owner's lease expired",
            "reclaim": "Reaper returns an expired row to READY and clears authority",
            "commit": "Fenced terminal write with last or previous token",
            "renew": "Fenced lease renewal with last or previous token",
            "inspect": "Read current row state without mutating it",
        },
        witnesses=(
            "currentOwnerCommitsTest",
            "reapedOwnerCannotCommitTest",
            "supersededOwnerCannotCommitTest",
            "liveLeaseBlocksReclaimTest",
        ),
        mutants=(
            {
                "name": "reap-keeps-token",
                "description": "reclaim() returns the row to READY without clearing owner_token",
            },
            {
                "name": "reaper-ignores-live-lease",
                "description": "reclaim() takes a claimed row even while its lease is still live",
            },
            {
                "name": "unfenced-commit",
                "description": "commit() ignores the fencing token and accepts any caller while CLAIMED",
            },
        ),
        bounds={"seed": 7, "max_samples": 200, "max_steps": 8, "n_traces": 12},
        limits=("Single row and logical lease flag; swap LeaseRow in conftest.py for production storage.",),
        model_qnt=_FENCED_LEASE_QNT,
        conftest_py=_FENCED_LEASE_CONFTEST,
    ),
    "idempotent-outbox": Blueprint(
        name="idempotent-outbox",
        summary="Enqueue, dispatch, ack, timeout/retry, and dead-letter with at-most-once effects",
        invariant="atMostOnceEffect",
        actions={
            "init": "Fresh empty outbox slot",
            "enqueue": "Insert a pending delivery item",
            "dispatch": "Move a pending item in-flight and increment attempts",
            "ack": "Confirm delivery and record the external side effect once",
            "timeout": "Return an in-flight item to PENDING or DEAD after max attempts",
            "inspect": "Read current outbox state and external effect count",
        },
        witnesses=(
            "enqueueDispatchAckTest",
            "retryAfterTimeoutDeliversOnceTest",
            "duplicateAckRejectedTest",
            "exhaustedRetriesDeadLetterTest",
        ),
        mutants=(
            {
                "name": "duplicate-effect-on-ack",
                "description": "ack() on an already-delivered item triggers a second external effect",
            },
            {
                "name": "ack-skips-effect",
                "description": "ack() marks DELIVERED without executing the external side effect",
            },
        ),
        bounds={"seed": 7, "max_samples": 200, "max_steps": 8, "n_traces": 12},
        limits=("Single outbox item with MAX_ATTEMPTS=2; swap OutboxItem in conftest.py for production outbox.",),
        model_qnt=_OUTBOX_QNT,
        conftest_py=_OUTBOX_CONFTEST,
    ),
    "bounded-cache": Blueprint(
        name="bounded-cache",
        summary="Capacity-bounded LRU cache with recency refresh and eviction",
        invariant="withinCapacity",
        actions={
            "init": "Fresh empty cache of capacity 2",
            "store": "Insert or update key, refreshing recency and evicting LRU if full",
            "fetch": "Look up key and refresh recency on hit",
            "inspect": "Read ordered cache entries and last read result",
        },
        witnesses=("evictsLeastRecentlyUsedTest", "missPreservesOrderTest"),
        mutants=(
            {
                "name": "stale-read",
                "description": "fetch() returns the cached value without refreshing recency",
            },
            {
                "name": "evicts-newest",
                "description": "store() evicts the most-recently-used entry instead of least-recently-used",
            },
        ),
        bounds={"seed": 7, "max_samples": 200, "max_steps": 8, "n_traces": 12},
        limits=("Capacity 2 over three keys; swap BoundedCache in conftest.py for production cache.",),
        model_qnt=_CACHE_QNT,
        conftest_py=_CACHE_CONFTEST,
    ),
    "monotonic-merge": Blueprint(
        name="monotonic-merge",
        summary="Shard/report aggregation with atomic rejection of incompatible inputs",
        invariant="atomicMerge",
        actions={
            "init": "Fresh empty aggregate",
            "mergeShard": "Merge a compatible shard or atomically reject an incompatible one",
            "inspect": "Read aggregate suites, case total, and last acceptance flag",
        },
        witnesses=("compatibleShardsMergeTest", "incompatibleShardLeavesAggregateUntouchedTest"),
        mutants=(
            {
                "name": "leaks-before-reject",
                "description": "merge_shard() adds the suite before rejecting an incompatible shard",
            },
            {
                "name": "drops-repeat-count",
                "description": "merge_shard() ignores case count when merging a second shard for an existing suite",
            },
        ),
        bounds={"seed": 7, "max_samples": 200, "max_steps": 6, "n_traces": 12},
        limits=("Two suite names and bounded counts; swap ReportAggregate in conftest.py for production merger.",),
        model_qnt=_MERGE_QNT,
        conftest_py=_MERGE_CONFTEST,
    ),
    "quota-ledger": Blueprint(
        name="quota-ledger",
        summary="Budget/rate-limit reserve, commit, and release with conservation invariant",
        invariant="budgetConserved",
        actions={
            "init": "Fresh ledger with total budget 5",
            "reserve": "Hold budget from available into reserved if sufficient",
            "commit": "Convert reserved budget into permanently spent budget",
            "release": "Return unspent reserved budget back to available",
            "inspect": "Read available, reserved, spent, and acceptance state",
        },
        witnesses=("reserveAndCommitTest", "releaseRestoresBudgetTest", "overdraftRejectedTest"),
        mutants=(
            {
                "name": "commit-forgets-reserved",
                "description": "commit() increments spent without decrementing reserved, breaking conservation",
            },
            {
                "name": "allows-overdraft",
                "description": "reserve() permits negative available balance when amount exceeds available",
            },
        ),
        bounds={"seed": 7, "max_samples": 200, "max_steps": 8, "n_traces": 12},
        limits=("Single account with TOTAL_BUDGET=5; swap QuotaLedger in conftest.py for production ledger.",),
        model_qnt=_QUOTA_QNT,
        conftest_py=_QUOTA_CONFTEST,
    ),
}


_TEST_TEMPLATE = """\
\"\"\"Contract tests for {contract_name}.\"\"\"

from pytest_quint_connect import quint_contract

test_{slug}_contract = quint_contract("quint-connect.json", driver="quint_driver")
"""

_INI_TEMPLATE = """\
[pytest]
testpaths = .
pythonpath =
{pythonpath_lines}
addopts = --strict-config --strict-markers
quint_required_contracts =
    {contract_name}
"""


def scaffold_contract(
    name: str,
    *,
    template: str,
    directory: Path,
    package: str | None = None,
    source: str | None = None,
    force: bool = False,
    run_codegen: bool = True,
    tool: QuintTool | None = None,
) -> ScaffoldResult:
    """Create a ready-to-run Quint contract directory from a named blueprint."""
    if not _SLUG_RE.match(name):
        raise ScaffoldError(
            f"invalid contract name {name!r}: use lowercase letters, digits, '-' or '_', starting with a letter"
        )
    blueprint = BLUEPRINTS.get(template)
    if blueprint is None:
        choices = ", ".join(sorted(BLUEPRINTS))
        raise ScaffoldError(f"unknown template {template!r}; available templates: {choices}")
    if bool(package) != bool(source):
        raise ScaffoldError("--package and --source must be given together to configure attest")

    target = directory.resolve()
    module = _slug_to_module(name)
    driver_module = f"{module}_driver"
    class_name = f"{_pascal(name)}Driver"
    test_file = target / f"test_{module}_contract.py"
    manifest_path = target / "quint-connect.json"
    model_path = target / "model.qnt"
    conftest_path = target / "conftest.py"
    driver_path = target / f"{driver_module}.py"
    ini_path: Path | None = None
    if not (target / "quint.ini").exists() and not (target / "pytest.ini").exists():
        if not (target.parent / "quint.ini").exists():
            ini_path = target / "quint.ini"

    planned = [manifest_path, model_path, conftest_path, test_file]
    if run_codegen:
        planned.append(driver_path)
    if ini_path is not None:
        planned.append(ini_path)
    if not force:
        existing = [path for path in planned if path.exists()]
        if existing:
            joined = ", ".join(str(p) for p in existing)
            raise ScaffoldError(f"refusing to overwrite existing file(s) without --force: {joined}")

    manifest_data: dict[str, Any] = {
        "version": 1,
        "name": name,
        "description": blueprint.summary,
        "module": module,
        "model": "model.qnt",
        "invariant": blueprint.invariant,
        "actions": dict(blueprint.actions),
        "witnesses": list(blueprint.witnesses),
        "mutants": [dict(m) for m in blueprint.mutants],
        "bounds": dict(blueprint.bounds),
        "limits": list(blueprint.limits),
    }
    pythonpath_entries = ["."]
    if package and source:
        src_path = Path(source).resolve()
        if not src_path.is_dir():
            raise ScaffoldError(f"--source directory does not exist: {src_path}")
        try:
            rel_source = Path(os.path.relpath(src_path, target)).as_posix()
        except ValueError:
            rel_source = src_path.as_posix()
        manifest_data["root"] = "."
        manifest_data["attest"] = {"package": package, "source": rel_source}
        pythonpath_entries.insert(0, rel_source)

    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    manifest_path.write_text(json.dumps(manifest_data, indent=2) + "\n", encoding="utf-8", newline="\n")
    written.append(manifest_path)

    model_path.write_text(blueprint.model_qnt.format(module=module), encoding="utf-8", newline="\n")
    written.append(model_path)

    conftest_path.write_text(
        blueprint.conftest_py.format(
            contract_name=name,
            driver_module=driver_module,
            class_name=class_name,
        ),
        encoding="utf-8",
        newline="\n",
    )
    written.append(conftest_path)

    test_file.write_text(
        _TEST_TEMPLATE.format(contract_name=name, slug=module),
        encoding="utf-8",
        newline="\n",
    )
    written.append(test_file)

    if ini_path is not None:
        pythonpath_lines = "\n".join(f"    {entry}" for entry in pythonpath_entries)
        ini_path.write_text(
            _INI_TEMPLATE.format(contract_name=name, pythonpath_lines=pythonpath_lines),
            encoding="utf-8",
            newline="\n",
        )
        written.append(ini_path)

    generated_driver: Path | None = None
    if run_codegen:
        contract = load_contract(manifest_path)
        if tool is None:
            raise ContractError("Quint tool is required when run_codegen=True")
        output = default_output(contract)
        ir = compile_ir(contract, tool)
        source_text = generate_module(contract, ir, output=output, class_name=class_name)
        output.write_text(source_text, encoding="utf-8", newline="\n")
        generated_driver = output
        written.append(output)

    return ScaffoldResult(
        directory=target,
        manifest=manifest_path,
        files_written=tuple(written),
        driver_path=generated_driver,
        ini_path=ini_path,
    )
