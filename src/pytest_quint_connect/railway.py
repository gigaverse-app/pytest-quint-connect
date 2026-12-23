"""Every scenario of a contract as one railway map, for the pull-request comment.

Scenarios that begin alike share a rail and fork where their steps differ, so a step many scenarios repeat is
drawn once. The map is a Mermaid gitGraph, the one diagram GitHub draws with rails. Its ``themeCSS`` gives each
dot and rail the color of the state it is in; without that style the same steps, names and forks still show.
"""

from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from .drawing import PALETTE, shown_value, words

# Mermaid sizes: a gitGraph puts neighbors PITCH apart, and labels are measured by their average letter.
PITCH, STEP_SIZE, STATE_SIZE = 50, 13, 12
STEP_LETTER, STATE_LETTER = STEP_SIZE * 0.54, STATE_SIZE * 0.53
QUIET = "#8c959f"
# GitHub draws a diagram this wide, with its own buttons in the right corners.
SHOWN_WIDTH, BUTTONS_LEFT, BUTTONS_HEIGHT = 878, 760, 125
# A larger map takes the room the decisions need in GitHub's comment; the stories, step by step, still show.
MAX_SIZE = 14_000


@dataclass(eq=False)
class Stop:
    """One step, shared by every scenario that reached it the same way."""

    action: str
    tag: str
    color: str
    moved: bool
    next: dict[tuple[str, str, str], "Stop"] = field(default_factory=dict)
    ends: list[str] = field(default_factory=list)
    scenarios: int = 0
    x: int = 0
    lane: int = 0
    straight: int = 0

    def onward(self) -> list["Stop"]:
        """The rail most scenarios take goes straight on, unless ``straight`` picked another; the rest fork off."""
        stops = sorted(self.next.values(), key=lambda stop: (-stop.scenarios, -stop.depth()))
        return stops[self.straight : self.straight + 1] + stops[: self.straight] + stops[self.straight + 1 :]

    def depth(self) -> int:
        return 1 + max((stop.depth() for stop in self.next.values()), default=0)

    def reach(self) -> float:
        return max(len(self.action) * STEP_LETTER, len(self.tag) * STATE_LETTER) / 2

    def names(self) -> str:
        return " · ".join(self.ends)

    def names_width(self) -> float:
        return len(self.names()) * STEP_LETTER

    def walk(self) -> Iterator["Stop"]:
        yield self
        for stop in self.next.values():
            yield from stop.walk()


def _plain(shown: str) -> str:
    """Text for a quoted gitGraph label: letters, digits and marks that mean nothing to Mermaid or GitHub."""
    kept = "".join(char for char in " ".join(shown.split()) if char.isalnum() or char in " .,:/+-'()")
    return (kept[:39] + "…" if len(kept) > 40 else kept).replace("'", "’") or "?"


def _tree(views: dict[str, Any]) -> Stop | None:
    states = [(one["name"], state["value"]) for one in views["lifecycles"] for state in one.get("states", [])]
    colors = {key: PALETTE[i % len(PALETTE)] for i, key in enumerate(states)}
    lifecycles = {name for name, _ in states}
    root: Stop | None = None
    for scenario in views.get("scenarios", []):
        stop, color = root, QUIET
        for number, step in enumerate(scenario["steps"]):
            moves = [(name, after) for name, _, _, after in step["changes"] if name in lifecycles]
            others = [
                (name, after)
                for name, _, before, after in step["changes"]
                if name not in lifecycles and before is not None
            ]
            if moves:
                color = colors.get(moves[0], color)
            if number == 0:
                tag = " + ".join(_plain(f"{words(name)} {shown_value(after).lower()}") for name, after in moves)
            elif moves:
                tag = " + ".join(dict.fromkeys(_plain(shown_value(after)) for _, after in moves))
            elif step.get("answer"):
                tag = f"‘{_plain(shown_value(step['answer']))}’"
            else:
                tag = _plain(f"{words(others[0][0])}: {shown_value(others[0][1])}") if others else ""
            if stop is None or number == 0:
                here = Stop("Start", tag, color, bool(moves))
                if root is None:
                    root = here
                elif root.tag != tag:
                    # Scenarios that start apart still share the first dot, which then claims no state.
                    root.tag, root.color, root.moved = "", QUIET, False
                stop = root
            else:
                here = Stop(_plain(words(step["action"])), tag, color, bool(moves))
                stop = stop.next.setdefault((here.action, tag, color), here)
            stop.scenarios += 1
        if stop is not None:
            stop.ends.append(_plain(words(scenario["name"].removesuffix("Test"))))
    return root


