"""Starter blueprints for ``pytest-quint-connect init``.

Each blueprint pairs a Quint 0.33.1 model with a minimal reference driver, named witnesses,
and mutations using ``string.Template`` placeholders (``$module``, ``$contract_name``,
``$driver_module``, ``$class_name``) so every model and Python snippet stays unescaped and readable.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from .contract import Bounds, Mutant

__all__ = ["BLUEPRINTS", "Blueprint"]


@dataclass(frozen=True)
class Blueprint:
    name: str
    summary: str
    invariant: str
    actions: Mapping[str, str]
    witnesses: tuple[str, ...]
    mutants: tuple[Mutant, ...]
    bounds: Bounds
    limits: tuple[str, ...]
    model_qnt: str
    conftest_py: str


# ---------------------------------------------------------------------------
# Blueprint 1: fenced-lease
# ---------------------------------------------------------------------------
_FENCED_LEASE_QNT = """\
// =============================================================================
// Starter blueprint: fenced-lease
//
// Models:  LeaseRow (swap for your production worker-lease / job-ownership store)
// Why:     Prevents split-brain writes when a paused worker wakes up after its
//          lease was reaped or handed to a newer owner.
// Covered: claim, expire, reclaim (reaper), fenced commit, fenced renew, inspect.
// Limits:  Single row, logical leaseLive flag (no wall clock), and two-generation
//          token memory (latest + previous).
// Update:  Whenever claim/reap/commit/renew transitions or fencing rules change.
// =============================================================================

module $module {

  // ===========================================================================
  // 1. TYPES
  // ===========================================================================

  /// Action event recorded at every step so pytest-quint-connect can drive Python.
  type Event = { op: str, usePrev: bool }

  /// Observable state read back from the system under test via observe().
  type View = {
    status: str,
    ownerToken: int,
    leaseLive: bool,
    writes: int,
    lastAccepted: bool,
  }

  /// Model-only token bookkeeping (not exposed by observe()).
  type ModelState = {
    lastToken: int,
    prevToken: int,
  }

  /// Combined output of a pure transition that updates both View and ModelState.
  type Transition = {
    observed: View,
    model: ModelState,
  }

  // ===========================================================================
  // 2. PURE TRANSITION LOGIC
  // ===========================================================================

  /// Pick either the current owner's token (usePrev=false) or the immediately
  /// superseded owner's token (usePrev=true) to test stale callers.
  pure def pickToken(usePrev: bool, st: ModelState): int =
    if (usePrev) st.prevToken else st.lastToken

  /// Claim a READY row and issue the next monotonic fencing token.
  pure def applyClaim(obs: View, st: ModelState): Transition =
    if (obs.status == "READY") {
      val issued = st.lastToken + 1
      {
        observed: {
          status: "CLAIMED",
          ownerToken: issued,
          leaseLive: true,
          writes: obs.writes,
          lastAccepted: true,
        },
        model: {
          lastToken: issued,
          prevToken: st.lastToken,
        },
      }
    } else {
      observed: { ...obs, lastAccepted: false },
      model: st,
    }

  /// Mark a live CLAIMED lease as expired so the reaper becomes eligible.
  pure def applyExpire(obs: View): View =
    if (obs.status == "CLAIMED" and obs.leaseLive)
      { ...obs, leaseLive: false, lastAccepted: true }
    else
      { ...obs, lastAccepted: false }

  /// Reclaim an expired CLAIMED row back to READY and clear its ownerToken.
  pure def applyReclaim(obs: View): View =
    if (obs.status == "CLAIMED" and not(obs.leaseLive))
      {
        status: "READY",
        ownerToken: 0,
        leaseLive: false,
        writes: obs.writes,
        lastAccepted: true,
      }
    else
      { ...obs, lastAccepted: false }

  /// Fenced terminal write. Accepts the current ownerToken while CLAIMED —
  /// including during the expired-but-unreaped window (standard fencing-token
  /// semantics: the reaper revokes authority, not wall-clock expiry).
  pure def applyCommit(obs: View, st: ModelState, usePrev: bool): View = {
    val token = pickToken(usePrev, st)
    if (obs.status == "CLAIMED" and token != 0 and token == obs.ownerToken)
      {
        status: "DONE",
        ownerToken: 0,
        leaseLive: false,
        writes: obs.writes + 1,
        lastAccepted: true,
      }
    else
      { ...obs, lastAccepted: false }
  }

  /// Fenced lease renewal. Only the current ownerToken may refresh leaseLive.
  pure def applyRenew(obs: View, st: ModelState, usePrev: bool): View = {
    val token = pickToken(usePrev, st)
    if (obs.status == "CLAIMED" and token != 0 and token == obs.ownerToken)
      { ...obs, leaseLive: true, lastAccepted: true }
    else
      { ...obs, lastAccepted: false }
  }

  // ===========================================================================
  // 3. STATE
  // ===========================================================================

  /// Most recent action dispatched to the driver.
  var event: Event

  /// Publicly observable snapshot of the row.
  var observed: View

  /// Internal token history used to simulate current vs. superseded callers.
  var model: ModelState

  // ===========================================================================
  // 4. ACTIONS
  // ===========================================================================

  /// Initialize a fresh claimable row with no owner and zero writes.
  action init = all {
    event' = { op: "init", usePrev: false },
    observed' = {
      status: "READY",
      ownerToken: 0,
      leaseLive: false,
      writes: 0,
      lastAccepted: true,
    },
    model' = { lastToken: 0, prevToken: 0 },
  }

  /// Drives LeaseRow.claim().
  action claim = {
    val updated = applyClaim(observed, model)
    all {
      event' = { op: "claim", usePrev: false },
      observed' = updated.observed,
      model' = updated.model,
    }
  }

  /// Drives LeaseRow.expire().
  action expire = all {
    event' = { op: "expire", usePrev: false },
    observed' = applyExpire(observed),
    model' = model,
  }

  /// Drives LeaseRow.reclaim().
  action reclaim = all {
    event' = { op: "reclaim", usePrev: false },
    observed' = applyReclaim(observed),
    model' = model,
  }

  /// Drives LeaseRow.commit(token) with current (usePrev=false) or stale token.
  action commit(usePrev: bool): bool = all {
    event' = { op: "commit", usePrev: usePrev },
    observed' = applyCommit(observed, model, usePrev),
    model' = model,
  }

  /// Drives LeaseRow.renew(token) with current (usePrev=false) or stale token.
  action renew(usePrev: bool): bool = all {
    event' = { op: "renew", usePrev: usePrev },
    observed' = applyRenew(observed, model, usePrev),
    model' = model,
  }

  /// Read-only observation step (no state mutation).
  action inspect = all {
    event' = { op: "inspect", usePrev: false },
    observed' = observed,
    model' = model,
  }

  // ===========================================================================
  // 5. EXPLORATION (STEP) & INVARIANT
  // ===========================================================================

  /// Nondeterministic step exploring claims, expiry, reclaims, and fenced calls.
  action step = {
    nondet usePrev = Set(false, true).oneOf()
    any {
      claim,
      expire,
      reclaim,
      commit(usePrev),
      renew(usePrev),
      inspect,
    }
  }

  // @invariant
  /// At most one terminal write occurs, tokens are non-negative, and ownership
  /// and lease flags always agree with the row lifecycle status.
  val fencedAuthority = and {
    observed.writes >= 0,
    observed.writes <= 1,
    observed.ownerToken >= 0,
    observed.status != "READY" or (observed.ownerToken == 0 and not(observed.leaseLive) and observed.writes == 0),
    observed.status != "CLAIMED" or (observed.ownerToken > 0 and observed.writes == 0),
    observed.status != "DONE" or (observed.writes == 1 and observed.ownerToken == 0 and not(observed.leaseLive)),
  }

  // ===========================================================================
  // 6. WITNESSES (DISASTER STORIES)
  // ===========================================================================

  /// Happy path: active owner claims a READY row and commits cleanly once.
  run currentOwnerCommitsTest =
    init
      // Step 1: Worker A claims the row and receives token 1.
      .then(claim)
      // Step 2: Worker A commits with its current token.
      .then(commit(false))
      .then(all {
        assert(and {
          observed.status == "DONE",
          observed.writes == 1,
          observed.ownerToken == 0,
          observed.lastAccepted,
        }),
        inspect,
      })

  /// Disaster story (paired with mutant `reap-keeps-token`):
  /// After Worker A's lease expires and the reaper reclaims the row, Worker A's
  /// late commit during the READY window must be rejected.
  run reapedOwnerCannotCommitTest =
    init
      // Step 1: Worker A claims the row (token 1).
      .then(claim)
      // Step 2: Worker A stalls and its lease expires.
      .then(expire)
      // Step 3: Reaper returns the row to READY and clears ownerToken.
      .then(reclaim)
      // Step 4: Worker A wakes up and attempts to commit with its reaped token.
      .then(commit(false))
      .then(all {
        assert(and {
          observed.status == "READY",
          observed.ownerToken == 0,
          observed.writes == 0,
          not(observed.lastAccepted),
        }),
        inspect,
      })

  /// Disaster story (paired with mutant `unfenced-commit`):
  /// After Worker B takes over with token 2, Worker A's stale token 1 must not
  /// be allowed to commit while the row is CLAIMED by Worker B.
  run supersededOwnerCannotCommitTest =
    init
      // Step 1: Worker A claims the row (token 1).
      .then(claim)
      // Step 2: Worker A's lease expires and is reclaimed.
      .then(expire)
      .then(reclaim)
      // Step 3: Worker B claims the row (token 2; token 1 moves to prevToken).
      .then(claim)
      // Step 4: Superseded Worker A tries to commit with prevToken.
      .then(commit(true))
      .then(all {
        assert(and {
          observed.status == "CLAIMED",
          observed.ownerToken == 2,
          observed.writes == 0,
          not(observed.lastAccepted),
        }),
        inspect,
      })

  /// Disaster story (paired with mutant `unfenced-renew`):
  /// A superseded worker holding token 1 must not be able to renew Worker B's
  /// expired lease back to live.
  run supersededOwnerCannotRenewTest =
    init
      // Step 1: Worker A claims (token 1), expires, and gets reaped.
      .then(claim)
      .then(expire)
      .then(reclaim)
      // Step 2: Worker B claims (token 2) and its lease later expires.
      .then(claim)
      .then(expire)
      // Step 3: Superseded Worker A tries to renew using prevToken.
      .then(renew(true))
      .then(all {
        assert(and {
          observed.status == "CLAIMED",
          observed.ownerToken == 2,
          not(observed.leaseLive),
          not(observed.lastAccepted),
        }),
        inspect,
      })

  /// Disaster story (paired with mutant `reaper-ignores-live-lease`):
  /// The reaper must refuse to steal a row whose lease is still live.
  run liveLeaseBlocksReclaimTest =
    init
      // Step 1: Worker A claims the row with a live lease.
      .then(claim)
      // Step 2: Reaper runs before expiry and must be refused.
      .then(reclaim)
      .then(all {
        assert(and {
          observed.status == "CLAIMED",
          observed.ownerToken == 1,
          observed.leaseLive,
          not(observed.lastAccepted),
        }),
        inspect,
      })
}
"""

_FENCED_LEASE_CONFTEST = """\
\"\"\"Driver for $contract_name.

