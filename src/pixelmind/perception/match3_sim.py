"""A small match-3 board model for looking ahead: apply a swap, clear matches, let tiles fall, repeat.

Read off one screenshot, so it knows the tiles on screen but not the ones that will drop in from the top:
cells emptied at the top of a column stay unknown (None) and never match. That makes every score a lower
bound, which is fine for comparing moves.

Rules follow the Royal Kingdom / Royal Match help pages:
- 4 in a row makes a rocket, 2x2 a propeller, L/T a TNT, 5 in a line a ball (made_special);
- a rocket clears its row or column, TNT a 5x5 square, two specials together a bigger area (blast);
- blockers (pillars, crates, ice blocks) break when a match is made next to them or a blast covers them;
- floor layers (snow, ice under tiles) break when the tile on top is cleared.
Blockers that need several hits are kept on the board, so hitting one again still counts.
"""

from __future__ import annotations

from dataclasses import dataclass, field

Cell = tuple[int, int]
SIDES = ((0, 1), (0, -1), (1, 0), (-1, 0))


@dataclass
class Board:
    tiles: dict[Cell, str | None]  # coloured tiles; None = unknown (a refill not seen yet)
    specials: dict[Cell, str] = field(default_factory=dict)
    blockers: set[Cell] = field(default_factory=set)  # goals hit from a neighbouring match or a blast
    floor: set[Cell] = field(default_factory=set)  # goal layers under tiles, hit when the tile clears
    cells: set[Cell] = field(default_factory=set)  # every playable cell (tiles fall only through these)
    focus: set[Cell] = field(default_factory=set)  # goals left over when this level was lost before: x2
    groups: dict[Cell, int] = field(default_factory=dict)  # cells of one big obstacle (a pillar): one hit

    def __post_init__(self):
        if not self.cells:
            self.cells = set(self.tiles) | set(self.specials) | self.blockers

    def copy(self) -> Board:
        return Board(dict(self.tiles), dict(self.specials), set(self.blockers), set(self.floor), self.cells,
                     self.focus, self.groups)

    @property
    def goals(self) -> set[Cell]:
        return self.blockers | self.floor


@dataclass
class Outcome:
    hits: int  # goal layers broken (blockers next to a match or in a blast, floor under cleared tiles)
    cleared: int  # tiles and specials cleared, cascades included
    made: str | None  # special created by the move, if any
    board: Board  # the board after everything settled
    shape: str = ""  # "line of 4", "set off tnt", "combine rocket_h + tnt"...
    at: Cell | None = None  # the cell the main match forms in (the moved tile ends there)


def _run(tiles: dict, r: int, c: int, dr: int, dc: int) -> int:
    kind, n = tiles.get((r, c)), 0
    while kind is not None and tiles.get((r + dr * (n + 1), c + dc * (n + 1))) == kind:
        n += 1
    return n


def lines_at(tiles: dict, r: int, c: int) -> tuple[set, set]:
    """The row and column runs of the same colour through (r, c)."""
    left, right = _run(tiles, r, c, 0, -1), _run(tiles, r, c, 0, 1)
    up, down = _run(tiles, r, c, -1, 0), _run(tiles, r, c, 1, 0)
    row = {(r, c + i) for i in range(-left, right + 1)}
    col = {(r + i, c) for i in range(-up, down + 1)}
    return row, col


def square_at(tiles: dict, r: int, c: int) -> set:
    kind = tiles.get((r, c))
    if kind is None:
        return set()
    for a in (-1, 0):
        for b in (-1, 0):
            sq = {(r + a + i, c + b + j) for i in (0, 1) for j in (0, 1)}
            if all(tiles.get(x) == kind for x in sq):
                return sq
    return set()


def match_at(tiles: dict, r: int, c: int) -> tuple[set, str]:
    """Cells cleared by the match through (r, c) and its shape ("" if none)."""
    row, col = lines_at(tiles, r, c)
    row, col = (row if len(row) >= 3 else set()), (col if len(col) >= 3 else set())
    sq = square_at(tiles, r, c)
    longest = max(len(row), len(col))
    if longest >= 5:
        shape = "line of 5"
    elif row and col:
        shape = "L/T shape"
    elif longest == 4:
        shape = "line of 4"
    elif sq:
        shape = "2x2 square"
    elif longest == 3:
        shape = "line of 3"
    else:
        return set(), ""
    return row | col | sq, shape


def made_special(tiles: dict, r: int, c: int, shape: str) -> str | None:
    if shape == "line of 5":
        return "ball"
    if shape == "L/T shape":
        return "tnt"
    if shape == "2x2 square":
        return "propeller"
    if shape == "line of 4":
        row, _ = lines_at(tiles, r, c)
        return "rocket_v" if len(row) >= 4 else "rocket_h"  # 4 across fires up/down
    return None


