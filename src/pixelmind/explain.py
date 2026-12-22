"""Plain words for the console: what was checked at a step, and why a finding is a bug.

A viewer who does not know the oracles should still follow a test. So every step lists the checks that ran, and
every finding gets one or two sentences that say what went wrong and whether we added that bug to the game.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

CHECKS = [  # oracle, what a pass means, what a failure is
    ("crash", "No crash", "Crash"),
    ("freeze", "No freeze", "Freeze"),
    ("soft_lock", "Not stuck", "Stuck"),
    ("rendering", "Textures drawn", "Missing texture"),
]


def _finding(f) -> SimpleNamespace:
    """Findings come as objects from a live run and as dicts from a saved one."""
    if isinstance(f, dict):
        return SimpleNamespace(oracle=f["oracle"], title=f["title"], detail=f["detail"], repro_steps=f["repro_steps"])
    return f


def _matches(f, rule: str) -> bool:
    """The benchmark's own rule format: an oracle name, or "oracle: words" that must be in the finding."""
    oracle, _, words = rule.partition(":")
    return f.oracle == oracle.strip() and words.strip().lower() in f"{f.title} {f.detail}".lower()


def checks(oracles: list[str], new_findings: list, invariants: list, action) -> list[dict]:
    """The checks of one step, in the order the page shows them. A rule over counters is listed only at the
    steps where it applies (a rule about swaps is not checked after a tap in a menu)."""
    failed = {f.oracle for f in new_findings}
    out = [{"label": bad if oracle in failed else good, "ok": oracle not in failed}
           for oracle, good, bad in CHECKS if oracle in oracles]
    if "invariant" in oracles:
        broken = " ".join(f.title for f in new_findings if f.oracle == "invariant")
        for inv in invariants:
            if inv.after_action and (action is None or not re.search(inv.after_action, action.label, re.IGNORECASE)):
                continue
            out.append({"label": inv.name[:1].upper() + inv.name[1:], "ok": inv.name not in broken, "rule": True})
    return out


def reason(finding) -> str:
    """Why this is a bug, for somebody who sees the game for the first time."""
    f = _finding(finding)
    last = re.sub(r" at \(\d+, \d+\)$", "", f.repro_steps[-1]) if f.repro_steps else ""
    after = f" right after {last}" if last and last not in ("Wait", "Launch the app") else ""
    if f.oracle == "crash":
        error = re.match(r"[\w.]+", f.detail)
        name = error.group(0).rsplit(".", 1)[-1] if error else ""
        meaning = ERRORS.get(name, "")
        told = f" The code {meaning} ({name})." if meaning else (f" The error is {name}." if name else "")
        return f"The game hit an error that it does not handle{after}.{told}"
    if f.oracle == "freeze":
        seconds = re.search(r"(\d+) ?s\b", f.detail)
        how_long = f"for {seconds.group(1)} seconds" if seconds else "for a long time"
        return f"The game stopped {how_long}{after}. A player sees a frozen screen."
    if f.oracle == "soft_lock":
        # Say what was pressed: a list of "Wait" steps looks as if nobody had touched the screen.
        last_move = max((i for i, step in enumerate(f.repro_steps) if step.startswith("Swap")), default=-1)
        here = f.repro_steps[last_move + 1:]
        taps, backs = sum(step.startswith("Tap") for step in here), sum(step == "Press Back" for step in here)
        pressed = [f"tapped the screen {taps} time{'s' if taps != 1 else ''}"] if taps else []
        # Back is the Back key of the device, not a button of the game: say so, or a reader looks for it.
        pressed += [f"pressed the Back key {backs} time{'s' if backs != 1 else ''}"] if backs else []
        if pressed:
            return (f"The agent {' and '.join(pressed)} and the game did not react. It could not leave this "
                    "screen, so a player would be stuck here.")
        tried = re.search(r"after (\d+) actions", f.detail)
        start = f"The agent tried {tried.group(1)} actions and" if tried else "The agent"
        return f"{start} could not leave this screen. A player would be stuck here."
    if f.oracle == "rendering":
        if "magenta" in f.title.lower():
            return "A part of the screen is solid magenta. Unity draws magenta where a texture is missing."
        return "The whole screen stayed one color for several steps."
    if f.oracle == "invariant":
        rule = f.title.split(": ", 1)[-1]
        return f"The game broke one of its own rules{after}. The rule says that {rule}."
    return ""