TODO: Replace ``LeaseRow`` below with imports from your real ownership/lease module,
and update ``sources`` (and ``attest``) in ``quint-connect.json`` to point at it.
\"\"\"

from collections.abc import Callable

import pytest
from $driver_module import $class_name, View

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
        if self.mutant == "unfenced-renew":
            authorized = self.status == "CLAIMED"
        else:
            authorized = self.status == "CLAIMED" and token != 0 and token == self.owner_token
        if authorized:
            self.lease_live = True
            self.last_accepted = True
        else:
            self.last_accepted = False


class StarterDriver($class_name):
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
        # Read-only snapshot directly from the row without triggering mutations.
        return {
            "status": self.row.status,
            "ownerToken": self.row.owner_token,
            "leaseLive": self.row.lease_live,
            "writes": self.row.writes,
            "lastAccepted": self.row.last_accepted,
        }


@pytest.fixture
def quint_driver() -> Callable[[HistoryContext], StarterDriver]:
    return StarterDriver
"""

# ---------------------------------------------------------------------------
# Blueprint 2: idempotent-outbox
# ---------------------------------------------------------------------------
_OUTBOX_QNT = """\
// =============================================================================
// Starter blueprint: idempotent-outbox
//
// Models:  OutboxItem (swap for your production outbox / deferred-delivery worker)
// Why:     Guarantees an external side effect fires at most once across retries,
//          duplicate acks, and dead-letter exhaustion.
// Covered: enqueue, dispatch, ack, timeout (retry / dead-letter), inspect.
// Limits:  Single outbox item with MAX_ATTEMPTS = 2 and synchronous effect count;
//          no concurrent workers or transport-level partial failures.
// Update:  Whenever retry limits, dead-letter rules, or ack idempotency change.
// =============================================================================

