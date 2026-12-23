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
MAX_NAMED = 3
MAX_SCENARIOS = 20
MAX_SCENARIO_STEPS = 12

_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")
# Mermaid reads these unescaped inside a quoted label; every other character is written as an entity code,
# so receipt text can neither end the label nor inject markup or a code fence.
_PLAIN = re.compile(r"[A-Za-z0-9 _.,:=()'+-]")

_BLANK = (None, "")
# Keeps "is 30" on one line of a label.
_NARROW = "\N{NO-BREAK SPACE}"


def text(value: object) -> str:
    """Model names in Markdown. An author's sentence may hold `code`; a name with a backtick in it must not start any."""
    return prose(value).replace("`", "&#96;")


def words(name: object) -> str:
    """An identifier as words: ``ready_for_pickup`` reads ``Ready for pickup``, ``noQuintTTL`` ``No quint TTL``.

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


def shown_value(value: object) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    return "none" if value in _BLANK else words(value)


def _step_name(step: dict[str, Any], fact: object) -> str:
    """``Give back``, or ``Give back (another Hold)`` when what moved this one was a step about another."""
    name = words(step.get("action"))
    return f"{name} (another {words(fact)})" if step.get("other") else name


def _condition(when: dict[str, list[Any]], lead: str = "if") -> str:
    """``if days is 30``, ``if Fined or late``; nothing for a flag that was both."""
    parts = []
    for name, values in when.items():
        shown = name if name[:1].isupper() else _lower(name)
        if set(map(type, values)) == {bool}:
            if len(values) > 1:
                return ""
            parts.append(shown if values[0] else f"not {shown}")
        else:
            parts.append(f"{shown} is {' or '.join(shown_value(value) for value in values)}")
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
        return f"{words(self.name)}: {shown_value(answer)}"


def _facts(changes: dict[str, Any]) -> list[str]:
    return [f"{words(name)}: {shown_value(value)}" for name, value in changes.items()]


def _outcome(outcome: dict[str, Any], state: object, answered: str) -> str:
    """What followed one step, as table text: the new state in bold, each fact it changed, and its answer."""
    parts = [f"**{text(shown_value(outcome.get('to')))}**"] if outcome.get("to") != state else []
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


def _concern(lifecycle: dict[str, Any]) -> set[object]:
    """The actions this fact is about: those that name one of its elements, and those that ever moved one."""
    return {*lifecycle.get("about", [])} | {
        step.get("action")
        for step in lifecycle.get("steps", [])
        if not all(_still(outcome, step.get("from")) for outcome in step.get("outcomes", []))
    }


def _never_tried(state: object, lifecycle: dict[str, Any], actions: list[str]) -> str:
    """The steps no history took in this state, as the Step column names them.

    A step missing here reads as one that was tried, so what does not fit is counted, never dropped.
    """
    steps, concern = lifecycle.get("steps", []), _concern(lifecycle)
    tried = {step.get("action") for step in steps if step.get("from") == state and not step.get("other")}

    def named(names: Iterable[str]) -> list[str]:
        return [f"**{text(words(name))}**" for name in names]

    never = named(name for name in actions if name in concern and name not in tried)
    # When steps name the one they are about, one about something else was not missing here. A fact of the whole
    # model has no such steps: each could have changed it, also one that never did.
    if not lifecycle.get("about"):
        # The initial action is in no step: it only ever begins a history.
        elsewhere = {step.get("action") for step in steps} - concern - tried
        others = [name for name in actions if name in elsewhere]
        if len(others) > MAX_NAMED:
            fact = text(words(lifecycle.get("name")))
            never.append(f"{'and ' if never else ''}{len(others)} steps that never changed this {fact} anywhere")
        else:
            never += named(others)
    return ", ".join(never)


def _gap(step: dict[str, Any], lifecycle: dict[str, Any]) -> str:
    """``*never tried while Fined*``: what else held at times in this state, but never when this step was taken."""
    if step.get("other") or (lifecycle.get("about") and step.get("action") not in _concern(lifecycle)):
        return ""
    shown = _condition(step.get("untried") or {}, "while")
    return f"*never tried {text(shown)}*" if shown else ""


def _unmoved(step: dict[str, Any], answers: _Answers, gap: str) -> str:
    """An action that changed nothing here, with what it answered: ``Request (Desk: Waiting)``."""
    name, action = text(words(step.get("action"))), step.get("action")
    explained, rest = _split(step.get("outcomes", []))
    said = {shown: answers.shown(action, outcome.get("answer")) for shown, outcome in explained}
    others = list(dict.fromkeys(shown for one in rest if (shown := answers.shown(action, one.get("answer")))))
    if others:
        # "Desk: Waiting or Ready for pickup" names the answer once.
        others = [others[0] + "".join(f" or {one.partition(': ')[2]}" for one in others[1:])]
    elif rest:
        others = [""]
    if len({*said.values(), *others}) == 1:
        details = [next(iter({*said.values(), *others}))]
    else:
        prefix = "otherwise " if said else ""
        details = [f"{shown}, {answer}" if answer else shown for shown, answer in said.items()]
        details += [f"{prefix}{others[0]}"] if any(others) else []
    detail = "; ".join([*(text(part) for part in details if part), *([gap] if gap else [])])
    return f"{name} ({detail})" if detail else name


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
        rows = [
            (
                f"**{text(_step_name(step, fact))}**",
                "<br>".join(filter(None, [_followed(step, answers), _gap(step, lifecycle)])),
            )
            for step in moved
        ]
        if still := [_unmoved(step, answers, _gap(step, lifecycle)) for step in taken if step not in moved]:
            rows.append((f"*No change to this {text(words(fact))}*", ", ".join(still)))
        if never := _never_tried(value, lifecycle, actions):
            rows.append((never, "*never tried here*"))
        for index, (name, followed) in enumerate(rows or [("*No later step*", "")]):
            lines.append(f"| {f'**{text(shown_value(value))}**' if index == 0 else ''} | {name} | {followed} |")
    return [*lines, ""]


def _escaped(line: str) -> str:
    return "".join(char if _PLAIN.fullmatch(char) else f"#{ord(char)};" for char in line)


def _wrapped(label: str, bullet: str = "") -> list[str]:
    """``label`` over lines short enough for an arrow or a box; a longer one ends in an ellipsis."""
    lines = textwrap.wrap(label, LINE - len(bullet), max_lines=MAX_LINES, placeholder="…") or [""]
    # Later lines start under the first one's text, not under its bullet.
    return [(_NARROW * 3 if bullet and number else bullet) + line for number, line in enumerate(lines)]


# Mermaid's arrow labels are bare gray boxes. These are padded, rounded tags. GitHub does not say which theme it
# draws, so the ground is worked out from the text: nearly black behind light text, nearly white behind dark. It
# must be solid, as the arrow passes behind it. Mermaid drops a style that contains ">".
_GROUND = "hsl(from currentColor 215 15% clamp(12, (50 - l) * 99, 96))"
_FLOWCHART = [
    "```mermaid",
    "---",
    "config:",
    f'  themeCSS: ".labelBkg{{padding:4px 10px;border-radius:8px;background:{_GROUND}!important;'
    "border:1px solid #7d859066}"
    '.edgeLabel,.edgeLabel p{background:transparent!important;text-align:left!important}"',
    "---",
]


class _Diagram:
    """The lifecycle's states as boxes and the steps that move between them as arrows."""

    def __init__(self, lifecycle: dict[str, Any]) -> None:
        self.states = [state.get("value") for state in lifecycle.get("states", [])]
        self.boxes = [_wrapped(shown_value(state.get("value"))) for state in lifecycle.get("states", [])]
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
                shown.append(f"{words(name)}: {shown_value(values[0])}")
        return shown

    @staticmethod
    def _step(step: dict[str, Any], to: object, fact: object) -> str:
        # What is in the brackets stays on one line.
        name = _step_name(step, fact).replace(" (another ", f" (another{_NARROW}")
        outcomes = step.get("outcomes", [])
        here = [outcome for outcome in outcomes if outcome.get("to") == to]
        if len(here) == len(outcomes):
            return name
        explained, rest = _split(outcomes)
        if len(here) == 1 and (shown := next((shown for shown, outcome in explained if outcome is here[0]), "")):
            return f"{name}, {shown.replace(' is ', f' is{_NARROW}')}"
        if any(outcome.get("to") != to for outcome in rest):
            return f"{name}, in {_calls(here)} of {_calls(outcomes)} calls"
        if any(outcome.get("to") not in (step.get("from"), to) for _, outcome in explained):
            return f"{name}, otherwise"
        return name

    @staticmethod
    def _label(labels: list[str]) -> list[str]:
        bullet = "• " if len(labels) > 1 else ""
        shown = [line for label in labels[:MAX_STEPS_ON_ARROW] for line in _wrapped(label, bullet)]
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

    def grid(self) -> list[str]:
        """The same moves as a table, for a model that circles too much to draw."""
        names = [text(shown_value(state)) for state in self.states]
        lines = [f"| From ↓ to → | {' | '.join(names)} |", f"|:--|{':--|' * len(names)}"]
        for start, name in enumerate(names):
            moves = [" ".join(self.arrows.get((start, to), [])) for to in range(len(names))]
            lines.append(f"| **{name}** | {' | '.join(text(m).replace(' • ', '<br>• ') for m in moves)} |")
        return [*lines, ""]

    def mermaid(self) -> list[str]:
        direction = "LR" if self._width("LR") <= MAX_WIDTH else "TB"
        lines = [f"flowchart {direction}"]
        for index, box in enumerate(self.boxes):
            shown = "<br>".join([f"<b>{_escaped(box[0])}</b>", *map(_escaped, box[1:])])
            lines.append(f'  s{index}("{shown}")')
        for number, (index, label) in enumerate(self.begins):
            lines.append(f"  b{number}(( )) -->{self._quoted(label)} s{index}")
        lines += [f"  s{start} -->{self._quoted(label)} s{to}" for (start, to), label in self.arrows.items()]
        return [*_FLOWCHART, *lines, "```", ""]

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
            shown.append(f"**{text(shown_value(value))}** ({plural(later, 'later step')})")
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
    """``**Give back** (hold 0, late)``: a flag that is off and an empty field say nothing a reader needs."""
    about = step.get("about")
    given = [f"{_lower(about[0])} {shown_value(about[1])}"] if about else []
    given += [
        _lower(name) if value is True else f"{_lower(name)} {shown_value(value)}"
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
        # "Hold 0", but "Fined (reader 0)": the second is a fact about something else.
        whose = "" if element is None else f" ({element})" if " " in str(element) else f" {shown_value(element)}"
        name = words(fact) + whose
        shown.append(text(f"{name}: {'' if before is None else f'{shown_value(before)} → '}{shown_value(after)}"))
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


PALETTE = ("#d97706", "#7d8590", "#0d9488", "#2f81f7", "#a371f7", "#db61a2", "#bf8700")


def _state_style(name: str, color: str) -> str:
    return f"  style {name} fill:{color}22,stroke:{color},stroke-width:2px"


def lifecycle_name(lifecycle: dict[str, Any]) -> str:
    return f"{text(words(lifecycle['name']))} lifecycle"


def lifecycles(views: dict[str, Any]) -> list[str]:
    """Only real state changes, with each arrow coloured like the state it enters."""
    lines = []
    for lifecycle in views.get("lifecycles", []):
        lines += [f"**{lifecycle_name(lifecycle)}** "]
        chart = _Diagram(lifecycle)
        if len(chart.states) == 2 and len(chart.arrows) == 2:
            a, b = map(shown_value, chart.states)
            actions = {
                words(step["action"])
                for step in lifecycle["steps"]
                if any(outcome["to"] != step["from"] for outcome in step["outcomes"])
            }
            if len(actions) == 1:
                action = actions.pop()
                lines[-1] += text(f"{a} ⇄ {b} via {action}")
                lines.append("")
                continue
        if "too_many" not in lifecycle and chart.refused() and chart.arrows and len(chart.states) <= MAX_STATES:
            lines[-1] += "<sub>Observed moves. An empty cell is a move these histories never made.</sub>"
            lines += ["", *chart.grid()]
            continue
        if "too_many" in lifecycle or (reason := chart.refused()):
            lines += ["Too many states to draw." if "too_many" in lifecycle else f"No diagram because {reason}.", ""]
            continue
        lines[-1] += "<sub>Observed moves. Dashed borders mark states with no onward move in these histories.</sub>"
        lines += [*_FLOWCHART, "flowchart TB"]
        ends = set(range(len(chart.states))) - {source for source, _ in chart.arrows}
        for i, state in enumerate(chart.states):
            state_label = "<br>".join(
                map(_escaped, textwrap.wrap(shown_value(state), 14, max_lines=3, placeholder="…"))
            )
            lines += [
                f'  s{i}(["#{ord("●○◆■▲★▼"[i])}; {state_label}"])',
                _state_style(f"s{i}", PALETTE[i]) + (",stroke-dasharray:5 3" if i in ends else ""),
            ]
        targets = []
        for i, (to, label) in enumerate(chart.begins):
            lines += [f"  b{i}(( )) -->{chart._quoted(label)} s{to}", _state_style(f"b{i}", "#7d8590")]
            targets.append(to)
        for (source, to), label in chart.arrows.items():
            lines.append(f"  s{source} -->{chart._quoted(label)} s{to}")
            targets.append(to)
        if ends:
            # GitHub sometimes crops the bottom of a diagram when it wraps a label.
            lines += [
                '  pad["<br><br><br><br>"]',
                *(f"  s{i} ~~~ pad" for i in sorted(ends)),
                "  style pad fill:none,stroke:none,color:transparent",
            ]
        lines += [f"  linkStyle {i} stroke:{PALETTE[to]},stroke-width:2px" for i, to in enumerate(targets)]
        lines += ["```", ""]
    return lines


def _story(scenario: dict[str, Any], fact: str, flags: set[str]) -> tuple[str, dict[str, bool], str, str]:
    """Group by the last recorded state of the newest object, showing the other objects alongside it."""
    states: dict[Any, Any] = {}
    moves: list[str] = []
    facts: dict[str, bool] = {}
    for step in scenario.get("steps", []):
        changes = []
        for name, element, _, after in step.get("changes", []):
            if name in flags and element is None and isinstance(after, bool):
                facts[name] = after
            if name == fact:
                states[element] = after
                label = f"{words(name)} {element} " if element is not None else ""
                changes.append(f"**{_escaped(label + shown_value(after))}**")
        if not moves and step.get("action") == "init":
            continue
        call = words(step["action"])
        about = step.get("about")
        args = [f"{_lower(about[0])} {about[1]}"] if about else []
        for k, v in step.get("arguments", {}).items():
            if v is not False and v not in _BLANK:
                args.append(f"{_lower(k)} {shown_value(v)}" if len(str(v)) <= 16 else f"{_lower(k)} …")
        if args:
            call += f" ({', '.join(args)})"
        if not changes and step.get("answer") not in _BLANK:
            changes.append("‘" + _escaped(shown_value(step["answer"])) + "’")
        moves.append(_escaped(call) + (" → " + ", ".join(changes) if changes else ""))
    outcome = shown_value(next(reversed(states.values()))) if states else f"No {words(fact).lower()} recorded"
    label = _escaped(words(str(scenario["name"]).removesuffix("Test")))
    final = ", ".join(
        _escaped(f"{words(fact)} {k} {shown_value(v)}" if k is not None else shown_value(v)) for k, v in states.items()
    )
    path = moves[:MAX_SCENARIO_STEPS]
    if len(path) < len(moves):
        path.append(f"… {len(moves) - len(path)} more steps")
    return outcome, facts, "\n".join(path) or "Initial state", f"**{label}**\n{final or _escaped(outcome)}"


def stories(views: dict[str, Any]) -> list[str]:
    """Share an opening step between stories with the same ending. Keep the flags that distinguish outcomes."""
    scenarios = views.get("scenarios", [])
    if not views.get("lifecycles") or len(scenarios) > MAX_SCENARIOS:
        return _scenarios(scenarios, _Answers(views))
    lifecycle = views["lifecycles"][0]
    fact = lifecycle["name"]
    colors = {shown_value(s["value"]): color for s, color in zip(lifecycle.get("states", []), PALETTE, strict=False)}
    flags = {
        name
        for state in lifecycle.get("states", [])
        for name, values in state.get("facts", {}).items()
        if any(isinstance(v, bool) for v in values)
    }
    # Show only facts that actually separate two stories with the same ending.
    # The least common combinations are the most useful ones to check first.
    endings = [_story(scenario, fact, flags) for scenario in scenarios]
    groups: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for state, facts, path, label in endings:
        differences = []
        for name, value in facts.items():
            values = [other[name] for end, other, _, _ in endings if end == state and name in other]
            if values.count(value) <= values.count(not value):
                differences.append(words(name) if value else f"not {_lower(name)}")
        summary = ", ".join(differences[:2])
        if len(differences) > 2:
            label += "\n" + _escaped(", ".join(differences[2:]))
        groups.setdefault((state, summary), []).append((path, label))
    ordered = sorted(groups.items(), key=lambda item: (not item[0][1], len(item[1])))
    lines = [
        f"**Follow each story to its end.** Stories share a frame when the newest {text(_lower(fact))} ends in the same state. Quoted words are the model’s replies.",
        "",
        "```mermaid",
        "---",
        "config:",
        "  flowchart:",
        "    curve: bumpX",
        "    nodeSpacing: 9",
        "    rankSpacing: 34",
        "    padding: 7",
        "    wrappingWidth: 420",
        "    subGraphTitleMargin:",
        "      top: 6",
        "      bottom: 16",
        "---",
        "flowchart LR",
    ]
    # GitHub lays out independent LR groups bottom-up. Draw the rare endings last so they appear first.
    for i, ((state, summary), members) in enumerate(reversed(ordered)):
        color = colors.get(state, "#7d8590")
        ending = state + (f" · {summary}" if summary else "")
        lines += [
            f'  subgraph g{i}["`**{_escaped(ending)} · {plural(len(members), "story", "stories")}**`"]',
            "  direction LR",
        ]
        shared: dict[str, str] = {}
        for j, (path, label) in enumerate(members):
            node = f"n{i}_{j}"
            opening, _, rest = path.partition("\n")
            if rest and sum(other.partition("\n")[0] == opening for other, _ in members) > 1:
                if opening not in shared:
                    shared[opening] = f"{node}a"
                    lines += [f'  {node}a["`{opening}`"]', f"  style {node}a fill:none,stroke:{PALETTE[0]}"]
                lines.append(f"  {shared[opening]} --- {node}")
                path = rest
            lines += [
                f'  {node}["`{path}`"]',
                f"  style {node} fill:none,stroke:{color},stroke-width:1.5px",
                f'  {node}e(["`{label}`"])',
                _state_style(f"{node}e", color),
                f"  {node} --- {node}e",
            ]
        lines += ["  end", f"  style g{i} fill:none,stroke:#8c959f66,stroke-width:1px"]
    return [*lines, "```", ""]


BANDS = "abcd"


def _band(assets: str, name: str, alt: str, size: str) -> str:
    return f'<img alt="{alt}" src="{assets}/outcomes/{name}.svg" {size}>'


def _bar(step: dict[str, Any], when: list[str], after: list[str], assets: str, stories: dict[str, Any]) -> list[str]:
    """One bar cut by how often each outcome happened, then each outcome with the story that shows it."""
    counts = [int(outcome.get("count", 0)) for outcome in step["outcomes"]]
    total, bar, lines, so_far = sum(counts), "", [], 0
    for band, count, condition, followed, outcome in zip(BANDS, counts, when, after, step["outcomes"], strict=False):
        width = round(100 * (so_far + count) / total) - round(100 * so_far / total)
        so_far += count
        bar += _band(assets, f"bar-{band}", band.upper(), f'width="{width}%" height="26"')
        tile = _band(assets, band, band.upper(), 'width="14" height="14"')
        title = f"{tile} <code>{count}×</code> {condition} → {followed}"
        story = stories.get(outcome.get("scenario"))
        if story is None:
            lines += [f"{title}<br>"]
            continue
        path = " → ".join(text(words(each["action"])) for each in story["steps"][1:])
        named = text(words(str(story["name"]).removesuffix("Test")))
        lines += ["<details>", f"<summary>{title}</summary>", "", f"**{named}**: {path}", "", "</details>"]
    # A segment too narrow for its letter says nothing the rows below do not.
    return [*([bar, ""] if min(counts) * 100 >= 4 * total else []), *lines, ""]


def outcomes(views: dict[str, Any], assets: str = "") -> list[str]:
    """For each lifecycle, the step that led to the most different states: how often each, and when.

    With the action's ``assets`` it is a bar; without them, or with more outcomes than colors, a table.
    """
    answers = _Answers(views)
    stories = {each["name"]: each for each in views.get("scenarios", [])}
    lines: list[str] = []
    for lifecycle in views.get("lifecycles", []):
        choices = [step for step in lifecycle.get("steps", []) if len(step.get("outcomes", [])) > 1]
        if not choices:
            continue
        step = max(choices, key=lambda one: (len({o.get("to") for o in one["outcomes"]}), _calls(one["outcomes"])))
        fact, start = text(words(lifecycle["name"])), text(shown_value(step["from"]))
        when = [text(_condition(one.get("when", {}), lead="").strip()) for one in step["outcomes"]]
        when = [shown[:1].upper() + shown[1:] or ("Otherwise" if any(when) else "Any other") for shown in when]
        after = [
            _outcome(one, step["from"], answers.shown(step.get("action"), one.get("answer")))
            for one in step["outcomes"]
        ]
        calls = _calls(step["outcomes"])
        lines += [f"**{text(_step_name(step, lifecycle['name']))}** · {calls} calls while {fact} was {start}", ""]
        if assets and len(after) <= len(BANDS) and calls:
            bold = [re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", each) for each in after]
            lines += _bar(step, when, bold, assets, stories)
        else:
            rows = zip(step["outcomes"], when, after, strict=True)
            lines += ["| Calls | When | What followed |", "| --: | :-- | :-- |"]
            lines += [*(f"| {one.get('count', 0)} | {shown} | {then} |" for one, shown, then in rows), ""]
    return lines


def describe(views: dict[str, Any], actions: list[str], *, details: bool = False) -> list[str]:
    """The Markdown for one contract's ``views``: each lifecycle, then the scenarios. ``actions`` gives the order."""
    answers = _Answers(views)
    histories = plural(int(views.get("histories", 0)), "history", "histories")
    lines: list[str] = []
    for lifecycle in views.get("lifecycles", []):
        if not details:
            lines += _lifecycle(lifecycle, histories, actions, answers)
    if not details:
        lines += _scenarios(views.get("scenarios", []), answers)
    if unknown := views.get("unknown"):
        names = ", ".join(text(name) for name in unknown)
        lines += [f"⚠️ No history had a value for {names}: check the path in the manifest's `views.facts`.", ""]
    return lines
