"""The Unity benchmark, against the fake game that speaks the Bridge protocol (no Unity needed)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from fake_bridge import FakeBridge

from pixelmind import bench
from pixelmind.cli import main
from pixelmind.config import Invariant, Profile
from pixelmind.decision.base import DecisionContext
from pixelmind.device.unity import UnityBridgeDevice
from pixelmind.explore import MODES, ScreenGraph, candidate_actions
from pixelmind.perception.bridge import BridgePerception


def bench_profile() -> Profile:
    p = Profile(name="fake-unity", game="unity_match3", modes=["exploratory"],
                ground_truth={"settings_exception": ["crash"], "free_purchase": ["invariant"]},
                invariants=[Invariant(name="purchase_costs_coins", after_action="BUY",
                                      expr="after.coins < before.coins or before.coins < 30")])
    p.device.type, p.device.settle_seconds = "unity", 0
    return p


def test_benchmark_counts_caught_bugs_and_false_alarms(tmp_path):
    bridges = []

    def device(profile):  # one fresh fake game per run, with that run's bug switched on
        bridges.append(FakeBridge(bugs=profile.device.bugs, seed=profile.decision.seed))
        return UnityBridgeDevice(port=bridges[-1].port)

    p = bench_profile()
    bugs = list(p.ground_truth)
    try:
        runs = bench.run_benchmark(p, bugs, ["heuristic", "random"], seeds=1, steps=70, out=str(tmp_path),
                                   device_factory=device, log=lambda _: None)
    finally:
        for b in bridges:
            b.close()
    assert [b.game.bugs for b in bridges] == [set(), {"settings_exception"}, {"free_purchase"}] * 2
    by = {(r.strategy, r.bug): r for r in runs}
    assert len(runs) == 6
    assert by["heuristic", "settings_exception"].caught and by["heuristic", "settings_exception"].first_step < 70
    assert by["heuristic", "free_purchase"].caught
    clean = [r for r in runs if r.bug is None]
    assert all(not r.caught and r.first_step is None and not r.other_findings for r in clean)  # no false alarms
    assert all(r.steps == 70 for r in runs if r.strategy == "random")  # the baseline is not stopped by guards

    path = bench.write_results(p, runs, bugs, seeds=1, steps=70, out=str(tmp_path))
    table = path.read_text()
    assert "| heuristic | 2/2 | 2/2 | 0 in 1 runs |" in table
    assert "| settings_exception | crash |" in table and "| free_purchase | invariant |" in table
    saved = json.loads((tmp_path / "bench.json").read_text())
    assert len(saved["runs"]) == 6 and saved["ground_truth"]["free_purchase"] == ["invariant"]


def test_random_tapper_presses_reported_buttons_and_swaps_neighbours():
    bridge = FakeBridge()
    try:
        dev = UnityBridgeDevice(port=bridge.port)
        ctx = DecisionContext(mode=MODES["exploratory"], goals=[], graph=ScreenGraph())
        tapper = bench.RandomTapper(seed=1, back_ratio=0)
        home = BridgePerception(dev).describe(dev.screenshot(), 0, None)
        picks = {tapper.decide(home, candidate_actions(home, ctx.mode), ctx).action.label for _ in range(30)}
        assert picks == {"Play", "Shop", "Settings"}  # no board on this screen: only the game's buttons

        dev.tap(*home.elements[0].center)
        level = BridgePerception(dev).describe(dev.screenshot(), 1, None)
        swaps = [a for a in (tapper.decide(level, candidate_actions(level, ctx.mode), ctx).action for _ in range(40))
                 if a.kind == "swipe"]
        assert swaps
        for a in swaps:
            start, end = bridge.game.cell(a.x, a.y), bridge.game.cell(a.x2, a.y2)
            assert start and end and abs(start[0] - end[0]) + abs(start[1] - end[1]) == 1
    finally:
        bridge.close()


def test_bench_unity_says_what_is_missing(tmp_path, capsys):
    no_truth = tmp_path / "p.yaml"
    no_truth.write_text("name: x\ndevice: {type: unity, app: /nowhere/Game.app}\n")
    assert main(["bench-unity", str(no_truth)]) == 2
    assert "no ground_truth" in capsys.readouterr().out
    editor = tmp_path / "e.yaml"
    editor.write_text("name: x\ndevice: {type: unity}\nground_truth: {a: [crash]}\n")
    assert main(["bench-unity", str(editor)]) == 2
    assert "device.app" in capsys.readouterr().out


def test_ground_truth_can_ask_for_words_and_known_bugs_are_set_aside():
    from pixelmind.bench import matches
    from pixelmind.types import Finding

    ours = Finding("crash", "critical", "Unhandled exception: NullReferenceException in Bugs.Hook",
                   "NullReferenceException: PixelMind injected: settings. Thrown in Bugs.Hook ()", 3, "s")
    theirs = Finding("crash", "critical", "Unhandled exception: NullReferenceException in CoinResourceBar.DoOnClick",
                     "Object reference not set", 9, "s")
    assert matches(ours, "crash") and matches(theirs, "crash")
    assert matches(ours, "crash: injected: settings") and not matches(theirs, "crash: injected: settings")
    assert matches(theirs, "crash: CoinResourceBar.DoOnClick") and not matches(theirs, "freeze")