module $module {

  // ===========================================================================
  // 1. TYPES
  // ===========================================================================

  /// Action event recorded at every step so pytest-quint-connect can drive Python.
  type Event = { op: str }

  /// Observable state read back from the outbox and external side-effect log.
  type View = {
    status: str,
    attempts: int,
    effects: int,
    lastAccepted: bool,
  }

  // ===========================================================================
  // 2. CONSTANTS
  // ===========================================================================

  /// Maximum delivery attempts before an unacknowledged item moves to DEAD.
  pure val MAX_ATTEMPTS = 2

  // ===========================================================================
  // 3. PURE TRANSITION LOGIC
  // ===========================================================================

  /// Enqueue a new item into an EMPTY slot; reject duplicate enqueues.
  pure def applyEnqueue(obs: View): View =
    if (obs.status == "EMPTY")
      { status: "PENDING", attempts: 0, effects: 0, lastAccepted: true }
    else
      { ...obs, lastAccepted: false }

  /// Move a PENDING item IN_FLIGHT and increment attempts while below MAX_ATTEMPTS.
  pure def applyDispatch(obs: View): View =
    if (obs.status == "PENDING" and obs.attempts < MAX_ATTEMPTS)
      {
        ...obs,
        status: "IN_FLIGHT",
        attempts: obs.attempts + 1,
        lastAccepted: true,
      }
    else
      { ...obs, lastAccepted: false }

  /// Acknowledge an IN_FLIGHT delivery and record the external side effect once.
  /// Duplicate acks after DELIVERED are refused without firing another effect.
  pure def applyAck(obs: View): View =
    if (obs.status == "IN_FLIGHT")
      {
        ...obs,
        status: "DELIVERED",
        effects: if (obs.effects == 0) 1 else obs.effects,
        lastAccepted: true,
      }
    else
      { ...obs, lastAccepted: false }

  /// Time out an IN_FLIGHT attempt: return to PENDING if retries remain,
  /// or move permanently to DEAD once attempts reaches MAX_ATTEMPTS.
  pure def applyTimeout(obs: View): View =
    if (obs.status == "IN_FLIGHT")
      {
        ...obs,
        status: if (obs.attempts >= MAX_ATTEMPTS) "DEAD" else "PENDING",
        lastAccepted: true,
      }
    else
      { ...obs, lastAccepted: false }

  // ===========================================================================
  // 4. STATE
  // ===========================================================================

  /// Most recent action dispatched to the driver.
  var event: Event

  /// Publicly observable snapshot of the outbox slot and external effect count.
  var observed: View

  // ===========================================================================
  // 5. ACTIONS
  // ===========================================================================

  /// Initialize a fresh EMPTY outbox slot with zero attempts and zero effects.
  action init = all {
    event' = { op: "init" },
    observed' = { status: "EMPTY", attempts: 0, effects: 0, lastAccepted: true },
  }

  /// Drives OutboxItem.enqueue().
  action enqueue = all {
    event' = { op: "enqueue" },
    observed' = applyEnqueue(observed),
  }

  /// Drives OutboxItem.dispatch().
  action dispatch = all {
    event' = { op: "dispatch" },
    observed' = applyDispatch(observed),
  }

  /// Drives OutboxItem.ack().
  action ack = all {
    event' = { op: "ack" },
    observed' = applyAck(observed),
  }

  /// Drives OutboxItem.timeout().
  action timeout = all {
    event' = { op: "timeout" },
    observed' = applyTimeout(observed),
  }

  /// Read-only observation step (no state mutation).
  action inspect = all {
    event' = { op: "inspect" },
    observed' = observed,
  }

  // ===========================================================================
  // 6. EXPLORATION (STEP) & INVARIANT
  // ===========================================================================

  /// Nondeterministic step exploring enqueue, dispatch, ack, and timeout paths.
  action step = any {
    enqueue,
    dispatch,
    ack,
    timeout,
    inspect,
  }

  // @invariant
  /// External side effect fires at most once, attempts stay within MAX_ATTEMPTS,
  /// and every lifecycle status agrees with attempt and effect counts.
  val atMostOnceEffect = and {
    observed.effects >= 0,
    observed.effects <= 1,
    observed.attempts >= 0,
    observed.attempts <= MAX_ATTEMPTS,
    observed.status != "EMPTY" or (observed.attempts == 0 and observed.effects == 0),
    observed.status != "PENDING" or observed.effects == 0,
    observed.status != "IN_FLIGHT" or (observed.attempts >= 1 and observed.effects == 0),
    observed.status != "DELIVERED" or (observed.attempts >= 1 and observed.effects == 1),
    observed.status != "DEAD" or (observed.attempts == MAX_ATTEMPTS and observed.effects == 0),
  }

  // ===========================================================================
  // 7. WITNESSES (DISASTER STORIES)
  // ===========================================================================

  /// Happy path (paired with mutant `ack-skips-effect`):
  /// Enqueue, dispatch, and ack transitions to DELIVERED with exactly one effect.
  run enqueueDispatchAckTest =
    init
      // Step 1: Enqueue an item into the empty outbox.
      .then(enqueue)
      // Step 2: Dispatch attempt 1.
      .then(dispatch)
      // Step 3: Acknowledge delivery and emit the single external effect.
      .then(ack)
      .then(all {
        assert(and {
          observed.status == "DELIVERED",
          observed.attempts == 1,
          observed.effects == 1,
          observed.lastAccepted,
        }),
        inspect,
      })

  /// Recovery story: a first attempt that times out retries and delivers once.
  run retryAfterTimeoutDeliversOnceTest =
    init
      // Step 1: Enqueue and dispatch attempt 1.
      .then(enqueue)
      .then(dispatch)
      // Step 2: Attempt 1 times out and returns to PENDING.
      .then(timeout)
      // Step 3: Attempt 2 dispatches and succeeds.
      .then(dispatch)
      .then(ack)
      .then(all {
        assert(and {
          observed.status == "DELIVERED",
          observed.attempts == 2,
          observed.effects == 1,
          observed.lastAccepted,
        }),
        inspect,
      })

  /// Disaster story (paired with mutant `duplicate-effect-on-ack`):
  /// A duplicate ack after DELIVERED must be rejected with zero extra side effects.
  run duplicateAckRejectedTest =
    init
      // Step 1: Enqueue, dispatch, and acknowledge delivery.
      .then(enqueue)
      .then(dispatch)
      .then(ack)
      // Step 2: Duplicate ack arrives and must be refused.
      .then(ack)
      .then(all {
        assert(and {
          observed.status == "DELIVERED",
          observed.effects == 1,
          not(observed.lastAccepted),
        }),
        inspect,
      })

  /// Disaster story (paired with mutant `retries-past-max-attempts`):
  /// Exhausting MAX_ATTEMPTS moves the item to DEAD and refuses further dispatch.
  run exhaustedRetriesDeadLetterTest =
    init
      // Step 1: Attempt 1 fails with a timeout.
      .then(enqueue)
      .then(dispatch)
      .then(timeout)
      // Step 2: Final attempt 2 also times out -> DEAD.
      .then(dispatch)
      .then(timeout)
      // Step 3: Attempting another dispatch on a DEAD item must be refused.
      .then(dispatch)
      .then(all {
        assert(and {
          observed.status == "DEAD",
          observed.attempts == MAX_ATTEMPTS,
          observed.effects == 0,
          not(observed.lastAccepted),
        }),
        inspect,
      })
}
"""

_OUTBOX_CONFTEST = """\
\"\"\"Driver for $contract_name.

