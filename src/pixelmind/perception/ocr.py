"""Text reading. RapidOCR runs PaddleOCR's PP-OCR models on ONNX Runtime (Apache-2.0).

We use it instead of the paddlepaddle package because it is ~5x faster on CPU (Apple Silicon
included) and much easier to install; the models are the same family the spec cites.
Measured on an M1 Pro: ~0.3 s for a 720x1280 frame.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from ..types import Box


@dataclass
class TextBox:
    text: str
    box: Box
    score: float


class OcrEngine:
    def __init__(self, min_score: float = 0.5):
        from rapidocr import RapidOCR

        # No text-direction classifier: game UI text is upright, and the classifier flips stylised
        # labels (Royal Match's "59.99 TL" came out as "716667", hiding a real-money button).
        self._engine = RapidOCR(params={"Global.use_cls": False})
        logging.getLogger("RapidOCR").setLevel(logging.WARNING)  # it logs every model load at INFO
        self.min_score = min_score

    def read(self, rgb: np.ndarray) -> list[TextBox]:
        result = self._engine(rgb[:, :, ::-1])  # RapidOCR expects BGR like OpenCV
        if result.boxes is None:
            return []
        out = []
        for pts, text, score in zip(result.boxes, result.txts, result.scores):
            if score < self.min_score or not text.strip():
                continue
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            out.append(TextBox(text.strip(), (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))), float(score)))
        return out
