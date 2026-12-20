"""Find legal swaps on a match-3 board from a screenshot alone (no game code, no per-level config).

1. Tiles are saturated, roughly square blobs; each hue bin (red, yellow, green, blue, purple) is a tile kind.
2. The grid pitch is the typical distance between neighbouring tiles; tiles snap to (row, col) with it.
3. A swap is legal if it lines up 3+ of a kind (or a 2x2 square, which many match-3 games also reward).

4. Cells that are not plain tiles are classified by colour: many hues = a special piece (rocket, bomb,
   propeller...), which is activated by swapping it with a neighbour; one strong hue = a blocker (leaves,
   ice...), which is usually the level goal, so matches next to blockers score higher.

Obstacles (crates, vases, doors) are not tiles, so swaps into them are never proposed. A wrong guess costs
one unresponsive swipe: the game snaps the tiles back and the agent learns the move does nothing.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

# OpenCV hue is 0-179
# Yellow starts at 19: wooden crates and boxes are orange-brown (hue ~16) and must not read as yellow tiles.
HUES = {"red": [(0, 7), (172, 179)], "yellow": [(19, 34)], "green": [(50, 85)], "blue": [(95, 128)],
        "purple": [(130, 165)]}


@dataclass
class Move:
    r: int
    c: int
    dr: int
    dc: int
    kind: str  # the tile kind that forms the match
    length: int  # longest line made (4+ usually creates a special tile); 2x2 square counts as 4
    start: tuple[int, int]  # pixel centre of the tile that moves
    end: tuple[int, int]  # pixel centre of the cell it moves into

    @property
    def direction(self) -> str:
        return {(0, 1): "right", (0, -1): "left", (1, 0): "down", (-1, 0): "up"}[(self.dr, self.dc)]

    def describe(self) -> str:
        shape = getattr(self, "shape", "") or (
            "2x2 square" if self.length == 4 and getattr(self, "square", False) else f"line of {self.length}")
        return f"swap {self.kind} tile at row {self.r + 1}, col {self.c + 1} {self.direction} ({shape})"


def _tiles(rgb: np.ndarray, top: float, bottom: float) -> list[tuple[int, int, str, int]]:
    h, w = rgb.shape[:2]
    y0, y1 = int(h * top), int(h * bottom)
    hsv = cv2.cvtColor(rgb[y0:y1], cv2.COLOR_RGB2HSV)
    sat = (hsv[..., 1] > 110) & (hsv[..., 2] > 90)
    lo, hi = (w * 0.05) ** 2, (w * 0.16) ** 2
    out = []
    for kind, ranges in HUES.items():
        mask = np.zeros(sat.shape, np.uint8)
        for a, b in ranges:
            mask |= ((hsv[..., 0] >= a) & (hsv[..., 0] <= b) & sat).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        n, labels, stats, cents = cv2.connectedComponentsWithStats(mask, 8)
        for i in range(1, n):
            bx, by, bw, bh, area = stats[i]
            if not lo <= area <= hi or not 0.6 <= bw / max(bh, 1) <= 1.6 or area < 0.45 * bw * bh:
                continue
            # tiles are drawn in vivid, bright colours; a dull blob of the same hue is part of an obstacle
            # (the navy drill at a marble pillar's end reads as "blue" otherwise)
            px = hsv[by:by + bh, bx:bx + bw][labels[by:by + bh, bx:bx + bw] == i]
            if np.median(px[:, 1]) < 170 or np.median(px[:, 2]) < 170:
                continue
            out.append((int(cents[i][0]), int(cents[i][1]) + y0, kind, int(max(bw, bh))))
    return out


def find_board(rgb: np.ndarray, top: float = 0.2, bottom: float = 0.88) -> tuple[dict, float, tuple] | None:
    """Return ({(row, col): kind}, pitch, (x0, y0)) or None when there is no board on screen."""
    tiles = _tiles(rgb, top, bottom)
    if len(tiles) < 6:
        return None
    pts = np.array([(x, y) for x, y, _, _ in tiles], float)
    size = np.median([s for *_, s in tiles])
    # pitch = median distance to the nearest tile in the same row or column
    near = []
    for i, (x, y) in enumerate(pts):
        d = np.abs(pts - (x, y))
        same_line = ((d[:, 1] < size * 0.3) | (d[:, 0] < size * 0.3)) & (d.sum(1) > size * 0.5)
        if same_line.any():
            near.append(d[same_line].max(1).min())
    if len(near) < 6:
        return None
    pitch = float(np.median(near))
    if not size * 0.9 <= pitch <= size * 1.6:
        return None
    # drop loose blobs (a coin badge, an icon above the board): a real tile has a neighbour one pitch away
    keep = []
    for i, (x, y) in enumerate(pts):
        d = np.abs(pts - (x, y))
        aligned = (d.min(1) < pitch * 0.3) & (d.max(1) > pitch * 0.7) & (d.max(1) < pitch * 2.3)
        # (up to two cells away: a tile boxed in by four specials has no tile right next to it)
        keep.append(bool(aligned.any()))
    keep_arr = np.array(keep)
    pts, tiles = pts[keep_arr], [t for t, k in zip(tiles, keep) if k]
    if len(tiles) < 6:
        return None
    x0, y0 = pts[:, 0].min(), pts[:, 1].min()
    rows = np.round((pts[:, 1] - y0) / pitch)
    cols = np.round((pts[:, 0] - x0) / pitch)
    # The nearest-neighbour pitch is a little short (tiles of different kinds sit a few pixels off centre),
    # and the error adds up across a 9-10 cell board: fit x = x0 + col * pitch (and y) by least squares.
    if len(set(cols)) >= 3 and len(set(rows)) >= 3:
        px, x0 = np.polyfit(cols, pts[:, 0], 1)
        py, y0 = np.polyfit(rows, pts[:, 1], 1)
        if 0.9 < px / pitch < 1.1 and 0.9 < py / pitch < 1.1:
            pitch = float((px + py) / 2)
            rows = np.round((pts[:, 1] - y0) / pitch)
            cols = np.round((pts[:, 0] - x0) / pitch)
    # A lone blob on the first or last row/column (a leaf on the frame, a badge) is decoration, not a tile.
    for _ in range(2):
        for axis in (rows, cols):
            for edge in (axis.min(), axis.max()):
                inner = edge + (1 if edge == axis.min() else -1)
                if (axis == edge).sum() <= 1 and (axis == inner).sum() >= 4:
                    ok = axis != edge
                    pts, rows, cols = pts[ok], rows[ok], cols[ok]
                    tiles = [t for t, k in zip(tiles, ok) if k]
                    break
    shift_r, shift_c = rows.min(), cols.min()
    y0, x0 = y0 + shift_r * pitch, x0 + shift_c * pitch
    grid: dict[tuple[int, int], str] = {}
    for r, c, (*_, kind, _) in zip(rows - shift_r, cols - shift_c, tiles):
        grid.setdefault((int(r), int(c)), kind)
    return grid, pitch, (float(x0), float(y0))


def _lines(grid: dict, r: int, c: int) -> tuple[set, set]:
    """Cells of the same kind in a row and in a column through (r, c), (r, c) included."""
    k = grid.get((r, c))
    out = []
    for dr, dc in ((0, 1), (1, 0)):
        cells = {(r, c)}
        for s in (1, -1):
            i = 1
            while grid.get((r + s * dr * i, c + s * dc * i)) == k:
                cells.add((r + s * dr * i, c + s * dc * i))
                i += 1
        out.append(cells)
    return out[0], out[1]


def _square(grid: dict, r: int, c: int) -> set:
    k = grid.get((r, c))
    for sr in (1, -1):
        for sc in (1, -1):
            cells = {(r + a, c + b) for a in (0, sr) for b in (0, sc)}
            if all(grid.get(x) == k for x in cells):
                return cells
    return set()


def _match(grid: dict, r: int, c: int) -> tuple[int, bool]:
    if grid.get((r, c)) is None:
        return 0, False
    row, col = _lines(grid, r, c)
    return max(len(row), len(col)), bool(_square(grid, r, c))


# What a special is worth when it is made, in "goal hits" it is expected to deliver later. Only useful if
# there are moves left to use it, so it is scaled down near the end of a level (see _horizon).
SPECIAL_VALUE = {"line of 5": 2.0, "L/T shape": 1.2, "line of 4": 0.9, "2x2 square": 0.8, "line of 3": 0.0}


def _score(grid: dict, r: int, c: int) -> tuple[float, int, str]:
    """(special value, tiles cleared, shape) of the match at (r, c); cleared 0 = no match."""
    row, col = _lines(grid, r, c)
    row, col = (row if len(row) >= 3 else set()), (col if len(col) >= 3 else set())
    square = _square(grid, r, c)
    longest = max(len(row), len(col))
    if longest >= 5:
        shape = "line of 5"
    elif row and col:
        shape = "L/T shape"
    elif longest == 4:
        shape = "line of 4"
    elif square:
        shape = "2x2 square"
    elif longest == 3:
        shape = "line of 3"
    else:
        return 0, 0, ""
    return SPECIAL_VALUE[shape], len(row | col | square), shape


def _horizon(moves_left: int | None) -> float:
    """How much a special made now is worth: full with plenty of moves, nothing on the last move."""
    if moves_left is None:
        return 1.0
    return max(0.0, min(1.0, (moves_left - 1) / 6))


def board_box(rgb: np.ndarray, top: float = 0.2, bottom: float = 0.88) -> tuple[int, int, int, int] | None:
    board = find_board(rgb, top, bottom)
    if board is None:
        return None
    grid, pitch, (x0, y0) = board
    rows, cols = [r for r, _ in grid], [c for _, c in grid]
    half = pitch / 2
    return (int(x0 + min(cols) * pitch - half), int(y0 + min(rows) * pitch - half),
            int(x0 + max(cols) * pitch + half), int(y0 + max(rows) * pitch + half))


def _goal_floor(hsv: np.ndarray, grid: dict, pitch: float, x0: float, y0: float) -> set:
    """Tile cells whose floor is a goal layer (ice, glass, frost): cyan or frosted white at the cell's corners,
    where the tile itself does not reach. Clearing a tile there breaks the layer."""
    h, w = hsv.shape[:2]
    o = int(pitch * 0.42)
    out = set()
    for (r, c) in grid:
        x, y = int(x0 + c * pitch), int(y0 + r * pitch)
        pts = [hsv[y + dy, x + dx] for dx in (-o, o) for dy in (-o, o) if 0 <= y + dy < h and 0 <= x + dx < w]
        if not pts:
            continue
        hue, sat, val = np.median(np.array(pts), axis=0)
        if 86 <= hue <= 106 and (sat > 95 or val > 228):
            out.add((r, c))
    return out


def special_type(patch_hsv: np.ndarray) -> str:
    """Which special a cell holds, from its colours (Royal Kingdom / Royal Match art):
    rocket_h / rocket_v (striped cylinder, navy ends; clears its row / column), tnt (red dynamite; 5x5),
    propeller (yellow pinwheel, navy cone; flies to a goal), ball (dark sphere with coloured dots; clears a
    colour), drill (the base of a marble pillar: navy and red, no yellow; not a special at all)."""
    hue, sat, val = patch_hsv[..., 0], patch_hsv[..., 1], patch_hsv[..., 2]
    colourful = (sat > 110) & (val > 90)
    red = (((hue <= 8) | (hue >= 165)) & colourful).mean()
    yellow = ((hue >= 15) & (hue <= 34) & colourful).mean()
    navy_mask = (hue >= 105) & (hue <= 135) & (sat > 80) & (val < 200)
    navy = navy_mask.mean()
    if navy > 0.3 and yellow < 0.12:
        return "drill" if red > 0.15 else "ball"
    if red >= 0.33:
        return "tnt"
    if yellow >= 0.42 and red < 0.22:
        return "propeller"
    if navy >= 0.18:
        ys, xs = np.nonzero(navy_mask)
        return "rocket_h" if xs.std() > 1.1 * max(ys.std(), 1) else "rocket_v"
    return "special"


def _on_board(hsv: np.ndarray, x: int, y: int, pitch: float) -> bool:
    """A cell's corners show the board (lavender), ice/snow or a pale goal; a wall or frame is brown/gold."""
    h, w = hsv.shape[:2]
    o = int(pitch * 0.45)
    pts = [hsv[y + dy, x + dx] for dx in (-o, o) for dy in (-o, o) if 0 <= y + dy < h and 0 <= x + dx < w]
    good = 0
    for hue, sat, val in pts:
        lavender = 98 <= hue <= 128 and 30 <= sat <= 140
        icy = 84 <= hue <= 108 and (sat > 60 or val > 220)
        pale = sat < 45 and val > 190
        leafy = 30 <= hue <= 80 and sat > 100  # ivy covering the cell
        good += lavender or icy or pale or leafy
    return good >= 2