TODO: Replace ``OutboxItem`` below with imports from your real outbox/worker code,
and update ``sources`` (and ``attest``) in ``quint-connect.json``.
\"\"\"

from collections.abc import Callable

import pytest
from $driver_module import $class_name, View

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
        if self.status != "PENDING" or (
            self.mutant != "retries-past-max-attempts" and self.attempts >= self.MAX_ATTEMPTS
        ):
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
        if self.mutant == "retries-past-max-attempts":
            self.status = "PENDING"
        else:
            self.status = "DEAD" if self.attempts >= self.MAX_ATTEMPTS else "PENDING"
        self.last_accepted = True


class StarterDriver($class_name):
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
        # Read-only snapshot of outbox row + independent external effect count.
        return {
            "status": self.item.status,
            "attempts": self.item.attempts,
            "effects": self.item.effects,
            "lastAccepted": self.item.last_accepted,
        }


@pytest.fixture
def quint_driver() -> Callable[[HistoryContext], StarterDriver]:
    return StarterDriver
"""

# ---------------------------------------------------------------------------
# Blueprint 3: bounded-cache
# ---------------------------------------------------------------------------
_CACHE_QNT = """\
// =============================================================================
// Starter blueprint: bounded-cache
//
// Models:  BoundedCache (swap for your production LRU / bounded cache)
// Why:     Guarantees capacity bounds, unique keys, and strict LRU eviction
//          order across reads, overwrites, and misses.
// Covered: store (insert/update with LRU eviction), fetch (recency refresh), inspect.
// Limits:  Capacity 2 over three keys ("a", "b", "c") and two integer values;
//          no TTL expiry or thread-concurrency interleaving.
// Update:  Whenever eviction policy, recency refresh rules, or read semantics change.
// =============================================================================

module $module {

  // ===========================================================================
  // 1. TYPES
  // ===========================================================================

  /// Single cached key-value pair ordered from least- to most-recently used.
  type Entry = { key: str, value: int }

  /// Outcome of the most recent fetch() call (NoRead after init/store).
  type Read = NoRead | Miss | Hit(int)

  /// Action event recorded at every step so pytest-quint-connect can drive Python.
  type Event = { op: str, key: str, value: int }

  /// Observable state read back from the cache without mutating recency.
  type View = {
    entries: List[Entry],
    lastRead: Read,
  }

  // ===========================================================================
  // 2. CONSTANTS
  // ===========================================================================

  /// Maximum entries retained before evicting the least-recently-used key.
  pure val CAPACITY = 2

  /// Small key universe (3 keys > CAPACITY) so eviction triggers cleanly.
  pure val KEYS = Set("a", "b", "c")

  /// Bounded value domain for nondeterministic exploration.
  pure val VALUES = Set(1, 2)

  // ===========================================================================
  // 3. PURE TRANSITION LOGIC
  // ===========================================================================

  /// Remove any existing entry for `target` while preserving LRU order.
  pure def withoutKey(items: List[Entry], target: str): List[Entry] =
    items.select(entry => entry.key != target)

  /// Look up `target` in the ordered entries list (0 or 1 element).
  pure def lookup(items: List[Entry], target: str): List[Entry] =
    items.select(entry => entry.key == target)

  /// Insert or update `key`, refreshing it to most-recently-used and evicting
  /// the head (least-recently-used) if inserting a new key at capacity.
  pure def applyStore(obs: View, key: str, value: int): View = {
    val kept = withoutKey(obs.entries, key)
    val trimmed = if (kept.length() >= CAPACITY) kept.tail() else kept
    {
      entries: trimmed.append({ key: key, value: value }),
      lastRead: NoRead,
    }
  }

  /// Fetch `key`: on hit, refresh its recency to the tail and return Hit(value);
  /// on miss, leave entry order untouched and return Miss.
  pure def applyFetch(obs: View, key: str): View = {
    val found = lookup(obs.entries, key)
    if (found.length() == 0)
      { entries: obs.entries, lastRead: Miss }
    else {
      val chosen = found.head()
      {
        entries: withoutKey(obs.entries, key).append(chosen),
        lastRead: Hit(chosen.value),
      }
    }
  }

  // ===========================================================================
  // 4. STATE
  // ===========================================================================

  /// Most recent action dispatched to the driver.
  var event: Event

  /// Publicly observable ordered cache entries and last fetch outcome.
  var observed: View

  // ===========================================================================
  // 5. ACTIONS
  // ===========================================================================

  /// Initialize an empty cache of capacity 2.
  action init = all {
    event' = { op: "init", key: "", value: 0 },
    observed' = { entries: List(), lastRead: NoRead },
  }

  /// Drives BoundedCache.put_entry(key, value).
  action store(key: str, value: int): bool = all {
    event' = { op: "store", key: key, value: value },
    observed' = applyStore(observed, key, value),
  }

  /// Drives BoundedCache.fetch_entry(key).
  action fetch(key: str): bool = all {
    event' = { op: "fetch", key: key, value: 0 },
    observed' = applyFetch(observed, key),
  }

  /// Read-only observation step (must not refresh recency).
  action inspect = all {
    event' = { op: "inspect", key: "", value: 0 },
    observed' = observed,
  }

  // ===========================================================================
  // 6. EXPLORATION (STEP) & INVARIANT
  // ===========================================================================

  /// Nondeterministic step exploring stores, fetches, and inspections.
  action step = {
    nondet key = KEYS.oneOf()
    nondet value = VALUES.oneOf()
    any {
      store(key, value),
      fetch(key),
      inspect,
    }
  }

  // @invariant
  /// Cache never exceeds CAPACITY and never holds duplicate keys.
  val withinCapacity = and {
    observed.entries.length() <= CAPACITY,
    observed.entries.foldl(Set(), (seen, entry) => seen.union(Set(entry.key))).size()
      == observed.entries.length(),
  }

  // ===========================================================================
  // 7. WITNESSES (DISASTER STORIES)
  // ===========================================================================

  /// Disaster story (paired with mutants `stale-read` and `evicts-newest`):
  /// Reading "a" refreshes its recency so inserting "c" evicts "b" (not "a").
  run evictsLeastRecentlyUsedTest =
    init
      // Step 1: Fill the capacity-2 cache with "a" (older) and "b" (newer).
      .then(store("a", 1))
      .then(store("b", 2))
      // Step 2: Fetch "a", promoting it ahead of "b".
      .then(fetch("a"))
      // Step 3: Insert "c" -> must evict least-recently-used "b".
      .then(store("c", 1))
      .then(all {
        assert(and {
          observed.entries.length() == CAPACITY,
          lookup(observed.entries, "a").length() == 1,
          lookup(observed.entries, "b").length() == 0,
          lookup(observed.entries, "c").length() == 1,
        }),
        inspect,
      })

  /// Disaster story (paired with mutant `update-skips-refresh`):
  /// Updating existing key "a" in place must refresh its recency so "b" is evicted next.
  run updateRefreshesRecencyTest =
    init
      // Step 1: Fill cache with "a" (older) and "b" (newer).
      .then(store("a", 1))
      .then(store("b", 2))
      // Step 2: Overwrite "a" with a new value, refreshing its recency.
      .then(store("a", 2))
      // Step 3: Insert "c" -> must evict "b", keeping updated "a"=2.
      .then(store("c", 1))
      .then(all {
        assert(and {
          observed.entries.length() == CAPACITY,
          lookup(observed.entries, "a").length() == 1,
          lookup(observed.entries, "a").head().value == 2,
          lookup(observed.entries, "b").length() == 0,
        }),
        inspect,
      })

  /// Edge case: fetching an absent key returns Miss and leaves cache entries untouched.
  run missPreservesOrderTest =
    init
      // Step 1: Store "a".
      .then(store("a", 1))
      // Step 2: Fetch absent key "c".
      .then(fetch("c"))
      .then(all {
        assert(and {
          observed.lastRead == Miss,
          observed.entries.length() == 1,
          lookup(observed.entries, "a").length() == 1,
        }),
        inspect,
      })
}
"""

_CACHE_CONFTEST = """\
\"\"\"Driver for $contract_name.

