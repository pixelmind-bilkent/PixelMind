"""The agent loop: screenshot -> perception -> oracles -> decision -> action, within a budget.

    device ──frame──> perception ──ScreenState──> oracles ──findings──> recorder
                                     │
                                     ├──> game plugin: level? legal moves? its own solver's move
                                     ├──> guards: take away unsafe actions, or stop the run
                                     └──> decider (fast layer, escalates to slow layer) ──action──> device

The loop knows no game and no phone: those come from plugins (game/, device/, decision/, knowledge/), and
every rule about what must never be done lives in guards.py.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from .config import REAL_MONEY, Profile
from .decision import DecisionContext, HierarchicalDecider, make_decider
from .device import Device, make_device
from .explore import MODES, ScreenGraph, candidate_actions
from .game import Game, make_game
from .guards import Chain, make_guards
from .knowledge import KnowledgeBase, make_knowledge
from .oracles import Observation, Oracle, make_oracles
from .perception import Perception
from .report import RunRecorder
from .types import Action, Decision, Finding

log = logging.getLogger(__name__)
RESTART_AFTER = {"crash", "freeze", "soft_lock"}  # recover and keep testing (spec 2.2.2)
MAX_STUCK_ESCALATIONS = 5  # per trap: after this many slow-layer tries without a new screen, stop paying


@dataclass
class RunResult:
    dir: str
    summary: dict
    findings: list[Finding]


class Agent:
    def __init__(self, profile: Profile, device: Device | None = None, perception: Perception | None = None,
                 decider: HierarchicalDecider | None = None, oracles: list[Oracle] | None = None,
                 on_step: Callable[[dict], None] | None = None, game: Game | None = None,
                 guards: Chain | None = None, knowledge: KnowledgeBase | None = None):
        self.p = profile
        self.device = device or make_device(profile.device, seed=profile.decision.seed)
        if perception is None and profile.device.type == "unity":
            from .perception.bridge import BridgePerception

            # the game reports its screen: no OCR models loaded
            perception = BridgePerception(self.device, profile.state_counters)
        self.perception = perception or Perception()
        self.decider = decider or make_decider(profile.decision)
        self.oracles = oracles if oracles is not None else make_oracles(profile.oracles, profile.invariants)
        self.graph = ScreenGraph()
        self.on_step = on_step  # live view hook (web UI): called once per step with what happened
        self.stop_requested = False
        self.error: str | None = None  # set when the run ends because the device dropped
        self.game = game or make_game(profile)
        self.game.graph = self.graph
        self.guards = guards or make_guards(profile)
        self.knowledge = knowledge if knowledge is not None else make_knowledge(profile.knowledge, offline=False)
        self.avoid = (REAL_MONEY if profile.on_phone else []) + (profile.avoid or [])

    def run(self) -> RunResult:
        p, dev = self.p, self.device
        rec = RunRecorder(p.output_dir, p.name)
        t0 = time.monotonic()
        stop_reason = "all modes finished"
        step = 0
        try:
            dev.start_app()
            for i, mode_name in enumerate(p.modes):
                steps_per_mode = max(1, (p.budget.max_steps - step) // (len(p.modes) - i))  # unused steps roll over
                mode = MODES[mode_name]
                ctx = DecisionContext(mode=mode, goals=p.goals, graph=self.graph)
                recent = deque(maxlen=50)
                since_start: list[str] = ["Launch the app"]
                prev_frame = prev_state = None
                pending: tuple[str, Action] | None = None
                goals_left = {g.lower() for g in p.goals}
                repeats = stuck_calls = 0

                for _ in range(steps_per_mode):
                    # ---- budget (FR-6): stop cleanly, the report is still written --------------------------
                    if time.monotonic() - t0 > p.budget.max_minutes * 60:
                        stop_reason = "time budget reached"
                        break
                    if self.decider.stats.total_cost >= p.budget.max_cost_usd:
                        stop_reason = "cost budget reached"
                        break
                    if self.stop_requested:
                        stop_reason = "stopped by user"
                        break

                    # ---- stay inside the game: ads, store pages and sign-in sheets open on top of it ------
                    left_game = dev.is_app_running() and not dev.in_app()
                    if left_game:
                        other = dev.foreground()
                        log.info("left the game (%s is in front): going back", other or "another app")
                        if pending:
                            self.guards.after(pending[1], prev_state, None, left_game=True)
                        dev.back()
                        dev.wait(1.0)
                        if not dev.in_app():
                            dev.start_app()
                            dev.wait(2.0)
                        pending = None

                    # ---- observe -------------------------------------------------------------------------
                    frame = dev.screenshot()
                    state = self.perception.describe(frame, step, prev_frame)
                    self.graph.visit(state)
                    halt = self.guards.stop(state)
                    if halt:
                        stop_reason = halt
                        rec.frame(frame)
                        self._emit(step, mode.name, frame, state, None, [], rec, stop_reason)
                        break
                    if pending:
                        self.guards.after(pending[1], prev_state, state, left_game=False)
                        self.graph.record(pending[0], pending[1], state.signature, changed=state.change >= 0.002)
                    recent.append(state.signature)
                    rec.frame(frame)
                    running = dev.is_app_running()
                    obs = Observation(step, state, frame, pending[1] if pending else None, prev_state,
                                      dev.read_new_logs(), running, dev.now(), self.graph, recent,
                                      frame_counter=dev.frame_counter(), stalled_seconds=dev.stalled_seconds())

                    # ---- oracles -------------------------------------------------------------------------
                    restart = not running
                    why = "" if running else ", the game is not running"
                    new_findings: list[Finding] = []
                    observed: list[Finding] = []  # every finding of this step, also one that is already listed
                    for oracle in self.oracles:
                        for f in oracle.observe(obs):
                            new = rec.add(f, since_start)
                            observed.append(rec.findings[f.key])
                            if new:
                                log.info("finding: [%s] %s", f.oracle, f.title)
                                new_findings.append(f)
                            if f.oracle in RESTART_AFTER and not (self.game.in_level(state) and running):
                                restart = True
                                # A bug that is already in the list gives no new card, so the restart line
                                # has to say that it happened again. Otherwise a restart looks unexplained.
                                kind = f.oracle.replace("_", " ")
                                seen = rec.findings[f.key].occurrences
                                why = f" after the {kind}" if new else f", the same {kind} again (seen {seen} times)"
                                trapped = set(list(recent)[-3:]) if f.oracle == "soft_lock" else {state.signature}
                                self.graph.bug_screens |= trapped
                    if restart:
                        rec.step(state, None, mode.name, note="restarting app")
                        self._emit(step, mode.name, frame, state, None, new_findings, rec, f"Restarting the app{why}",
                                   observed=observed)
                        dev.restart_app()
                        self.game.restarted()
                        since_start = ["Launch the app"]
                        prev_frame = prev_state = pending = None
                        recent.clear()
                        repeats = stuck_calls = 0
                        step += 1
                        continue

                    goals_left -= {g for g in goals_left if any(g in t.lower() for t in state.texts)}
                    if mode.name == "smoke" and p.goals and not goals_left:
                        rec.step(state, None, mode.name, note="all smoke goals reached")
                        break

                    # ---- decide --------------------------------------------------------------------------
                    # stuck = circling between the same 1-2 screens AND only repeating actions already tried there
                    window = list(recent)[-p.decision.stuck_after_steps :]
                    ctx.stuck = repeats >= p.decision.stuck_after_steps and len(set(window)) <= 2
                    if state.is_new:
                        stuck_calls = 0
                    if ctx.stuck and stuck_calls >= MAX_STUCK_ESCALATIONS:
                        ctx.stuck = False  # the VLM could not find a way out either: let the soft-lock oracle decide
                    ctx.screenshot = frame
                    view = self.game.look(frame, state)
                    cands = candidate_actions(state, mode, self.avoid, view.moves, view.board)
                    cands = self.guards.allow(cands, view, state, frame)
                    decision = self.game.play(cands, view, state)
                    if decision is None and [a.kind for a in cands.values()] == ["wait"]:
                        # Tiles are falling or a level is loading. Nothing to choose, so no model is asked.
                        decision = Decision(cands[next(iter(cands))], 1.0, "heuristic",
                                            reason="the game is busy and only waiting is allowed")
                    if decision is not None:
                        self.decider.stats.add(decision)
                    else:
                        ctx.notes = self._notes(state)
                        decision = self.decider.decide(state, cands, ctx)
                    if decision.suspected_bug:
                        rec.add(Finding("vlm", "minor", "Possible visual bug (VLM)", decision.suspected_bug,
                                        step, state.signature, needs_review=True), since_start)
                    rec.step(state, decision, mode.name)
                    self._emit(step, mode.name, frame, state, decision, new_findings, rec, choices=len(cands),
                               observed=observed)
                    if step % 20 == 0:
                        log.info("step %d/%d · %s mode · %d screens · %d bugs · $%.4f", step, p.budget.max_steps,
                                 mode.name, self.graph.coverage, len(rec.findings), self.decider.stats.total_cost)

                    # ---- act -----------------------------------------------------------------------------
                    self._execute(decision.action)
                    repeats = repeats + 1 if self.graph.times_tried(state.signature, decision.action) else 0
                    stuck_calls += ctx.stuck and decision.layer == "slow"
                    ctx.history.append(decision.action.describe())
                    since_start.append(decision.action.describe())
                    pending = (state.signature, decision.action)
                    prev_frame, prev_state = frame, state
                    step += 1
                else:
                    continue
                if stop_reason != "all modes finished":
                    break
        except Exception as e:
            log.exception("run aborted")
            stop_reason = f"device connection lost ({type(e).__name__})"
            self.error = stop_reason
        try:
            dev.close()
        except Exception:  # noqa: BLE001, S110 - the device may already be gone
            pass
        stats = self.decider.stats
        summary = {
            "profile": p.name,
            "modes": p.modes,
            "strategy": p.decision.strategy,
            "models": {"fast": p.decision.fast_model, "slow": p.decision.slow_model},
            "threshold": p.decision.confidence_threshold,
            "seed": p.decision.seed,
            "steps": step,
            "screens": self.graph.coverage,
            "escalation_rate": stats.escalations / max(stats.steps, 1),
            "degraded_steps": stats.degraded_steps,
            "cost_usd": {"fast": stats.cost_fast, "slow": stats.cost_slow, "total": stats.total_cost},
            "mean_latency_s": {
                "fast": sum(stats.latency_fast) / max(len(stats.latency_fast), 1),
                "slow": sum(stats.latency_slow) / max(len(stats.latency_slow), 1),
            },
            "duration_s": time.monotonic() - t0,
            "stop_reason": stop_reason,
            "findings": len(rec.findings),
        }
        rec.finish(summary)
        return RunResult(str(rec.dir), summary, list(rec.findings.values()))

    def _notes(self, state) -> str:
        """Help-center passages about what is on screen, for the slow layer (it may not know the game)."""
        if self.knowledge is None or not state.texts:
            return ""
        return self.knowledge.notes(" ".join(state.texts), k=2, max_chars=700)

    def _emit(self, step, mode, frame, state, decision, new_findings, rec, note="", choices=None, observed=None) -> None:
        if self.on_step is None:
            return
        stats = self.decider.stats
        self.on_step({
            "step": step, "max_steps": self.p.budget.max_steps, "mode": mode, "frame": frame, "state": state,
            "decision": decision, "new_findings": new_findings, "note": note, "run_dir": str(rec.dir),
            "choices": choices,  # how many actions were allowed: with one, nobody really chose
            "observed": observed if observed is not None else new_findings,
            "screens": self.graph.coverage, "bugs": len(rec.findings), "cost": stats.total_cost,
            "escalation_rate": stats.escalations / max(stats.steps, 1),
        })

    def _execute(self, a: Action) -> None:
        dev, settle = self.device, self.p.device.settle_seconds
        # Never touch another app: a notification or a link may have opened one since the screenshot.
        if a.kind in ("tap", "swipe", "text", "back") and dev.is_app_running() and not dev.in_app():
            log.info("skipping %s: the game is not in front (%s)", a.describe(), dev.foreground() or "?")
            dev.start_app()
            dev.wait(2.0)
            return
        if a.kind == "tap":
            for _ in range(a.repeat):
                dev.tap(a.x, a.y)
        elif a.kind == "swipe":
            dev.swipe(a.x, a.y, a.x2, a.y2)
            if self.p.device.swipe_settle_seconds is not None:
                settle = self.p.device.swipe_settle_seconds
        elif a.kind == "back":
            dev.back()
        elif a.kind == "text":
            dev.type_text(a.text)
        elif a.kind == "restart":
            dev.restart_app()
        elif a.kind == "wait":
            early = getattr(dev, "wait_for_board", None) if self.p.device.wait_ends_early else None
            if early is not None:
                early(max(settle, 1.0) + settle)
                return
            dev.wait(max(settle, 1.0))
        if settle:
            dev.wait(settle)
