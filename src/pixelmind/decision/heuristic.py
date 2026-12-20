"""Model-free deciders: used as offline fallback, as the 'degraded' mode and as evaluation baselines."""

from __future__ import annotations

import random

from ..types import Action, Decision, ScreenState
from .base import Decider, DecisionContext


class HeuristicDecider(Decider):
    """Least-tried-first exploration. Also the fallback when an API is down (spec 2.2.2)."""

    name = "heuristic"

    def __init__(self, seed: int = 0):
        self.rng = random.Random(seed)

    def decide(self, state: ScreenState, candidates: dict[str, Action], ctx: DecisionContext) -> Decision:
        def cost(key: str) -> float:
            a = candidates[key]
            c = ctx.graph.times_tried(state.signature, a) * 10.0
            if ctx.graph.leads_to_bug(state.signature, a):
                c += 100
            if a.kind in ("back", "wait"):
                c += 5  # only when everything else was tried a few times
            if a.kind == "tap" and a.label.startswith("region@"):
                c += 1  # text buttons first: they usually lead somewhere new
            if a.repeat > 1:
                c += 2
            return c

        scores = {k: cost(k) for k in candidates}
        best = min(scores.values())
        ties = [k for k, v in scores.items() if v == best]
        key = self.rng.choice(ties)
        return Decision(candidates[key], confidence=1.0 / len(ties), layer="heuristic", reason=f"least tried ({best:g})")


class RandomDecider(Decider):
    """Android-Monkey-like baseline: random taps anywhere, sometimes Back. Ignores perception."""

    name = "random"

    def __init__(self, seed: int = 0, back_ratio: float = 0.1):
        self.rng = random.Random(seed)
        self.back_ratio = back_ratio

    def decide(self, state: ScreenState, candidates: dict[str, Action], ctx: DecisionContext) -> Decision:
        if self.rng.random() < self.back_ratio:
            return Decision(Action("back"), 1.0, "random")
        x, y = self.rng.randrange(state.width), self.rng.randrange(state.height)
        return Decision(Action("tap", x=x, y=y), 1.0, "random")