def _longest_run(mask: np.ndarray, axis: int) -> np.ndarray:
    """Length of the longest run of True along `axis`, for every row (axis=1) or column (axis=0)."""
    m = mask if axis == 0 else mask.T  # runs go down the first axis
    best = np.zeros(m.shape[1], int)
    cur = np.zeros(m.shape[1], int)
    for line in m:
        cur = np.where(line, cur + 1, 0)
        best = np.maximum(best, cur)
    return best


def _frame(hsv: np.ndarray, tiles_box: tuple[float, float, float, float], pitch: float,
           top: float = 0.2, bottom: float = 0.88) -> tuple[float, float, float, float]:
    """The board's gold frame around the tiles (x0, y0, x1, y1): the nearest long gold line on each side of
    the tiles. Ivy or pillars can hide whole rows and columns of the board, so the tiles alone under-state
    it; but scenery above the board (a castle with gold trim on a boss level) has gold lines too, so only
    the line closest to the tiles counts, never one further out. No line on a side: the tiles' own edge."""
    h, w = hsv.shape[:2]
    a, b = int(h * top), int(h * bottom)
    gold = (hsv[a:b, :, 0] >= 14) & (hsv[a:b, :, 0] <= 30) & (hsv[a:b, :, 1] > 140) & (hsv[a:b, :, 2] > 170)
    # a frame line is one unbroken gold stroke several cells long; a stack of gold roofs (birdhouses down
    # a column) has as much gold but in pieces
    rows = np.nonzero(_longest_run(gold, axis=1) > max(w * 0.25, 3 * pitch))[0] + a
    cols = np.nonzero(_longest_run(gold, axis=0) > max((b - a) * 0.3, 3 * pitch))[0]
    tx0, ty0, tx1, ty1 = tiles_box
    m = pitch * 0.3

    def nearest(lines, edge, below):
        side = [v for v in lines if (v > edge + m if below else v < edge - m)]
        return float(min(side) if below else max(side)) if side else edge

    return nearest(cols, tx0, False), nearest(rows, ty0, False), nearest(cols, tx1, True), nearest(rows, ty1, True)


