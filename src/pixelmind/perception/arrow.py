"""Tutorial arrows: a big yellow arrow pointing down at the button the game wants pressed next."""

from __future__ import annotations

import cv2
import numpy as np


def tutorial_arrow(rgb: np.ndarray) -> tuple[int, int] | None:
    """Where a downward tutorial arrow points (just below its tip), or None. The arrow is a solid bright
    yellow shape taller than wide: a narrow shaft on top, the widest part (the head) below the middle,
    narrowing to a point at the bottom."""
    h, w = rgb.shape[:2]
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    mask = ((hsv[..., 0] >= 18) & (hsv[..., 0] <= 34) & (hsv[..., 1] > 150) & (hsv[..., 2] > 200)).astype(np.uint8)
    mask[: int(h * 0.12)] = 0  # the top bar: coins, timers
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    best = None
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < w * h * 0.012 or bh < bw * 0.9 or bw > w * 0.3:
            continue
        blob = labels[y:y + bh, x:x + bw] == i
        widths = blob.sum(1)
        head = int(np.argmax(widths))
        top = widths[: max(1, bh // 4)].mean()
        tip = widths[-max(1, bh // 8):].mean()
        if head < bh * 0.4 or top > widths[head] * 0.75 or tip > widths[head] * 0.4:
            continue
        if area / (bw * bh) < 0.35:  # solid, not a yellow outline
            continue
        tip_cols = np.nonzero(blob[-max(1, bh // 8):].any(0))[0]
        cx = x + int(tip_cols.mean())
        point = (cx, min(h - 1, y + bh + int(h * 0.05)))
        if best is None or area > best[0]:
            best = (area, point)
    return best[1] if best else None