TODO: Replace ``BoundedCache`` below with imports from your real cache implementation,
and update ``sources`` (and ``attest``) in ``quint-connect.json``.
\"\"\"

from collections import OrderedDict
from collections.abc import Callable

import pytest
from $driver_module import $class_name, Read, View

from pytest_quint_connect import HistoryContext


class BoundedCache:
    \"\"\"Minimal reference implementation — swap this for your production cache.\"\"\"

    def __init__(self, capacity: int, mutant: str | None = None) -> None:
        self.capacity = capacity
        self.mutant = mutant
        self.store: OrderedDict[str, int] = OrderedDict()

    def put_entry(self, key: str, value: int) -> None:
        if key in self.store:
            if self.mutant != "update-skips-refresh":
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


class StarterDriver($class_name):
    def __init__(self, context: HistoryContext) -> None:
        self.mutant = context.mutant
        self.cache = BoundedCache(2, mutant=self.mutant)
        self.last_read: Read = {"tag": "NoRead"}

    def init(self) -> None:
        self.cache = BoundedCache(2, mutant=self.mutant)
        self.last_read = {"tag": "NoRead"}

    def store(self, key: str, value: int) -> None:
        self.cache.put_entry(key, value)
        self.last_read = {"tag": "NoRead"}

    def fetch(self, key: str) -> None:
        found = self.cache.fetch_entry(key)
        self.last_read = {"tag": "Miss"} if found is None else {"tag": "Hit", "value": found}

    def inspect(self) -> None:
        pass

    def observe(self) -> View:
        # Read internal OrderedDict items directly (never via fetch_entry) so
        # observation is strictly side-effect-free and never alters recency.
        return {
            "entries": [{"key": k, "value": v} for k, v in self.cache.store.items()],
            "lastRead": self.last_read,
        }


@pytest.fixture
def quint_driver() -> Callable[[HistoryContext], StarterDriver]:
    return StarterDriver
"""

# ---------------------------------------------------------------------------
# Blueprint 4: monotonic-merge
# ---------------------------------------------------------------------------
_MERGE_QNT = """\
// =============================================================================
// Starter blueprint: monotonic-merge
//
// Models:  ReportAggregate (swap for your production shard/report reducer)
// Why:     Guarantees compatible shards accumulate monotonically (including
//          repeated shards for the same suite) while incompatible shards fail
//          atomically with zero leaked state.
// Covered: mergeShard (compatible + incompatible), inspect.
// Limits:  Two suite names ("alpha", "beta") and small positive counts (1, 2);
//          compatibility is modeled as a boolean flag rather than full schema diffing.
// Update:  Whenever merge compatibility rules or accumulation semantics change.
// =============================================================================

