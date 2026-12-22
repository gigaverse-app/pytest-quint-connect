"""Show a reader who does not know Quint what a model claims: a small diagram, a table and its scenarios.

Everything here is drawn from the receipt's ``views`` (:mod:`.views`), which holds what generated histories did.
An arrow or a row is therefore something that happened, never a rule, and the text beside it says so. Only reports
import this module: a test run records the facts and does not pay for drawing them.
"""

import re
import textwrap
from collections.abc import Iterable
from typing import Any

from .markdown import plural
from .markdown import text as prose

__all__ = ["describe", "words"]

# What a pull-request comment, about 760 pixels wide inside, shows at three quarters of its size or more.
MAX_WIDTH = 1000
MAX_STATES = 7
MAX_ARROWS = 12
# Steps between the same two states share one arrow; more than this belong in the table.
MAX_STEPS_ON_ARROW = 3
LINE = 24
MAX_LINES = 3
MAX_FACTS = 3
MAX_UNTRIED = 3
MAX_NAMED = 3
MAX_SCENARIOS = 20
MAX_SCENARIO_STEPS = 12

_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")
# Mermaid reads these unescaped inside a quoted label; every other character is written as an entity code,
# so receipt text can neither end the label nor inject markup or a code fence.
_PLAIN = re.compile(r"[A-Za-z0-9 _.,:=()'+-]")

_BLANK = (None, "")
# Keeps "is 546" on one line of a label.
_NARROW = "\N{NO-BREAK SPACE}"


def text(value: object) -> str:
    """Model names in Markdown. An author's sentence may hold `code`; a name with a backtick in it must not start any."""
    return prose(value).replace("`", "&#96;")


def words(name: object) -> str:
    """An identifier as words: ``awaiting_payment`` reads ``Awaiting payment``, ``noQuintTTL`` ``No quint TTL``.

    Anything that is not one identifier, such as a name a person already wrote with spaces, is left as it is.
    """
    written = str(name)
    if not _IDENTIFIER.fullmatch(written):
        return written
    if written.isupper() and len(written) > 3:
        # `RETRYABLE` and `IN_PROGRESS` are a naming convention; `TTL` is an abbreviation.
        written = written.lower()
    parts = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|_+", " ", written).split()
    sentence = " ".join(part if part.isupper() and len(part) > 1 else part.lower() for part in parts)
    return sentence[:1].upper() + sentence[1:]


def _lower(name: object) -> str:
    shown = words(name)
    return shown if shown[:2].isupper() else shown[:1].lower() + shown[1:]


def _value(value: object) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    return "none" if value in _BLANK else words(value)


def _step_name(step: dict[str, Any], fact: object) -> str:
    """``Give back``, or ``Give back (another Hold)`` when what moved this one was a step about another."""
    name = words(step.get("action"))
    return f"{name} (another {words(fact)})" if step.get("other") else name


def _condition(when: dict[str, list[Any]], lead: str = "if") -> str:
    """``if amount is 546``, ``if Event closed or offline``; nothing for a flag that was both."""
    parts = []
    for name, values in when.items():
        shown = name if name[:1].isupper() else _lower(name)
        if set(map(type, values)) == {bool}:
            if len(values) > 1:
                return ""
            parts.append(shown if values[0] else f"not {shown}")
        else:
            parts.append(f"{shown} is {' or '.join(_value(value) for value in values)}")
    return f"{lead} {' or '.join(parts)}" if parts else ""


class _Answers:
    """Which calls' answers are worth showing: an action that only ever answers "no" or nothing has none."""

    def __init__(self, views: dict[str, Any]) -> None:
        self.name = views.get("answer")
        self._speaks: set[object] = set()
        for lifecycle in views.get("lifecycles", []):
            for step in lifecycle.get("steps", []):
                self._note(step.get("action"), (outcome.get("answer") for outcome in step.get("outcomes", [])))
        for scenario in views.get("scenarios", []):
            for step in scenario.get("steps", []):
                self._note(step.get("action"), [step.get("answer")])

    def _note(self, action: object, answers: Iterable[object]) -> None:
        if any(answer not in _BLANK and answer is not False for answer in answers):
            self._speaks.add(action)

    def shown(self, action: object, answer: object) -> str:
        if self.name is None or answer in _BLANK or action not in self._speaks:
            return ""
        return f"{words(self.name)}: {_value(answer)}"


