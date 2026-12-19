"""The board reader finds tiles by colour, snaps them to a grid and proposes only legal swaps."""

import numpy as np

from pixelmind.perception.match3 import board_box, find_board, find_moves

COLORS = {"R": (220, 30, 30), "Y": (240, 200, 20), "G": (40, 190, 60), "B": (30, 90, 230)}


def draw(rows: list[str], cell: int = 80, top: int = 500) -> np.ndarray:
    """A fake screenshot: one coloured square per tile, '.' = empty cell (an obstacle)."""
    img = np.full((1600, 720, 3), 40, np.uint8)
    for r, row in enumerate(rows):
        for c, k in enumerate(row):
            if k in COLORS:
                y, x = top + r * cell, 40 + c * cell
                img[y + 8 : y + cell - 8, x + 8 : x + cell - 8] = COLORS[k]
    return img


def test_reads_the_grid():
    grid, pitch, _ = find_board(draw(["RGBY", "GRBY", "BYRG", "YBGR"]))
    assert abs(pitch - 80) <= 1
    assert grid[(0, 0)] == "red" and grid[(1, 2)] == "blue" and grid[(3, 0)] == "yellow"


def legal_swaps(rows: list[str]) -> set[tuple[int, int, int, int]]:
    """Reference: try every swap of two adjacent tiles and keep those that line up 3 or make a 2x2 square."""
    g = {(r, c): k for r, row in enumerate(rows) for c, k in enumerate(row) if k in COLORS}

    def hit(g, r, c):
        k = g[(r, c)]
        for dr, dc in ((0, 1), (1, 0)):
            n = 1 + sum(1 for i in range(1, 9) if all(g.get((r + dr * j, c + dc * j)) == k for j in range(1, i + 1)))
            n += sum(1 for i in range(1, 9) if all(g.get((r - dr * j, c - dc * j)) == k for j in range(1, i + 1)))
            if n >= 3:
                return True
        return any(all(g.get((r + a, c + b)) == k for a in (0, sr) for b in (0, sc)) for sr in (1, -1) for sc in (1, -1))

    out = set()
    for (r, c), kind in g.items():
        for o in ((r, c + 1), (r + 1, c)):
            if o in g and g[o] != kind:
                h = dict(g)
                h[(r, c)], h[o] = h[o], h[(r, c)]
                if hit(h, r, c) or hit(h, *o):
                    out.add((r, c, *o))
    return out


def test_finds_exactly_the_legal_swaps():
    for rows in (["RRGR", "YBYB", "BYBY"], ["RGBY", "GRBY", "BYRG", "YBGR"], ["RR.R", "YGYB", "GYBG"]):
        found = {(m.r, m.c, m.r + m.dr, m.c + m.dc) for m in find_moves(draw(rows))}
        found = {(a, b, c, d) if (a, b) < (c, d) else (c, d, a, b) for a, b, c, d in found}
        assert found == legal_swaps(rows), rows


def test_describes_the_swap():
    m = next(m for m in find_moves(draw(["RRGR", "YBYB", "BYBY"])) if (m.r, m.c) == (0, 3))
    assert m.describe() == "swap red tile at row 1, col 4 left (line of 3)"


def test_never_swaps_into_an_obstacle():
    # Lining up the reds would need the empty cell at (0, 2): no swap may touch it.
    moves = find_moves(draw(["RR.R", "YGYB", "GYBG"]))
    assert all((0, 2) not in ((m.r, m.c), (m.r + m.dr, m.c + m.dc)) for m in moves)
    assert all(m.kind != "red" for m in moves)


def test_no_board_no_moves():
    blank = np.full((1600, 720, 3), 40, np.uint8)
    assert find_moves(blank) == [] and board_box(blank) is None


def test_prefers_specials_over_plain_lines():
    # Moving (2,2) red up makes a line of 5 on row 1; moving (0,3) red down only makes a line of 3 there.
    moves = find_moves(draw(["GBYRY", "RRGRR", "YGRBG", "BYBGB"]))
    assert moves[0].describe().startswith("swap red tile at row 3, col 3 up (line of 5)")


def test_goal_hits_beat_specials_and_specials_fade_on_the_last_moves():
    from pixelmind.perception.match3 import SPECIAL_VALUE, _horizon

    assert _horizon(None) == 1.0 and _horizon(1) == 0.0 and _horizon(20) == 1.0
    assert 0 < _horizon(4) < 1
    # a special is worth less than two goal hits right now, so breaking ice beats farming specials
    assert max(SPECIAL_VALUE.values()) * 10 <= 2 * 10


def test_moves_left_is_read_under_the_moves_label():
    from pixelmind.config import Profile
    from pixelmind.game import make_game
    from pixelmind.types import Element, ScreenState

    g = make_game(Profile.model_validate({"game": "match3", "level_text": "Hamle"}))
    s = ScreenState(0, 828, 1792, [Element("a", "text", "Hamle", (656, 110, 771, 154)),
                                   Element("b", "text", "13", (661, 171, 763, 259)),
                                   Element("c", "text", "37", (531, 218, 585, 259))], [], {}, "s", 0.1)
    assert g.moves_left(s) == 13


def test_cascade_counts_the_free_follow_up_match():
    from pixelmind.perception.match3 import _cascade

    # column 0 holds B over R over (cleared); when the cleared cell empties, B and R fall one row and
    # the R lands next to the two R's on the bottom row: a free line of 3.
    grid = {(0, 0): "B", (1, 0): "R", (2, 0): "Y", (2, 1): "R", (2, 2): "R", (1, 1): "G", (1, 2): "B",
            (0, 1): "Y", (0, 2): "G"}
    assert _cascade(grid, {(2, 0)}) == {(2, 0), (2, 1), (2, 2)}
    assert _cascade(grid, {(0, 1)}) == set()  # nothing lines up after that one


def test_a_column_of_identical_specials_is_a_line_of_obstacles():
    from pixelmind.perception.match3 import _fixed_rows_of_specials

    specials = {(r, -1): "rocket_h" for r in range(10)} | {(4, 4): "propeller", (2, 2): "rocket_h"}
    blockers: set = set()
    _fixed_rows_of_specials(specials, blockers)
    assert specials == {(4, 4): "propeller", (2, 2): "rocket_h"}
    assert blockers == {(r, -1) for r in range(10)}