def blast(kind: str, other: str | None, at: Cell, b: Board) -> tuple[set, int]:
    """Cells a special (or two combined) clears when set off at `at`, and how many goals propellers fly to."""
    r, c = at
    cells = b.cells

    def lines(rs=(), cs=()):
        return {x for x in cells if x[0] in rs or x[1] in cs}

    def square(radius):
        return {x for x in cells if abs(x[0] - r) <= radius and abs(x[1] - c) <= radius}

    rockets = {"rocket_h", "rocket_v"}
    if other is None:
        if kind == "rocket_h":
            return lines(rs=(r,)), 0
        if kind == "rocket_v":
            return lines(cs=(c,)), 0
        if kind == "tnt":
            return square(2), 0
        if kind == "propeller":
            return {at, *((r + dr, c + dc) for dr, dc in SIDES)} & cells, 1
        if kind == "ball":
            colour = b.tiles.get(at)
            return ({x for x, k in b.tiles.items() if k == colour} if colour else set()), 0
        return square(1), 0
    pair = {kind, other}
    if "ball" in pair:
        return set(cells), 0
    if kind in rockets and other in rockets:
        return lines(rs=(r,), cs=(c,)), 0
    if pair & rockets and "tnt" in pair:
        return lines(rs=(r - 1, r, r + 1), cs=(c - 1, c, c + 1)), 0
    if pair == {"tnt"}:
        return square(4), 0
    if pair == {"propeller"}:
        return {at}, 3
    if "propeller" in pair:  # carries the other special to the spot where it hits most goals
        partner = other if kind == "propeller" else kind
        best = max(b.goals, key=lambda g: len(blast(partner, None, g, b)[0] & b.goals), default=at)
        return blast(partner, None, best, b)[0], 0
    return square(1), 0


def _clear(b: Board, cleared: set, near: set) -> int:
    """Remove cleared tiles/specials; count goal hits. `near` = cells next to which a match was made."""
    floor_hit = b.floor & {x for x in cleared if x in b.tiles or x in b.specials}
    b.floor -= cleared
    hit = floor_hit | (b.blockers & (near | cleared))
    # a match along a 4-cell pillar moves it once: count each obstacle once, however many cells it touches
    objects = {b.groups.get(x, x) for x in hit}
    hits = len(objects) + len({b.groups.get(x, x) for x in hit & b.focus})  # leftovers of a past try: x2
    for x in cleared:
        b.tiles.pop(x, None)
        b.specials.pop(x, None)
    return hits


def _fall(b: Board) -> None:
    """Tiles and specials drop down their column through playable cells; blockers stay put and hold up
    whatever is above them. Cells left empty at the top of each run become unknown refills (None)."""
    cols = {c for _, c in b.cells}
    for c in cols:
        rows = sorted(r for r, cc in b.cells if cc == c)
        run: list[int] = []
        for r in [*rows, None]:
            if r is not None and (r, c) not in b.blockers and (not run or r == run[-1] + 1):
                run.append(r)
                continue
            if run:  # settle one contiguous run of open cells
                stack = [("t", b.tiles[(x, c)]) if (x, c) in b.tiles else ("s", b.specials[(x, c)])
                         for x in run if (x, c) in b.tiles or (x, c) in b.specials]
                for x in run:
                    b.tiles.pop((x, c), None)
                    b.specials.pop((x, c), None)
                empty = len(run) - len(stack)
                for x in run[:empty]:
                    b.tiles[(x, c)] = None
                for x, (what, kind) in zip(run[empty:], stack):
                    (b.tiles if what == "t" else b.specials)[(x, c)] = kind
            run = [r] if r is not None and (r, c) not in b.blockers else []


def _cascade(b: Board, rounds: int = 4) -> tuple[int, int]:
    hits = cleared_n = 0
    for _ in range(rounds):
        _fall(b)
        found: set = set()
        for (r, c), kind in b.tiles.items():
            if kind is not None and (r, c) not in found:
                found |= match_at(b.tiles, r, c)[0]
        if not found:
            break
        near = {(r + dr, c + dc) for r, c in found for dr, dc in SIDES}
        hits += _clear(b, found, near)
        cleared_n += len(found)
    return hits, cleared_n


def _set_off(b: Board, start: set, kind_at: dict) -> tuple[set, int]:
    """Blast area of the specials in `start`, chaining into specials caught in the blast."""
    area: set = set()
    extra = 0
    todo = list(start)
    done: set = set()
    while todo:
        x = todo.pop()
        if x in done:
            continue
        done.add(x)
        a, e = blast(kind_at[x], None, x, b)
        area |= a
        extra += e
        todo += [y for y in a if y in b.specials and y not in done]
        kind_at.update({y: b.specials[y] for y in a if y in b.specials})
    return area, extra