def _facts(changes: dict[str, Any]) -> list[str]:
    return [f"{words(name)}: {_value(value)}" for name, value in changes.items()]


def _outcome(outcome: dict[str, Any], state: object, answered: str) -> str:
    """What followed one step, as table text: the new state in bold, each fact it changed, and its answer."""
    parts = [f"**{text(_value(outcome.get('to')))}**"] if outcome.get("to") != state else []
    parts += [text(fact) for fact in _facts(outcome.get("changes", {}))]
    return ", ".join([*(parts or ["nothing changes"]), *([text(answered)] if answered else [])])


def _still(outcome: dict[str, Any], state: object) -> bool:
    return outcome.get("to") == state and not outcome.get("changes")


def _calls(outcomes: list[dict[str, Any]]) -> int:
    return sum(int(outcome.get("count", 0)) for outcome in outcomes)


def _split(outcomes: list[dict[str, Any]]) -> tuple[list[tuple[str, dict[str, Any]]], list[dict[str, Any]]]:
    """The outcomes a condition tells apart, with it, and those nothing the reader is shown explains."""
    told = [(_condition(outcome.get("when") or {}), outcome) for outcome in outcomes]
    return [(shown, one) for shown, one in told if shown], [one for shown, one in told if not shown]


def _followed(step: dict[str, Any], answers: _Answers) -> str:
    """Everything one action did in one state, one line per outcome, each after what told it from the others."""
    state, action, outcomes = step.get("from"), step.get("action"), step.get("outcomes", [])

    def line(outcome: dict[str, Any]) -> str:
        return _outcome(outcome, state, answers.shown(action, outcome.get("answer")))

    if len(outcomes) == 1:
        return f"→ {line(outcomes[0])}"
    explained, rest = _split(outcomes)
    lines = [f"{text(shown)} → {line(outcome)}" for shown, outcome in explained]
    otherwise = "otherwise " if explained else ""
    if len(rest) == 2 and len({(repr(one.get("to")), repr(one.get("answer"))) for one in rest}) == 1:
        # Two outcomes that differ by one more fact are one outcome in which that sometimes happened.
        fewer, more = sorted(rest, key=lambda one: len(one.get("changes", {})))
        extra = {k: v for k, v in more.get("changes", {}).items() if k not in fewer.get("changes", {})}
        if {**fewer.get("changes", {}), **extra} == more.get("changes", {}):
            also = f"in {more.get('count')} of {_calls(rest)} calls also {', '.join(_facts(extra))}"
            return "<br>".join([*lines, f"{otherwise}→ {line(fewer)}; {text(also)}"])
    if len(rest) == 1:
        lines.append(f"{otherwise}→ {line(rest[0])}")
    else:
        lines += [f"{otherwise}in {one.get('count')} of {_calls(rest)} calls → {line(one)}" for one in rest]
    return "<br>".join(lines)