module $module {

  // ===========================================================================
  // 1. TYPES
  // ===========================================================================

  /// Action event recorded at every step so pytest-quint-connect can drive Python.
  type Event = { op: str, suite: str, count: int, compatible: bool }

  /// Observable aggregate state read back via observe().
  type View = {
    suites: Set[str],
    totalCases: int,
    lastAccepted: bool,
  }

  // ===========================================================================
  // 2. CONSTANTS
  // ===========================================================================

  /// Suite names explored during nondeterministic traces.
  pure val SUITES = Set("alpha", "beta")

  /// Positive per-shard case counts explored during nondeterministic traces.
  pure val COUNTS = Set(1, 2)

  // ===========================================================================
  // 3. PURE TRANSITION LOGIC
  // ===========================================================================

  /// Merge a compatible shard into the aggregate (adding its suite and count),
  /// or atomically reject an incompatible shard with zero partial mutation.
  pure def applyMergeShard(obs: View, suite: str, count: int, compatible: bool): View =
    if (compatible)
      {
        suites: obs.suites.union(Set(suite)),
        totalCases: obs.totalCases + count,
        lastAccepted: true,
      }
    else
      { ...obs, lastAccepted: false }

  // ===========================================================================
  // 4. STATE
  // ===========================================================================

  /// Most recent action dispatched to the driver.
  var event: Event

  /// Publicly observable aggregate suites, total cases, and last acceptance flag.
  var observed: View

  // ===========================================================================
  // 5. ACTIONS
  // ===========================================================================

  /// Initialize a fresh empty aggregate.
  action init = all {
    event' = { op: "init", suite: "", count: 0, compatible: true },
    observed' = { suites: Set(), totalCases: 0, lastAccepted: true },
  }

  /// Drives ReportAggregate.merge_shard(suite, count, compatible).
  action mergeShard(suite: str, count: int, compatible: bool): bool = all {
    event' = { op: "mergeShard", suite: suite, count: count, compatible: compatible },
    observed' = applyMergeShard(observed, suite, count, compatible),
  }

  /// Read-only observation step (no state mutation).
  action inspect = all {
    event' = { op: "inspect", suite: "", count: 0, compatible: true },
    observed' = observed,
  }

  // ===========================================================================
  // 6. EXPLORATION (STEP) & INVARIANT
  // ===========================================================================

  /// Nondeterministic step exploring compatible and incompatible shard merges.
  action step = {
    nondet suite = SUITES.oneOf()
    nondet count = COUNTS.oneOf()
    nondet compatible = Set(true, false).oneOf()
    any {
      mergeShard(suite, count, compatible),
      inspect,
    }
  }

  // @invariant
  /// Case totals stay non-negative, cover at least one case per merged suite,
  /// and remain zero whenever no suites have been accepted.
  val atomicMerge = and {
    observed.totalCases >= 0,
    observed.totalCases >= observed.suites.size(),
    observed.suites.size() != 0 or observed.totalCases == 0,
  }

  // ===========================================================================
  // 7. WITNESSES (DISASTER STORIES)
  // ===========================================================================

  /// Happy path: compatible shards from distinct suites merge cleanly.
  run compatibleShardsMergeTest =
    init
      // Step 1: Merge compatible shard from "alpha" (1 case).
      .then(mergeShard("alpha", 1, true))
      // Step 2: Merge compatible shard from "beta" (2 cases).
      .then(mergeShard("beta", 2, true))
      .then(all {
        assert(and {
          observed.suites == Set("alpha", "beta"),
          observed.totalCases == 3,
          observed.lastAccepted,
        }),
        inspect,
      })

  /// Disaster story (paired with mutant `drops-repeat-count`):
  /// A second compatible shard for an already-seen suite must still add its cases.
  run repeatedSuiteAccumulatesCasesTest =
    init
      // Step 1: Merge first compatible shard for "alpha" (1 case).
      .then(mergeShard("alpha", 1, true))
      // Step 2: Merge second compatible shard for "alpha" (2 cases).
      .then(mergeShard("alpha", 2, true))
      .then(all {
        assert(and {
          observed.suites == Set("alpha"),
          observed.totalCases == 3,
          observed.lastAccepted,
        }),
        inspect,
      })

  /// Disaster story (paired with mutant `leaks-before-reject`):
  /// Rejecting an incompatible shard must not leak its suite name or case count.
  run incompatibleShardLeavesAggregateUntouchedTest =
    init
      // Step 1: Merge compatible shard for "alpha" (1 case).
      .then(mergeShard("alpha", 1, true))
      // Step 2: Attempt to merge an incompatible shard for "beta" (2 cases).
      .then(mergeShard("beta", 2, false))
      .then(all {
        assert(and {
          observed.suites == Set("alpha"),
          observed.totalCases == 1,
          not(observed.lastAccepted),
        }),
        inspect,
      })
}
"""

_MERGE_CONFTEST = """\
\"\"\"Driver for $contract_name.

TODO: Replace ``ReportAggregate`` below with imports from your real merge/reducer module,
and update ``sources`` (and ``attest``) in ``quint-connect.json``.
\"\"\"

from collections.abc import Callable

import pytest
from $driver_module import $class_name, View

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


class StarterDriver($class_name):
    def __init__(self, context: HistoryContext) -> None:
        self.mutant = context.mutant
        self.agg = ReportAggregate(mutant=self.mutant)

    def init(self) -> None:
        self.agg = ReportAggregate(mutant=self.mutant)

    def merge_shard(self, suite: str, count: int, compatible: bool) -> None:
        self.agg.merge_shard(suite, count, compatible)

    def inspect(self) -> None:
        pass

    def observe(self) -> View:
        # Read-only copy of aggregate state.
        return {
            "suites": set(self.agg.suites),
            "totalCases": self.agg.total_cases,
            "lastAccepted": self.agg.last_accepted,
        }


@pytest.fixture
def quint_driver() -> Callable[[HistoryContext], StarterDriver]:
    return StarterDriver
"""

# ---------------------------------------------------------------------------
# Blueprint 5: quota-ledger
# ---------------------------------------------------------------------------
_QUOTA_QNT = """\
// =============================================================================
// Starter blueprint: quota-ledger
//
// Models:  QuotaLedger (swap for your production billing / quota / rate-limit ledger)
// Why:     Guarantees strict budget conservation (available + reserved + spent ==
//          TOTAL_BUDGET) and prevents overdrafts or phantom balance inflation.
// Covered: reserve, commit, release, inspect.
// Limits:  Single account with TOTAL_BUDGET = 5 and discrete amounts {1, 2, 3};
//          no multi-account transfers, refunds of spent balance, or currency rounding.
// Update:  Whenever reservation, commit, release, or overdraft rules change.
// =============================================================================