def _cells(rgb: np.ndarray, grid: dict, pitch: float, x0: float, y0: float) -> tuple[set, set]:
    """Classify the non-tile cells inside the board's bounding box: (specials, blockers)."""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    h, w = rgb.shape[:2]
    rows, cols = [r for r, _ in grid], [c for _, c in grid]
    box = (x0 + min(cols) * pitch, y0 + min(rows) * pitch, x0 + max(cols) * pitch, y0 + max(rows) * pitch)
    fx0, fy0, fx1, fy1 = _frame(hsv, box, pitch)  # widen to the frame: ivy, pillars hide rows and columns
    rows += [r for r in range(-20, 30) if fy0 < y0 + r * pitch < fy1]
    cols += [c for c in range(-20, 30) if fx0 < x0 + c * pitch < fx1]
    half = max(int(pitch * 0.35), 2)
    specials: dict[tuple[int, int], str] = {}
    blockers: set = set()
    for r in range(min(rows), max(rows) + 1):
        for c in range(min(cols), max(cols) + 1):
            if (r, c) in grid:
                continue
            x, y = int(x0 + c * pitch), int(y0 + r * pitch)
            if not (half <= x < w - half and half <= y < h - half):
                continue
            patch = hsv[y - half:y + half, x - half:x + half].reshape(-1, 3)
            sat = (patch[:, 1] > 110) & (patch[:, 2] > 90)
            if sat.mean() < 0.4:
                # not colourful: board background, a gap, or a pale goal (marble pillar, ice block, no tile)
                pale = ((patch[:, 1] < 40) & (patch[:, 2] > 215)).mean()
                icy = ((patch[:, 0] >= 84) & (patch[:, 0] <= 104)
                       & ((patch[:, 1] > 95) | (patch[:, 2] > 228))).mean()
                if pale >= 0.3 or icy >= 0.5:
                    blockers.add((r, c))
                continue
            if not _on_board(hsv, x, y, pitch):
                continue  # the gap between two parts of the board (wall, frame), not a cell
            bins = np.histogram(patch[sat, 0], bins=[0, 10, 22, 35, 85, 130, 160, 181])[0] / len(patch)
            if (bins > 0.06).sum() >= 3:
                specials[(r, c)] = special_type(hsv[y - half:y + half, x - half:x + half])
            else:
                blockers.add((r, c))
    # A colourful obstacle bigger than one cell (a box of candles, a 2x2 chest) shows up as a 2x2 block of
    # "specials": those are blockers, not pieces that can be set off.
    big = {(r + a, c + b) for r, c in specials for a in (0, 1) for b in (0, 1)
           if all((r + i, c + j) in specials for i in (0, 1) for j in (0, 1))}
    # the coloured base of a marble pillar (blue drill, red trim) looks like a special: it is part of the goal
    parts = {cell for cell, kind in specials.items() if kind == "drill"}
    out = {cell: kind for cell, kind in specials.items() if cell not in big and cell not in parts}
    return out, blockers | big | parts


