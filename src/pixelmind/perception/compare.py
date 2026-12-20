"""OCR perception against the Bridge's ground truth (issue #29, roadmap 2.4).

The OCR path (`state.Perception`: RapidOCR + contours) is what PixelMind uses on games it cannot open, such as
Royal Kingdom on the phone. On a Unity game with the PixelMind Bridge we know what is really on screen, so the
same frames can score it:

- buttons found: a Bridge button the agent could press, with an OCR element (text or region) inside it;
- text recall: a visible text of the game that OCR read exactly (case, spaces and punctuation ignored);
- character accuracy: 1 - edit distance / length, for the best OCR reading inside the text's box;
- OCR texts on nothing: OCR readings that fall on no button and no text of the game (noise, art, the board);
- time per frame: `Perception.describe` on the frame, models already loaded.

Collecting frames needs the game; measuring does not. `collect` saves each frame (png) and the Bridge's ui reply
(json) side by side, `measure` reads a folder of those, so a table can be made again without Unity.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from ..types import Box, ScreenState

# The way from the home screen through the screens of a match-3 level, only buttons that spend nothing.
# Each entry is (step for testgen.execute.CaseRunner, name of the screen it leads to).
GEMMATCH3_TOUR: list[tuple[dict | None, str]] = [
    (None, "home"),
    ({"action": "tap_label", "arg": "Settings Button"}, "settings"),
    ({"action": "tap_label", "arg": "Close Panel Button"}, "home"),  # back does not close it
    ({"action": "tap_label", "arg": "Level 1"}, "level panel"),
    ({"action": "tap_label", "arg": "Play"}, "level"),
    ({"action": "wait", "arg": 3}, "level"),
    ({"action": "swipe_board", "arg": "auto"}, "level"),
    ({"action": "swipe_board", "arg": "auto"}, "level"),
    ({"action": "swipe_board", "arg": "auto"}, "level"),
]


@dataclass
class Truth:
    text: str
    box: Box
    kind: str  # "text": the game's own box for the text; "button": the text is somewhere in the button


@dataclass
class FrameScore:
    name: str
    screen: str
    buttons: int = 0
    buttons_found: int = 0
    texts: int = 0
    texts_exact: int = 0
    char_accuracy_sum: float = 0.0
    ocr_texts: int = 0
    ocr_on_nothing: int = 0
    hidden_texts: int = 0  # texts the Bridge lists that have no visible box (closed panels)
    seconds: float = 0.0
    misses: list[str] = field(default_factory=list)


def normalize(text: str) -> str:
    return re.sub(r"[^\w∞/]", "", text.lower())


def char_accuracy(truth: str, read: str) -> float:
    a, b = normalize(truth), normalize(read)
    if not a:
        return 1.0 if not b else 0.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return max(0.0, 1.0 - prev[-1] / len(a))


def _scaled(box, sx: float, sy: float) -> Box:
    x1, y1, x2, y2 = box
    return int(x1 * sx), int(y1 * sy), int(x2 * sx), int(y2 * sy)


def _visible(box) -> bool:
    # A closed panel is scaled to zero: its texts are still active, with a box of no size in the middle of the
    # screen. Unity's Rect.Overlaps lets those through, so the Bridge lists them in "texts".
    return box[2] - box[0] >= 2 and box[3] - box[1] >= 2


def _inside(point: tuple[float, float], box: Box, pad: int = 4) -> bool:
    x, y = point
    return box[0] - pad <= x <= box[2] + pad and box[1] - pad <= y <= box[3] + pad


def _center(box: Box) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def truth_from_ui(ui: dict, width: int, height: int) -> tuple[list[Truth], list[Box], int]:
    """(visible texts, boxes of the buttons the agent could press, texts listed without a visible box).
    A button whose label is its object name ("Settings Button") shows no text: it counts as a button only.
    A button under a panel counts for nothing."""
    sx = width / ui["width"] if ui.get("width") else 1.0
    sy = height / ui["height"] if ui.get("height") else 1.0
    truths, buttons = [], []
    for e in ui.get("elements", []):
        if not _visible(e["box"]):
            continue
        box = _scaled(e["box"], sx, sy)
        if e["kind"] == "button":
            if e.get("covered_by"):  # under a panel: neither pressable nor visible
                continue
            if e.get("interactable", True):
                buttons.append(box)
            name = e.get("path", "").rsplit("/", 1)[-1]
            if e["label"] and e["label"] != name:
                truths.append(Truth(e["label"], box, "button"))
        elif e["kind"] == "text":
            truths.append(Truth(e["label"], box, "text"))
    hidden = sum(1 for e in ui.get("elements", []) if e["kind"] == "text" and not _visible(e["box"]))
    return truths, buttons, hidden


def score_frame(state: ScreenState, ui: dict, name: str = "", screen: str = "", seconds: float = 0.0) -> FrameScore:
    truths, buttons, hidden = truth_from_ui(ui, state.width, state.height)
    ocr = [e for e in state.elements if e.kind == "text"]
    out = FrameScore(name, screen, buttons=len(buttons), texts=len(truths), ocr_texts=len(ocr),
                     hidden_texts=hidden, seconds=seconds)
    out.buttons_found = sum(1 for b in buttons if any(_inside(e.center, b, pad=0) for e in state.elements))
    for t in truths:
        near = [e.label for e in ocr if _inside(_center(e.box), t.box)]
        if len(near) > 1:  # "∞" and "60m" read apart: try the words of the box together too
            near.append(" ".join(near))
        best = max((char_accuracy(t.text, r) for r in near), default=0.0)
        out.char_accuracy_sum += best
        if best == 1.0:
            out.texts_exact += 1
        else:
            out.misses.append(f"{t.text!r} read as {near[0]!r}" if near else f"{t.text!r} not read")
    known = [t.box for t in truths] + buttons
    out.ocr_on_nothing = sum(1 for e in ocr if not any(_inside(_center(e.box), b) for b in known))
    return out


def summarize(scores: list[FrameScore]) -> dict:
    def ratio(a, b):
        return round(a / b, 3) if b else None

    rows = {}
    for key in [*dict.fromkeys(s.screen for s in scores), "all"]:
        group = [s for s in scores if key in ("all", s.screen)]
        t = sum(s.texts for s in group)
        rows[key] = {
            "frames": len(group),
            "buttons": sum(s.buttons for s in group),
            "buttons_found": ratio(sum(s.buttons_found for s in group), sum(s.buttons for s in group)),
            "texts": t,
            "text_recall": ratio(sum(s.texts_exact for s in group), t),
            "char_accuracy": ratio(sum(s.char_accuracy_sum for s in group), t),
            "ocr_texts": sum(s.ocr_texts for s in group),
            "ocr_on_nothing": ratio(sum(s.ocr_on_nothing for s in group), sum(s.ocr_texts for s in group)),
            "hidden_texts": sum(s.hidden_texts for s in group),
            "seconds_per_frame": round(sum(s.seconds for s in group) / len(group), 3) if group else None,
        }
    return rows


def table(rows: dict) -> str:
    def pct(v):
        return "–" if v is None else f"{v * 100:.0f}%"

    lines = [("| Screen | Frames | Buttons found | Texts read exactly | Character accuracy | OCR texts on nothing "
             "| Time per frame |"), "|---|---|---|---|---|---|---|"]
    for key, r in rows.items():
        lines.append(f"| {key} | {r['frames']} | {pct(r['buttons_found'])} of {r['buttons']} "
                     f"| {pct(r['text_recall'])} of {r['texts']} | {pct(r['char_accuracy'])} "
                     f"| {pct(r['ocr_on_nothing'])} of {r['ocr_texts']} | {r['seconds_per_frame']:.2f} s |")
    return "\n".join(lines)


# ---- with the game ----------------------------------------------------------------------------------------------

def collect(device, out: Path, tour: list[tuple[dict | None, str]] = GEMMATCH3_TOUR) -> int:
    """Walk the tour and save frame + Bridge ui at each stop. A stop that cannot be reached ends the tour."""
    import cv2

    from ..testgen.execute import CaseRunner, StepFailed

    out.mkdir(parents=True, exist_ok=True)
    runner = CaseRunner(device, settle_s=1.0)
    device.start_app()
    time.sleep(2)
    saved = 0
    for i, (step, screen) in enumerate(tour):
        if step is not None:
            try:
                runner.step(step)
            except StepFailed as e:
                print(f"tour stopped before '{screen}': {e}")
                break
            time.sleep(1.0)
        ui = device.call("ui")
        rgb = device.screenshot()
        if not ui.get("ok") or rgb is None:
            continue
        name = f"{i:02d}"
        cv2.imwrite(str(out / f"{name}.png"), np.ascontiguousarray(rgb[:, :, ::-1]))
        (out / f"{name}.json").write_text(json.dumps({"screen": screen, "ui": ui}))
        saved += 1
    return saved


def measure(folder: Path, perception=None) -> tuple[list[FrameScore], dict]:
    import cv2

    from .state import Perception

    perception = perception or Perception()
    scores = []
    frames = sorted(folder.glob("*.png"))
    if frames:  # load the models before the clock starts
        perception.describe(cv2.imread(str(frames[0]))[:, :, ::-1].copy(), 0, None)
    for png in frames:
        meta = json.loads(png.with_suffix(".json").read_text())
        rgb = cv2.imread(str(png))[:, :, ::-1].copy()
        t0 = time.perf_counter()
        state = perception.describe(rgb, 0, None)
        scores.append(score_frame(state, meta["ui"], png.stem, meta["screen"], time.perf_counter() - t0))
    rows = summarize(scores)
    (folder / "scores.json").write_text(json.dumps({"rows": rows, "frames": [asdict(s) for s in scores]}, indent=1))
    (folder / "table.md").write_text(table(rows) + "\n")
    return scores, rows
