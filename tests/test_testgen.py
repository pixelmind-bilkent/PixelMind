"""WP2: test cases from code. Extractor on our own C# fixture, schema, generators, executor on the fake Bridge."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from fake_bridge import FakeBridge

from pixelmind.device.unity import UnityBridgeDevice
from pixelmind.testgen import generate as gen
from pixelmind.testgen.execute import find_button, find_swap, resolve_key, run_cases
from pixelmind.testgen.extract import button_label, scan_project, scan_source
from pixelmind.testgen.schema import ACTIONS, STATE_OPS, TEXT_OPS, validate_cases

FIXTURE = Path(__file__).parent / "fixtures" / "unity_project"
SCHEMA = Path(__file__).parent.parent / "docs" / "testcase.schema.json"


# ---- 2.1 extractor ----------------------------------------------------------------------------------------------

def test_scan_finds_buttons_handlers_events_counters():
    s = scan_project(FIXTURE)
    assert s.files == 3  # Plugins/ is skipped
    buttons = {b["field"]: b for b in s.buttons}
    assert set(buttons) == {"_playButton", "m_settingsBtn", "shopButton"}  # not the commented-out one
    assert buttons["_playButton"]["label"] == "Play" and buttons["_playButton"]["handler"] == "OnPlay"
    assert buttons["m_settingsBtn"]["handler"] == "lambda"
    assert {"GameEvents.LevelStarted", "GameEvents.MoveMade", "OnCoinsChanged"} <= set(s.events)
    assert "GameEvents.NotAnEvent" not in s.events  # was inside a string
    assert {"LevelManager._moveCount", "Wallet.m_Coins", "Wallet._gems"} <= set(s.counters)
    assert "Wallet._musicVolume" not in s.counters
    assert not any(k.startswith("Tween.") for k in s.counters)
    assert [c.name for c in s.classes if c.clickable] == ["TileView"]


def test_button_labels():
    assert button_label("_playButton") == "Play"
    assert button_label("m_settingsBtn") == "Settings"
    assert button_label("buyGemButton") == "Buy Gem"


def test_listener_without_field_declares_a_button():
    src = "class A { void Start() { GetComponent<Button>(); closeBtn.onClick.AddListener(Close); } }"
    assert scan_source(src)[0].handlers == {"closeBtn": "Close"}


# ---- 2.2 schema and generators ----------------------------------------------------------------------------------

def test_python_validator_matches_json_schema():
    schema = json.loads(SCHEMA.read_text())
    step = schema["properties"]["steps"]["items"]["properties"]
    assert tuple(step["action"]["enum"]) == ACTIONS
    state, text = schema["properties"]["expect"]["items"]["oneOf"]
    assert tuple(state["properties"]["op"]["enum"]) == STATE_OPS
    assert tuple(text["properties"]["op"]["enum"]) == TEXT_OPS


def test_validator_drops_bad_cases():
    good = {"id": "ok", "title": "t", "steps": [{"action": "back"}], "expect": []}
    bad = [{"id": "Bad Id", "title": "t", "steps": [{"action": "back"}], "expect": []},
           {"id": "x", "title": "t", "steps": [{"action": "fly"}], "expect": []},
           {"id": "y", "title": "t", "steps": [{"action": "back"}], "expect": [{"state": "A.b", "op": "equals"}]},
           {"id": "z", "title": "t", "steps": [{"action": "swipe_board", "arg": "1 1 1 1"}], "expect": []}]
    cases, errs = validate_cases({"cases": [good, dict(good), *bad]})
    assert cases == [good]
    assert len(errs) == 5 and any("duplicate" in e for e in errs)


def test_offline_generator_is_valid_and_safe():
    cases = gen.generate_offline(scan_project(FIXTURE), n=10)
    ids = [c["id"] for c in cases]
    assert "swap-uses-move-levelmanager-movecount" in ids and "open-play" in ids
    assert validate_cases(cases)[1] == []


def test_llm_generator_retries_with_errors(monkeypatch):
    replies = iter([
        'Here you go:\n```json\n[{"id": "bad id", "title": "x", "steps": [], "expect": []}]\n```',
        ('[{"id": "settings-keeps-coins", "title": "Opening settings does not change the coins", '
        '"steps": [{"action": "tap_label", "arg": "Settings"}], '
        '"expect": [{"state": "Wallet.m_Coins", "op": "unchanged"}]}]'),
    ])
    sent = []

    def fake_post(url, key, body, timeout=0):
        sent.append(body)
        return {"choices": [{"message": {"content": next(replies)}}], "usage": {"cost": 0.001}}

    monkeypatch.setattr(gen, "post_json", fake_post)
    cases, info = gen.generate_llm(scan_project(FIXTURE), n=1, api_key="test")
    assert [c["id"] for c in cases] == ["settings-keeps-coins"]
    assert info["cost_usd"] == 0.002 and len(sent) == 2
    assert "invalid" in sent[1]["messages"][-1]["content"]
    assert "m_Coins" in sent[0]["messages"][0]["content"]  # the summary reached the prompt


# ---- 2.3 executor -----------------------------------------------------------------------------------------------

def test_find_button_and_swap():
    ui = {"elements": [{"kind": "button", "label": "BUY GEM", "path": "Canvas/Shop/Buy", "box": [0, 0, 2, 2]},
                       {"kind": "button", "label": "", "path": "Canvas/Home/SettingsButton", "box": [0, 0, 2, 2]},
                       {"kind": "button", "label": "Play", "covered_by": "Popup", "box": [0, 0, 2, 2]}]}
    assert find_button(ui, "buy gem")["path"] == "Canvas/Shop/Buy"
    assert find_button(ui, "Settings")["path"] == "Canvas/Home/SettingsButton"
    assert find_button(ui, "Play") is None  # covered
    assert find_button(ui, "Settings Opener")["path"] == "Canvas/Home/SettingsButton"  # code name vs screen name
    assert find_button(ui, "Music Toggle") is None
    board = {"rows": 2, "cols": 4, "cells": [["red", "red", "blue", "red"], ["blue", "green", "red", "green"]]}
    assert find_swap(board) == (0, 2, 0, 1)
    assert find_swap({"rows": 1, "cols": 3, "cells": [["red", "special:tnt", "red"]]}) is None
    assert resolve_key({"LevelManager._moveCount": 3}, "Level.MoveCount") == "LevelManager._moveCount"


CASES = [
    {"id": "swap-uses-move", "title": "A swap uses one move",
     "steps": [{"action": "tap_label", "arg": "Play"}, {"action": "swipe_board", "arg": "auto"}],
     "expect": [{"state": "Level.MovesLeft", "op": "decreases"}, {"text": "Moves:", "op": "visible"}]},
    {"id": "buy-costs-coins", "title": "Buying a gem costs coins",
     "steps": [{"action": "tap_label", "arg": "Shop"}, {"action": "tap_label", "arg": "BUY GEM"}],
     "expect": [{"state": "Wallet.m_Coins", "op": "decreases"}, {"state": "Wallet.Gems", "op": "increases"}]},
    {"id": "settings-opens", "title": "Settings does not crash",
     "steps": [{"action": "tap_label", "arg": "Settings"}, {"action": "wait", "arg": 0}], "expect": []},
    {"id": "missing-button", "title": "A button that is not there",
     "steps": [{"action": "tap_label", "arg": "Leaderboard"}], "expect": []},
    {"id": "missing-later", "title": "A button missing after the first step is a failure",
     "steps": [{"action": "tap_label", "arg": "Shop"}, {"action": "tap_label", "arg": "Leaderboard"}], "expect": []},
]


@pytest.mark.parametrize("bugs,expected", [
    ([], {"swap-uses-move": "pass", "buy-costs-coins": "pass", "settings-opens": "pass",
          "missing-button": "blocked", "missing-later": "fail"}),
    (["free_purchase", "settings_exception"], {"swap-uses-move": "pass", "buy-costs-coins": "fail",
                                               "settings-opens": "fail", "missing-button": "blocked",
                                               "missing-later": "fail"}),
])
def test_cases_run_through_the_bridge(tmp_path, bugs, expected):
    bridge = FakeBridge(bugs=bugs)
    device = UnityBridgeDevice(port=bridge.port)
    try:
        device.start_app()
        out, results = run_cases(device, CASES, out_root=str(tmp_path), settle_s=0)
    finally:
        device.close()
        bridge.close()
    got = {r.id: r.status for r in results}
    assert got == expected, [(r.id, r.reason) for r in results]
    by_id = {r.id: r for r in results}
    if bugs:
        assert "Wallet.m_Coins: expected decreases, got 100 -> 100" in by_id["buy-costs-coins"].reason
        assert "game crashed" in by_id["settings-opens"].reason
    assert "no button 'Leaderboard'" in by_id["missing-button"].reason
    report = (out / "report.md").read_text()
    assert f"{list(expected.values()).count('pass')}/5 passed" in report and "blocked 1" in report
    junit = (out / "junit.xml").read_text()
    assert junit.count("<testcase") == 5 and 'skipped="1"' in junit and "<skipped " in junit
    assert len(json.loads((out / "results.json").read_text())) == 5


def test_baseline_is_the_first_value_seen(tmp_path):
    """The real Bridge reports active objects only: the move counter exists only once the level is open."""
    bridge = FakeBridge()
    real = bridge.game.handle

    def handle(line):
        reply = real(line)
        if line == "state" and bridge.game.screen != "level":
            reply["values"].pop("Level.MovesLeft")
        return reply

    bridge.game.handle = handle
    cases = [CASES[0],
             {"id": "only-at-end", "title": "Value appears only after the last step",
              "steps": [{"action": "tap_label", "arg": "Play"}],
              "expect": [{"state": "Level.MovesLeft", "op": "changes"}]}]
    device = UnityBridgeDevice(port=bridge.port)
    try:
        device.start_app()
        _, results = run_cases(device, cases, out_root=str(tmp_path), settle_s=0)
    finally:
        device.close()
        bridge.close()
    by_id = {r.id: r for r in results}
    assert by_id["swap-uses-move"].status == "pass", by_id["swap-uses-move"].reason
    assert by_id["only-at-end"].status == "fail"  # None -> 15 must not count as "changes"
    assert "nothing to compare" in by_id["only-at-end"].reason


def test_swap_waits_for_the_board_to_settle():
    from pixelmind.testgen.execute import CaseRunner

    board = {"rows": 1, "cols": 4, "cells": [["red", "red", "blue", "red"]],
             "positions": [[10, 10], [20, 10], [30, 10], [40, 10]]}
    replies = iter([False, False, True])

    class Dev:
        frozen = False

        def __init__(self):
            self.swipes = []

        def observe(self):
            return {"board": {"board": dict(board, accepts_input=next(replies))}}

        def swipe(self, *a):
            self.swipes.append(a)

    dev = Dev()
    assert CaseRunner(dev, settle_s=0).step({"action": "swipe_board", "arg": "auto"}) == "swap (0,2) with (0,3)"
    assert dev.swipes == [(30, 10, 40, 10)]


def test_offline_rules_pick_real_move_counters_and_skip_spending():
    from pixelmind.testgen.extract import ClassInfo, CodeSummary

    summary = CodeSummary("x", 1, [
        ClassInfo("GeneratorItemAction", "a.cs", counters=["GeneratorItemAction._moveUpTime"]),
        ClassInfo("InGameUIManager", "b.cs", counters=["InGameUIManager._moveCount"]),
        ClassInfo("LevelData", "c.cs", counters=["LevelData.MovesLeft"]),
        ClassInfo("Panel", "d.cs", buttons=["buyButton", "boosterButton", "button", "_settingsOpener",
                                            "_settingsCloser"]),
    ])
    cases = gen.generate_offline(summary, level_path=["Level 1", "Play"])
    swaps = [c for c in cases if c["id"].startswith("swap")]
    assert [c["source"] for c in swaps] == ["InGameUIManager._moveCount", "LevelData.MovesLeft"]
    assert [s["arg"] for s in swaps[0]["steps"][:2]] == ["Level 1", "Play"]
    assert [c["id"] for c in cases if c["id"].startswith("open")] == ["open-settings-opener"]


def test_button_is_found_by_the_name_of_its_parent():
    """Gem-Match3: the level's music button is an object called 'Button' under 'Music Setting'."""
    ui = {"elements": [
        {"kind": "button", "label": "Button", "path": "UI/Settings Panel/Exit Button/Button", "box": [0, 0, 2, 2]},
        {"kind": "button", "label": "Button", "path": "UI/Settings Panel/Music Setting/Button", "box": [0, 0, 2, 2]},
        {"kind": "button", "label": "On", "path": "UI/Sound Setting/Slider Settings Button", "box": [0, 0, 2, 2]}]}
    assert find_button(ui, "Music")["path"].endswith("Music Setting/Button")
    assert find_button(ui, "Sound Toggle")["path"].endswith("Slider Settings Button")
    assert find_button(ui, "Leaderboard") is None


