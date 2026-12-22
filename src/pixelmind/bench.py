"""Benchmark on a Unity test game with injected bugs: how many known bugs does PixelMind catch, how many
false alarms does it raise, how fast and at what cost, next to a random tapper on the same game.

    pixelmind bench-unity profiles/gemmatch3-bugs.yaml --bugs all --seeds 3 --steps 200

One run = one game build with one bug switched on (or none: the clean build measures false alarms), one
strategy, one seed. The profile's `ground_truth` says which findings count as catching each bug: an oracle name,
or "oracle: words" when the words must be in the finding. `known_findings` lists bugs the game already has, in
the same form. Results go to <out>/bench.md (the table for slides and reports) and <out>/bench.json (every run).
"""

from __future__ import annotations

import json
import random
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import Profile
from .decision import HierarchicalDecider
from .decision.base import Decider, DecisionContext
from .device import Device
from .game import Game, GameView
from .guards import Chain
from .types import Action, Decision, ScreenState

NEIGHBOURS = {"up": (-1, 0), "down": (1, 0), "left": (0, -1), "right": (0, 1)}


class RandomTapper(Decider):
    """Baseline: presses a random button the game reports, or swaps two random neighbours on the board.

    Stronger than a blind monkey (it knows where the buttons and the board cells are), so the comparison
    measures what the agent's choices add, not what the Bridge adds.
    """

    name = "random"

    def __init__(self, seed: int = 0, back_ratio: float = 0.1):
        self.rng = random.Random(seed)
        self.back_ratio = back_ratio

    def decide(self, state: ScreenState, candidates: dict[str, Action], ctx: DecisionContext) -> Decision:
        if self.rng.random() < self.back_ratio:
            return Decision(Action("back"), 1.0, "random")
        taps = [a for a in candidates.values() if a.kind == "tap" and a.repeat == 1]
        swap = self._swap(state)
        if swap is not None and (not taps or self.rng.random() < 0.5):
            return Decision(swap, 1.0, "random")
        if taps:
            return Decision(self.rng.choice(taps), 1.0, "random")
        x, y = self.rng.randrange(state.width), self.rng.randrange(state.height)
        return Decision(Action("tap", x=x, y=y), 1.0, "random")

    def _swap(self, state: ScreenState) -> Action | None:
        b = ((getattr(state, "bridge", None) or {}).get("board") or {}).get("board")
        if not b or not b.get("positions"):
            return None
        rows, cols, pos = b["rows"], b["cols"], b["positions"]
        sx, sy = getattr(state, "bridge_scale", (1.0, 1.0))
        r, c = self.rng.randrange(rows), self.rng.randrange(cols)
        ways = [(name, d) for name, d in NEIGHBOURS.items() if 0 <= r + d[0] < rows and 0 <= c + d[1] < cols]
        if not ways:
            return None
        name, (dr, dc) = self.rng.choice(ways)
        (x, y), (x2, y2) = pos[r * cols + c], pos[(r + dr) * cols + c + dc]
        return Action("swipe", x=int(x * sx), y=int(y * sy), x2=int(x2 * sx), y2=int(y2 * sy),
                      label=f"random swap at row {r + 1}, col {c + 1} {name}")


class NoGame(Game):
    """The baseline gets no help from a game plugin: no solver, no 'prefer' buttons, no route back to a level."""

    def look(self, frame, state) -> GameView:
        return GameView()

    def play(self, cands, view, state) -> Decision | None:
        return None


@dataclass
class BenchRun:
    strategy: str
    bug: str | None  # None = clean build
    seed: int
    caught: bool
    first_step: int | None  # step of the first finding from an expected oracle
    other_findings: list[str]  # findings no injected bug explains (needs-review ones are left out)
    known_findings: list[str]  # findings that match a bug the game is known to have (profile.known_findings)
    steps: int
    cost_usd: float
    duration_s: float
    stop_reason: str
    run_dir: str


def matches(finding, rule: str) -> bool:
    """`rule` is an oracle name, or "oracle: words" where the words must be in the finding's title or detail."""
    oracle, _, words = rule.partition(":")
    text = f"{finding.title} {finding.detail}".lower()
    return finding.oracle == oracle.strip() and words.strip().lower() in text