def _untried(state: object, lifecycle: dict[str, Any], actions: list[str]) -> list[str]:
    """The steps no history took in this state, and those none took in it while some other fact held as it once did.

    A step missing here reads as one that was tried, so what does not fit is counted, never dropped.
    """
    steps, about = lifecycle.get("steps", []), {*lifecycle.get("about", [])}
    concern = about | {
        step.get("action")
        for step in steps
        if not all(_still(outcome, step.get("from")) for outcome in step.get("outcomes", []))
    }
    here = [step for step in steps if step.get("from") == state and not step.get("other")]
    tried = {step.get("action") for step in here}
    never = [words(name) for name in actions if name in concern and name not in tried]
    # When steps name the one they are about, one about something else was not missing here. A fact of the whole
    # model has no such steps: each could have changed it, also one that never did.
    if not about:
        # The initial action is in no step: it only ever begins a history.
        elsewhere = {step.get("action") for step in steps} - concern - tried
        others = [words(name) for name in actions if name in elsewhere]
        fact = words(lifecycle.get("name"))
        many = (
            [f"{'and ' if never else ''}{len(others)} steps that never changed this {fact} anywhere"]
            if len(others) > MAX_NAMED
            else []
        )
        never += many or others
    missed: dict[tuple[str, Any], dict[str, None]] = {}
    for step in here:
        for name, values in (step.get("untried") or {}).items():
            for value in values if not about or step.get("action") in concern else []:
                missed.setdefault((name, value), {})[words(step.get("action"))] = None
    # Facts that go together, such as "not let in" and "no mail sent", leave out the same steps: one line for both.
    distinct: dict[tuple[str, ...], dict[str, list[Any]]] = {}
    for (name, value), names in missed.items():
        distinct.setdefault(tuple(names), {}).setdefault(name, []).append(value)
    lines = [", ".join(never)] if never else []
    lines += [f"{_condition(when, 'while')}: {', '.join(names)}" for names, when in distinct.items()][:MAX_UNTRIED]
    return lines + ([f"and {len(distinct) - MAX_UNTRIED} more"] if len(distinct) > MAX_UNTRIED else [])


def _unmoved(step: dict[str, Any], answers: _Answers) -> str:
    """An action that changed nothing here, with what it answered: ``Reserve (Checkout: Sold out)``."""
    name, action = text(words(step.get("action"))), step.get("action")
    explained, rest = _split(step.get("outcomes", []))
    said = {shown: answers.shown(action, outcome.get("answer")) for shown, outcome in explained}
    others = list(dict.fromkeys(shown for one in rest if (shown := answers.shown(action, one.get("answer")))))
    if others:
        # "Checkout: Sold out or Reserved" names the answer once.
        others = [others[0] + "".join(f" or {one.partition(': ')[2]}" for one in others[1:])]
    elif rest:
        others = [""]
    if len({*said.values(), *others}) == 1:
        details = [next(iter({*said.values(), *others}))]
    else:
        prefix = "otherwise " if said else ""
        details = [f"{shown}, {answer}" if answer else shown for shown, answer in said.items()]
        details += [f"{prefix}{others[0]}"] if any(others) else []
    detail = "; ".join(part for part in details if part)
    return f"{name} ({text(detail)})" if detail else name


def _table(lifecycle: dict[str, Any], actions: list[str], answers: _Answers) -> list[str]:
    """What each step did in each state, the steps that left it alone, and the steps no history took there."""
    steps, fact = lifecycle.get("steps", []), lifecycle.get("name")
    lines = [f"| While {text(words(fact))} is | Step | What followed |", "| :-- | :-- | :-- |"]
    for state in lifecycle.get("states", []):
        value = state.get("value")
        taken = [step for step in steps if step.get("from") == value]
        moved = [step for step in taken if not all(_still(outcome, value) for outcome in step.get("outcomes", []))]
        # Steps that leave this state come first.
        moved.sort(key=lambda step: all(outcome.get("to") == value for outcome in step.get("outcomes", [])))
        rows = [(f"**{text(_step_name(step, fact))}**", _followed(step, answers)) for step in moved]
        if still := [_unmoved(step, answers) for step in taken if step not in moved]:
            rows.append((f"*No change to this {text(words(fact))}*", ", ".join(still)))
        if never := _untried(value, lifecycle, actions):
            rows.append(("*Never tried here*", "<br>".join(map(text, never))))
        for index, (name, followed) in enumerate(rows or [("*No later step*", "")]):
            lines.append(f"| {f'**{text(_value(value))}**' if index == 0 else ''} | {name} | {followed} |")
    return [*lines, ""]


def _escaped(line: str) -> str:
    return "".join(char if _PLAIN.fullmatch(char) else f"#{ord(char)};" for char in line)


