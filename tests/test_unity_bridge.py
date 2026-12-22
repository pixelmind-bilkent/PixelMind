"""The Unity Bridge path end to end, against a fake game that speaks the Bridge protocol (no Unity needed)."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from fake_bridge import FakeBridge

from pixelmind.agent import Agent
from pixelmind.config import Invariant, Profile
from pixelmind.device.unity import UnityBridgeDevice
from pixelmind.perception.bridge import BridgePerception, button_label, counter_name, state_counters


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
    notes, again = [], []
    def watch(ev):
        notes.append(ev["note"])
        again.extend(f for f in ev["observed"] if f not in ev["new_findings"])
    res = Agent(profile(tmp_path, bridge.port), on_step=watch).run()
    # A bug that shows up again is told to the console too, so its check fails again and its card counts up.
    assert all(f.occurrences > 1 for f in again)
    assert any(f.occurrences > 1 for f in res.findings) == bool(again)
    restarts = [n for n in notes if n.startswith("Restarting the app")]
    assert "Restarting the app after the crash" in restarts, restarts  # a restart line says what it follows
    assert all(n != "Restarting the app" for n in restarts), restarts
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


def test_number_only_buttons_are_named_after_their_object():
    """Seen on Gem-Match3: booster buttons are labelled by their count ("40"), the coin bar by the amount."""
    path = "Level Panel/InnerPanel/Add Boosters To Level/TNTButton"
    assert button_label({"label": "40", "path": path}) == "TNTButton"
    assert button_label({"label": "30/250", "path": "Upper Bar/Main Event Panel"}) == "Main Event Panel"
    assert button_label({"label": "Level 2", "path": "Lower Bar/Level Panel Button/Button"}) == "Level 2"
    assert button_label({"label": "902d 17h", "path": "Left Event Bar/Event"}) == "902d 17h"
    assert button_label({"label": "7"}) == "7"


def test_save_folder_is_put_back_before_a_run(tmp_path):
    from pixelmind.device.unity import restore_data

    clean, used = tmp_path / "clean", tmp_path / "used"
    (clean / "General").mkdir(parents=True)
    (clean / "General" / "UserData.json").write_text('{"currentLevel": 1}')
    (clean / "General" / "UserData.json.meta").write_text("unity")
    (used / "General").mkdir(parents=True)
    (used / "General" / "UserData.json").write_text('{"currentLevel": 7}')
    restore_data({str(clean): str(used), str(tmp_path / "missing"): str(used)})
    assert (used / "General" / "UserData.json").read_text() == '{"currentLevel": 1}'
    assert not (used / "General" / "UserData.json.meta").exists()


def test_board_changes_are_counted(bridge):
    dev = UnityBridgeDevice(port=bridge.port)
    perception = BridgePerception(dev)
    assert "board_changes" not in perception.describe(dev.screenshot(), 0, None).counters  # no board on the menu
    bridge.game.press("Play")
    def look(step):
        c = perception.describe(dev.screenshot(), step, None).counters
        return c["board_changes"], c["board_still"]

    first, again = look(1), look(2)
    bridge.game.board[0][0], bridge.game.board[0][1] = bridge.game.board[0][1], "other"
    assert (first, again, look(3), look(4)) == ((0.0, 1.0), (0.0, 2.0), (1.0, 0.0), (1.0, 1.0))


def test_a_freeze_that_ended_between_two_looks_is_still_reported(tmp_path):
    """Seen on Gem-Match3 on 19 Dec 2026: a 12 s freeze was over before the frame counter had stood still for
    8 s in our looks. The Bridge now measures the stall inside the game."""
    game = FakeBridge(bugs=["stall_shop"], reports_stall=True)
    try:
        res = Agent(profile(tmp_path, game.port, steps=40)).run()
        freezes = [f for f in res.findings if f.oracle == "freeze"]
        assert len(freezes) == 1 and "stood still for 12s after Tap 'Shop'" in freezes[0].detail, res.findings
    finally:
        game.close()

    clean = FakeBridge(reports_stall=True)
    try:
        res = Agent(profile(tmp_path, clean.port, steps=40)).run()
        assert [f for f in res.findings if f.oracle == "freeze"] == [], res.findings
    finally:
        clean.close()


def test_look_around_presses_each_button_of_a_screen_once_before_play(tmp_path):
    """Seen on Gem-Match3: random exploring left the level panel without touching its booster buttons."""
    b = FakeBridge(level_panels=True)
    try:
        p = profile(tmp_path, b.port, steps=30)
        p.prefer, p.look_around = LEVEL_LOOP, 6
        res = Agent(p).run()
        rows = [json.loads(line) for line in (Path(res.dir) / "actions.jsonl").read_text().splitlines()]
        actions = [r["action"] for r in rows]
        play = next(i for i, a in enumerate(actions) if "'Play'" in a)
        before = actions[:play]
        # home, shop and settings are each looked at before the first level, every button once per screen
        assert any("'Shop'" in a for a in before) and any("'Settings'" in a for a in before), before
        assert len(before) == len(set(before)) or len(before) <= 8, before
        assert b.game.levels_started >= 1  # and then it plays
    finally:
        b.close()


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


def test_clean_save_goes_in_once_per_run_not_at_every_restart(monkeypatch, tmp_path):
    """A restart (after a crash) must keep the levels the agent won: restoring the clean save there sent
    Gem-Match3 back to level 1 every time, so a run never reached level 2."""
    from pixelmind.device import unity

    restores, launches = [], []

    class FakeProc:
        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(unity, "restore_data", lambda folders: restores.append(dict(folders)))
    monkeypatch.setattr(unity.subprocess, "Popen", lambda *a, **k: launches.append(a) or FakeProc())
    dev = unity.UnityBridgeDevice(app=str(tmp_path / "Game.app"), fresh_data={"clean": "used"})
    monkeypatch.setattr(dev, "_binary", lambda: ["game"])
    monkeypatch.setattr(dev, "_wait_ready", lambda seconds: None)
    dev.start_app()
    dev.restart_app()
    dev.restart_app()
    assert len(restores) == 1 and len(launches) == 3


def test_every_test_case_starts_from_the_clean_save(monkeypatch, tmp_path):
    """An agent run now keeps the levels it won, so the save can be at level 3 when test cases run. Each case
    must copy the clean save back, or 'tap Level 1' finds no such button."""
    from pixelmind.device import unity
    from pixelmind.testgen.execute import CaseRunner

    restores = []
    monkeypatch.setattr(unity, "restore_data", lambda folders: restores.append(dict(folders)))
    dev = unity.UnityBridgeDevice(app=str(tmp_path / "Game.app"), fresh_data={"clean": "used"})
    monkeypatch.setattr(dev, "stop_app", lambda: None)
    monkeypatch.setattr(dev, "start_app", lambda: None)
    monkeypatch.setattr(dev, "read_new_logs", list)
    runner = CaseRunner(dev, settle_s=0)
    runner._reset()
    runner._reset()
    assert restores == [{"clean": "used"}, {"clean": "used"}]


def test_a_wait_ends_when_the_board_takes_a_move_again(bridge):
    """Demo pace: a wait for falling tiles must not cost its whole time once the game says the board is ready.
    With no board on screen it lasts as long as a plain wait."""
    import time

    dev = UnityBridgeDevice(port=bridge.port)
    try:
        start = time.monotonic()
        dev.wait_for_board(0.5)
        assert time.monotonic() - start >= 0.5  # the home screen has no board
        dev.tap(270, 435)  # Play: a level opens
        start = time.monotonic()
        dev.wait_for_board(3.0)
        assert time.monotonic() - start < 1.5
    finally:
        dev.close()
