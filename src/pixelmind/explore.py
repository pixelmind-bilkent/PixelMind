"""Exploration memory (FR-11) and test modes (FR-4).

The screen graph remembers which screens were seen and which actions were tried on each, so the
agent does not repeat itself and we can report screen coverage. Test modes decide what the agent
is trying to do and which extra actions it may take. New modes are added to `MODES` (spec 2.2.4).
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from .types import Action, ScreenState


@dataclass
class ScreenGraph:
    nodes: dict[str, dict] = field(default_factory=dict)
    tried: dict[tuple[str, str], int] = field(default_factory=lambda: defaultdict(int))
    edges: dict[tuple[str, str], set[str]] = field(default_factory=lambda: defaultdict(set))
    steps_since_new: int = 0
    responsive: set[tuple[str, str]] = field(default_factory=set)  # (screen, action) that changed the frame
    bug_screens: set[str] = field(default_factory=set)  # screens where a crash/freeze/soft lock was reported

    def visit(self, state: ScreenState) -> bool:
        is_new = state.signature not in self.nodes
        if is_new:
            self.nodes[state.signature] = {"first_step": state.step, "texts": state.texts[:20], "visits": 0}
            self.steps_since_new = 0
        else:
            self.steps_since_new += 1
        self.nodes[state.signature]["visits"] += 1
        state.is_new = is_new
        return is_new

    def record(self, signature: str, action: Action, result_signature: str, changed: bool = True) -> None:
        self.tried[(signature, action.key)] += 1
        self.edges[(signature, action.key)].add(result_signature)
        if changed:
            self.responsive.add((signature, action.key))

    def times_tried(self, signature: str, action: Action) -> int:
        return self.tried.get((signature, action.key), 0)

    def leads_to_bug(self, signature: str, action: Action) -> bool:
        """True if this action was seen to lead to an already reported blocking bug. Avoiding those paths
        lets the agent spend its budget on finding new bugs instead of re-finding the same one."""
        return bool(self.edges.get((signature, action.key), set()) & self.bug_screens)

    def route(self, start: str, goal) -> list[str] | None:
        """Shortest list of action keys that led from `start` to a screen where `goal(texts)` holds, using
        only transitions seen so far. None if no such screen was reached from here yet."""
        nxt: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for (sig, key), results in self.edges.items():
            for r in results:
                if r != sig:
                    nxt[sig].append((key, r))
        frontier, seen = [(start, [])], {start}
        while frontier:
            sig, path = frontier.pop(0)
            if path and goal(self.nodes.get(sig, {}).get("texts", [])):
                return path
            for key, r in nxt[sig]:
                if r not in seen:
                    seen.add(r)
                    frontier.append((r, [*path, key]))
        return None

    @property
    def coverage(self) -> int:
        return len(self.nodes)


@dataclass
class Mode:
    name: str
    instruction: str  # given to the decision layers
    rapid_taps: bool = False
    swipes: bool = False


MODES: dict[str, Mode] = {
    "smoke": Mode(
        "smoke",
        "Smoke test. Quickly check that the main screens open: {goals}. "
        "Prefer actions that lead to a goal screen that has not been reached yet.",
    ),
    "exploratory": Mode(
        "exploratory",
        "Exploratory test. Find screens and features that have not been visited yet. "
        "Prefer actions that were tried fewer times. Avoid going back and forth between the same two screens.",
    ),
    "boundary": Mode(
        "boundary",
        "Boundary and negative input test. Stress the interface: tap buttons many times quickly, "
        "press Back during transitions, and use unusual sequences a normal player would not.",
        rapid_taps=True,
        swipes=True,
    ),
}


def _inside(pt: tuple[int, int], box) -> bool:
    return box[0] <= pt[0] <= box[2] and box[1] <= pt[1] <= box[3]


def blocked_elements(state: ScreenState, avoid: list[str]) -> set[str]:
    """Elements whose text matches an avoid pattern, plus any button that contains or sits in one."""
    if not avoid:
        return set()
    pattern = re.compile("|".join(f"(?:{a})" for a in avoid), re.IGNORECASE)
    hits = [e for e in state.elements if e.kind == "text" and pattern.search(e.label)]
    blocked = {e.id for e in hits}
    for e in state.elements:
        if any(_inside(h.center, e.box) or _inside(e.center, h.box) for h in hits):
            blocked.add(e.id)
    return blocked


def candidate_actions(state: ScreenState, mode: Mode, avoid: list[str] | None = None,
                      moves: list | None = None, board: tuple | None = None) -> dict[str, Action]:
    """Every action the agent may choose on this screen, keyed by a short id for the decision layer.

    moves/board come from perception.match3 when the profile plays a match-3 game: legal swaps are offered
    first, and taps on the board's tiles are dropped (tapping a tile does nothing in a swap game).
    """
    cands: dict[str, Action] = {}
    for i, m in enumerate(moves or []):
        (x, y), (x2, y2) = m.start, m.end
        cands[f"m{i}"] = Action("swipe", x=x, y=y, x2=x2, y2=y2, label=m.describe())
    blocked = blocked_elements(state, avoid or [])
    for e in state.elements:
        if e.id in blocked or (board and _inside(e.center, board)):
            continue
        x, y = e.center
        cands[e.id] = Action("tap", target=e.id, x=x, y=y, label=e.label)
        if mode.rapid_taps:
            cands[f"{e.id}_x5"] = Action("tap", target=e.id, x=x, y=y, label=e.label, repeat=5)
    if mode.swipes:
        w, h = state.width, state.height
        cands["swipe_up"] = Action("swipe", x=w // 2, y=int(h * 0.7), x2=w // 2, y2=int(h * 0.3), label="up")
        cands["swipe_left"] = Action("swipe", x=int(w * 0.8), y=h // 2, x2=int(w * 0.2), y2=h // 2, label="left")
    cands["back"] = Action("back")
    cands["wait"] = Action("wait")
    return cands