def _wrapped(label: str) -> list[str]:
    """``label`` over lines short enough for an arrow or a box; a longer one ends in an ellipsis."""
    return textwrap.wrap(label, LINE, max_lines=MAX_LINES, placeholder="…") or [""]


class _Diagram:
    """The lifecycle's states as boxes and the steps that move between them as arrows."""

    def __init__(self, lifecycle: dict[str, Any]) -> None:
        self.states = [state.get("value") for state in lifecycle.get("states", [])]
        self.boxes = [_wrapped(_value(state.get("value"))) for state in lifecycle.get("states", [])]
        for box, state in zip(self.boxes, lifecycle.get("states", []), strict=True):
            box += [line for fact in self._always(state, lifecycle)[:MAX_FACTS] for line in _wrapped(fact)]
        self.begins = [
            (
                self.states.index(begin.get("value")),
                [line for action in begin.get("actions", []) for line in _wrapped(words(action))],
            )
            for begin in lifecycle.get("begins", [])
            if begin.get("value") in self.states
        ]
        steps: dict[tuple[int, int], list[str]] = {}
        for step in lifecycle.get("steps", []):
            for to in dict.fromkeys(outcome.get("to") for outcome in step.get("outcomes", [])):
                if to != step.get("from") and to in self.states and step.get("from") in self.states:
                    pair = (self.states.index(step.get("from")), self.states.index(to))
                    steps.setdefault(pair, []).append(self._step(step, to, lifecycle.get("name")))
        self.arrows = {pair: self._label(labels) for pair, labels in steps.items()}

    @staticmethod
    def _always(state: dict[str, Any], lifecycle: dict[str, Any]) -> list[str]:
        """The facts that held whenever an element was in ``state``, unless they held in every other state too."""
        shown = []
        for name, values in state.get("facts", {}).items():
            everywhere = {repr(other.get("facts", {}).get(name)) for other in lifecycle.get("states", [])}
            if len(values) == 1 and len(everywhere) > 1:
                shown.append(f"{words(name)}: {_value(values[0])}")
        return shown

    @staticmethod
    def _step(step: dict[str, Any], to: object, fact: object) -> str:
        name, outcomes = _step_name(step, fact), step.get("outcomes", [])
        here = [outcome for outcome in outcomes if outcome.get("to") == to]
        if len(here) == len(outcomes):
            return name
        explained, rest = _split(outcomes)
        if len(here) == 1 and (shown := next((shown for shown, outcome in explained if outcome is here[0]), "")):
            return f"{name}, {shown.replace(' is ', f' is{_NARROW}')}"
        if any(outcome.get("to") != to for outcome in rest):
            return f"{name}, in {_calls(here)} of {_calls(outcomes)} calls"
        return f"{name}, otherwise"

    @staticmethod
    def _label(labels: list[str]) -> list[str]:
        bullet = "• " if len(labels) > 1 else ""
        shown = [line for label in labels[:MAX_STEPS_ON_ARROW] for line in _wrapped(bullet + label)]
        return [*shown, f"and {len(labels) - MAX_STEPS_ON_ARROW} more"] if len(labels) > MAX_STEPS_ON_ARROW else shown

    def _ranks(self) -> list[list[int]]:
        """The states in the columns Mermaid lays them out in: each one after everything that leads to it.

        An arrow back to a state already on the way there does not push it further along.
        """
        rank = dict.fromkeys(range(len(self.states)), 0)
        done: set[int] = set()

        def place(state: int, path: tuple[int, ...]) -> None:
            for start, to in self.arrows:
                if start == state and to not in path:
                    rank[to] = max(rank[to], rank[state] + 1)
                    if to not in done or rank[to] == rank[state] + 1:
                        place(to, (*path, to))
            done.add(state)

        for index in dict.fromkeys([*(index for index, _ in self.begins), *rank]):
            if index not in done:
                place(index, (index,))
        return [[index for index in rank if rank[index] == column] for column in range(max(rank.values()) + 1)]

    def _width(self, direction: str) -> int:
        """About how wide GitHub draws this, in pixels, as measured with its Mermaid (12.3.0) and settings.

        Text takes up to 8 for each character. A box is at least 120 wide inside 30 of padding and wraps its text at
        spaces; boxes side by side are 40 apart; an arrow is its label and 72 more; the whole has a margin of 48.
        """

        def wide(lines: list[str]) -> int:
            return 8 * max((len(line) for line in lines), default=0)

        def box(index: int) -> int:
            return 30 + max(120, wide([word for line in self.boxes[index] for word in line.split()]))

        ranks = self._ranks()
        place = {index: number for number, rank in enumerate(ranks) for index in rank}
        if direction == "TB":
            # An arrow that passes other boxes, or leads back, needs a lane of its own beside them.
            lanes = [wide(label) + 40 for (start, to), label in self.arrows.items() if place[to] != place[start] + 1]
            return 96 + max(sum(map(box, rank)) + 40 * (len(rank) - 1) for rank in ranks) + sum(lanes)
        arrows = [
            max((wide(label) for (start, _), label in self.arrows.items() if start in rank), default=0) + 72
            for rank in ranks[:-1]
        ]
        begins = 32 + 72 + max((wide(label) for _, label in self.begins), default=0) if self.begins else 0
        return 96 + sum(max(map(box, rank)) for rank in ranks) + sum(arrows) + begins

    def refused(self) -> str | None:
        """Why this is not drawn, in one clause; None when it stays readable."""
        if not self.arrows:
            return "no step moved it from one state to another"
        if len(self.states) > MAX_STATES:
            return f"{len(self.states)} states are too many to follow in one picture"
        if len(self.arrows) > min(MAX_ARROWS, 2 * len(self.states)):
            return f"{len(self.arrows)} arrows between {len(self.states)} states would tangle"
        if min(self._width("LR"), self._width("TB")) > MAX_WIDTH:
            return "its labels are too wide to stay readable"
        return None

    def mermaid(self) -> list[str]:
        direction = "LR" if self._width("LR") <= MAX_WIDTH else "TB"
        lines = [f"flowchart {direction}"]
        for index, box in enumerate(self.boxes):
            shown = "<br>".join([f"<b>{_escaped(box[0])}</b>", *map(_escaped, box[1:])])
            lines.append(f'  s{index}("{shown}")')
        for number, (index, label) in enumerate(self.begins):
            lines.append(f"  b{number}(( )) -->{self._quoted(label)} s{index}")
        lines += [f"  s{start} -->{self._quoted(label)} s{to}" for (start, to), label in self.arrows.items()]
        return ["```mermaid", *lines, "```", ""]

    @staticmethod
    def _quoted(label: list[str]) -> str:
        return f'|"{"<br>".join(map(_escaped, label))}"|' if label else ""


