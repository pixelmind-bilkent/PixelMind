"""Names for the screens of a game, for people: the console's map and the report show them."""

from __future__ import annotations

import re

# Words in object names that say nothing to a viewer ("SettingsCanvas", "In Game UI"), and names of plain holders.
NAME_NOISE = {"canvas", "group", "background", "ui", "clone"}
HOLDERS = {"elements", "content", "container", "holder", "panel", "inner panel", "root", "viewport"}


def _readable(name: str) -> str:
    """'SettingsCanvas' -> 'Settings', 'Level Panel(Clone)' -> 'Level Panel', a plain holder -> ''."""
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", re.sub(r"[_()]", " ", name)).split()
    out = " ".join(w for w in words if w.lower() not in NAME_NOISE)
    return "" if out.lower() in HOLDERS else out[:28]


def screen_name(state, known: set[str]) -> str:
    """A short name for a new screen on the console's map, "" if nothing on it says what it is.

    With the Bridge: the outermost object around its buttons and texts that no earlier screen had. In Gem-Match3
    every canvas holds one child called "Elements", and the level dialog opens inside the main menu's canvas, so
    the list of open screens alone cannot tell them apart. `known` collects the object names seen so far.
    """
    snap = getattr(state, "bridge", None) or {}
    ui = snap.get("ui", {})
    fresh: dict[str, tuple[int, int]] = {}  # name -> (depth, minus how many things are inside it)
    here: set[str] = set()
    for path in [*ui.get("screens", []), *(e.get("path", "").rsplit("/", 1)[0] for e in ui.get("elements", []))]:
        for depth, part in enumerate(path.split("/")):
            here.add(part)
            name = _readable(part)
            if name and part not in known:
                d, n = fresh.get(name, (depth, 0))
                fresh[name] = (min(d, depth), n - 1)
    known |= here
    if fresh:
        return min(fresh, key=lambda n: (fresh[n], n))
    if (snap.get("board") or {}).get("board"):
        return "Board"
    words = [t for t in state.texts if 3 <= len(t) <= 28 and sum(ch.isalpha() for ch in t) > len(t) / 2]
    return max(words, key=lambda t: (all(ch.isalpha() or ch in " !" for ch in t), len(t)), default="")
