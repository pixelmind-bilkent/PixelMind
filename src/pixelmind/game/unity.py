"""Match-3 played through the PixelMind Bridge: the board comes from the game itself (IPixelMindBoard), not from
the screenshot. Everything after reading the board (the solver, its lookahead, dud-swap memory, level notebook)
is the same Match3 plugin that plays Royal Kingdom."""

from __future__ import annotations

from ..perception.match3 import ReadBoard, moves_from
from ..perception.match3_sim import Board
from . import GameView, register
from .match3 import Match3


def read_bridge_board(state) -> tuple[ReadBoard, dict] | None:
    snap = getattr(state, "bridge", None) or {}
    b = (snap.get("board") or {}).get("board")
    if not b or not b.get("cells"):
        return None
    rows, cols = b["rows"], b["cols"]
    pos = b["positions"]
    sx, sy = getattr(state, "bridge_scale", (1.0, 1.0))
    # Cell kinds follow IPixelMindBoard: "red" = a coloured tile, "special:rocket_h" = a special the solver knows
    # (rocket_h, rocket_v, tnt, ball, propeller), "blocker:box" = an obstacle that is a level goal, null = empty.
    tiles, specials, blockers = {}, {}, set()
    for r in range(rows):
        for c in range(cols):
            kind = b["cells"][r][c]
            if kind is None:
                continue
            if kind.startswith("special:"):
                specials[(r, c)] = kind.split(":", 1)[1]
            elif kind.startswith("blocker:"):
                blockers.add((r, c))
            else:
                tiles[(r, c)] = kind
    x0, y0 = pos[0][0] * sx, pos[0][1] * sy
    if cols > 1:
        pitch = (pos[1][0] - pos[0][0]) * sx
    elif rows > 1:
        pitch = (pos[cols][1] - pos[0][1]) * sy
    else:
        pitch = 1.0
    return ReadBoard(Board(tiles, specials, blockers), abs(pitch) or 1.0, (x0, y0)), b


def _layout(rb: ReadBoard) -> tuple:
    b = rb.board
    return tuple(sorted({**b.tiles, **{k: "special:" + v for k, v in b.specials.items()}}.items()))


@register("unity_match3")
class UnityMatch3(Match3):
    def look(self, frame, state) -> GameView:
        self._track_level(state)
        read = read_bridge_board(state)
        if read is None:
            return GameView(in_level=False)
        rb, raw = read
        if not raw.get("accepts_input", True):
            # a cascade is running or a popup is on top: wait instead of swapping into the animation
            return GameView(in_level=True, moves=[], info={"layout": _layout(rb)})
        layout = _layout(rb)
        if layout != getattr(self, "layout", None):
            # The game itself says the board is settled: no need to wait a step for falling tiles, as the
            # screenshot-based plugin must. A new board makes every swap worth trying again.
            self.layout = layout
            self.tried.clear()
        moves_left = raw.get("moves_left", -1)
        moves = moves_from(rb, moves_left if moves_left >= 0 else None)
        xs = [p[0] for p in raw["positions"]]
        ys = [p[1] for p in raw["positions"]]
        half = rb.pitch / 2
        box = (int(min(xs) - half), int(min(ys) - half), int(max(xs) + half), int(max(ys) + half))
        if moves and self.level_text:
            self.level_seen = state.step
        return GameView(in_level=True, moves=moves, board=box, info={"layout": _layout(rb)})

    def moves_left(self, state) -> int | None:
        read = read_bridge_board(state)
        if read is None:
            return None
        n = read[1].get("moves_left", -1)
        return n if n >= 0 else None