def _all_matches(grid: dict) -> set:
    """Every cell that is part of a line of 3+ on this board."""
    out = set()
    for cell in grid:
        row, col = _lines(grid, *cell)
        out |= (row if len(row) >= 3 else set()) | (col if len(col) >= 3 else set())
    return out


def _cascade(grid: dict, cleared: set, rounds: int = 3) -> set:
    """Cells cleared by chain reactions after `cleared` is removed: tiles above fall into the gaps (only down
    their own column, through cells that hold tiles), new lines of 3+ clear, and so on. New tiles dropping
    in from the top are unknown, so only matches among tiles already on the board count: a lower bound."""
    g = {cell: kind for cell, kind in grid.items() if cell not in cleared}
    holes = set(cleared)
    extra: set = set()
    for _ in range(rounds):
        for c in {c for _, c in holes}:
            col = sorted(r for r, cc in [*g, *holes] if cc == c)
            stack = [g[(r, c)] for r in col if (r, c) in g]  # top to bottom, gaps closed
            for r in col:
                g.pop((r, c), None)
            for r, kind in zip(reversed(col), reversed(stack)):
                g[(r, c)] = kind  # tiles settle at the bottom of the column
        holes = set()
        found = _all_matches(g)
        if not found:
            break
        extra |= found
        for cell in found:
            g.pop(cell)
        holes = found
    return extra


