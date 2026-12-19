from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import httpx
import numpy as np

from ..explore import Mode, ScreenGraph
from ..types import Action, Decision, ScreenState


@dataclass
class DecisionContext:
    mode: Mode
    goals: list[str]
    graph: ScreenGraph
    history: list[str] = field(default_factory=list)  # recent action descriptions, oldest first
    stuck: bool = False
    screenshot: np.ndarray | None = None  # only the slow layer may look at pixels
    notes: str = ""  # game documentation relevant to this screen (knowledge/), for the slow layer

    def instruction(self) -> str:
        return self.mode.instruction.format(goals=", ".join(self.goals) or "the main menu screens")


class Decider(ABC):
    name = "base"

    @abstractmethod
    def decide(self, state: ScreenState, candidates: dict[str, Action], ctx: DecisionContext) -> Decision: ...


class ApiError(RuntimeError):
    pass


def post_json(url: str, api_key: str, body: dict, timeout: float = 30.0, retries: int = 2) -> dict:
    """POST with a small retry loop (spec 2.2.2: retry, then the caller falls back)."""
    last = ""
    for attempt in range(retries + 1):
        try:
            r = httpx.post(url, json=body, headers={"Authorization": f"Bearer {api_key}"}, timeout=timeout)
        except httpx.HTTPError as e:
            last = f"network error: {e}"
        else:
            if r.status_code < 400:
                return r.json()
            last = f"HTTP {r.status_code}: {r.text[:300]}"
            if r.status_code != 429 and r.status_code < 500:
                break  # bad request / auth: retrying will not help
        time.sleep(0.5 * 2**attempt)
    raise ApiError(last)
