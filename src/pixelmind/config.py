"""Test profile (FR-3): a YAML file that QA staff can edit without writing code."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


class DeviceConfig(BaseModel):
    type: Literal["android", "ios", "unity"] = "android"
    serial: str | None = None  # adb serial; None = the only connected device
    apk: str | None = None  # installed before the run if given
    package: str | None = None  # Android applicationId or iOS bundle id, e.g. com.studio.game
    wda_url: str = "http://127.0.0.1:8100"  # iOS only: WebDriverAgent, forwarded over USB by iproxy
    bugs: list[str] = Field(default_factory=list)  # unity only: which injected bugs to turn on
    bridge_port: int = 8790  # unity only: the PixelMind Bridge port inside the game
    app: str | None = None  # unity only: desktop build to start (.app / .exe); empty = the game runs in the Editor
    # unity only: save folders to put back before the game starts, as {clean copy: folder the game writes}. A game
    # keeps levels won and coins between runs, so without this two runs of a benchmark do not start the same.
    fresh_data: dict[str, str] = Field(default_factory=dict)
    settle_seconds: float = 0.6  # wait after each action before the next screenshot
    # Wait after a swipe, if it should differ. In a match-3 a swipe is a move on the board: a demo sets this
    # higher so that people can follow each move, and the menus stay fast.
    swipe_settle_seconds: float | None = None
    # unity only: a wait step ends as soon as the board takes a move again, instead of after its full time.
    wait_ends_early: bool = False


class BudgetConfig(BaseModel):
    max_minutes: float = 10.0
    max_cost_usd: float = 1.0
    max_steps: int = 300


class DecisionConfig(BaseModel):
    # hierarchical = fast layer + escalation; the others are baselines for the evaluation (RQ1, RQ3)
    strategy: Literal["hierarchical", "fast_only", "vlm_every_step", "heuristic", "random"] = "hierarchical"
    fast: Literal["jev", "heuristic"] = "jev"
    fast_model: str = "typesafe/jev-1.14"
    slow_model: str = "qwen/qwen3-vl-30b-a3b-instruct"
    confidence_threshold: float = 0.3  # FR-9; 0.3 gave ~9% escalation with Jev 1.14 (13 Dec 2026)
    stuck_after_steps: int = 8  # escalate when no new screen for this many steps
    seed: int = 0


class OracleConfig(BaseModel):
    freeze_seconds: float = 8.0
    freeze_min_inputs: int = 3
    soft_lock_steps: int = 25
    magenta_min_area: float = 0.001  # a solid magenta block must cover at least this share of the frame
    blank_steps: int = 5


class Invariant(BaseModel):
    """A rule over counters read from the screen (FR-16).

    `expr` is a Python expression over counter names. If `after_action` is set, the rule is checked
    only after an action whose label contains that text (a regular expression, case does not matter), and
    `before.<name>` / `after.<name>` are available. Example: {after_action: "Buy", expr: "after.coins < before.coins"}.
    """

    name: str
    expr: str
    after_action: str | None = None


# Never tap these on a real game: real-money purchases, subscriptions, ad installs (spec: safe exploration).
REAL_MONEY = [
    r"[$€£₺]\s?\d",                                  # $4.99, ₺129,99
    r"\d[\d.,]*\s?(tl|try|usd|eur|\$|€|₺)\b",        # 129,99 TL
    r"\b(buy|purchase|subscribe|pay|satın al|abone ol|öde|install|yükle)\b",
]


class KnowledgeConfig(BaseModel):
    """One source of game documentation (pixelmind/knowledge)."""

    type: Literal["helpshift", "files"] = "helpshift"
    url: str  # help center home page, or a folder for "files"
    sections: list[str] | None = None  # only sections whose address contains one of these words


class Profile(BaseModel):
    name: str = "unnamed"
    title: str | None = None  # shown in the web console, e.g. "Royal Match"
    match3: bool = False  # read the board and offer legal swaps (perception/match3.py)
    game: str | None = None  # game plugin (pixelmind/game): generic, match3, ...; default from match3
    # Text that is on screen only while a level is being played (Royal Match: "Hamle" = moves). While it is
    # visible the agent may only swap tiles or wait: never tap boosters, settings or anything else.
    level_text: str | None = None
    # Buttons that move the game forward (start the next level, collect a reward, close a win screen).
    # When one is on screen it is pressed before the decision layer is asked, so levels get played.
    prefer: list[str] = Field(default_factory=list)
    # After this many steps outside a level without pressing a 'prefer' button, reopen the game: it starts
    # on the home screen with the next level's button. Never done inside a level. None = keep exploring.
    wander_limit: int | None = None
    # After a level ends (and at the start of a run), leave this many steps to the decision layers before a
    # 'prefer' button is pressed again. Without it the agent goes from level to level and the menus, where
    # many bugs live (settings, shop, events), are hardly visited. 0 = press 'prefer' buttons at once.
    explore_first: int = 0
    # On a menu screen, press up to this many buttons that were not pressed there yet before a 'prefer' button.
    # Random exploring can leave a screen without touching half of it (the booster buttons of a level panel).
    look_around: int = 0
    look_once: bool = False  # look-around presses a button name once per run, not once on every screen
    # Out of moves with a "continue for coins" offer: decline it (never pay) by tapping the dialog's close
    # button, which loses the level and one life like any player who gives up. give_up_tap is the close
    # button's position as a fraction of the screen (x, y). Without it, list the texts in stop_on instead.
    give_up_on: list[str] = Field(default_factory=list)
    give_up_tap: tuple[float, float] | None = None
    # Stop the whole run as soon as one of these is on screen (e.g. "out of moves" / "level failed"),
    # so the agent never gives up a level and costs the player a life. The phone is left as it is.
    stop_on: list[str] = Field(default_factory=list)
    # Extra regexes on element text that are never tapped (nor the button around them). On real devices they
    # are added to REAL_MONEY, so a profile can only make the agent more careful, never less.
    avoid: list[str] | None = None
    # Unity Bridge: which of the game's own values become counters, as counter name -> reflected member, e.g.
    # {moves_left: "LevelManager._moveCount"}. The Bridge reports every field that looks like state, which is
    # noisy (timers, indexes). With this list only the named values are counters, under the names the
    # invariants use. Empty = every numeric value the Bridge reports, named after its member.
    state_counters: dict[str, str] = Field(default_factory=dict)
    modes: list[Literal["smoke", "exploratory", "boundary"]] = Field(default_factory=lambda: ["exploratory"])
    goals: list[str] = Field(default_factory=list)  # smoke mode: screen texts that must be reached
    device: DeviceConfig = Field(default_factory=DeviceConfig)
    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    decision: DecisionConfig = Field(default_factory=DecisionConfig)
    oracles: OracleConfig = Field(default_factory=OracleConfig)
    invariants: list[Invariant] = Field(default_factory=list)
    # Benchmark only (pixelmind bench-unity): injected bug id -> oracles that count as catching it, e.g.
    # {crash_settings: [crash], free_coins: [invariant]}. A normal run does not read it.
    # An entry can ask for words in the finding too: "crash: injected: settings" is a crash finding whose title
    # or detail contains "injected: settings". Needed when the game has a crash of its own.
    ground_truth: dict[str, list[str]] = Field(default_factory=dict)
    # Benchmark only: bugs that the game already has, in the same form. Findings that match are listed as known
    # bugs of the game. They are not false alarms and they do not count as catching an injected bug.
    known_findings: list[str] = Field(default_factory=list)
    knowledge: list[KnowledgeConfig] = Field(default_factory=list)  # game docs the slow layer can consult
    output_dir: str = "runs"

    @property
    def on_phone(self) -> bool:
        """A real phone with real stores and accounts: every spending and privacy guard applies."""
        return self.device.type in ("android", "ios")

    @classmethod
    def load(cls, path: str | Path) -> Profile:
        return cls.model_validate(_read(Path(path)))


def _read(path: Path) -> dict:
    """A profile file as a dict. `extends: other.yaml` (next to this file) is read first and this file is laid
    over it: dicts are merged key by key, everything else is replaced. So a profile with injected bugs only
    lists what differs from the clean one."""
    data = yaml.safe_load(path.read_text()) or {}
    base = data.pop("extends", None)
    return _merge(_read(path.parent / base), data) if base else data


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, value in over.items():
        out[key] = _merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out