def run_benchmark(profile: Profile, bugs: list[str], strategies: list[str], seeds: int, steps: int, out: str,
                  device_factory: Callable[[Profile], Device] | None = None,
                  log: Callable[[str], None] = print) -> list[BenchRun]:
    """Every strategy x (clean build + each bug alone) x seed. `device_factory` lets tests use a fake game."""
    from .agent import Agent

    truth = {b: set(profile.ground_truth[b]) for b in bugs}
    runs: list[BenchRun] = []
    log(f"{'strategy':<13} {'bug':<22} {'seed':>4}  {'caught':<6} {'step':>5}  other findings")
    for strategy in strategies:
        for bug in [None, *bugs]:
            for seed in range(seeds):
                p = profile.model_copy(deep=True)
                p.name = f"bench-{strategy}-{bug or 'clean'}-s{seed}"
                p.device.bugs = [bug] if bug else []
                p.device.swipe_settle_seconds = None  # the slower pace of a demo is not part of the measurement
                p.look_once = False  # and neither is its shorter look around the menus
                p.device.wait_ends_early = False
                p.decision.strategy, p.decision.seed = strategy, seed  # type: ignore[assignment]
                p.budget.max_steps, p.output_dir = steps, out
                extra: dict = {"device": device_factory(p)} if device_factory else {}
                if strategy == "random":
                    extra |= {"decider": HierarchicalDecider(None, None, 0.0, RandomTapper(seed)),
                              "game": NoGame(p), "guards": Chain([])}
                t0 = time.monotonic()
                res = Agent(p, **extra).run()
                expected = truth.get(bug, set())
                hits = [f for f in res.findings if any(matches(f, rule) for rule in expected)]
                rest = [f for f in res.findings if f not in hits and not f.needs_review]
                known = [f for f in rest if any(matches(f, rule) for rule in profile.known_findings)]
                others = [f"{f.oracle}: {f.title}" for f in rest if f not in known]
                run = BenchRun(strategy, bug, seed, bool(hits), min((f.step for f in hits), default=None), others,
                               [f"{f.oracle}: {f.title}" for f in known],
                               res.summary["steps"], res.summary["cost_usd"]["total"], time.monotonic() - t0,
                               res.summary["stop_reason"], res.dir)
                runs.append(run)
                mark = "-" if bug is None else ("yes" if run.caught else "NO")
                log(f"{strategy:<13} {bug or '(clean)':<22} {seed:>4}  {mark:<6} "
                    f"{run.first_step if run.first_step is not None else '':>5}  {'; '.join(others)}"
                    + (f"  [known: {len(known)}]" if known else ""))
    return runs


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def render_markdown(profile: Profile, runs: list[BenchRun], bugs: list[str], seeds: int, steps: int) -> str:
    strategies = list(dict.fromkeys(r.strategy for r in runs))
    lines = [
        f"# Unity benchmark: {profile.title or profile.name}",
        "",
        (f"Measured on {time.strftime('%Y-%m-%d')}. {steps} steps per run, {seeds} seeds per case. Each bug is "
        "switched on alone. The clean build has no bug, so every finding on it is a false alarm."),
        "",
        ("| Strategy | Bug runs that caught the bug | Bugs caught at least once | False alarms on clean runs "
        "| Other findings on bug runs | Mean cost per run | Mean time per run |"),
        "|---|---|---|---|---|---|---|",
    ]
    for s in strategies:
        mine = [r for r in runs if r.strategy == s]
        bug_runs = [r for r in mine if r.bug]
        clean = [r for r in mine if not r.bug]
        once = sum(any(r.caught for r in bug_runs if r.bug == b) for b in bugs)
        lines.append(
            f"| {s} | {sum(r.caught for r in bug_runs)}/{len(bug_runs)} | {once}/{len(bugs)} "
            f"| {sum(len(r.other_findings) for r in clean)} in {len(clean)} runs "
            f"| {sum(len(r.other_findings) for r in bug_runs)} | ${_mean([r.cost_usd for r in mine]):.4f} "
            f"| {_mean([r.duration_s for r in mine]):.0f} s |")
    lines += ["", "| Bug | Expected oracle | " + " | ".join(f"{s}: caught, mean first step" for s in strategies) + " |",
              "|---|---|" + "---|" * len(strategies)]
    for b in bugs:
        cells = []
        for s in strategies:
            mine = [r for r in runs if r.strategy == s and r.bug == b]
            first = [r.first_step for r in mine if r.first_step is not None]
            cells.append(f"{sum(r.caught for r in mine)}/{len(mine)}" + (f", step {_mean(first):.0f}" if first else ""))
        lines.append(f"| {b} | {', '.join(sorted(profile.ground_truth[b]))} | " + " | ".join(cells) + " |")
    seen = sorted({k for r in runs for k in r.known_findings})
    if seen:
        lines += ["", ("The game has bugs of its own that we did not put in. They are not counted above. "
                       "Runs that reported them:"), ""]
        lines += [f"- {k} ({sum(k in r.known_findings for r in runs)} of {len(runs)} runs)" for k in seen]
    lost = [r for r in runs if r.stop_reason.startswith("device connection lost")]
    if lost:
        lines += ["", (f"{len(lost)} of {len(runs)} runs lost the connection to the game and ended early. "
                      "They are counted as they ended.")]
    return "\n".join(lines) + "\n"


def write_results(profile: Profile, runs: list[BenchRun], bugs: list[str], seeds: int, steps: int, out: str) -> Path:
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "bench.json").write_text(json.dumps(
        {"profile": profile.name, "date": time.strftime("%Y-%m-%d"), "steps": steps, "seeds": seeds,
         "ground_truth": {b: sorted(profile.ground_truth[b]) for b in bugs},
         "runs": [asdict(r) for r in runs]}, indent=2) + "\n")
    path = folder / "bench.md"
    path.write_text(render_markdown(profile, runs, bugs, seeds, steps))
    return path
