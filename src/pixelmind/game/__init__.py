"""Game plugins: what the agent knows about one kind of game.

The agent loop is the same for every game. A game plugin answers three questions about the current screen:

- `look`: is a level being played, and which in-game moves are legal (e.g. tile swaps)?
- `play`: does the game's own solver have a move? (None = let the decision layers choose)
- `notes`: anything the plugin wants the slow layer to read (e.g. help-center passages).

Plugins are looked up by name (`game:` in the profile). New ones register with `@register("name")`, or from
another package through the `pixelmind.games` entry point, so adding a game never touches the agent loop.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, ClassVar

from ..types import Action, Decision

if TYPE_CHECKING:
    import numpy as np

    from ..config import Profile
    from ..perception.state import ScreenState


@dataclass
class GameView:
    in_level: bool = False
    moves: list | None = None  # game moves for candidate_actions (match-3: perception.match3.Move)
    board: tuple[int, int, int, int] | None = None  # screen area the moves cover: elements inside are not taps
    info: dict = field(default_factory=dict)


class Game:
    """Base plugin: a game with menus only. Presses the profile's 'prefer' buttons (Level N, Play, Collect)
    so the game moves forward, and leaves everything else to the decision layers."""

    name: ClassVar[str] = "generic"

    def __init__(self, profile: Profile):
        self.p = profile
        self.level_text = (profile.level_text or "").lower()
        self.level_seen = -99
        self.tried: set[str] = set()  # labels tried on this screen without any effect
        self.graph = None  # the agent's ScreenGraph, set by the agent: lets a plugin find its way back
        self.progress_step = 0  # last step that played a level or pressed a 'prefer' button
        self.left_level_step = 0  # last step inside a level: menus are explored for a while after it
        self._prefer = re.compile("|".join(f"(?:{x})" for x in profile.prefer), re.IGNORECASE) \
            if profile.prefer else None
        self._ranked = [re.compile(x, re.IGNORECASE) for x in profile.prefer]  # earlier = more important
        self.pressed: dict[tuple[str, str], int] = {}  # (screen, label) -> presses since the last level
        self.looked: dict[str, set[str]] = {}  # screen -> buttons pressed there once to see what they do
        self.looked_names: set[str] = set()  # every button name that look-around pressed in this run
        self._give_up = [re.compile(x, re.IGNORECASE) for x in profile.give_up_on]

    def restarted(self) -> None:
        """The agent opened the game again after a bug. The game is on its first screen, so the buttons that
        move it forward are fresh. Without this, two presses of "Level 1" that ended in a crash kept the
        agent out of the level for the rest of the run (seen in 5 of 14 benchmark runs on 22 Dec 2026)."""
        self.pressed.clear()

    def in_level(self, state: ScreenState) -> bool:
        """A level is on screen, or was a moment ago: a notification banner or an animation can hide the
        level's text for a few frames, and that must not let the agent tap around the screen."""
        if self.level_text and any(self.level_text in t.lower() for t in state.texts):
            self.level_seen = state.step
            return True
        return bool(self.level_text) and state.step - self.level_seen <= 4

    def look(self, frame: np.ndarray, state: ScreenState) -> GameView:
        in_level = self.in_level(state)
        self.see_arrow(frame, in_level)
        return GameView(in_level=in_level)

    def see_arrow(self, frame: np.ndarray, in_level: bool) -> None:
        """Remember where a tutorial arrow points (outside levels), for play() to follow."""
        from pixelmind.perception.arrow import tutorial_arrow

        self.arrow = None if in_level else tutorial_arrow(frame)

    def give_up(self, state: ScreenState) -> Decision | None:
        """Out of moves and offered to continue for coins: decline (never pay), the level is lost."""
        if not self._give_up or self.p.give_up_tap is None:
            return None
        screen = " ".join(state.texts)
        if not any(x.search(t) for x in self._give_up for t in [*state.texts, screen]):
            return None
        fx, fy = self.p.give_up_tap
        tap = Action("tap", x=int(state.width * fx), y=int(state.height * fy), label="decline: close the offer")
        return Decision(tap, 1.0, "heuristic", reason="out of moves: declining the coin offer (level lost)")

    def play(self, cands: dict[str, Action], view: GameView, state: ScreenState) -> Decision | None:
        out = self.give_up(state)
        if out is not None:
            return out
        if state.change >= 0.01:
            self.tried.clear()  # the screen moved: earlier no-effect actions may work now
        if view.in_level:
            self.progress_step = self.left_level_step = state.step
            self.pressed.clear()
        # A level's own popups (win, lose) are answered at once. On the menus the decision layers get
        # `explore_first` steps before the plugin goes back to playing.
        exploring = not view.in_level and state.step - self.left_level_step < self.p.explore_first
        if not view.in_level and self.p.look_around:
            done = self.looked.setdefault(state.signature, set())
            for a in cands.values() if len(done) < self.p.look_around else []:
                wanted = any(pattern.search(a.label or "") for pattern in self._ranked)
                again = self.p.look_once and a.label in self.looked_names
                if a.kind == "tap" and a.label and a.label not in done and not wanted and not again:
                    done.add(a.label)
                    self.looked_names.add(a.label)
                    return Decision(a, 1.0, "heuristic", reason="not pressed on this screen yet: look before moving on")
        # Patterns in profile order: on a level popup "Play" beats the popup's "Level 10" title. The same
        # button on the same screen is pressed at most twice until a level is played (a title that only
        # looks like a button, or a button that does nothing, must not trap the agent).
        for pattern in (self._ranked if self._prefer is not None and not exploring else []):
            for a in cands.values():
                k = (state.signature, a.label)
                if a.kind == "tap" and a.label and pattern.search(a.label) and self.pressed.get(k, 0) < 2:
                    self.pressed[k] = self.pressed.get(k, 0) + 1
                    self.progress_step = state.step
                    return Decision(a, 1.0, "heuristic", reason="moves the game forward (profile 'prefer')")
        arrow = getattr(self, "arrow", None)
        if arrow is not None and not view.in_level:
            k = (state.signature, "tutorial arrow")
            if self.pressed.get(k, 0) < 2:  # a tutorial: press what its big yellow arrow points at
                self.pressed[k] = self.pressed.get(k, 0) + 1
                self.progress_step = state.step
                tap = Action("tap", x=int(arrow[0]), y=int(arrow[1]), label="tutorial arrow")
                return Decision(tap, 1.0, "heuristic", reason="the game's tutorial arrow points here")
        route = None if exploring else self._head_back(cands, state)
        if route is not None:
            return route
        limit = self.p.wander_limit
        if limit and not view.in_level and state.step - self.progress_step >= limit:
            self.progress_step = state.step
            return Decision(Action("restart"), 1.0, "heuristic",
                            reason=f"no way to a level for {limit} steps: reopening the game on its home screen")
        return None

    def _head_back(self, cands, state) -> Decision | None:
        """No 'prefer' button here, but one was seen on a screen we know how to reach: go back there, so
        the agent keeps playing levels instead of wandering menus. Exploration still happens on the way,
        and whenever no route is known."""
        if self.graph is None or self._prefer is None:
            return None
        path = self.graph.route(state.signature, lambda texts: any(self._prefer.search(t) for t in texts))
        if not path:
            return None
        for a in cands.values():
            if a.key == path[0] and f"route:{a.key}" not in self.tried:
                self.tried.add(f"route:{a.key}")
                return Decision(a, 1.0, "heuristic", reason=f"heading back to play ({len(path)} steps)")
        return None

    def notes(self, state: ScreenState) -> str:
        return ""


GAMES: dict[str, type[Game]] = {"generic": Game}


def register(name: str):
    def deco(cls: type[Game]) -> type[Game]:
        cls.name = name
        GAMES[name] = cls
        return cls
    return deco


def make_game(profile: Profile) -> Game:
    from . import match3, unity  # noqa: F401  (registers the built-in plugins)

    for ep in entry_points(group="pixelmind.games"):
        if ep.name not in GAMES:
            GAMES[ep.name] = ep.load()
    name = profile.game or ("match3" if profile.match3 else "generic")
    if name not in GAMES:
        raise ValueError(f"unknown game plugin {name!r}; known: {', '.join(sorted(GAMES))}")
    return GAMES[name](profile)


__all__ = ["GAMES", "Game", "GameView", "make_game", "register"]
