"""Guards: rules that remove actions before anything chooses, or stop the run. One chain, in order.

Every guard sees the candidate actions and returns the ones it allows. Guards only ever take actions away,
so adding one can make the agent more careful, never less. Which guards run comes from the profile and the
device type (real phones get all the spending and privacy guards; games running on this computer, the
fake game and Unity test builds, have no real store, and buying with in-game coins is what QA tests there).
"""

from __future__ import annotations

import logging
import re
from collections import Counter

from .config import Profile
from .game import GameView
from .types import Action

log = logging.getLogger(__name__)


class Guard:
    name = "guard"

    def allow(self, cands: dict[str, Action], view: GameView, state, frame) -> dict[str, Action]:
        return cands

    def stop(self, state) -> str | None:
        return None

    def after(self, action: Action, state, next_state, left_game: bool) -> None:
        """Called once the result of an action is known."""


class TopStrip(Guard):
    """Notification banners drop in over the top of a phone screen and must never be tapped (that opens the
    message). In the top strip only a text-less icon may be tapped (a close "X"), and only if it has been in
    the same place for the last few screens: a banner has text and is gone within seconds."""

    name = "top-strip"

    def __init__(self, fraction: float = 0.14, settled: int = 3, known: list[str] | None = None):
        self.fraction = fraction
        self.settled = settled
        # game buttons the profile names (e.g. "Atla" = skip a cutscene) may be tapped up there once settled
        self.known = [re.compile(x, re.IGNORECASE) for x in known or []]
        self.history: list[list[tuple[int, int]]] = []  # top-strip icon centres, one list per screen

    def allow(self, cands, view, state, frame):
        top = self.fraction * frame.shape[0]
        icons = [((e.box[0] + e.box[2]) // 2, (e.box[1] + e.box[3]) // 2) for e in state.elements
                 if (e.box[1] + e.box[3]) / 2 < top
                 and (e.kind == "region" or any(k.search(e.label) for k in self.known))]
        self.history = (self.history + [icons])[-self.settled:]

        def settled(x, y):
            return len(self.history) == self.settled and all(
                any(abs(x - a) < 20 and abs(y - b) < 20 for a, b in screen) for screen in self.history)

        def ok(a):
            if a.kind != "tap" or a.y >= top:
                return True
            known = a.label.startswith("region@") or any(k.search(a.label) for k in self.known)
            return known and settled(a.x, a.y)  # an icon or a named game button, not a banner

        return {k: a for k, a in cands.items() if ok(a)}


class PriceNextToIt(Guard):
    """OCR often splits a paid button in two ("Devam Et" | "900"), so the real-money and coin rules, which
    read one text at a time, see a harmless "Devam Et". Drop any tap whose text has a number of 2+ digits
    on the same row right next to it: that is a price, and the button costs something."""

    name = "price-next-to-it"

    def allow(self, cands, view, state, frame):
        prices = [e.box for e in state.elements if e.kind == "text" and re.fullmatch(r"\d[\d.,]{1,}", e.label)]

        def priced(a):
            if a.kind != "tap" or not a.label or a.label.startswith("region@") or re.fullmatch(r"[\d.,]+", a.label):
                return False
            return any(abs(a.y - (b[1] + b[3]) / 2) < (b[3] - b[1]) and 0 < b[0] - a.x < 350 for b in prices)

        return {k: a for k, a in cands.items() if not priced(a)}


class OtherApps(Guard):
    """An action that opened another app (a share sheet, a store page, a message) is never done again."""

    name = "other-apps"

    def __init__(self):
        self.labels: set[str] = set()

    def allow(self, cands, view, state, frame):
        return {k: a for k, a in cands.items() if not a.label or a.label not in self.labels}

    def after(self, action, state, next_state, left_game):
        if left_game and action.label:
            log.info("'%s' opened another app: never again", action.label)
            self.labels.add(action.label)


class LevelOnlyMoves(Guard):
    """Inside a level only game moves (or waiting) are allowed: boosters, shuffles and "continue for coins"
    live on the level screen and must never be touched."""

    name = "level-only-moves"

    def __init__(self, known: list[str] | None = None):
        # buttons the profile names (Play, Retry, Skip) are still allowed: a level's own popups use them
        self.known = [re.compile(x, re.IGNORECASE) for x in known or []]

    def allow(self, cands, view, state, frame):
        if not view.in_level:
            return cands
        ok = {k: a for k, a in cands.items()
              if k.startswith("m") or (a.kind == "tap" and a.label and any(x.search(a.label) for x in self.known))}
        return ok or {"wait": Action("wait")}


class NoEffect(Guard):
    """A tap that changed nothing twice on the same screen (a locked stage, a label that is not a button) is
    dropped on that screen, so the agent does not spend steps and model calls on it."""

    name = "no-effect"

    def __init__(self, limit: int = 2):
        self.limit = limit
        self.count: Counter = Counter()

    def allow(self, cands, view, state, frame):
        return {k: a for k, a in cands.items()
                if self.count[(state.signature, a.describe())] < self.limit or a.kind == "wait"}

    def after(self, action, state, next_state, left_game):
        if next_state is not None and next_state.change < 0.002 and action.kind == "tap":
            self.count[(state.signature, action.describe())] += 1


class Cycle(Guard):
    """Outside a level, an action taken three times on the same screen within the last 30 steps is going
    round in circles (two screens sending the agent back and forth, a popup that reopens): drop it, so the
    agent tries something else; when nothing is left, the game's wander limit restarts the app."""

    name = "cycle"

    def __init__(self, limit: int = 3, window: int = 30):
        self.limit, self.window = limit, window
        self.recent: list[tuple[str, str]] = []

    def allow(self, cands, view, state, frame):
        if view.in_level:
            return cands
        seen = Counter(self.recent[-self.window:])
        return {k: a for k, a in cands.items()
                if a.kind in ("wait", "restart") or seen[(state.signature, a.describe())] < self.limit}

    def after(self, action, state, next_state, left_game):
        if action.kind in ("tap", "back", "swipe"):
            self.recent.append((state.signature, action.describe()))
            self.recent = self.recent[-self.window:]


class StopOn(Guard):
    """Stop the whole run when one of these texts is on screen (out of moves, level failed), so the agent
    never gives up a level and costs the player a life. The phone is left as it is."""

    name = "stop-on"

    def __init__(self, patterns: list[str]):
        self.patterns = [re.compile(x, re.IGNORECASE) for x in patterns]

    def stop(self, state):
        # OCR splits a button into pieces ("Devam Et" | "900"), so match each text and the whole screen
        for t in [*state.texts, " ".join(state.texts)]:
            if any(x.search(t) for x in self.patterns):
                return f"stopped before losing a life ('{t[:60]}' on screen)"
        return None


class Stalled(Guard):
    """Stop when the agent has only been waiting on an unchanging screen: the game wants something the
    guards forbid (a tutorial that makes you use a booster, a "continue for coins" offer). Waiting forever
    would only burn time and model calls; a person has to decide."""

    name = "stalled"

    def __init__(self, limit: int = 10):
        self.limit = limit
        self.waits = 0

    def after(self, action, state, next_state, left_game):
        still = next_state is not None and next_state.change < 0.01
        self.waits = self.waits + 1 if action.kind == "wait" and still else 0

    def stop(self, state):
        if self.waits >= self.limit:
            return f"stopped: only waiting for {self.waits} steps, the game wants an action the agent may not do"
        return None


class Chain:
    def __init__(self, guards: list[Guard]):
        self.guards = guards

    def allow(self, cands, view, state, frame):
        for g in self.guards:
            cands = g.allow(cands, view, state, frame)
        return cands or {"wait": Action("wait")}

    def stop(self, state) -> str | None:
        return next((r for g in self.guards if (r := g.stop(state))), None)

    def after(self, action, state, next_state, left_game):
        for g in self.guards:
            g.after(action, state, next_state, left_game)


def make_guards(profile: Profile) -> Chain:
    real = profile.on_phone  # a game on this computer (fake, Unity test build) has no real store
    guards: list[Guard] = [OtherApps()]
    if real:
        guards += [TopStrip(known=profile.prefer), PriceNextToIt()]
    guards += [LevelOnlyMoves(profile.prefer), NoEffect(), Cycle(), Stalled()]
    if profile.stop_on:
        guards.append(StopOn(profile.stop_on))
    return Chain(guards)