ERRORS = {  # what the usual Unity exceptions mean, for a reader who does not program
    "NullReferenceException": "used an object that does not exist",
    "KeyNotFoundException": "looked up an entry that is not in its table",
    "IndexOutOfRangeException": "read past the end of a list",
    "ArgumentOutOfRangeException": "read past the end of a list",
    "InvalidOperationException": "did something that is not allowed in that state",
    "DivideByZeroException": "divided by zero",
}


def headline(finding) -> str:
    """A title that says what a player sees. The technical title ("NullReferenceException in X.Y") stays in the
    details of the card."""
    f = _finding(finding)
    last = re.sub(r" at \(\d+, \d+\)$", "", f.repro_steps[-1]) if f.repro_steps else ""
    after = f" after {last}" if last and last not in ("Wait", "Launch the app") else ""
    if f.oracle == "crash":
        return f"The game crashes{after}"
    if f.oracle == "freeze":
        return f"The game freezes{after}"
    if f.oracle == "soft_lock":
        return "No way out of this screen"
    if f.oracle == "rendering":
        return "A texture is missing" if "magenta" in f.title.lower() else "The screen is blank"
    if f.oracle == "invariant":
        rule = f.title.split(": ", 1)[-1]
        return rule[:1].upper() + rule[1:]
    return ""


def origin(finding, profile) -> dict | None:
    """Did we add this bug to the test game, or does the game have it by itself? None if the profile cannot say."""
    if profile is None:
        return None
    f = _finding(finding)
    # The game's own bugs first: their rules are exact, and a short rule of ours ("invariant: booster") would
    # also match the game's own "combining two boosters".
    if any(_matches(f, r) for r in profile.known_findings):
        return {"kind": "game", "text": "The game's own bug"}
    for bug, rules in profile.ground_truth.items():
        if bug in profile.device.bugs and any(_matches(f, r) for r in rules):
            return {"kind": "added", "text": "We added this bug"}
    return None


INTENTS = [  # how a reason of our own code starts, and what it means for a viewer
    ("best swap", "Playing the level. Our solver picked the swap that helps the level goal most."),
    ("tiles still falling", "Waiting for the tiles to stop falling."),
    ("every swap was tried", "Every swap was tried, so it lets the board settle."),
    ("heading back to play", "Going back to a level along a path it has seen before."),
    ("not pressed on this screen yet", "Exploring. This button was not pressed on this screen yet."),
    ("moves the game forward", "This button moves the game forward, as the profile of the game says."),
    ("board hidden by an overlay", "A panel hides the board, so it taps to close it."),
    ("the overlay stays", "The panel is still there, so it tries Back once."),
    ("out of moves", "Out of moves. It declines the offer that costs coins."),
    ("no way to a level", "It found no way to a level, so it opens the game again."),
    ("the game's tutorial arrow", "The tutorial arrow of the game points here."),
    ("least tried", "Exploring. This is the action it tried least on this screen."),
]


def intent(layer: str, reason: str, choices: int | None = None) -> str:
    """What this step is for, in one or two sentences. Our own code handles the board and the paths it knows.
    A model is asked on the screens where no fixed rule fits."""
    if layer == "heuristic":
        return next((text for start, text in INTENTS if reason.startswith(start)), reason)
    if layer == "fast":
        if choices == 1:
            return "Only one action was allowed here, so there was nothing to choose."
        among = f"the {choices} actions" if choices else "the actions"
        return f"No fixed rule fits this screen, so Jev picked from {among} that are allowed."
    if layer == "slow":
        said = re.sub(r"^escalated \(.*?\): ", "", reason).strip().rstrip(".")
        start = "Jev was not sure, so Qwen-VL looked at the picture" if reason.startswith("escalated") else \
            "Qwen-VL looked at the picture"
        return f'{start} and said "{said}".' if said else f"{start}."
    if layer == "random":
        return "A random tap, as a baseline to compare with."
    return ""
