from pixelmind.perception.match3_sim import Board, _fall, apply, blast, search


def grid(rows: list[str]) -> dict:
    names = {"R": "red", "G": "green", "B": "blue", "Y": "yellow"}
    return {(r, c): names[ch] for r, line in enumerate(rows) for c, ch in enumerate(line) if ch in names}


def test_tiles_fall_but_not_through_a_blocker():
    b = Board({(0, 0): "red", (1, 0): "blue", (3, 0): "green"}, blockers={(2, 0)}, cells={(0, 0), (1, 0), (2, 0),
                                                                                           (3, 0), (4, 0)})
    _fall(b)
    assert b.tiles[(4, 0)] == "green" and b.tiles[(3, 0)] is None  # green fell, refill unknown
    assert b.tiles[(0, 0)] == "red" and b.tiles[(1, 0)] == "blue"  # held up by the blocker


def test_match_next_to_a_blocker_and_on_ice_counts_as_hits():
    b = Board(grid(["RRGR", "GBYB"]), blockers={(2, 0)}, cells=set(grid(["RRGR", "GBYB"])) | {(2, 0)},
              floor={(0, 1)})
    out = apply(b, (0, 2), (0, 3))  # red slides left: RRR on row 0
    assert out is not None and out.shape == "line of 3"
    assert out.hits == 1  # the ice under (0, 1); the blocker at (2, 0) is not next to row 0


def test_lookahead_prefers_making_a_rocket_that_reaches_the_goals():
    # Row 0 can become RRRR (a vertical rocket at col 3); column 3 is full of blockers below it.
    rows = ["RRBRG", "GYRYB", "BGYGY", "YBGBG"]
    tiles = grid(rows)
    blockers = {(4, 3), (5, 3), (6, 3)}
    cells = set(tiles) | blockers
    b = Board(tiles, blockers=blockers, cells=cells)
    best = search(b, moves_left=10)[0]
    assert best[2].made == "rocket_v"


def test_rocket_and_tnt_combo_clears_three_rows_and_columns():
    b = Board({(r, c): "red" for r in range(7) for c in range(7)})
    area, _ = blast("rocket_h", "tnt", (3, 3), b)
    assert (0, 2) in area and (6, 4) in area and (2, 0) in area and (0, 0) not in area


def test_a_match_along_a_long_pillar_is_one_hit_not_four():
    tiles = {(0, 0): "red", (0, 1): "red", (0, 2): "green", (0, 3): "red", (1, 2): "blue"}
    pillar = {(1, 0), (1, 1), (1, 3)}
    cells = set(tiles) | pillar
    loose = Board(dict(tiles), blockers=set(pillar), cells=cells)
    one = Board(dict(tiles), blockers=set(pillar), cells=cells, groups=dict.fromkeys(pillar, 0))
    assert apply(loose, (0, 2), (0, 3)).hits == 2  # (1, 0) and (1, 1) touch the red line
    assert apply(one, (0, 2), (0, 3)).hits == 1


def test_on_a_boss_board_specials_are_set_off_not_hoarded():
    from pixelmind.perception.match3_sim import Board, search

    # a rocket that can go off now, and a plain line of 3 elsewhere; no goals on the board
    tiles = {(r, c): ["red", "blue", "green", "yellow"][(r * 2 + c) % 4] for r in range(7) for c in range(7)}
    tiles[(6, 0)] = tiles[(6, 1)] = "red"
    tiles[(6, 2)] = "blue"
    tiles[(5, 2)] = "red"
    tiles[(3, 3)] = None
    b = Board(tiles=tiles, specials={(3, 3): "rocket_h"})
    assert not b.goals
    best = search(b, 20)[0]
    assert "rocket" in best[2].shape or best[2].shape.startswith(("set off", "combine"))


def test_in_the_endgame_specials_on_the_board_are_set_off_not_kept():
    from pixelmind.perception.match3_sim import Board, search

    tiles = {(r, c): ["red", "blue", "green", "yellow"][(r * 2 + c) % 4] for r in range(7) for c in range(7)}
    tiles[(6, 0)] = tiles[(6, 1)] = "red"
    tiles[(6, 2)] = "blue"
    tiles[(5, 2)] = "red"
    specials = {(1, 1): "rocket_h", (1, 4): "tnt", (3, 3): "rocket_v"}
    for x in specials:
        tiles[x] = None
    b = Board(tiles=tiles, specials=specials, blockers={(0, 6)}, groups={})
    best = search(b, 2)[0]
    assert best[2].shape.startswith(("set off", "combine"))
