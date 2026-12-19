"""The Unity Bridge path end to end, against a fake game that speaks the Bridge protocol (no Unity needed)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from fake_bridge import FakeBridge

from pixelmind.agent import Agent
from pixelmind.config import Invariant, Profile
from pixelmind.device.unity import UnityBridgeDevice
from pixelmind.perception.bridge import BridgePerception, counter_name, state_counters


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


def test_freeze_is_read_from_the_game_frame_counter(tmp_path):
    """T1.4: with the Bridge a freeze is the game's frame counter standing still, not a guess from pixels."""
    frozen = FakeBridge(bugs=["freeze_shop"])
    try:
        p = profile(tmp_path, frozen.port, steps=40)
        p.oracles.freeze_seconds = 0.05
        res = Agent(p).run()
        freezes = [f for f in res.findings if f.oracle == "freeze"]
        assert len(freezes) == 1 and "frame counter stays at" in freezes[0].detail, res.findings
        assert frozen.game.restarts >= 2  # start of the run, then the recovery after the finding
    finally:
        frozen.close()

    clean = FakeBridge()
    try:
        p = profile(tmp_path, clean.port, steps=60)
        p.oracles.freeze_seconds = 0.05  # even with a tiny limit a running game is not a freeze
        res = Agent(p).run()
        assert [f for f in res.findings if f.oracle == "freeze"] == [], res.findings
    finally:
        clean.close()


LEVEL_LOOP = ["^Continue$", "^Play Again$", "^Play$", "^Close Panel Button$"]


def test_level_loop_plays_level_after_level(tmp_path):
    """T1.6: a win panel is answered with Continue and the next level is started, again and again."""
    b = FakeBridge(level_panels=True)
    try:
        p = profile(tmp_path, b.port, steps=150)
        p.prefer, p.avoid, p.explore_first = LEVEL_LOOP, ["Play On"], 6
        res = Agent(p).run()
        assert b.game.levels_won >= 2 and b.game.levels_started >= 3, (b.game.levels_won, b.game.levels_started)
        assert b.game.play_on_presses == 0
        # the menus are still visited between two levels: the shop bug needs the agent to go there
        rows = (Path(res.dir) / "actions.jsonl").read_text().splitlines()
        assert any("Gems:" in row for row in rows), "the agent went from level to level and never saw the shop"
    finally:
        b.close()


def test_out_of_moves_declines_the_coin_offer_and_plays_again(tmp_path):
    """T1.6: Play On costs coins. The agent closes the offer (it is asked twice) and presses Play Again."""
    b = FakeBridge(level_panels=True, moves_per_level=2, swaps_to_win=99)  # every level runs out of moves
    try:
        p = profile(tmp_path, b.port, steps=120)
        p.prefer, p.avoid = LEVEL_LOOP, ["Play On", "BUY"]
        Agent(p).run()
        assert b.game.play_on_presses == 0
        assert b.game.coins == 100  # nothing was spent
        assert b.game.levels_started >= 3  # lost, declined twice, played again, at least twice
    finally:
        b.close()


def test_profile_names_the_counters_it_wants(bridge):
    """T1.8: the Bridge reports every field that looks like state. A profile picks the ones that are counters."""
    values = {"LevelManager._moveCount": 29, "LevelManager._moveUpTime": 0.4, "InGameUIManager._moveCount": 29,
              "SaveManager._userData.coinAmount": 14100, "AudioManager.isMuted": False, "LevelGrid.Name": "grid"}
    assert state_counters(values, {}) == {"move_count": 29.0, "move_up_time": 0.4, "coin_amount": 14100.0}
    wanted = {"moves_left": "LevelManager._moveCount", "coins": "_userData.coinAmount",
              "hearts": "SaveManager._userData.heartAmount"}
    # a full key or the end of one; a value the game does not report is left out, not guessed
    assert state_counters(values, wanted) == {"moves_left": 29.0, "coins": 14100.0}
    values["SaveManager._userData.heartAmount"] = 5
    assert state_counters(values, wanted) == {"moves_left": 29.0, "coins": 14100.0, "hearts": 5.0}

    dev = UnityBridgeDevice(port=bridge.port)
    state = BridgePerception(dev, {"wallet": "Wallet.m_Coins"}).describe(dev.screenshot(), 0, None)
    assert state.counters == {"coins": 100.0, "wallet": 100.0}  # "Coins: 100" on screen, plus the named value
