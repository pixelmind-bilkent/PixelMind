"""Match-3 plugin (Royal Match, Royal Kingdom...): reads the board, offers legal swaps, plays the best one."""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..perception.match3 import board_box, moves_from, read_board
from ..types import Action, Decision
from . import Game, GameView, register

LEVEL = re.compile(r"(?:b[öo]l[üu]m|level)\s*(\d+)", re.IGNORECASE)


class Notebook:
    """What the agent learnt about each level, kept between attempts (and runs): where goals were still
    left on the board when an attempt ran out of moves, and wins. The layout of a level is the same on
    every attempt (only the tile colours change), so goals that were left over last time sit in the
    hard-to-reach spots: the next attempt aims at them first (they count double in the solver)."""

    def __init__(self, path: Path):
        self.path = path
        try:
            self.levels: dict[str, dict] = json.loads(path.read_text())
        except (OSError, ValueError):
            self.levels = {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.levels, indent=1))

    def lost(self, level: int, left: list[tuple[int, int]]) -> None:
        entry = self.levels.setdefault(str(level), {"tries": 0, "wins": 0, "left": []})
        entry["tries"] += 1
        entry["left"] = (entry["left"] + [left])[-3:]  # the last three attempts
        self._save()

    def won(self, level: int) -> None:
        entry = self.levels.setdefault(str(level), {"tries": 0, "wins": 0, "left": []})
        entry["tries"] += 1
        entry["wins"] += 1
        self._save()

    def not_special(self, level: int, point: tuple[int, int]) -> None:
        """Something read as a special did nothing when swapped twice: an obstacle (a birdhouse, a box)."""
        entry = self.levels.setdefault(str(level), {"tries": 0, "wins": 0, "left": []})
        pts = entry.setdefault("not_special", [])
        if list(point) not in pts:
            pts.append(list(point))
            self._save()

    def obstacles(self, level: int | None) -> list[tuple[int, int]]:
        entry = self.levels.get(str(level)) if level is not None else None
        return [tuple(pt) for pt in (entry or {}).get("not_special", [])]

    def focus(self, level: int | None) -> list[tuple[int, int]]:
        """Screen points of goals left over in past lost attempts of this level."""
        entry = self.levels.get(str(level)) if level is not None else None
        return [tuple(pt) for attempt in (entry or {}).get("left", []) for pt in attempt]


