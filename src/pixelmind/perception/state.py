"""Screenshot -> ScreenState (FR-7).

Elements come from two sources:
  * OCR text boxes (most menu buttons in 2D games carry text)
  * non-text regions found with classic contour detection (tiles, icons, cards)

The region finder is a placeholder for a learned detector. It sits behind `RegionDetector`
so OmniParser's MIT-licensed icon_detect_v3 or Grounding DINO can replace it without touching
the rest of the pipeline. Avoid Ultralytics YOLO weights/code: they are AGPL-3.0 (spec 1.3.3).
"""

from __future__ import annotations

import hashlib
import re
from typing import Protocol

import cv2
import numpy as np

from ..types import Box, Element, ScreenState
from .ocr import OcrEngine, TextBox

COUNTER_RE = re.compile(r"^\s*([A-Za-z][A-Za-z ]{0,20}?)\s*[:x×]?\s*(-?\d[\d,.]*)\s*$")


class RegionDetector(Protocol):
    def detect(self, rgb: np.ndarray) -> list[Box]: ...


class ContourRegionDetector:
    """Finds solid blobs (tiles, icons, cards). Cheap, no model, good enough for flat 2D UIs."""

    def __init__(self, min_area: float = 0.002, max_area: float = 0.12, max_regions: int = 40):
        self.min_area, self.max_area, self.max_regions = min_area, max_area, max_regions

    def detect(self, rgb: np.ndarray) -> list[Box]:
        h, w = rgb.shape[:2]
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        edges = cv2.Canny(gray, 40, 120)
        edges = cv2.dilate(edges, np.ones((3, 3), np.uint8))
        contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes = []
        for c in contours:
            x, y, bw, bh = cv2.boundingRect(c)
            area = bw * bh / (w * h)
            if self.min_area <= area <= self.max_area and 0.2 <= bw / max(bh, 1) <= 5:
                boxes.append((x, y, x + bw, y + bh))
        boxes.sort(key=lambda b: (b[1], b[0]))
        return boxes[: self.max_regions]


def _contains(outer: Box, inner: Box) -> bool:
    cx, cy = (inner[0] + inner[2]) // 2, (inner[1] + inner[3]) // 2
    return outer[0] <= cx <= outer[2] and outer[1] <= cy <= outer[3]


def parse_counters(texts: list[str]) -> dict[str, float]:
    """'Coins: 120' -> {'coins': 120}. Values feed the invariant oracle (FR-16)."""
    counters: dict[str, float] = {}
    for t in texts:
        m = COUNTER_RE.match(t)
        if m:
            name = m.group(1).strip().lower().replace(" ", "_")
            try:
                counters[name] = float(m.group(2).replace(",", ""))
            except ValueError:
                continue
    return counters


def dhash(rgb: np.ndarray, size: int = 8) -> str:
    small = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), (size + 1, size), interpolation=cv2.INTER_AREA)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    return f"{int(''.join('1' if b else '0' for b in bits), 2):016x}"


def frame_change(a: np.ndarray | None, b: np.ndarray) -> float:
    """Fraction of pixels that changed noticeably between two frames (on a 1/4 scale copy)."""
    if a is None or a.shape != b.shape:
        return 1.0
    sa = cv2.resize(a, (a.shape[1] // 4, a.shape[0] // 4), interpolation=cv2.INTER_AREA).astype(np.int16)
    sb = cv2.resize(b, (b.shape[1] // 4, b.shape[0] // 4), interpolation=cv2.INTER_AREA).astype(np.int16)
    return float((np.abs(sa - sb).max(axis=2) > 25).mean())


def screen_signature(texts: list[str], rgb: np.ndarray) -> str:
    """Which screen is this? Texts with digits removed (so 'Coins: 120' and 'Coins: 90' match).
    Falls back to a coarse image hash for screens without text."""
    words = sorted({re.sub(r"\d+", "#", t.lower()) for t in texts if len(t) > 1})
    basis = "|".join(words) if words else dhash(rgb)
    return hashlib.sha1(basis.encode()).hexdigest()[:10]


class Perception:
    """Stateless apart from caching models, so several agents can share one instance (spec 2.2.5)."""

    def __init__(self, ocr: OcrEngine | None = None, regions: RegionDetector | None = None):
        self.ocr = ocr or OcrEngine()
        self.regions = regions or ContourRegionDetector()

    def describe(self, rgb: np.ndarray, step: int, previous: np.ndarray | None) -> ScreenState:
        h, w = rgb.shape[:2]
        text_boxes: list[TextBox] = self.ocr.read(rgb)
        elements: list[Element] = []
        for tb in text_boxes:
            elements.append(Element(f"e{len(elements)}", "text", tb.text, tb.box, tb.score))
        for box in self.regions.detect(rgb):
            # a region that contains text is the button around that text: we already have it
            if any(_contains(box, tb.box) for tb in text_boxes):
                continue
            label = f"region@{(box[0] + box[2]) // 2},{(box[1] + box[3]) // 2}"
            elements.append(Element(f"e{len(elements)}", "region", label, box, 0.5))
        texts = [tb.text for tb in text_boxes]
        return ScreenState(
            step=step,
            width=w,
            height=h,
            elements=elements,
            texts=texts,
            counters=parse_counters(texts),
            signature=screen_signature(texts, rgb),
            change=frame_change(previous, rgb),
        )