def _dead_ends(lifecycle: dict[str, Any]) -> str:
    """The states no history left, with how many later steps had the chance: not proof that none ever can."""
    shown = []
    for state in lifecycle.get("states", []):
        value = state.get("value")
        outcomes = [
            outcome
            for step in lifecycle.get("steps", [])
            if step.get("from") == value
            for outcome in step.get("outcomes", [])
        ]
        if outcomes and all(outcome.get("to") == value for outcome in outcomes):
            later = sum(int(outcome.get("count", 0)) for outcome in outcomes)
            shown.append(f"**{text(_value(value))}** ({plural(later, 'later step')})")
    return f" No history left {' or '.join(shown)}." if shown else ""


def _lifecycle(lifecycle: dict[str, Any], histories: str, actions: list[str], answers: _Answers) -> list[str]:
    name = text(words(lifecycle.get("name")))
    if "too_many" in lifecycle:
        return [
            f"**{name}** is not drawn: it took {lifecycle['too_many']} different values. A lifecycle needs a fact "
            "with a few named states.",
            "",
        ]
    diagram = _Diagram(lifecycle)
    refused = diagram.refused()
    caption = (
        f"An arrow is a step that moved it in at least one of the {histories} Quint generated, and a fact in a box "
        "held every time it was there. A missing arrow is something they never did, not proof that it cannot happen."
        if refused is None
        else f"Not drawn as a diagram, because {refused}. From the {histories} Quint generated."
    )
    return [
        f"**{name}: what moves it from state to state.** {caption}{_dead_ends(lifecycle)}",
        "",
        *(diagram.mermaid() if refused is None else []),
        *_table(lifecycle, actions, answers),
    ]