def made_special(grid: dict, r: int, c: int, shape: str) -> str | None:
    """The special a match makes (help pages): 4 in a row across makes a rocket that fires up and down,
    4 in a column makes one that fires across; L/T makes TNT, 2x2 a propeller, 5 in a line a ball."""
    if shape == "line of 5":
        return "ball"
    if shape == "L/T shape":
        return "tnt"
    if shape == "2x2 square":
        return "propeller"
    if shape == "line of 4":
        row, _ = _lines(grid, r, c)
        return "rocket_v" if len(row) >= 4 else "rocket_h"
    return None


def blast(kind: str, other: str | None, at: tuple, cells: set, goals: set, grid: dict,
          rows: int, cols: int) -> tuple[set, int]:
    """Cells a special (or two combined) clears when set off at `at`, per the game's help pages, plus the
    number of goals propellers fly to (they pick a goal, not a fixed area)."""
    r, c = at

    def lines(rs=(), cs=()):
        return {cell for cell in cells if cell[0] in rs or cell[1] in cs}

    def square(radius):
        return {cell for cell in cells if abs(cell[0] - r) <= radius and abs(cell[1] - c) <= radius}

    pair = {kind, other or ""}
    rocket = {"rocket_h", "rocket_v"}
    if other is None:
        if kind == "rocket_h":
            return lines(rs=(r,)), 0
        if kind == "rocket_v":
            return lines(cs=(c,)), 0
        if kind == "tnt":
            return square(2), 0
        if kind == "propeller":
            return square(0) | {(r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)}, 1
        if kind == "ball":  # clears every tile of the swapped tile's colour
            colour = grid.get(at)
            return {cell for cell, k in grid.items() if k == colour} if colour else set(), 0
        return square(1), 0  # unknown special: assume a small blast
    if "ball" in pair:
        return set(cells), 0  # a ball with another special: most of the board
    if pair <= rocket | {""} and len(pair & rocket) == 2 or (kind in rocket and other in rocket):
        return lines(rs=(r,), cs=(c,)), 0
    if pair & rocket and "tnt" in pair:
        return lines(rs=(r - 1, r, r + 1), cs=(c - 1, c, c + 1)), 0
    if kind == "tnt" and other == "tnt":
        return square(4), 0
    if kind == "propeller" and other == "propeller":
        return square(0), 3
    if "propeller" in pair:  # carries the other special to a goal: count its area around the goal-densest spot
        partner = other if kind == "propeller" else kind
        best = max(goals, key=lambda g: len(blast(partner, None, g, cells, goals, grid, rows, cols)[0] & goals),
                   default=at)
        return blast(partner, None, best, cells, goals, grid, rows, cols)[0], 0
    return square(1), 0