def test_case_opens_the_screen_its_button_lives_in(tmp_path):
    """The class in 'source' names the screen. Without that hint the case stays blocked, as before."""
    cases = [{"id": "back-with-hint", "title": "Back", "source": "PlayScreen._backButton -> OnBack",
              "steps": [{"action": "tap_label", "arg": "Back"}], "expect": []},
             {"id": "back-without-hint", "title": "Back",
              "steps": [{"action": "tap_label", "arg": "Back"}], "expect": []},
             {"id": "no-way-through-the-shop", "title": "Buy", "source": "ShopScreen._buyGem -> Buy",
              "steps": [{"action": "tap_label", "arg": "BUY GEM"}], "expect": []}]
    bridge = FakeBridge()
    device = UnityBridgeDevice(port=bridge.port)
    try:
        device.start_app()
        _, results = run_cases(device, cases, out_root=str(tmp_path), settle_s=0)
    finally:
        device.close()
        bridge.close()
    by_id = {r.id: r for r in results}
    assert by_id["back-with-hint"].status == "pass", by_id["back-with-hint"].reason
    assert by_id["back-with-hint"].steps == ["tap 'Play' to reach it, tap 'Back'"]
    assert by_id["back-without-hint"].status == "blocked"
    assert by_id["no-way-through-the-shop"].status == "blocked"  # 'Shop' has a spending word: not pressed
    assert bridge.game.gems == 0


