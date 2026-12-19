"""Fast layer: TypeSafe Jev, a decision model that returns typed answers with probabilities (FR-8).

We call it through OpenRouter's System One endpoint, so one OpenRouter key serves both layers.
Only structured text is sent, never screenshots (spec 1.3.3, KVKK/GDPR).

Request/response shape (OpenRouter docs, Oct 2026):
  POST https://openrouter.ai/api/alpha/decisions
  {"model": "typesafe/jev-1.14", "state": {...}, "questions": {"next": {"type": "choice",
   "instructions": "...", "criteria": {"e0": "Tap 'PLAY' ...", ...}}}}
  -> {"answers": {"next": {"type": "choice", "choice": "e0", "confidence": 0.83,
                           "probabilities": {"e0": 0.83, ...}}}, "usage": {...}}
The question key itself is not shown to the model, so all meaning goes into instructions/criteria.
"""

from __future__ import annotations

import os
import time

from ..types import Action, Decision, ScreenState
from .base import Decider, DecisionContext, post_json

JEV_URL = "https://openrouter.ai/api/alpha/decisions"
JEV_PRICE_PER_INPUT_TOKEN = 0.042 / 1_000_000  # output tokens are free
MAX_OPTIONS = 255  # Jev limit for one choice question


def describe_candidate(state: ScreenState, action: Action, ctx: DecisionContext) -> str:
    tried = ctx.graph.times_tried(state.signature, action)
    kind = "icon/tile" if action.label.startswith("region@") else "button/text"
    base = action.describe() + (f" ({kind})" if action.kind == "tap" else "")
    known_bug = " Leads to a bug that was already reported." if ctx.graph.leads_to_bug(state.signature, action) else ""
    return f"{base}. Tried {tried} times on this screen.{known_bug}"


class JevDecider(Decider):
    name = "jev"

    def __init__(self, model: str = "typesafe/jev-1.14", api_key: str | None = None):
        self.model = model
        self.api_key = api_key or os.environ.get("OPENROUTER_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("OPENROUTER_API_KEY is not set (needed for the Jev fast layer)")

    def build_request(self, state: ScreenState, candidates: dict[str, Action], ctx: DecisionContext) -> dict:
        keys = list(candidates)[:MAX_OPTIONS]
        return {
            "model": self.model,
            "state": {
                "test_goal": ctx.instruction(),
                "screen": state.to_prompt(),
                "screen_is_new": state.is_new,
                "screens_discovered": ctx.graph.coverage,
                "recent_actions": ctx.history[-8:],
            },
            "questions": {
                "next": {
                    "type": "choice",
                    "instructions": "You are testing a mobile game described in the state. Which action should "
                    "the tester take next to best serve the `test_goal`?",
                    "criteria": {k: describe_candidate(state, candidates[k], ctx) for k in keys},
                }
            },
        }

    def decide(self, state: ScreenState, candidates: dict[str, Action], ctx: DecisionContext) -> Decision:
        t0 = time.monotonic()
        resp = post_json(JEV_URL, self.api_key, self.build_request(state, candidates, ctx), timeout=10)
        ans = resp["answers"]["next"]
        key = ans["choice"]
        probs = ans.get("probabilities") or {}
        confidence = float(probs.get(key, ans.get("confidence", 0.0)))
        usage = resp.get("usage") or {}
        cost = usage.get("cost")
        if cost is None:
            cost = usage.get("input_tokens", 0) * JEV_PRICE_PER_INPUT_TOKEN
        return Decision(
            candidates[key],
            confidence=confidence,
            layer="fast",
            reason=f"jev p={confidence:.2f}",
            cost_usd=float(cost),
            latency_s=time.monotonic() - t0,
        )