@dataclass
class ReadBoard:
    """A board read off one screenshot: the model to search on, and where its cells are on screen."""

    board: object  # match3_sim.Board
    pitch: float
    origin: tuple[float, float]

    def px(self, cell) -> tuple[int, int]:
        return int(self.origin[0] + cell[1] * self.pitch), int(self.origin[1] + cell[0] * self.pitch)

    def cell(self, x: float, y: float) -> tuple[int, int]:
        return round((y - self.origin[1]) / self.pitch), round((x - self.origin[0]) / self.pitch)


def read_board(rgb: np.ndarray, top: float = 0.2, bottom: float = 0.88) -> ReadBoard | None:
    from .match3_sim import Board

    found = find_board(rgb, top, bottom)
    if found is None:
        return None
    grid, pitch, (x0, y0) = found
    specials, blockers = _cells(rgb, grid, pitch, x0, y0)
    _fixed_rows_of_specials(specials, blockers)
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    floor = _goal_floor(hsv, grid, pitch, x0, y0)
    return ReadBoard(Board(dict(grid), dict(specials), set(blockers), set(floor),
                           groups=_objects(hsv, blockers, pitch, x0, y0)), pitch, (x0, y0))


def _objects(hsv: np.ndarray, blockers: set, pitch: float, x0: float, y0: float) -> dict:
    """Group the cells of big pale obstacles (a marble pillar lying across 3-4 cells, with its navy drill)
    into one object each: the game moves a pillar one step per neighbouring match, not one per cell."""
    half = max(int(pitch * 0.35), 2)
    h, w = hsv.shape[:2]
    big = set()
    for r, c in blockers:
        x, y = int(x0 + c * pitch), int(y0 + r * pitch)
        patch = hsv[max(y - half, 0):min(y + half, h), max(x - half, 0):min(x + half, w)].reshape(-1, 3)
        if not len(patch):
            continue
        pale = ((patch[:, 1] < 45) & (patch[:, 2] > 190)).mean()
        navy = ((patch[:, 0] >= 105) & (patch[:, 0] <= 135) & (patch[:, 1] > 80) & (patch[:, 2] < 200)).mean()
        if pale >= 0.25 or navy >= 0.3:
            big.add((r, c))
    # a pillar is a straight run (across or down); two pillars stacked side by side stay two objects
    groups: dict = {}
    gid = 0
    for dr, dc in ((0, 1), (1, 0)):
        for r, c in sorted(big):
            if (r, c) in groups or (r - dr, c - dc) in big and (r - dr, c - dc) not in groups:
                continue
            run = [(r, c)]
            while (run[-1][0] + dr, run[-1][1] + dc) in big and (run[-1][0] + dr, run[-1][1] + dc) not in groups:
                run.append((run[-1][0] + dr, run[-1][1] + dc))
            if len(run) >= 2 or (dr, dc) == (1, 0):
                for cell in run:
                    groups[cell] = gid
                gid += 1
    return groups


