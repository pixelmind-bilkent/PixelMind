"""Slow layer: a Qwen-VL model, called only when the fast layer is unsure or the agent is stuck (FR-9).

Uses OpenRouter's OpenAI-compatible chat API. The screenshot is sent with element ids drawn on it
("set-of-marks"), so the model answers with an id from our candidate list instead of raw pixel
coordinates, which VLMs get wrong often.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time

import cv2
import numpy as np

from ..types import Action, Decision, ScreenState
from .base import ApiError, Decider, DecisionContext, post_json
from .jev import describe_candidate

CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
# Fallback estimate if the API does not return a cost (USD per token, qwen3-vl-30b-a3b on OpenRouter, Dec 2026)
PRICE_IN, PRICE_OUT = 0.15 / 1e6, 0.60 / 1e6


def draw_marks(rgb: np.ndarray, state: ScreenState) -> np.ndarray:
    img = rgb.copy()
    for e in state.elements:
        x1, y1, x2, y2 = e.box
        cv2.rectangle(img, (x1, y1), (x2, y2), (255, 0, 0), 2)
        cv2.putText(img, e.id, (x1 + 3, y1 + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 0, 0), 2)
    return img


def encode_jpeg(rgb: np.ndarray, width: int = 540) -> str:
    h, w = rgb.shape[:2]
    small = cv2.resize(rgb, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)
    _, buf = cv2.imencode(".jpg", small[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 80])
    return base64.b64encode(buf.tobytes()).decode()


class VlmDecider(Decider):
    name = "vlm"

    def __init__(self, model: str = "qwen/qwen3-vl-30b-a3b-instruct", api_key: str | None = None):
        self.model = model
        self.api_key = api_key or os.environ.get("OPENROUTER_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("OPENROUTER_API_KEY is not set (needed for the VLM slow layer)")

    def build_prompt(self, state: ScreenState, candidates: dict[str, Action], ctx: DecisionContext) -> str:
        options = "\n".join(f"- {k}: {describe_candidate(state, a, ctx)}" for k, a in candidates.items())
        history = "\n".join(f"{i + 1}. {h}" for i, h in enumerate(ctx.history[-10:])) or "(none)"
        stuck = "The agent seems STUCK: no new screen for a while. Find a way forward.\n" if ctx.stuck else ""
        notes = f"Notes from the game's official help center:\n{ctx.notes}\n" if ctx.notes else ""
        return (
            f"You are a QA tester playing a 2D mobile game on a phone.\nGoal: {ctx.instruction()}\n{stuck}{notes}"
            f"Recent actions:\n{history}\n\nRed boxes on the screenshot are labelled with ids. "
            f"Choose exactly one of these actions:\n{options}\n\n"
            'Reply with JSON only: {"action": "<id>", "reason": "<short>", "suspected_bug": null}. '
            "Set suspected_bug only for a VISUAL defect you can see in this screenshot (missing or placeholder "
            "texture, broken or overlapping graphics, cut-off or garbled text, an error message). Navigation, "
            "game rules and anything from the action list are not visual defects: use null."
        )

    def decide(self, state: ScreenState, candidates: dict[str, Action], ctx: DecisionContext) -> Decision:
        if ctx.screenshot is None:
            raise ApiError("slow layer needs the screenshot")
        t0 = time.monotonic()
        image = encode_jpeg(draw_marks(ctx.screenshot, state))
        body = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": 200,
            "usage": {"include": True},
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": self.build_prompt(state, candidates, ctx)},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image}"}},
                    ],
                }
            ],
        }
        resp = post_json(CHAT_URL, self.api_key, body, timeout=60)
        text = resp["choices"][0]["message"]["content"] or ""
        parsed = parse_reply(text)
        key = parsed.get("action")
        if key not in candidates:
            raise ApiError(f"VLM chose unknown action {key!r}: {text[:200]}")
        usage = resp.get("usage") or {}
        cost = usage.get("cost")
        if cost is None:
            cost = usage.get("prompt_tokens", 0) * PRICE_IN + usage.get("completion_tokens", 0) * PRICE_OUT
        return Decision(
            candidates[key],
            confidence=1.0,
            layer="slow",
            reason=str(parsed.get("reason", ""))[:200],
            cost_usd=float(cost),
            latency_s=time.monotonic() - t0,
            suspected_bug=parsed.get("suspected_bug") or None,
        )


def parse_reply(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}