def _call(step: dict[str, Any]) -> str:
    """``**Report refund** (amount 200)``: a flag that is off and an empty field say nothing a reader needs."""
    about = step.get("about")
    given = [f"{_lower(about[0])} {_value(about[1])}"] if about else []
    given += [
        _lower(name) if value is True else f"{_lower(name)} {_value(value)}"
        for name, value in (step.get("arguments") or {}).items()
        if value is not False and value not in _BLANK
    ]
    return f"**{text(words(step.get('action')))}**" + (f" ({text(', '.join(given))})" if given else "")


def _changes(step: dict[str, Any], answers: _Answers) -> str:
    """What one step changed. Something new starts with no flags, counts or text worth telling, so those are left out."""
    shown = []
    for fact, element, before, after in step.get("changes", []):
        if before is None and not after:
            continue
        # "Ticket 0", but "Let in (buyer 0)": the second is a fact about something else.
        whose = "" if element is None else f" ({element})" if " " in str(element) else f" {_value(element)}"
        name = words(fact) + whose
        shown.append(text(f"{name}: {'' if before is None else f'{_value(before)} → '}{_value(after)}"))
    if step.get("more"):
        shown.append(f"and {step['more']} more")
    answered = answers.shown(step.get("action"), step.get("answer"))
    return "; ".join([*(shown or ["nothing changes"]), *([text(answered)] if answered else [])])


def _scenarios(scenarios: list[dict[str, Any]], answers: _Answers) -> list[str]:
    """Each witness as a story: its name in words, then its numbered steps and what each one changed."""
    if not scenarios:
        return []
    begins = {_changes(scenario["steps"][0], answers) for scenario in scenarios if scenario.get("steps")}
    begins.discard("nothing changes")
    shared = begins.pop() if len(begins) == 1 else None if begins else ""
    lines = ["**Scenarios the author wrote, step by step**" + (f". Each starts with {shared}." if shared else "."), ""]
    lines += ["| Scenario | Steps |", "| :-- | :-- |"]
    for scenario in scenarios[:MAX_SCENARIOS]:
        steps = list(scenario.get("steps", []))
        told = [f"0. starts with {_changes(steps[0], answers)}"] if shared is None and steps else []
        told += [
            f"{number}. {_call(step)} → {_changes(step, answers)}"
            for number, step in enumerate(steps[1 : MAX_SCENARIO_STEPS + 1], 1)
        ]
        if len(steps) - 1 > MAX_SCENARIO_STEPS:
            told.append(f"…and {plural(len(steps) - 1 - MAX_SCENARIO_STEPS, 'more step')} in the receipt")
        name = re.sub(r"(?<=.)Test$", "", str(scenario.get("name")))
        lines.append(f"| {text(words(name))} | {'<br>'.join(told)} |")
    lines.append("")
    if len(scenarios) > MAX_SCENARIOS:
        lines += [f"…and {plural(len(scenarios) - MAX_SCENARIOS, 'more scenario')} in the receipt.", ""]
    return lines


def describe(views: dict[str, Any], actions: list[str]) -> list[str]:
    """The Markdown for one contract's ``views``: each lifecycle, then the scenarios. ``actions`` gives the order."""
    answers = _Answers(views)
    histories = plural(int(views.get("histories", 0)), "history", "histories")
    lines: list[str] = []
    for lifecycle in views.get("lifecycles", []):
        lines += _lifecycle(lifecycle, histories, actions, answers)
    lines += _scenarios(views.get("scenarios", []), answers)
    if unknown := views.get("unknown"):
        names = ", ".join(text(name) for name in unknown)
        lines += [f"⚠️ No history had a value for {names}: check the path in the manifest's `views.facts`.", ""]
    return lines
