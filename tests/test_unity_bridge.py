"""The Unity Bridge path end to end, against a fake game that speaks the Bridge protocol (no Unity needed)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from fake_bridge import FakeBridge

from pixelmind.agent import Agent
from pixelmind.config import Invariant, Profile
from pixelmind.device.unity import UnityBridgeDevice
from pixelmind.perception.bridge import BridgePerception, counter_name


@pytest.fixture
def bridge():
    b = FakeBridge(bugs=["free_purchase", "settings_exception"])
    yield b
    b.close()


def profile(tmp_path, port, steps=120):
    p = Profile(name="unity-e2e", modes=["exploratory"], output_dir=str(tmp_path), game="unity_match3",
                invariants=[Invariant(name="purchase_costs_coins", after_action="BUY",
                                      expr="after.coins < before.coins or before.coins < 30")])
    p.device.type, p.device.bridge_port, p.device.settle_seconds = "unity", port, 0
    p.decision.strategy = "heuristic"
    p.budget.max_steps = steps
    return p


def test_counter_names():
    assert counter_name("Wallet.m_Coins") == "coins"
    assert counter_name("Level.MovesLeft") == "moves_left"
    assert counter_name("Shop._gems") == "gems"


def test_perception_reads_the_game_not_pixels(bridge):
    dev = UnityBridgeDevice(port=bridge.port)
    frame = dev.screenshot()
    assert frame.shape == (960, 540, 3)
    state = BridgePerception(dev).describe(frame, 0, None)
    assert [e.label for e in state.elements] == ["Play", "Shop", "Settings"]
    assert state.counters["coins"] == 100  # the real value from reflection
    assert "Coins: 100" in state.texts
    dev.tap(*state.elements[1].center)
    assert BridgePerception(dev).describe(dev.screenshot(), 1, frame).texts[1] == "Shop"


def test_agent_plays_and_finds_bugs_through_the_bridge(tmp_path, bridge):
    res = Agent(profile(tmp_path, bridge.port)).run()
    titles = {f.title for f in res.findings}
    assert any("purchase_costs_coins" in t for t in titles), titles
    assert any(f.oracle == "crash" and "NullReferenceException" in f.detail for f in res.findings), res.findings
    assert bridge.game.swaps >= 3  # the solver played the board it read from the game
    assert (Path(res.dir) / "summary.json").exists()


def test_bridge_board_reads_specials_and_blockers():
    """Cell kinds from IPixelMindBoard: 'special:<kind>' and 'blocker:<name>' are not plain colours."""
    import types

    from pixelmind.game.unity import read_bridge_board

    cells = [["red", "special:tnt", "blocker:box"], ["blue", None, "red"]]
    positions = [[100 + 50 * c, 200 + 50 * r] for r in range(2) for c in range(3)]
    snap = {"board": {"ok": True, "board": {"rows": 2, "cols": 3, "accepts_input": True, "moves_left": 9,
                                             "cells": cells, "positions": positions}}}
    rb, _ = read_bridge_board(types.SimpleNamespace(bridge=snap, bridge_scale=(1.0, 1.0)))
    assert rb.board.tiles == {(0, 0): "red", (1, 0): "blue", (1, 2): "red"}
    assert rb.board.specials == {(0, 1): "tnt"}
    assert (0, 2) in rb.board.blockers
    assert rb.pitch == 50


def test_profile_with_the_macos_build_also_starts_a_windows_or_linux_build(tmp_path):
    """T0.5: profiles name GemMatch.app. On Windows the build next to it is GemMatch.exe."""
    (tmp_path / "GemMatch.exe").write_text("")
    dev = UnityBridgeDevice(app=str(tmp_path / "GemMatch.app"))
    assert dev._binary() == [str(tmp_path / "GemMatch.exe")]
    (tmp_path / "GemMatch.exe").unlink()
    (tmp_path / "GemMatch.x86_64").write_text("")
    assert dev._binary() == [str(tmp_path / "GemMatch.x86_64")]
    mac = tmp_path / "Other.app" / "Contents" / "MacOS"
    mac.mkdir(parents=True)
    (mac / "Other").write_text("")
    assert UnityBridgeDevice(app=str(tmp_path / "Other.app"))._binary() == [str(mac / "Other")]