def test_offline_rules_know_level_buttons_and_power_ups():
    from pixelmind.testgen.extract import ClassInfo, CodeSummary

    summary = CodeSummary("x", 1, [
        ClassInfo("InGameSettingsButton", "a.cs", buttons=["_musicButton"]),
        ClassInfo("InGamePowerUpPanel", "b.cs", buttons=["jesterHatShuffleButton"]),
        ClassInfo("SettingsCanvasManager", "c.cs", buttons=["soundToggle"]),
    ])
    cases = {c["id"]: c for c in gen.generate_offline(summary, level_path=["Level 1", "Play"])}
    assert set(cases) == {"open-music", "open-sound-toggle"}  # the power-up button spends a resource
    assert [s.get("arg") for s in cases["open-music"]["steps"][:4]] == ["Level 1", "Play", 4, "Music"]
    assert cases["open-sound-toggle"]["steps"][0]["arg"] == "Sound Toggle"


def _gm3_like_summary():
    from pixelmind.testgen.extract import ClassInfo, CodeSummary

    return CodeSummary("x", 1, [
        ClassInfo("LevelManager", "a.cs", counters=["LevelManager._moveCount"]),
        ClassInfo("InGamePowerUpPanel", "b.cs", buttons=["jesterHatShuffleButton"]),
        ClassInfo("SettingsPanel", "c.cs", buttons=["_settingsOpener", "_musicButton"]),
    ])