def apply(b: Board, a: Cell, o: Cell) -> Outcome | None:
    """Swap the pieces at a and o (neighbours). None if the game would bounce the swap back."""
    if a in b.blockers or o in b.blockers or o not in b.cells or a not in b.cells:
        return None
    nb = b.copy()
    sa, so = nb.specials.get(a), nb.specials.get(o)
    if sa or so:  # setting off a special (or two together) at the cell it moves into
        if sa and so:
            area, extra = blast(sa, so, o, nb)
            nb.specials.pop(a)
            nb.specials.pop(o)
            chained = {x for x in area if x in nb.specials}
            if chained:
                more, e2 = _set_off(nb, chained, {x: nb.specials[x] for x in chained})
                area |= more
                extra += e2
            shape = f"combine {sa} + {so}"
        else:
            pos, kind = (a, sa) if sa else (o, so)
            dest = o if sa else a
            tile = nb.tiles.pop(dest, None)
            nb.specials.pop(pos)
            nb.specials[dest] = kind
            if tile is not None:
                nb.tiles[pos] = tile
            area, extra = _set_off(nb, {dest}, {dest: kind})
            shape = f"set off {kind}"
        hits = _clear(nb, area, set()) + extra
        h2, c2 = _cascade(nb)
        return Outcome(hits + h2, len(area) + c2, None, nb, shape)
    ta, to = nb.tiles.get(a), nb.tiles.get(o)
    if ta is None or to is None or ta == to:
        return None
    nb.tiles[a], nb.tiles[o] = to, ta
    ca, sha = match_at(nb.tiles, *a)
    co, sho = match_at(nb.tiles, *o)
    if not (ca or co):
        return None
    cleared = ca | co
    made = None
    rank = {"line of 5": 4, "L/T shape": 3, "line of 4": 2, "2x2 square": 1, "line of 3": 0, "": -1}
    where, shape = (a, sha) if rank[sha] >= rank[sho] else (o, sho)
    made = made_special(nb.tiles, *where, shape)
    near = {(r + dr, c + dc) for r, c in cleared for dr, dc in SIDES}
    hits = _clear(nb, cleared, near)
    if made:
        nb.specials[where] = made
        nb.tiles.pop(where, None)
    h2, c2 = _cascade(nb)
    return Outcome(hits + h2, len(cleared) + c2, made, nb, shape, where)


def swaps(b: Board):
    """Every neighbour pair worth trying once: tile/tile, special/anything."""
    for (r, c) in sorted(set(b.tiles) | set(b.specials)):
        for dr, dc in ((0, 1), (1, 0)):
            o = (r + dr, c + dc)
            if o in b.tiles or o in b.specials:
                yield (r, c), o


def potential(b: Board) -> float:
    """Goals the specials on the board could still hit (each set off on its own, where it stands)."""
    total = 0.0
    goals = b.goals
    for x, kind in b.specials.items():
        area, extra = blast(kind, None, x, b)
        total += len(area & goals) + extra
    return total


def value(o: Outcome, before: Board | None = None) -> float:
    if before is not None and not before.goals:
        # a boss level: no goals on the board, the boss above it is hurt by specials going off (a plain
        # match barely scratches it). Set specials off, and make new ones; do not hoard them.
        fired = len(before.specials) + (1 if o.made else 0) - len(o.board.specials)
        made = {"propeller": 2, "rocket_h": 4, "rocket_v": 4, "tnt": 5, "ball": 6}.get(o.made or "", 0)
        combo = 10 if o.shape.startswith("combine") else 0  # two specials together hit far harder
        return 0.3 * o.cleared + 6 * max(0, fired) + made + combo
    return 10 * o.hits + 0.3 * o.cleared


def search(b: Board, moves_left: int | None = None, width: int = 10) -> list[tuple[Cell, Cell, Outcome, float]]:
    """Rank swaps by goals hit now plus the best follow-up move on the board they leave (two-ply lookahead),
    plus what the specials left on the board could still do. With one move left only the move counts."""
    first = [(a, o, out) for a, o in swaps(b) if (out := apply(b, a, o)) is not None]
    if not first:
        return []
    left = moves_left if moves_left is not None else 20
    # Endgame: with about as many moves left as specials on the board, keeping a special for later is
    # worth nothing (there is no later): set them off now.
    keep = 4 if left > len(b.specials) + 2 else 0
    ranked = []
    for a, o, out in first:
        quick = value(out, b) + (keep * potential(out.board) if left > 1 else 0)
        ranked.append((quick, a, o, out))
    ranked.sort(key=lambda t: -t[0])
    result = []
    for i, (quick, a, o, out) in enumerate(ranked):
        score = value(out, b)
        if left > 1 and i < width:
            nxt = [value(o2, out.board) + (3 * potential(o2.board) if left > 2 and keep else 0)
                   for a2, o2_ in swaps(out.board) if (o2 := apply(out.board, a2, o2_)) is not None]
            score += 0.8 * max(nxt, default=0.0)
        elif left > 1:
            score = quick * 0.9  # outside the search width: keep its quick estimate, ranked below
        result.append((a, o, out, score))
    result.sort(key=lambda t: -t[3])
    return result
