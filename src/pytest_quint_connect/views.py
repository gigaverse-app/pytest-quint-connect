"""What a model claims, taken from the histories Quint generated, for reports to show a reviewer.

A manifest's ``views`` names a few facts by where the model keeps them. From those this module reads two things.
Each witness becomes a scenario: every step, what it answered and which facts it changed. Each lifecycle follows
one fact, for every hold, job or row that has it: the states it takes, and what each step did in each state.

Everything here is an observation of generated histories, never a rule read from the model's source: a step no
history took is unknown, not forbidden. Nothing here is compared with the code, so it can never change a verdict.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Any

from .compare import plain, quint_text
from .contract import Contract
from .itf import QList, QMap, Record, State, Variant, load_trace
from .replay import Step, shown_arguments, steps

__all__ = ["views"]

Scalar = str | int | bool
# A fact's value per element of the list or map it is read from; the one key of a fact of the whole model is None.
Reading = dict[Scalar | None, Scalar]
# What told one outcome from the others: any of these arguments or facts having one of these values.
When = dict[str, list[Scalar]]

# A lifecycle fact that takes more values than this has no states a reader could follow.
MAX_VALUES = 12
MAX_CHANGES = 6

_MISSING = object()
_PART = re.compile(r"\.?([A-Za-z_]\w*)|(\[)")


class _Compound(str):
    """A record, collection or variant with a payload, as Quint writes it: one value to show, not one word to compare."""


def _scalar(value: object) -> Scalar:
    """A model value as a report shows it: a scalar as itself, a unit variant by its tag, the rest as Quint writes it."""
    shown = plain(value)
    if isinstance(shown, (str, int, bool)):
        return shown
    written = quint_text(shown)
    return written if isinstance(value, Variant) and value.is_unit else _Compound(written)


def _close(path: str, opened: int) -> int:
    """The index of the ``]`` that closes the ``[`` at ``opened``; the manifest already checked that there is one."""
    depth = 0
    for index in range(opened, len(path)):
        depth += {"[": 1, "]": -1}.get(path[index], 0)
        if depth == 0:
            return index
    raise ValueError(path)


def _read(path: str, state: State, element: object) -> object:
    """The value at ``path`` in ``state``: ``[]`` is this element, ``[2]`` a position, ``[other.path]`` what that holds."""
    value: object = state.values
    at = 0
    while at < len(path):
        found = _PART.match(path, at)
        if found is None:
            return _MISSING
        if found.group(1) is not None:
            key: object = found.group(1)
            at = found.end()
            if not isinstance(value, Mapping) or isinstance(value, QMap):
                return _MISSING
        else:
            closed = _close(path, found.start(2))
            inner = path[found.start(2) + 1 : closed]
            key = element if not inner else int(inner) if inner.isdigit() else _read(inner, state, element)
            at = closed + 1
            if isinstance(value, QList):
                if not isinstance(key, int) or not 0 <= key < len(value):
                    return _MISSING
                value = value[key]
                continue
            if not isinstance(value, QMap):
                return _MISSING
        if key is _MISSING or key not in value:
            return _MISSING
        value = value[key]
    return value


def _elements(path: str, state: State) -> list[object]:
    """The keys of the list or map ``path`` opens with ``[]``; ``[None]`` for a fact of the whole model."""
    head, bracket, _ = path.partition("[]")
    if not bracket:
        return [None]
    # In `observed.fined[holds[].reader]` the elements are those of `holds`, the innermost collection.
    collection = _read(head.rpartition("[")[2], state, None)
    if isinstance(collection, QList):
        return list(range(len(collection)))
    return list(collection) if isinstance(collection, QMap) else []


def _owners(path: str, state: State) -> dict[Scalar | None, Scalar]:
    """Whose fact each element's value really is, when ``path`` reads it through a pointer.

    In ``fined[holds[].reader]`` two holds of one reader share one value: "reader 0", not "hold 0" and "hold 1".
    """
    opened = path.find("[")
    pointer = path[opened + 1 : _close(path, opened)] if opened >= 0 else ""
    if "[]" not in pointer:
        return {}
    kind = re.split(r"\W+", pointer.strip("[]"))[-1]
    return {key: f"{kind} {value}" for key, value in _reading(pointer, state).items()}


def _reading(path: str, state: State) -> Reading:
    found = ((element, _read(path, state, element)) for element in _elements(path, state))
    return {None if key is None else _scalar(key): _scalar(value) for key, value in found if value is not _MISSING}


@dataclass(frozen=True)
class _Taken:
    """One step of one history: what was called and every fact before and after it.

    ``carried`` is everything the event or picks held; ``arguments`` only what this action is seen to use.
    """

    action: str
    carried: dict[str, Scalar]
    arguments: dict[str, Scalar]
    before: dict[str, Reading]
    after: dict[str, Reading]
    owners: dict[str, dict[Scalar | None, Scalar]]


@dataclass
class _Outcome:
    """What one action did from one state: where it led, what else it changed, and every call that did so."""

    to: Scalar
    changes: dict[str, Scalar]
    answer: Scalar | None
    calls: list[dict[str, Scalar]] = field(default_factory=list)
    scenario: str | None = None


def _used(histories: list[list[Step]], contract: Contract) -> dict[str, set[str]]:
    """The event fields each action really uses: those that ever differ from the first state's event record.

    An event record holds every action's fields, so a call also carries fields that mean nothing to it. Quint does
    not say which are its own, but a field an action never sets keeps the value the initial event gave it.
    """
    used: dict[str, set[str]] = {}
    for history in histories:
        blank = history[0].args if contract.convention == "event" else Record()
        for step in history:
            names = used.setdefault(step.action, set())
            names |= {key for key, value in step.args.items() if key not in blank or blank[key] != value}
    return used


def _taken(
    history: list[Step], contract: Contract, used: dict[str, set[str]], parameters: Mapping[str, tuple[str, ...]] | None
) -> list[_Taken]:
    facts = contract.views.facts if contract.views else {}
    taken = []
    before: dict[str, Reading] = {name: {} for name in facts}
    for step in history:
        after = {name: _reading(path, step.state) for name, path in facts.items()}
        arguments, whole = shown_arguments(step, parameters, contract.convention)
        kept = {key: _scalar(value) for key, value in arguments.items() if not whole or key in used[step.action]}
        carried = {key: _scalar(value) for key, value in step.args.items()}
        owners = {name: _owners(path, step.state) for name, path in facts.items()}
        taken.append(_Taken(step.action, carried, kept, before, after, owners))
        before = after
    return taken


def _scenario(
    name: str, history: list[_Taken], answer: str | None, about: Mapping[str, dict[str, str]]
) -> dict[str, Any]:
    """One witness, step by step: each call, its answer, and each fact it changed as ``[fact, element, before, after]``.

    An element is named only in a history that has more than one, so a single hold is not "hold 0".
    """
    several = {fact for taken in history for fact, reading in taken.after.items() if len(reading) > 1}
    shown = []
    for index, taken in enumerate(history):
        changes: list[list[Any]] = []
        for fact, reading in taken.after.items():
            for element, value in reading.items():
                earlier = taken.before[fact].get(element)
                owner = taken.owners[fact].get(element, element) if fact in several else None
                change = [fact, owner, earlier, value]
                if fact != answer and earlier != value and change not in changes:
                    changes.append(change)
        arguments = dict(taken.arguments)
        entry: dict[str, Any] = {"action": taken.action, "arguments": arguments, "changes": changes[:MAX_CHANGES]}
        if known := [(fact, items[taken.action]) for fact, items in about.items() if taken.action in items]:
            # "hold 0", not "id 0": in another action the same argument may name a reader.
            fact, item = known[0]
            arguments.pop(item, None)
            entry["about"] = [fact, taken.carried[item]]
        if len(changes) > MAX_CHANGES:
            entry["more"] = len(changes) - MAX_CHANGES
        if answer is not None and index and None in taken.after[answer]:
            entry["answer"] = taken.after[answer][None]
        shown.append(entry)
    return {"name": name, "steps": shown}


def _names(argument: Scalar | None, element: Scalar | None) -> bool:
    """Whether a call's argument names ``element``. A flag never does, though Python finds ``False == 0``."""
    return not isinstance(argument, bool) and argument == element


def _about(fact: str, histories: Iterable[list[_Taken]]) -> dict[str, str]:
    """For each action, the argument that says which element it is about, when the histories show there is one.

    ``collect(id: 1)`` is about hold 1. The argument is found from the actions that changed this fact of one
    existing element, and must have been that element every time. Other actions with the same argument are about
    the same thing, except those that add elements: there is no element yet for theirs to name.
    """
    candidates: dict[str, set[str]] = {}
    carries: dict[str, set[str]] = {}
    adds: set[str] = set()
    for history in histories:
        for taken in history:
            before = taken.before[fact]
            carries.setdefault(taken.action, set()).update(taken.arguments)
            changed = [key for key, value in taken.after[fact].items() if key in before and before[key] != value]
            if any(key not in before for key in taken.after[fact]):
                adds.add(taken.action)
            if len(changed) == 1 and changed[0] is not None:
                named = {name for name, value in taken.carried.items() if _names(value, changed[0])}
                candidates[taken.action] = candidates.get(taken.action, named) & named
    names = [name for found in candidates.values() for name in found]
    if not names:
        return {}
    # `id` is the hold in every action that has it; another argument matches only by accident, in a few.
    item = max(sorted(set(names)), key=names.count)
    return {
        action: item
        for action, arguments in carries.items()
        if action not in adds and item in candidates.get(action, arguments)
    }


def _condition(outcome: _Outcome, among: list[_Outcome]) -> When:
    """What every call with this outcome had, and no call with another did; empty when a reader is shown no such thing.

    One argument or earlier fact with at most two values, or two of them of which each call had one: "if late or
    already fined". Values that calls merely happened to share with other outcomes are never offered as a rule, nor
    is a whole record or list: hardly two calls share one, so it separates any outcomes by accident.
    """
    others = [call for other in among if other is not outcome for call in other.calls]
    telling: When = {}
    for name in dict.fromkeys(name for call in outcome.calls for name in call):
        elsewhere = [call.get(name, _MISSING) for call in others]
        if _MISSING in elsewhere:
            continue
        values = list(
            dict.fromkeys(
                call[name]
                for call in outcome.calls
                if name in call and call[name] not in elsewhere and not isinstance(call[name], _Compound)
            )
        )
        if values and len(values) <= 2:
            telling[name] = values

    def told(names: tuple[str, ...]) -> list[int]:
        return [sum(call.get(name, _MISSING) in telling[name] for call in outcome.calls) for name in names]

    def every(names: tuple[str, ...]) -> bool:
        return all(any(call.get(name, _MISSING) in telling[name] for name in names) for call in outcome.calls)

    for names in combinations(telling, 1):
        if every(names):
            return {name: telling[name] for name in names}
    # Two conditions fit by chance more easily than one, so each has to explain more than a single call.
    for names in combinations(telling, 2):
        if every(names) and min(told(names)) > 1:
            return {name: telling[name] for name in names}
    return {}


def _decided_by(outcomes: list[_Outcome]) -> list[tuple[_Outcome, When]]:
    """The outcomes of one action from one state as a decision list: what told each from all those after it."""
    remaining = sorted(outcomes, key=lambda outcome: len(outcome.calls))
    decided: list[tuple[_Outcome, When]] = []
    while len(remaining) > 1:
        found = next(((outcome, when) for outcome in remaining if (when := _condition(outcome, remaining))), None)
        if found is None:
            break
        decided.append(found)
        remaining.remove(found[0])
    # The one left may have a condition of its own: "lease expired" says more than "otherwise".
    return decided + [(outcome, _condition(outcome, outcomes) if len(remaining) == 1 else {}) for outcome in remaining]


def _lifecycle(
    fact: str,
    shows: tuple[str, ...],
    answer: str | None,
    histories: list[tuple[str | None, list[_Taken]]],
    about: Mapping[str, str],
) -> dict[str, Any]:
    """Every value ``fact`` took, what held in it, and what each action did from it, for all elements together."""
    states: dict[Scalar, dict[str, dict[Scalar, None]]] = {}
    begins: dict[Scalar, dict[str, None]] = {}
    # Keyed by the state, the action, and whether the action was about another element, as when returning one
    # reader's book makes the next reader's hold ready.
    outcomes: dict[tuple[Scalar, str, bool], list[_Outcome]] = {}
    tried: dict[tuple[Scalar, str, bool], dict[str, dict[Scalar, None]]] = {}
    for scenario, history in histories:
        for index, taken in enumerate(history):
            for element, value in taken.after[fact].items():

                def held(readings: dict[str, Reading], name: str, element: Scalar | None = element) -> Scalar | None:
                    return readings[name].get(element, readings[name].get(None))

                item = about.get(taken.action)
                seen = states.setdefault(value, {name: {} for name in shows})
                other = item is not None and not _names(taken.carried.get(item), element)
                # A fact it shares with another element, such as its reader's, is not something done to this one.
                own = [name for name in shows if not other or element not in taken.owners[name]]
                if other and all(
                    taken.before[name].get(element, _MISSING) == taken.after[name].get(element, _MISSING)
                    for name in (fact, *own)
                ):
                    continue
                entered = taken.before[fact].get(element) != value
                for name in own:
                    known = held(taken.after, name)
                    # What an element that has since moved on shares with a newer one, such as its reader, says
                    # nothing about it: count a fact when the element enters the state or its own step sets it.
                    if known is not None and (entered or known != held(taken.before, name)):
                        seen[name][known] = None
                if element not in taken.before[fact]:
                    begins.setdefault(value, {})
                    if index:
                        begins[value][taken.action] = None
                    continue
                before = taken.before[fact][element]
                changes = {
                    name: after
                    for name in own
                    if (after := held(taken.after, name)) is not None and after != held(taken.before, name)
                }
                said = taken.after[answer].get(None) if answer is not None else None
                known_outcomes = outcomes.setdefault((before, taken.action, other), [])
                for name in shows:
                    if (earlier := held(taken.before, name)) is not None:
                        tried.setdefault((before, taken.action, other), {}).setdefault(name, {})[earlier] = None
                outcome = next(
                    (one for one in known_outcomes if (one.to, one.changes, one.answer) == (value, changes, said)), None
                )
                if outcome is None:
                    known_outcomes.append(outcome := _Outcome(value, changes, said))
                # Facts first: of two reasons that fit equally well, the one the author named is offered.
                call = {
                    name: earlier
                    for name in taken.before
                    if name not in (fact, answer) and (earlier := held(taken.before, name)) is not None
                }
                own_arguments = {name: given for name, given in taken.arguments.items() if name != item}
                outcome.calls.append(call | {k: v for k, v in own_arguments.items() if k not in call})
                outcome.scenario = outcome.scenario or scenario
    return {
        "name": fact,
        "about": sorted(about),
        "states": [
            {"value": value, "facts": {name: list(values) for name, values in seen.items()}}
            for value, seen in states.items()
        ],
        "begins": [{"value": value, "actions": list(actions)} for value, actions in begins.items()],
        "steps": [
            {
                "from": before,
                "action": action,
                **({"other": True} if other else {}),
                # What else was true in this state at some time, though never when this action was tried.
                "untried": {
                    name: missed
                    for name, values in tried.get((before, action, other), {}).items()
                    if (missed := [value for value in states[before][name] if value not in values])
                },
                "outcomes": [
                    {
                        "to": outcome.to,
                        "changes": outcome.changes,
                        "answer": outcome.answer,
                        "when": when,
                        "count": len(outcome.calls),
                        "scenario": outcome.scenario,
                    }
                    for outcome, when in _decided_by(group)
                ],
            }
            for (before, action, other), group in outcomes.items()
        ],
    }


def views(
    contract: Contract, traces: Mapping[str, Path], parameters: Mapping[str, tuple[str, ...]] | None
) -> dict[str, Any] | None:
    """The scenarios and lifecycles ``contract``'s manifest asks for; None when its manifest names no facts.

    ``traces`` are the generated histories by case id. They are read in that order, so one seed always gives
    the same result, on any shard of a run. A fact no history ever had is named in ``unknown``: a misspelled
    path must be visible, but it is a mistake in the picture, not in the contract.
    """
    if contract.views is None:
        return None
    replayed = {case: [step for step, _ in steps(load_trace(path), contract)] for case, path in traces.items()}
    used = _used(list(replayed.values()), contract)
    histories = {case: _taken(history, contract, used, parameters) for case, history in replayed.items()}
    held = {
        name for history in histories.values() for taken in history for name, reading in taken.after.items() if reading
    }
    witness = {f"witness-{name}": name for name in contract.witnesses}
    named = [(witness.get(case), history) for case, history in histories.items()]
    about = {fact: _about(fact, histories.values()) for fact in contract.views.lifecycles}
    lifecycles = []
    for fact, shows in contract.views.lifecycles.items():
        if fact not in held:
            continue
        lifecycle = _lifecycle(fact, shows, contract.views.answer, named, about[fact])
        if len(lifecycle["states"]) > MAX_VALUES:
            lifecycle = {"name": fact, "too_many": len(lifecycle["states"])}
        lifecycles.append(lifecycle)
    return {
        "histories": len(histories),
        "declared_arguments": parameters is not None,
        "answer": contract.views.answer,
        "unknown": [name for name in contract.views.facts if name not in held],
        "scenarios": [
            _scenario(name, histories[case], contract.views.answer, about)
            for case, name in witness.items()
            if case in histories
        ],
        "lifecycles": lifecycles,
    }
