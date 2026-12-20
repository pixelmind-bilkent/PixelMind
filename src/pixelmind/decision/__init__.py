"""Decision layers and the escalation policy (FR-8, FR-9).

`make_decider` turns the profile's `decision.strategy` into a decider. Every strategy in the
evaluation (RQ1-RQ3) is just a different configuration of the same agent.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from ..config import DecisionConfig
from ..types import Action, Decision, ScreenState
from .base import ApiError, Decider, DecisionContext
from .heuristic import HeuristicDecider, RandomDecider

log = logging.getLogger(__name__)


@dataclass
class DecisionStats:
    steps: int = 0
    escalations: int = 0
    degraded_steps: int = 0
    cost_fast: float = 0.0
    cost_slow: float = 0.0
    latency_fast: list[float] = field(default_factory=list)
    latency_slow: list[float] = field(default_factory=list)

    def add(self, d: Decision) -> None:
        self.steps += 1
        if d.layer == "slow":
            self.escalations += 1
            self.cost_slow += d.cost_usd
            self.latency_slow.append(d.latency_s)
        elif d.layer == "fast":
            self.cost_fast += d.cost_usd
            self.latency_fast.append(d.latency_s)

    @property
    def total_cost(self) -> float:
        return self.cost_fast + self.cost_slow


class HierarchicalDecider(Decider):
    """Fast layer first; escalate to the slow layer when unsure or stuck. Falls back to the heuristic
    decider when an API is unavailable and marks those steps as degraded (spec 2.2.2)."""

    name = "hierarchical"

    def __init__(self, fast: Decider | None, slow: Decider | None, threshold: float, fallback: Decider):
        self.fast, self.slow, self.threshold, self.fallback = fast, slow, threshold, fallback
        self.stats = DecisionStats()

    def _try(self, decider: Decider | None, state, candidates, ctx) -> Decision | None:
        if decider is None:
            return None
        try:
            return decider.decide(state, candidates, ctx)
        except (ApiError, KeyError) as e:
            log.warning("%s layer failed: %s", decider.name, e)
            return None

    def decide(self, state: ScreenState, candidates: dict[str, Action], ctx: DecisionContext) -> Decision:
        skip_fast = ctx.stuck and self.slow is not None  # stuck: go straight to the slow layer if we have one
        fast = None if skip_fast else self._try(self.fast, state, candidates, ctx)
        if fast is not None and (fast.confidence >= self.threshold or self.slow is None):
            decision = fast
        else:
            decision = self._try(self.slow, state, candidates, ctx) or fast
        if decision is None:
            decision = self.fallback.decide(state, candidates, ctx)
            if self.fast is not None or self.slow is not None:
                self.stats.degraded_steps += 1
        if fast is not None and decision is not fast:  # keep the fast layer's opinion: RQ3 needs it
            decision.reason = f"escalated (fast p={fast.confidence:.2f} -> {fast.action.describe()}): {decision.reason}"
            decision.fast_confidence = fast.confidence
        self.stats.add(decision)
        if fast is not None and decision is not fast:  # we paid for the fast call even though we escalated
            self.stats.cost_fast += fast.cost_usd
            self.stats.latency_fast.append(fast.latency_s)
        return decision


def make_decider(cfg: DecisionConfig) -> HierarchicalDecider:
    fallback = HeuristicDecider(seed=cfg.seed)
    if cfg.strategy == "random":
        return HierarchicalDecider(None, None, 0.0, RandomDecider(seed=cfg.seed))
    if cfg.strategy == "heuristic":
        return HierarchicalDecider(None, None, 0.0, fallback)

    from .vlm import VlmDecider

    if cfg.fast == "jev":
        from .jev import JevDecider

        fast: Decider = JevDecider(cfg.fast_model)
    else:
        fast = HeuristicDecider(seed=cfg.seed)
    if cfg.strategy == "fast_only":
        return HierarchicalDecider(fast, None, 0.0, fallback)
    if cfg.strategy == "vlm_every_step":
        return HierarchicalDecider(None, VlmDecider(cfg.slow_model), 1.1, fallback)
    return HierarchicalDecider(fast, VlmDecider(cfg.slow_model), cfg.confidence_threshold, fallback)


__all__ = ["Decider", "DecisionContext", "DecisionStats", "HierarchicalDecider", "make_decider"]