def find_moves(rgb: np.ndarray, top: float = 0.2, bottom: float = 0.88, limit: int = 30,
               moves_left: int | None = None) -> list[Move]:
    rb = read_board(rgb, top, bottom)
    return moves_from(rb, moves_left, limit) if rb else []


def moves_from(rb: ReadBoard, moves_left: int | None = None, limit: int = 30) -> list[Move]:
    """Legal moves, best first, ranked by goal progress with a two-move lookahead (see match3_sim):
    goals hit now (blockers next to a match or in a blast, ice/snow under cleared tiles), cascades among
    the tiles on screen, the best follow-up move on the board left behind (so a rocket made now and fired
    next move counts), and what the specials left on the board could still hit. Near the end of a level
    the lookahead shrinks: on the last move only the move itself counts."""
    from .match3_sim import search

    b = rb.board
    grid, specials = b.tiles, b.specials  # type: ignore[attr-defined]
    lengths = {"line of 5": 5, "L/T shape": 5, "line of 4": 4, "2x2 square": 4, "line of 3": 3}
    moves = []
    for a, o, out, score in search(b, moves_left):  # type: ignore[arg-type]
        (r, c), (r2, c2) = a, o
        if a in specials or o in specials:
            kind = "special"
            if o in specials and a not in specials:
                (r, c), (r2, c2) = o, a  # swipe the special into the tile, like a player would
        else:
            if out.at == a:
                (r, c), (r2, c2) = o, a  # name the tile that moves into the match
            kind = grid[(r, c)]
        m = Move(r, c, r2 - r, c2 - c, kind, lengths.get(out.shape, 0), rb.px((r, c)), rb.px((r2, c2)))
        m.shape = out.shape  # type: ignore[attr-defined]
        m.square = out.shape == "2x2 square"  # type: ignore[attr-defined]
        m.hits = out.hits  # type: ignore[attr-defined]
        m.made = out.made  # type: ignore[attr-defined]
        m.score = score  # type: ignore[attr-defined]
        moves.append(m)
    return moves[:limit]


def _fixed_rows_of_specials(specials: dict, blockers: set) -> None:
    """Four or more "specials" of one kind down a whole column or along a row are not specials, which
    the game makes one at a time: they are a fixed line of obstacles (birdhouses, boxes) to break."""
    lines: dict = {}
    for (r, c), kind in specials.items():
        lines.setdefault(("c", c, kind), []).append((r, c))
        lines.setdefault(("r", r, kind), []).append((r, c))
    for cells in lines.values():
        if len(cells) >= 4:
            for cell in cells:
                if cell in specials:
                    del specials[cell]
                    blockers.add(cell)
