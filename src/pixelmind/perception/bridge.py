"""Perception for games with the PixelMind Bridge: the game says what is on screen, nothing is guessed.

Produces the same ScreenState as the OCR pipeline, so the decision layers, guards and oracles do not change:
- elements = the buttons the Bridge reports (label, exact box), minus covered and disabled ones;
- texts    = every visible text;
- counters = numbers parsed from texts, overridden by the game's real values read by reflection
             (`Wallet.coins` -> `coins`), so the invariant oracle checks the truth, not an OCR reading.
             A profile can name the values it wants (`state_counters`), then only those are taken;
- signature = the open screens and the words on them, without digits.
The raw Bridge reply is kept on the state as `state.bridge` for game plugins (the board, moves left).
"""

from __future__ import annotations

import hashlib
import re

import numpy as np

from ..types import Element, ScreenState
from .state import frame_change, parse_counters


def counter_name(key: str) -> str:
    """'Wallet.m_Coins' -> 'coins', 'LevelData.MovesLeft' -> 'moves_left'."""
    member = key.rsplit(".", 1)[-1]
    member = re.sub(r"^(m_|_+|k_)", "", member)
    member = re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", member).lower()
    return member


ONLY_A_NUMBER = re.compile(r"[\d\s/.,:x×+%∞-]+")


def button_label(element: dict) -> str:
    """The Bridge labels a button by its first text. When that text is only a number (a booster count, the
    coin bar), the label would change with the value and say nothing: use the object's name instead."""
    label = element.get("label") or ""
    if ONLY_A_NUMBER.fullmatch(label):
        return (element.get("path") or label).rsplit("/", 1)[-1] or label
    return label


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def state_counters(values: dict, wanted: dict[str, str]) -> dict[str, float]:
    """Counters from the Bridge `state` reply. `wanted` maps a counter name to a reflected member; a member
    also matches the end of a longer key, so "UserData.coinAmount" finds "SaveManager._userData.coinAmount"."""
    out = {}
    if not wanted:
        for key, value in values.items():
            number = _number(value)
            if number is not None:
                out[counter_name(key)] = number
        return out
    for name, member in wanted.items():
        key = member if member in values else next((k for k in values if k.endswith("." + member)), None)
        number = _number(values.get(key)) if key else None
        if number is not None:
            out[name] = number
    return out


class BridgePerception:
    def __init__(self, device, counters: dict[str, str] | None = None):
        self.device = device
        self.wanted = counters or {}
        self.cells = None  # the tiles at the last look
        self.board_changes = 0
        self.board_still = 0  # looks in a row with the same tiles

    def describe(self, rgb: np.ndarray, step: int, previous: np.ndarray | None) -> ScreenState:
        snap = self.device.observe()
        ui = snap.get("ui", {})
        h, w = rgb.shape[:2]
        sx = w / ui["width"] if ui.get("width") else 1.0  # screenshot and screen size can differ (Retina)
        sy = h / ui["height"] if ui.get("height") else 1.0
        elements = []
        for e in ui.get("elements", []):
            if e["kind"] != "button" or not e.get("interactable", True) or e.get("covered_by"):
                continue
            x1, y1, x2, y2 = e["box"]
            box = (int(x1 * sx), int(y1 * sy), int(x2 * sx), int(y2 * sy))
            elements.append(Element(f"e{len(elements)}", "text", button_label(e), box, 1.0))
        texts = list(dict.fromkeys(ui.get("texts", [])))  # unique, in screen order
        counters = parse_counters(texts)
        counters.update(state_counters(snap.get("state", {}).get("values", {}), self.wanted))
        board = (snap.get("board") or {}).get("board")
        if board:
            # How often the tiles changed so far, and for how many looks they have been still. A rule can then
            # say "a swap on a still board that moved tiles uses one move". It does not blame a swap that the
            # game refused, or one sent while the tiles of the swap before it were still falling.
            changed = self.cells is not None and board.get("cells") != self.cells
            self.board_changes += changed
            self.board_still = 0 if changed else self.board_still + 1
            self.cells = board.get("cells")
            counters["board_changes"] = float(self.board_changes)
            counters["board_still"] = float(self.board_still)
        words = sorted({re.sub(r"\d+", "#", t.lower()) for t in texts if len(t) > 1})
        basis = "|".join(ui.get("screens", [])) + "||" + "|".join(words)
        state = ScreenState(
            step=step,
            width=w,
            height=h,
            elements=elements,
            texts=texts,
            counters=counters,
            signature=hashlib.sha1(basis.encode()).hexdigest()[:10],
            change=frame_change(previous, rgb),
        )
        state.bridge = snap  # type: ignore[attr-defined]
        state.bridge_scale = (sx, sy)  # type: ignore[attr-defined]
        return state