@register("match3")
class Match3(Game):
    def look(self, frame, state) -> GameView:
        in_level = self.in_level(state)
        self._track_level(state)  # "Bölüm 13" shows on the map and the level popups, not inside the level
        rb = board = read_board(frame)
        self.see_arrow(frame, in_level)
        # A full grid of tiles is a level even without the "moves" box (timed mini-games); a few coloured
        # icons on a shop or map screen are not.
        if not (in_level or not self.level_text or (board and len(board.board.tiles) >= 30)):
            return GameView(in_level=False)
        moves = []
        if rb is not None:
            b = rb.board
            for x, y in self.notebook.obstacles(self.level):  # learnt: looks special, is an obstacle (a goal)
                cell = rb.cell(x, y)
                if cell in b.specials:
                    del b.specials[cell]
                    b.blockers.add(cell)
            b.focus = {rb.cell(x, y) for x, y in self.notebook.focus(self.level)} & b.goals
            moves = moves_from(rb, self.moves_left(state))
            if moves:  # a live board (not one dimmed behind the out-of-moves popup)
                self.goals_left = [rb.px(cell) for cell in sorted(b.goals)]
        if moves and self.level_text:
            self.level_seen = state.step
        layout = tuple(sorted(board.board.tiles.items())) if board else ()
        return GameView(in_level=in_level or bool(moves), moves=moves, board=board_box(frame),
                        info={"layout": layout})

    @property
    def notebook(self) -> Notebook:
        if getattr(self, "_notebook", None) is None:
            self._notebook = Notebook(Path(".cache/levels") / f"{self.p.name or 'game'}.json")
        return self._notebook

    level: int | None = None

    def _track_level(self, state) -> None:
        """Level number from "Bölüm 13" / "Level 13" on screen; a higher number than before means a win."""
        for t in state.texts:
            m = LEVEL.search(t)
            if m:
                n = int(m.group(1))
                if self.level is not None and n == self.level + 1:
                    self.notebook.won(self.level)
                self.level = n
                return

    def moves_left(self, state) -> int | None:
        """The number under the level's "moves" label (Royal Kingdom: "Hamle"), read by OCR."""
        if not self.level_text:
            return None
        label = next((e for e in state.elements if self.level_text in e.label.lower()), None)
        if label is None:
            return None
        lx = (label.box[0] + label.box[2]) / 2
        below = [e for e in state.elements if e.label.isdigit() and abs((e.box[0] + e.box[2]) / 2 - lx) < 80
                 and 0 <= e.box[1] - label.box[3] < 150]
        return int(below[0].label) if below else None

    def play(self, cands, view, state) -> Decision | None:
        """Inside a level the board solver plays, not the language models: faster, free and better.
        A swap that left the screen unchanged (a misread tile) is skipped until the board moves."""
        if view.in_level:
            self.left_level_step = state.step  # the base plugin only sees the level's popups, not its moves
        out = self.give_up(state)
        if out is not None:
            if self.level is not None and getattr(self, "goals_left", None) is not None:
                self.notebook.lost(self.level, self.goals_left)  # aim there next time
                self.goals_left = None
            return out
        if not view.moves:
            pressed = super().play(cands, view, state)  # a level popup: Retry, Play, Skip...
            if pressed is not None and pressed.action.kind == "tap":
                return pressed
            if view.in_level:
                # Level on screen but no tiles readable: an overlay ("new item unlocked", a tip) dims the
                # board and waits for a tap. After a few still frames tap the empty sky above the board,
                # which closes such overlays and never hits a booster, a tile or the HUD.
                self.idle = getattr(self, "idle", 0) + 1 if state.change < 0.01 else 0
                if self.idle >= 3:
                    self.idle = 0
                    self.dismissals = getattr(self, "dismissals", 0) + 1
                    if self.dismissals == 4 and not self.p.on_phone:
                        # Three taps closed nothing. Try Back once, so that "no way out" is said only after
                        # every way was tried (the soft lock oracle asks for it). Not on a phone: there Back
                        # can offer to leave the level, and leaving costs a life.
                        return Decision(Action("back"), 1.0, "heuristic", reason="the overlay stays: try Back once")
                    tap = Action("tap", x=state.width // 2, y=int(state.height * 0.3), label="dismiss overlay")
                    return Decision(tap, 1.0, "heuristic", reason="board hidden by an overlay: tap to close it")
            return pressed
        self.idle = self.dismissals = 0
        # Only a change in the tiles themselves means the last swap worked: idle animations (leaves
        # swaying, a character blinking) change pixels too and must not make a dud swap look new.
        layout = view.info.get("layout")
        if not hasattr(self, "bad") or self.bad_level != self.level:
            self.bad_level, self.duds, self.bad = self.level, {}, set()
        pending = getattr(self, "pending", None)
        if pending is not None:
            self.pending = None
            if _same(layout, pending[1]):  # the last swap changed no tile: a misread, scenery or a locked cell
                self.duds[pending[0]] = self.duds.get(pending[0], 0) + 1
                if self.duds[pending[0]] >= 2:
                    self.bad.add(pending[0])  # never try this swipe again in this level
                    if pending[2] and self.level is not None:  # a "special" that never goes off
                        self.notebook.not_special(self.level, pending[2])
        cands = {k: a for k, a in cands.items() if not (k.startswith("m") and _swipe(a) in self.bad)}
        if not _same(layout, getattr(self, "layout", None)):
            # The tiles moved since the last look: a cascade may still be falling. Look again before
            # swapping, so the move is chosen on the board that will actually be there (a human waits too).
            self.layout = layout
            self.tried.clear()
            self.settle = getattr(self, "settle", 0) + 1
            if self.settle <= 3:
                return Decision(Action("wait"), 1.0, "heuristic", reason="tiles still falling: wait for the board")
        self.settle = 0
        for key, a in cands.items():
            if key.startswith("m") and a.label not in self.tried:
                self.tried.add(a.label)
                special = (a.x, a.y) if "special" in (a.label or "") else None
                self.pending = (_swipe(a), layout, special)
                return Decision(a, 1.0, "heuristic", reason="best swap for the level goals and moves left")
        return Decision(Action("wait"), 1.0, "heuristic", reason="every swap was tried: let the board settle")


def _same(a, b) -> bool:
    """Two board layouts match, allowing one cell to flicker (a sparkle over a tile, a half-faded tile)."""
    if a is None or b is None:
        return a is b
    da, db = dict(a), dict(b)
    return sum(da.get(k) != db.get(k) for k in set(da) | set(db)) <= 1


def _swipe(a) -> tuple:
    """Where a swap starts and ends on screen (cells do not move within a level, tile colours do)."""
    return (round(a.x / 20), round(a.y / 20), round((a.x2 or 0) / 20), round((a.y2 or 0) / 20))