def test_case_problems_catch_what_the_schema_cannot():
    summary, path = _gm3_like_summary(), ["Level 1", "Play"]

    def case(cid, steps, expect=()):
        return {"id": cid, "title": "t", "steps": steps, "expect": list(expect)}

    ok = case("swap", [{"action": "tap_label", "arg": "Level 1"}, {"action": "tap_label", "arg": "Play"},
                       {"action": "wait", "arg": 3}, {"action": "swipe_board", "arg": "auto"}],
              [{"state": "LevelManager._moveCount", "op": "decreases"}])
    assert gen.case_problems(ok, summary, path) == []
    bad = {
        "home-swipe": case("home-swipe", [{"action": "swipe_board", "arg": "auto"}]),
        "wrong-order": case("wrong-order", [{"action": "tap_label", "arg": "Play"},
                                            {"action": "tap_label", "arg": "Level 1"},
                                            {"action": "swipe_board", "arg": "auto"}]),
        "play-on": case("play-on", [{"action": "tap_label", "arg": "Play On"}]),
        "jester": case("jester", [{"action": "tap_label", "arg": "Jester Hat Shuffle"}]),
        "event": case("event", [{"action": "back"}], [{"state": "GameEvents.OnShuffleBoard", "op": "changes"}]),
        "invented": case("invented", [{"action": "back"}], [{"state": "UserData.currentLevel", "op": "increases"}]),
        "both-ways": case("both-ways", [{"action": "back"}],
                          [{"state": "LevelManager._moveCount", "op": "increases"},
                           {"state": "LevelManager._moveCount", "op": "decreases"}]),
    }
    for cid, c in bad.items():
        assert gen.case_problems(c, summary, path), cid
    assert "events are not values" in gen.case_problems(bad["event"], summary, path)[0]
    assert "InGamePowerUpPanel" in gen.case_problems(bad["jester"], summary, path)[0]
    kept, errors = gen.check_cases([ok, *bad.values()], summary, path)
    assert [c["id"] for c in kept] == ["swap"] and len(errors) >= len(bad)