module $module {

  // ===========================================================================
  // 1. TYPES
  // ===========================================================================

  /// Action event recorded at every step so pytest-quint-connect can drive Python.
  type Event = { op: str, amount: int }

  /// Observable balance buckets read back from the ledger via observe().
  type View = {
    available: int,
    reserved: int,
    spent: int,
    lastAccepted: bool,
  }

  // ===========================================================================
  // 2. CONSTANTS
  // ===========================================================================

  /// Fixed total budget conserved across available, reserved, and spent.
  pure val TOTAL_BUDGET = 5

  /// Transfer amounts explored during nondeterministic traces.
  pure val AMOUNTS = Set(1, 2, 3)

  // ===========================================================================
  // 3. PURE TRANSITION LOGIC
  // ===========================================================================

  /// Hold `amount` from available into reserved; refuse overdrafts or non-positive amounts.
  pure def applyReserve(obs: View, amount: int): View =
    if (amount > 0 and obs.available >= amount)
      {
        available: obs.available - amount,
        reserved: obs.reserved + amount,
        spent: obs.spent,
        lastAccepted: true,
      }
    else
      { ...obs, lastAccepted: false }

  /// Convert `amount` from reserved into permanently spent; refuse if reserved < amount.
  pure def applyCommit(obs: View, amount: int): View =
    if (amount > 0 and obs.reserved >= amount)
      {
        available: obs.available,
        reserved: obs.reserved - amount,
        spent: obs.spent + amount,
        lastAccepted: true,
      }
    else
      { ...obs, lastAccepted: false }

  /// Return unspent `amount` from reserved back to available; refuse over-release.
  pure def applyRelease(obs: View, amount: int): View =
    if (amount > 0 and obs.reserved >= amount)
      {
        available: obs.available + amount,
        reserved: obs.reserved - amount,
        spent: obs.spent,
        lastAccepted: true,
      }
    else
      { ...obs, lastAccepted: false }

  // ===========================================================================
  // 4. STATE
  // ===========================================================================

  /// Most recent action dispatched to the driver.
  var event: Event

  /// Publicly observable balance buckets and last acceptance flag.
  var observed: View

  // ===========================================================================
  // 5. ACTIONS
  // ===========================================================================

  /// Initialize a fresh ledger with TOTAL_BUDGET available and zero reserved/spent.
  action init = all {
    event' = { op: "init", amount: 0 },
    observed' = { available: TOTAL_BUDGET, reserved: 0, spent: 0, lastAccepted: true },
  }

  /// Drives QuotaLedger.reserve(amount).
  action reserve(amount: int): bool = all {
    event' = { op: "reserve", amount: amount },
    observed' = applyReserve(observed, amount),
  }

  /// Drives QuotaLedger.commit(amount).
  action commit(amount: int): bool = all {
    event' = { op: "commit", amount: amount },
    observed' = applyCommit(observed, amount),
  }

  /// Drives QuotaLedger.release(amount).
  action release(amount: int): bool = all {
    event' = { op: "release", amount: amount },
    observed' = applyRelease(observed, amount),
  }

  /// Read-only observation step (no state mutation).
  action inspect = all {
    event' = { op: "inspect", amount: 0 },
    observed' = observed,
  }

  // ===========================================================================
  // 6. EXPLORATION (STEP) & INVARIANT
  // ===========================================================================

  /// Nondeterministic step exploring reserve, commit, release, and inspect calls.
  action step = {
    nondet amount = AMOUNTS.oneOf()
    any {
      reserve(amount),
      commit(amount),
      release(amount),
      inspect,
    }
  }

  // @invariant
  /// Every bucket stays non-negative and total budget is strictly conserved.
  val budgetConserved = and {
    observed.available >= 0,
    observed.reserved >= 0,
    observed.spent >= 0,
    observed.available + observed.reserved + observed.spent == TOTAL_BUDGET,
  }

  // ===========================================================================
  // 7. WITNESSES (DISASTER STORIES)
  // ===========================================================================

  /// Disaster story (paired with mutant `commit-forgets-reserved`):
  /// Committing 2 of 3 reserved units must decrement reserved to 1 and leave available at 2.
  run reserveAndCommitTest =
    init
      // Step 1: Reserve 3 units from the initial budget of 5.
      .then(reserve(3))
      // Step 2: Commit 2 reserved units into spent.
      .then(commit(2))
      .then(all {
        assert(and {
          observed.available == 2,
          observed.reserved == 1,
          observed.spent == 2,
          observed.lastAccepted,
        }),
        inspect,
      })

  /// Happy path: releasing unspent reserved units returns them to available.
  run releaseRestoresBudgetTest =
    init
      // Step 1: Reserve 3 units.
      .then(reserve(3))
      // Step 2: Release 2 unused units back to available.
      .then(release(2))
      .then(all {
        assert(and {
          observed.available == 4,
          observed.reserved == 1,
          observed.spent == 0,
          observed.lastAccepted,
        }),
        inspect,
      })

  /// Disaster story (paired with mutant `allows-overdraft`):
  /// Reserving more than available must be refused without going negative.
  run overdraftRejectedTest =
    init
      // Step 1: Reserve 3 units, leaving only 2 available.
      .then(reserve(3))
      // Step 2: Attempt to reserve another 3 units -> must be refused.
      .then(reserve(3))
      .then(all {
        assert(and {
          observed.available == 2,
          observed.reserved == 3,
          observed.spent == 0,
          not(observed.lastAccepted),
        }),
        inspect,
      })

  /// Disaster story (paired with mutant `release-allows-overrelease`):
  /// Releasing more than reserved must be refused so available cannot exceed TOTAL_BUDGET.
  run overReleaseRejectedTest =
    init
      // Step 1: Reserve 2 units (available=3, reserved=2).
      .then(reserve(2))
      // Step 2: Attempt to release 3 units -> must be refused.
      .then(release(3))
      .then(all {
        assert(and {
          observed.available == 3,
          observed.reserved == 2,
          observed.spent == 0,
          not(observed.lastAccepted),
        }),
        inspect,
      })
}
"""

_QUOTA_CONFTEST = """\
\"\"\"Driver for $contract_name.

TODO: Replace ``QuotaLedger`` below with imports from your real quota/billing module,
and update ``sources`` (and ``attest``) in ``quint-connect.json``.
\"\"\"

from collections.abc import Callable

import pytest
from $driver_module import $class_name, View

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
        if amount <= 0 or (self.mutant != "release-allows-overrelease" and self.reserved < amount):
            self.last_accepted = False
            return
        self.reserved -= amount
        self.available += amount
        self.last_accepted = True


class StarterDriver($class_name):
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
        # Read-only snapshot of all three balance buckets.
        return {
            "available": self.ledger.available,
            "reserved": self.ledger.reserved,
            "spent": self.ledger.spent,
            "lastAccepted": self.ledger.last_accepted,
        }


@pytest.fixture
def quint_driver() -> Callable[[HistoryContext], StarterDriver]:
    return StarterDriver
