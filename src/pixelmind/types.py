"""Core data types shared by every component.

Components talk to each other only through these types, so each one can be
developed and tested on its own (spec 2.2.4, Supportability).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

Box = tuple[int, int, int, int]  # x1, y1, x2, y2 in screen pixels


@dataclass
class Element:
    """Something on the screen the agent may interact with."""

    id: str
    kind: Literal["text", "region"]
    label: str
    box: Box
    score: float = 1.0

    @property
    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.box
        return (x1 + x2) // 2, (y1 + y2) // 2


@dataclass
class ScreenState:
    """Structured description of one screenshot (FR-7). This is what the fast layer sees."""

    step: int
    width: int
    height: int
    elements: list[Element]
    texts: list[str]
    counters: dict[str, float]
    signature: str  # stable id of "which screen is this", used for coverage (FR-11)
    change: float  # 0..1, how much the frame differs from the previous one
    is_new: bool = False

    def to_prompt(self, max_elements: int = 40) -> dict:
        """Compact, text-only view. Never contains pixels (spec 1.3.3)."""
        return {
            "screen_size": [self.width, self.height],
            "texts": self.texts[:60],
            "counters": self.counters,
            "elements": [
                {"id": e.id, "kind": e.kind, "label": e.label, "center": list(e.center)}
                for e in self.elements[:max_elements]
            ],
            "frame_change_since_last_step": round(self.change, 3),
        }


ActionKind = Literal["tap", "swipe", "back", "wait", "restart", "text"]


@dataclass
class Action:
    kind: ActionKind
    target: str | None = None  # element id, if the action is tied to one
    x: int = 0
    y: int = 0
    x2: int = 0
    y2: int = 0
    text: str = ""
    label: str = ""  # human readable, used in reproduction steps
    repeat: int = 1  # boundary mode: rapid repeated taps

    @property
    def key(self) -> str:
        """Stable identity of the action on a screen, used to remember what was already tried (FR-11)."""
        if self.kind in ("tap", "swipe"):
            what = self.label if self.label and not self.label.startswith("region@") else f"{self.x // 40},{self.y // 40}"
            return f"{self.kind}x{self.repeat}:{what}"
        return self.kind

    def describe(self) -> str:
        if self.kind == "tap":
            where = f"'{self.label}' at ({self.x}, {self.y})" if self.label else f"({self.x}, {self.y})"
            return f"Tap {where}" + (f" {self.repeat} times quickly" if self.repeat > 1 else "")
        if self.kind == "swipe":
            if self.label and self.label not in ("up", "left"):  # a match-3 swap: "swap red tile at row 1 ..."
                return self.label[0].upper() + self.label[1:]
            return f"Swipe ({self.x}, {self.y}) -> ({self.x2}, {self.y2})"
        if self.kind == "text":
            return f"Type '{self.text}'"
        return {"back": "Press Back", "wait": "Wait", "restart": "Restart the app"}[self.kind]


@dataclass
class Decision:
    action: Action
    confidence: float
    layer: Literal["fast", "slow", "heuristic", "random"]
    reason: str = ""
    cost_usd: float = 0.0
    latency_s: float = 0.0
    suspected_bug: str | None = None  # only the slow layer fills this; always needs human review
    fast_confidence: float | None = None  # set when the step was escalated: what the fast layer would have said


Severity = Literal["critical", "major", "minor"]


@dataclass
class Finding:
    oracle: str
    severity: Severity
    title: str
    detail: str
    step: int
    signature: str
    needs_review: bool = False  # True for findings that come only from the VLM (FR-20)
    occurrences: int = 1
    repro_steps: list[str] = field(default_factory=list)
    video: str | None = None
    log_excerpt: list[str] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, str, str]:
        return self.oracle, self.signature, self.title

    def to_dict(self) -> dict:
        return asdict(self)