def test_llm_gets_the_level_path_and_unsafe_cases_are_sent_back(monkeypatch):
    replies = iter([
        ('[{"id": "jester", "title": "x", "steps": [{"action": "tap_label", "arg": "Jester Hat Shuffle"}], '
        '"expect": []}]'),
        ('[{"id": "music", "title": "Music opens", "steps": [{"action": "tap_label", "arg": "Settings Opener"}, '
        '{"action": "tap_label", "arg": "Music"}], "expect": []}]'),
    ])
    sent = []

    def fake_post(url, key, body, timeout=0):
        sent.append(body)
        return {"choices": [{"message": {"content": next(replies)}}], "usage": {"cost": 0.0}}

    monkeypatch.setattr(gen, "post_json", fake_post)
    cases, _info = gen.generate_llm(_gm3_like_summary(), n=1, api_key="test", level_path=["Level 1", "Play"])
    assert [c["id"] for c in cases] == ["music"] and len(sent) == 2
    assert "tap_label 'Level 1' then tap_label 'Play'" in sent[0]["messages"][0]["content"]
    assert "InGamePowerUpPanel" in sent[1]["messages"][-1]["content"]


def test_llm_keeps_the_best_round(monkeypatch):
    good = ('[{"id": "a", "title": "t", "steps": [{"action": "back"}], "expect": []}, '
            '{"id": "b", "title": "t", "steps": [{"action": "tap_label", "arg": "Play On"}], "expect": []}]')
    replies = iter([good, "sorry, here is nothing useful", "[]"])

    def fake_post(url, key, body, timeout=0):
        return {"choices": [{"message": {"content": next(replies)}}], "usage": {"cost": 0.0}}

    monkeypatch.setattr(gen, "post_json", fake_post)
    cases, info = gen.generate_llm(_gm3_like_summary(), n=2, api_key="test")
    assert [c["id"] for c in cases] == ["a"]  # round 1, not the empty last round
    assert any("Play On" in e for e in info["dropped"])