class _Map:
    """Where each stop goes. ``signs`` are the stops whose scenario names need a short rail of their own."""

    def __init__(self, root: Stop) -> None:
        self.root = root
        self.signs: dict[Stop, int] = {}
        self._arrange()
        while (stop := self._crowded()) is not None:
            self.signs[stop] = 0
            self._arrange()

    def spare(self, stop: Stop, after: Stop) -> int:
        """How many hidden commits keep two neighbors' words apart, and carry the names of what ended here."""
        spare = max(0, -(-int(stop.reach() + after.reach() + 8) // PITCH) - 1)
        return max(spare, 1) if self.signed(stop, after) else spare

    def signed(self, stop: Stop, after: Stop) -> bool:
        return bool(stop.ends) and stop not in self.signs and after is stop.onward()[0]

    def _arrange(self) -> None:
        self.lanes: list[list[Stop]] = []
        self._place(self.root)
        self._lane(self.root)

    def _place(self, stop: Stop) -> None:
        for after in stop.next.values():
            after.x = stop.x + PITCH * (1 + self.spare(stop, after))
            self._place(after)

    def _lane(self, stop: Stop) -> None:
        """A rail's last fork takes the next lane, so no rail crosses another."""
        number, line = len(self.lanes), [stop]
        self.lanes.append(line)
        while line[-1].next:
            line.append(line[-1].onward()[0])
        for stop in line:
            stop.lane = number
        for stop in reversed(line):
            if stop in self.signs:
                self.signs[stop] = len(self.lanes)
                self.lanes.append([])
            for fork in stop.onward()[1:]:
                self._lane(fork)

    def _crowded(self) -> Stop | None:
        """The first stop whose names, written under its rail, would touch other names or the lane below."""
        for number, line in enumerate(self.lanes):
            below = self.lanes[number + 1] if number + 1 < len(self.lanes) else []
            for stop in line:
                if not stop.ends or not stop.next or stop in self.signs:
                    continue
                left, right = stop.x + 8, stop.x + 22 + stop.names_width()
                under = any(one.tag and one.x - one.reach() < right and one.x + one.reach() > left for one in below)
                if under or any(stop.x < one.x < right and one.ends and one.next for one in line):
                    return stop
        return None

    def covered(self, pad: int = 0) -> int:
        """How much of the map GitHub's own buttons would cover: two at the top right, six at the bottom right."""
        ends = [
            max((stop.x + (stop.reach() if stop.next else 24 + stop.names_width()) for stop in line), default=0)
            for line in self.lanes
        ]
        wide = max(ends) + 45 + pad * PITCH
        scale = min(1, SHOWN_WIDTH / wide)
        hidden = 0.0
        for number, end in enumerate(ends):
            if number == 0 or (len(ends) - number) * PITCH * scale < BUTTONS_HEIGHT:
                hidden += max(0, (SHOWN_WIDTH - wide * scale) / 2 + (end + 45) * scale - BUTTONS_LEFT)
        return round(hidden)


def _best(root: Stop) -> _Map:
    """Any rail may go straight on. Keep the longest-shared one unless another keeps names clear of the buttons."""
    best = _Map(root).covered()
    for stop in root.walk():
        kept = stop.straight
        for choice in range(len(stop.next)) if best and len(stop.next) > 1 else ():
            stop.straight = choice
            if (covered := _Map(root).covered()) < best:
                best, kept = covered, choice
        stop.straight = kept
    return _Map(root)


class _Graph:
    """The gitGraph's commits, and the style of each: Mermaid names neither, so a style counts to its element."""

    def __init__(self, plan: _Map) -> None:
        self.plan = plan
        self.lines: list[str] = []
        self.styles: defaultdict[tuple[str, str, str], list[int]] = defaultdict(list)
        self.used: Counter[str] = Counter()
        self.commits = self.spacers = self.rails = self.tags = 0
        self.pad = next((pad for pad in range(8) if not plan.covered(pad)), 0)
        last = [stop for line in plan.lanes for stop in line if not stop.next]
        self.longest = max(last, key=lambda stop: stop.x + stop.names_width())
        self._stop(plan.root)
        self._rail(plan.root)

    def _style(self, scope: str, element: str, number: int, style: str, inner: str = "") -> None:
        self.styles[f".commit-{scope} {element}", inner, style].append(number)

    def _dot(self, style: str) -> None:
        self._style("bullets", "circle", self.commits, style)

    def _label(self, style: str, inner: str = "") -> None:
        self._style("labels", "g", self.commits, style, inner)

    def _track(self, style: str) -> None:
        self.rails += 1
        self._style("arrows", "path", self.rails, style)

    def _commit(self, label: str, tag: str = "") -> None:
        # Commit ids must differ. Trailing spaces make them, and vanish when drawn.
        self.lines.append(f'commit id: "{label}{" " * self.used[label]}"' + (f' tag: "{tag}"' if tag else ""))
        self.used[label] += 1
        self.commits += 1

    def _stop(self, stop: Stop) -> None:
        self._commit(stop.action, stop.tag)
        self._dot(f"display:inline;fill:{stop.color}!important;stroke:{stop.color}!important")
        if stop.moved:
            self._dot("r:8px")
        if stop.tag:
            self.tags += 1
            if stop.moved:
                self._style("labels", ".tag-label", self.tags, "font-weight:700")

    def _spacer(self, track: str) -> None:
        # Its name is a number in characters that have no width, so it shows nothing even without the style.
        self.spacers += 1
        self._commit(f"{self.spacers:b}".translate({48: 0x200B, 49: 0x200C}))
        self._track(track)

    def _sign(self, stop: Stop, track: str, dx: int, dy: int) -> None:
        """A hidden commit that carries the names of the scenarios that end at ``stop``."""
        self._commit(stop.names())
        self._track(track)
        # A label is centered on its commit. Moving it by half its own width anchors its left edge instead.
        self._label(f"transform-box:fill-box;transform:translate(calc(50% + {dx}px),{dy}px)")
        self._label(
            f"display:inline!important;fill:{QUIET}!important;opacity:.28!important;rx:9px;height:18px",
            " .commit-label-bkg",
        )
        self._label("transform:translateY(1px)!important;font-style:italic", " .commit-label")

    def _ride(self, stop: Stop, after: Stop) -> None:
        """A rail keeps the color of the state it is in: it changes at the stop that moved it, not before."""
        track, spare = f"stroke:{stop.color}!important", self.plan.spare(stop, after)
        if self.plan.signed(stop, after):
            self._sign(stop, track, -36, -3)
            spare -= 1
        for _ in range(spare):
            self._spacer(track)
        self._stop(after)
        self._track(track)
        if not after.next:
            self._sign(after, "display:none", -32, -20)
        if after is self.longest and self.pad:
            # Invisible commits past the longest rail push the whole map left, from under GitHub's buttons.
            for _ in range(self.pad + 1 + int(after.names_width() // PITCH)):
                self._spacer("visibility:hidden")

    def _rail(self, stop: Stop) -> None:
        while stop.next:
            if stop in self.plan.signs:
                lane = self.plan.signs[stop]
                self.lines.append(f"branch b{lane} order: {lane}")
                self._sign(stop, f"stroke:{stop.color}!important", 2, -20)
                self.lines.append(f"checkout b{stop.lane}")
            straight, *forks = stop.onward()
            for fork in forks:
                self.lines.append(f"branch b{fork.lane} order: {fork.lane}")
                self._ride(stop, fork)
                self._rail(fork)
                self.lines.append(f"checkout b{stop.lane}")
            self._ride(stop, straight)
            stop = straight

    def css(self) -> str:
        # Mermaid drops a themeCSS that contains ">", so no child selectors here.
        rules = [
            ".commit-label-bkg,.tag-label-bkg,.tag-hole{display:none}",
            f".commit-label{{transform:translateY(-35px);font-size:{STEP_SIZE}px}}",
            f".tag-label{{font-size:{STATE_SIZE}px!important;transform:translateY(-10px)}}",
            ".arrow{stroke-width:5px!important}",
            ".commit-bullets circle{display:none;r:4.5px}",
        ]
        for (element, inner, style), numbers in self.styles.items():
            chosen = ",".join(f":nth-of-type({number})" for number in numbers)
            only = f":is({chosen})" if len(numbers) > 1 else chosen
            rules.append(f"{element}{only}{inner}{{{style}}}")
        return "".join(rules)


def railway(views: dict[str, Any]) -> list[str]:
    """The map with its key; nothing without a lifecycle to color it by, or when it would be too large."""
    if not views.get("lifecycles") or not (root := _tree(views)) or not root.next:
        return []
    graph = _Graph(_best(root))
    lines = [
        "```mermaid",
        "---",
        "config:",
        "  gitGraph:",
        "    parallelCommits: true",
        "    rotateCommitLabel: false",
        "    showBranches: false",
        "    mainBranchName: b0",
        "    mainBranchOrder: 0",
        f'  themeCSS: "{graph.css()}"',
        "---",
        "gitGraph LR:",
        *(f"  {line}" for line in graph.lines),
        "```",
        "",
    ]
    if sum(map(len, lines)) > MAX_SIZE:
        return []
    return [
        "**Follow a rail to the name at its end: that is one story.** Stories share a rail until their steps differ. "
        "At a big dot the state changes to the one in bold and the rail takes its color. At a small dot it stays; "
        "‘quotes’ are what the step answered.",
        "",
        *lines,
    ]