"""


BLUEPRINTS: Mapping[str, Blueprint] = MappingProxyType(
    {
        "fenced-lease": Blueprint(
            name="fenced-lease",
            summary="Worker claim, lease expiry, reaper reclaim, and fenced commit/renew",
            invariant="fencedAuthority",
            actions=MappingProxyType(
                {
                    "init": "Fresh claimable row with no owner",
                    "claim": "Acquire row and issue a monotonic fencing token",
                    "expire": "Mark the current owner's lease expired",
                    "reclaim": "Reaper returns an expired row to READY and clears authority",
                    "commit": "Fenced terminal write with last or previous token",
                    "renew": "Fenced lease renewal with last or previous token",
                    "inspect": "Read current row state without mutating it",
                }
            ),
            witnesses=(
                "currentOwnerCommitsTest",
                "reapedOwnerCannotCommitTest",
                "supersededOwnerCannotCommitTest",
                "supersededOwnerCannotRenewTest",
                "liveLeaseBlocksReclaimTest",
            ),
            mutants=(
                Mutant(
                    name="reap-keeps-token",
                    description="reclaim() returns the row to READY without clearing owner_token",
                ),
                Mutant(
                    name="reaper-ignores-live-lease",
                    description="reclaim() takes a claimed row even while its lease is still live",
                ),
                Mutant(
                    name="unfenced-commit",
                    description="commit() ignores the fencing token and accepts any caller while CLAIMED",
                ),
                Mutant(
                    name="unfenced-renew",
                    description="renew() ignores the fencing token and extends the lease for a superseded caller",
                ),
            ),
            bounds=Bounds(seed=7, max_samples=200, max_steps=10, n_traces=24),
            limits=(
                "Single row, logical lease flag, and two-generation token memory (latest + previous); "
                "swap LeaseRow in conftest.py for production storage.",
            ),
            model_qnt=_FENCED_LEASE_QNT,
            conftest_py=_FENCED_LEASE_CONFTEST,
        ),
        "idempotent-outbox": Blueprint(
            name="idempotent-outbox",
            summary="Enqueue, dispatch, ack, timeout/retry, and dead-letter with at-most-once effects",
            invariant="atMostOnceEffect",
            actions=MappingProxyType(
                {
                    "init": "Fresh empty outbox slot",
                    "enqueue": "Insert a pending delivery item",
                    "dispatch": "Move a pending item in-flight and increment attempts",
                    "ack": "Confirm delivery and record the external side effect once",
                    "timeout": "Return an in-flight item to PENDING or DEAD after max attempts",
                    "inspect": "Read current outbox state and external effect count",
                }
            ),
            witnesses=(
                "enqueueDispatchAckTest",
                "retryAfterTimeoutDeliversOnceTest",
                "duplicateAckRejectedTest",
                "exhaustedRetriesDeadLetterTest",
            ),
            mutants=(
                Mutant(
                    name="duplicate-effect-on-ack",
                    description="ack() on an already-delivered item triggers a second external effect",
                ),
                Mutant(
                    name="ack-skips-effect",
                    description="ack() marks DELIVERED without executing the external side effect",
                ),
                Mutant(
                    name="retries-past-max-attempts",
                    description="timeout() returns an exhausted item to PENDING instead of DEAD and allows extra retries",
                ),
            ),
            bounds=Bounds(seed=7, max_samples=200, max_steps=14, n_traces=40),
            limits=("Single outbox item with MAX_ATTEMPTS=2; swap OutboxItem in conftest.py for production outbox.",),
            model_qnt=_OUTBOX_QNT,
            conftest_py=_OUTBOX_CONFTEST,
        ),
        "bounded-cache": Blueprint(
            name="bounded-cache",
            summary="Capacity-bounded LRU cache with recency refresh and eviction",
            invariant="withinCapacity",
            actions=MappingProxyType(
                {
                    "init": "Fresh empty cache of capacity 2",
                    "store": "Insert or update key, refreshing recency and evicting LRU if full",
                    "fetch": "Look up key and refresh recency on hit",
                    "inspect": "Read ordered cache entries and last read result",
                }
            ),
            witnesses=(
                "evictsLeastRecentlyUsedTest",
                "updateRefreshesRecencyTest",
                "missPreservesOrderTest",
            ),
            mutants=(
                Mutant(
                    name="stale-read",
                    description="fetch() returns the cached value without refreshing recency",
                ),
                Mutant(
                    name="evicts-newest",
                    description="store() evicts the most-recently-used entry instead of least-recently-used",
                ),
                Mutant(
                    name="update-skips-refresh",
                    description="store() updates an existing key in place without refreshing its recency",
                ),
            ),
            bounds=Bounds(seed=7, max_samples=200, max_steps=10, n_traces=24),
            limits=("Capacity 2 over three keys; swap BoundedCache in conftest.py for production cache.",),
            model_qnt=_CACHE_QNT,
            conftest_py=_CACHE_CONFTEST,
        ),
        "monotonic-merge": Blueprint(
            name="monotonic-merge",
            summary="Shard/report aggregation with atomic rejection of incompatible inputs",
            invariant="atomicMerge",
            actions=MappingProxyType(
                {
                    "init": "Fresh empty aggregate",
                    "mergeShard": "Merge a compatible shard or atomically reject an incompatible one",
                    "inspect": "Read aggregate suites, case total, and last acceptance flag",
                }
            ),
            witnesses=(
                "compatibleShardsMergeTest",
                "repeatedSuiteAccumulatesCasesTest",
                "incompatibleShardLeavesAggregateUntouchedTest",
            ),
            mutants=(
                Mutant(
                    name="leaks-before-reject",
                    description="merge_shard() adds the suite before rejecting an incompatible shard",
                ),
                Mutant(
                    name="drops-repeat-count",
                    description="merge_shard() ignores case count when merging a second shard for an existing suite",
                ),
            ),
            bounds=Bounds(seed=7, max_samples=200, max_steps=8, n_traces=20),
            limits=("Two suite names and bounded counts; swap ReportAggregate in conftest.py for production merger.",),
            model_qnt=_MERGE_QNT,
            conftest_py=_MERGE_CONFTEST,
        ),
        "quota-ledger": Blueprint(
            name="quota-ledger",
            summary="Budget/rate-limit reserve, commit, and release with conservation invariant",
            invariant="budgetConserved",
            actions=MappingProxyType(
                {
                    "init": "Fresh ledger with total budget 5",
                    "reserve": "Hold budget from available into reserved if sufficient",
                    "commit": "Convert reserved budget into permanently spent budget",
                    "release": "Return unspent reserved budget back to available",
                    "inspect": "Read available, reserved, spent, and acceptance state",
                }
            ),
            witnesses=(
                "reserveAndCommitTest",
                "releaseRestoresBudgetTest",
                "overdraftRejectedTest",
                "overReleaseRejectedTest",
            ),
            mutants=(
                Mutant(
                    name="commit-forgets-reserved",
                    description="commit() increments spent without decrementing reserved, breaking conservation",
                ),
                Mutant(
                    name="allows-overdraft",
                    description="reserve() permits negative available balance when amount exceeds available",
                ),
                Mutant(
                    name="release-allows-overrelease",
                    description="release() ignores the reserved balance check, inflating available above total budget",
                ),
            ),
            bounds=Bounds(seed=7, max_samples=200, max_steps=10, n_traces=20),
            limits=("Single account with TOTAL_BUDGET=5; swap QuotaLedger in conftest.py for production ledger.",),
            model_qnt=_QUOTA_QNT,
            conftest_py=_QUOTA_CONFTEST,
        ),
    }
)