def test_checks_are_taken_from_the_clean_build(tmp_path):
    """Cases with guessed checks (an LLM's numbers) are rewritten from what the clean build does, and the
    rewritten cases then catch a bug that the guessed ones missed or blamed wrongly."""
    from pixelmind.testgen import expectations_from

    guessed = [
        {"id": "buy", "title": "Buying a gem", "source": "Shop.buyGem -> Buy",
         "steps": [{"action": "tap_label", "arg": "Shop"}, {"action": "tap_label", "arg": "BUY GEM"}],
         "expect": [{"state": "Wallet.m_Coins", "op": "equals", "value": 80},  # wrong number: coins go down by 30
                    {"state": "Wallet.Gems", "op": "unchanged"},             # wrong direction
                    {"state": "Store.Receipts", "op": "increases"},          # the game has no such value
                    {"text": "Thanks for buying", "op": "visible"}]},        # no such text
        {"id": "swap", "title": "A swap", "steps": [{"action": "tap_label", "arg": "Play"},
                                                    {"action": "swipe_board", "arg": "auto"}],
         "expect": [{"state": "Level.MovesLeft", "op": "equals", "value": 19}, {"text": "Moves:", "op": "visible"}]},
        {"id": "nowhere", "title": "Not on the clean build either",
         "steps": [{"action": "tap_label", "arg": "Leaderboard"}], "expect": []},
    ]
    bridge = FakeBridge()
    device = UnityBridgeDevice(port=bridge.port)
    try:
        device.start_app()
        runs = [run_cases(device, guessed, out_root=str(tmp_path), settle_s=0)[1] for _ in range(2)]
    finally:
        device.close()
        bridge.close()
    assert all(r.status == "fail" for r in runs[0][:2])  # as guessed, both fail on the clean build
    kept, notes = expectations_from(guessed, runs)
    by_id = {c["id"]: c for c in kept}
    assert set(by_id) == {"buy", "swap"} and any("nowhere: dropped" in n for n in notes)
    # coins end at 70 and 40 in the two runs (they are saved), so not an exact value: the direction is kept
    assert by_id["buy"]["expect"] == [{"state": "Wallet.m_Coins", "op": "decreases"},
                                      {"state": "Wallet.Gems", "op": "increases"}]
    assert by_id["swap"]["expect"] == [{"state": "Level.MovesLeft", "op": "equals", "value": 14},
                                       {"text": "Moves:", "op": "visible"}]
    assert by_id["buy"]["reference"] == "clean build" and by_id["buy"]["source"] == "Shop.buyGem -> Buy"
    assert any("Store.Receipts is not reported" in n for n in notes)
    assert any("Thanks for buying" in n for n in notes)
    assert validate_cases(kept)[1] == []

    bridge = FakeBridge(bugs=["free_purchase"])
    device = UnityBridgeDevice(port=bridge.port)
    try:
        device.start_app()
        results = run_cases(device, kept, out_root=str(tmp_path), settle_s=0)[1]
    finally:
        device.close()
        bridge.close()
    got = {r.id: r.status for r in results}
    assert got == {"buy": "fail", "swap": "pass"}
    assert "Wallet.m_Coins: expected decreases" in results[0].reason


def test_a_reply_cut_off_by_the_token_limit_keeps_its_full_cases():
    whole = '{"id": "a", "title": "t", "steps": [], "expect": []}'
    cut = f'```json\n[{whole},\n {whole.replace(chr(34) + "a", chr(34) + "b")},\n {{"id": "c", "title": "t", "ste'
    assert [c["id"] for c in gen.parse_reply(cut)] == ["a", "b"]
    with pytest.raises(ValueError):
        gen.parse_reply('[{"id": "c", "ti')  # nothing complete: still an error, so the model is asked again
