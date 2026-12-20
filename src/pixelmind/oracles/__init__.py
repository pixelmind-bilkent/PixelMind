"""Test oracles: deterministic rules that decide what counts as a bug (FR-12 .. FR-17).

Oracles run after every step on an `Observation`. To add one, subclass `Oracle` and register
it in `make_oracles`; the agent core does not change (spec 2.2.4).
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field

import cv2
import numpy as np

from ..config import Invariant, OracleConfig
from ..explore import ScreenGraph
from ..types import Action, Finding, ScreenState

STATIC = 0.002  # frame_change below this = "nothing happened"


@dataclass
class Observation:
    step: int
    state: ScreenState
    frame: np.ndarray
    action: Action | None  # the action taken just before this observation
    prev_state: ScreenState | None
    logs: list[str]
    app_running: bool
    now: float
    graph: ScreenGraph
    recent_signatures: deque = field(default_factory=lambda: deque(maxlen=50))
    # Frames the game has drawn so far, when the device can ask the game itself (Unity Bridge `ping`). The
    # Bridge answers `ping` from its own thread, so the number stops while the game's main thread hangs.
    frame_counter: int | None = None
    # The longest time the game's main thread stood still since the last observation, measured inside the game
    # (Unity Bridge). None when the device cannot tell.
    stalled_seconds: float | None = None


class Oracle(ABC):
    name = "oracle"

    @abstractmethod
    def observe(self, obs: Observation) -> list[Finding]: ...

    def _finding(self, obs: Observation, severity, title: str, detail: str, logs=None) -> Finding:
        return Finding(self.name, severity, title, detail, obs.step, obs.state.signature, log_excerpt=logs or [])


class CrashOracle(Oracle):
    """Crashes and ANRs from the device log and the process list (FR-12).

    The Unity Bridge reports an unhandled exception as one line, "CRASH: unhandled exception: <message> |
    <first stack frame>". Each different exception becomes its own finding, named after the exception and the
    method that threw it, so the report says where to look. The same exception seen again, also on another
    screen, is counted on the first finding and not listed twice.
    """

    name = "crash"
    CRASH = re.compile(r"FATAL EXCEPTION|Fatal signal|Native crash|CRASH:", re.IGNORECASE)
    ANR = re.compile(r"\bANR in\b|isn't responding", re.IGNORECASE)
    EXCEPTION = re.compile(r"CRASH: unhandled exception: (?P<message>.*?)(?: \| (?P<frame>.*))?$")

    def __init__(self) -> None:
        self.first_screen: dict[str, str] = {}  # finding title -> screen where it was first seen

    def observe(self, obs: Observation) -> list[Finding]:
        out = []
        exceptions: dict[str, tuple[str, list[str]]] = {}  # title -> (detail, log lines)
        crash_lines = []
        for line in obs.logs:
            if not self.CRASH.search(line):
                continue
            parsed = self._exception(line)
            if parsed is None:
                crash_lines.append(line)
            else:
                exceptions.setdefault(parsed[0], (parsed[1], []))[1].append(line)
        for title, (detail, lines) in exceptions.items():
            f = self._finding(obs, "critical", title, detail, list(dict.fromkeys(lines)))
            f.signature = self.first_screen.setdefault(title, obs.state.signature)
            out.append(f)
        anr_lines = [ln for ln in obs.logs if self.ANR.search(ln)]
        anr_on_screen = any(self.ANR.search(t) for t in obs.state.texts)
        if crash_lines or not obs.app_running:
            excerpt = crash_lines or obs.logs[-20:]
            first = crash_lines[0] if crash_lines else "process is no longer running"
            out.append(self._finding(obs, "critical", "App crashed", first, excerpt))
        if anr_lines or anr_on_screen:
            out.append(self._finding(obs, "critical", "Application Not Responding (ANR)",
                                     (anr_lines or ["ANR dialog on screen"])[0], anr_lines))
        return out

    def _exception(self, line: str) -> tuple[str, str] | None:
        """(title, detail) for a Bridge exception line, None for any other crash line."""
        m = self.EXCEPTION.search(line)
        if m is None:
            return None
        message, frame = m["message"].strip(), (m["frame"] or "").strip()
        # A player build writes the full path of the computer that built it: keep the part inside the project.
        frame = re.sub(r"\(at [^)]*?[/\\](Assets[/\\][^)]*)\)", r"(at \1)", frame)
        kind = re.match(r"[A-Za-z_][\w.]*", message)
        name = kind.group(0).rsplit(".", 1)[-1] if kind else "exception"
        # Unity writes a frame as "Shop.BuyBundle (System.Int32 id) (at Assets/Scripts/Shop.cs:41)"
        method = re.match(r"[\w.<>`+]+", frame)
        where = re.search(r"\(at (?:.*[/\\])?([^/\\]+:\d+)\)", frame)
        title = f"Unhandled exception: {name}" + (f" in {method.group(0)}" if method else "")
        detail = message + (f". Thrown in {frame}" if frame else "")
        if where:
            title += f" ({where.group(1)})"
        return title, detail


class FreezeOracle(Oracle):
    """Interface freeze: the screen does not change and does not respond to input (FR-10, FR-13).

    A static screen alone is not a freeze (the player may just be thinking). We need inputs that
    got no response, over some time, and preferably an input that is *known* to work on this screen.

    With the Unity Bridge we do not guess from pixels. The Bridge measures the gap between two frames inside the
    game: a gap of `freeze_seconds` or more is a freeze, also when it ended before we looked again. An older
    Bridge only reports how many frames were drawn: then the number must stand still for `freeze_seconds`.
    """

    name = "freeze"

    def __init__(self, cfg: OracleConfig):
        self.cfg = cfg
        self.static_since: float | None = None
        self.dead_inputs: list[Action] = []
        self.reported = False
        self.counter: int | None = None  # last frame counter seen, and since when it has not moved
        self.counter_since = 0.0
        self.counter_inputs: list[Action] = []
        self.stalling = False  # a stall is reported once, also when the next look still sees it

    def observe(self, obs: Observation) -> list[Finding]:
        if obs.stalled_seconds is not None:
            return self._from_stall(obs)
        if obs.frame_counter is not None:
            return self._from_frame_counter(obs)
        if _responded(obs) or not obs.app_running:
            self.static_since, self.dead_inputs, self.reported = None, [], False
            return []
        if self.static_since is None:
            self.static_since = obs.now
        a = obs.action
        # only inputs aimed at something we detected count: a tap on empty space is expected to do nothing
        if a is not None and (a.kind == "back" or (a.kind in ("tap", "swipe") and a.target is not None)):
            self.dead_inputs.append(a)
        # input-response check: at least one dead input is known to have changed this screen before.
        # Without it we cannot tell a freeze from tapping decorative labels, so we stay quiet
        # (real hangs are still caught as ANRs by the crash oracle).
        known_responsive = any((obs.state.signature, x.key) in obs.graph.responsive for x in self.dead_inputs)
        enough = len(self.dead_inputs) >= self.cfg.freeze_min_inputs and known_responsive
        if enough and obs.now - self.static_since >= self.cfg.freeze_seconds and not self.reported:
            self.reported = True
            tried = "; ".join(x.describe() for x in self.dead_inputs[-5:])
            return [self._finding(obs, "critical", "Interface freeze",
                                  f"Screen unchanged for {obs.now - self.static_since:.0f}s after "
                                  f"{len(self.dead_inputs)} inputs ({tried})")]
        return []

    def _from_stall(self, obs: Observation) -> list[Finding]:
        if not obs.app_running or obs.stalled_seconds < self.cfg.freeze_seconds:
            self.stalling = False
            return []
        if self.stalling:
            return []
        self.stalling = True
        after = f" after {obs.action.describe()}" if obs.action is not None else ""
        return [self._finding(obs, "critical", "Interface freeze",
                              f"The game's main thread stood still for {obs.stalled_seconds:.0f}s{after}")]

    def _from_frame_counter(self, obs: Observation) -> list[Finding]:
        # any change counts as alive: the counter starts again from zero when the game is restarted
        if obs.frame_counter != self.counter or not obs.app_running:
            self.counter, self.counter_since = obs.frame_counter, obs.now
            self.counter_inputs, self.reported = [], False
            return []
        if obs.action is not None and obs.action.kind in ("tap", "swipe", "back"):
            self.counter_inputs.append(obs.action)
        stuck_for = obs.now - self.counter_since
        if (self.reported or stuck_for < self.cfg.freeze_seconds
                or len(self.counter_inputs) < self.cfg.freeze_min_inputs):
            return []
        self.reported = True
        tried = "; ".join(x.describe() for x in self.counter_inputs[-5:])
        return [self._finding(obs, "critical", "Interface freeze",
                              f"The game drew no new frame for {stuck_for:.0f}s (frame counter stays at "
                              f"{obs.frame_counter}) after {len(self.counter_inputs)} inputs ({tried})")]


def _responded(obs: Observation) -> bool:
    """Did the last input change the screen? A few new digits ("Coins: 140" -> "Coins: 110") move less than
    0.2% of the pixels, so the words and counters are compared too. Without this a purchase looked like a dead
    input and a working shop was reported as frozen."""
    if obs.state.change >= STATIC:
        return True
    prev = obs.prev_state
    return prev is not None and (prev.texts != obs.state.texts or prev.counters != obs.state.counters)


class SoftLockOracle(Oracle):
    """Logical soft lock: the game still responds, but the agent cannot leave a screen (FR-14)."""

    name = "soft_lock"

    def __init__(self, cfg: OracleConfig):
        self.cfg = cfg

    def observe(self, obs: Observation) -> list[Finding]:
        window = list(obs.recent_signatures)[-self.cfg.soft_lock_steps :]
        if len(window) < self.cfg.soft_lock_steps or not obs.app_running or len(set(window)) > 2:
            return []
        # Only a lock if every way out was tried here: Back and every detected element. Otherwise the
        # agent may simply not have found the exit yet (e.g. random taps on empty space).
        sig, g = obs.state.signature, obs.graph
        tried_all = g.times_tried(sig, Action("back")) > 0 and all(
            g.times_tried(sig, Action("tap", x=e.center[0], y=e.center[1], label=e.label)) > 0
            for e in obs.state.elements
        )
        # ...and no action from these screens is known to lead anywhere else
        trapped = set(window)
        known_exit = any(dst not in trapped for (src, _), dsts in g.edges.items() if src in trapped for dst in dsts)
        if not tried_all or known_exit:
            return []
        # The agent restarts the app after this finding, so it fires once per episode. Use one canonical
        # signature for the trapped screens (e.g. "Sound ON"/"Sound OFF") so repeats are merged in the report.
        texts = ", ".join(obs.state.texts[:5])
        f = self._finding(obs, "major", "Soft lock",
                          f"No way out of this screen after {len(window)} actions (screen: {texts})")
        f.signature = min(set(window))
        return [f]


def magenta_blocks(frame: np.ndarray, min_area: float, min_side: int = 12, min_fill: float = 0.85) -> list[tuple]:
    """Solid magenta rectangles in the frame, as (x, y, w, h) boxes, largest first.

    Unity draws a missing material or shader as a flat #FF00FF quad, so a missing texture is a solid block.
    Pink art (gem highlights, particles) also has pure magenta pixels, but as thin or scattered shapes. Counting
    pixels reported those as bugs (0.5% of the screen in Gem-Match3), so we look at the shape of each region.
    """
    r, g, b = frame[..., 0], frame[..., 1], frame[..., 2]
    # G < 25 and not < 16: the Bridge sends JPEG frames, which lift the green channel a little at block edges
    mask = ((r > 240) & (g < 25) & (b > 240)).astype(np.uint8)
    if not mask.any():
        return []
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    need = min_area * mask.size
    out = []
    for x, y, w, h, area in stats[1:count]:  # row 0 is the background
        if area >= need and w >= min_side and h >= min_side and area / (w * h) >= min_fill:
            out.append((int(area), (int(x), int(y), int(w), int(h))))
    return [box for _, box in sorted(out, reverse=True)]


class RenderingOracle(Oracle):
    """Missing textures (Unity draws broken shaders/materials magenta) and blank screens (FR-15)."""

    name = "rendering"

    def __init__(self, cfg: OracleConfig):
        self.cfg = cfg
        self.blank_run = 0

    def observe(self, obs: Observation) -> list[Finding]:
        f = obs.frame
        out = []
        blocks = magenta_blocks(f, self.cfg.magenta_min_area)
        if blocks:
            x, y, w, h = blocks[0]
            more = f" and {len(blocks) - 1} more" if len(blocks) > 1 else ""
            out.append(self._finding(obs, "major", "Missing texture (magenta placeholder)",
                                     f"Solid magenta block of {w}x{h} px at ({x}, {y}){more}"))
        if obs.app_running and f.std() < 3:
            self.blank_run += 1
            if self.blank_run == self.cfg.blank_steps:
                out.append(self._finding(obs, "major", "Blank screen",
                                         f"Screen has been a single color for {self.blank_run} steps"))
        else:
            self.blank_run = 0
        return out


class InvariantOracle(Oracle):
    """Rules over counters read from the screen, e.g. coins must drop after a purchase (FR-16)."""

    name = "invariant"

    def __init__(self, invariants: list[Invariant]):
        self.invariants = invariants

    def observe(self, obs: Observation) -> list[Finding]:
        out = []
        for inv in self.invariants:
            try:
                if inv.after_action:
                    if obs.prev_state is None or obs.action is None:
                        continue
                    if not re.search(inv.after_action, obs.action.label, re.IGNORECASE):
                        continue
                    ns = {"before": _Ns(obs.prev_state.counters), "after": _Ns(obs.state.counters)}
                else:
                    ns = dict(obs.state.counters)
                ok = eval(inv.expr, {"__builtins__": {}}, ns)
            except (NameError, AttributeError, KeyError):
                continue  # counter not on this screen
            if not ok:
                out.append(self._finding(obs, "major", f"Invariant violated: {inv.name}",
                                         f"`{inv.expr}` is false. Counters: {obs.state.counters}"))
        return out


class _Ns:
    def __init__(self, d: dict):
        self.__dict__.update(d)


def make_oracles(cfg: OracleConfig, invariants: list[Invariant]) -> list[Oracle]:
    return [CrashOracle(), FreezeOracle(cfg), SoftLockOracle(cfg), RenderingOracle(cfg), InvariantOracle(invariants)]


__all__ = ["Observation", "Oracle", "make_oracles"]
