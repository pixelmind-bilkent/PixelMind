"""The web console starts a test, streams it, and lists it afterwards."""

import time

from fastapi.testclient import TestClient

from pixelmind import server


def _unity_profile(folder, port, steps=40):
    (folder / "bridge.yaml").write_text(
        f"name: bridge\ngame: unity_match3\nmodes: [exploratory]\n"
        f"device: {{type: unity, bridge_port: {port}, settle_seconds: 0}}\n"
        f"decision: {{strategy: heuristic}}\nbudget: {{max_steps: {steps}}}\n")


def test_live_view_shows_what_the_bridge_reports():
    """Bridge mode: the page gets the game's own buttons, board and counters, and the swap the agent chose."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parent))
    from fake_bridge import FakeBridge

    from pixelmind.device.unity import UnityBridgeDevice
    from pixelmind.perception.bridge import BridgePerception
    from pixelmind.types import Action, Decision

    bridge = FakeBridge()
    try:
        dev = UnityBridgeDevice(port=bridge.port)
        home = BridgePerception(dev).describe(dev.screenshot(), 0, None)
        summary = server.bridge_summary(home)
        assert [e["label"] for e in summary["elements"]] == ["Play", "Shop", "Settings"]
        assert summary["elements"][0] == {"label": "Play", "path": "Home/Play", "kind": "button",
                                          "interactable": True, "covered_by": None}
        assert summary["board"] is None and summary["screens"] == ["home"]

        dev.tap(*home.elements[0].center)  # Play: the level opens
        bridge.game.coins = 70  # as if something was bought: the counter moves between the two steps
        frame = dev.screenshot()
        level = BridgePerception(dev).describe(frame, 1, None)
        (x1, y1), (x2, y2) = bridge.game.cell_pos(2, 3), bridge.game.cell_pos(2, 4)
        swap = Decision(Action("swipe", x=x1, y=y1, x2=x2, y2=y2, label="swap"), 1.0, "heuristic")
        live = server.Live()
        for step, state in ((0, home), (1, level)):
            live.update({"step": step, "max_steps": 10, "mode": "exploratory", "frame": frame, "state": state,
                         "decision": swap if step else None, "new_findings": [], "note": "", "run_dir": None,
                         "screens": 1, "bugs": 0, "cost": 0.0, "escalation_rate": 0.0})
        ev = live.snapshot()["event"]
        board = ev["bridge"]["board"]
        assert (board["rows"], board["cols"], board["moves_left"]) == (6, 6, 15)
        assert board["cells"] == bridge.game.board and board["swap"] == [[2, 3], [2, 4]]
        counters = {c["name"]: c for c in ev["counters"]}
        assert ev["counters"][0] == {"name": "coins", "value": 70, "moved": True}  # changed this step: listed first
        assert not counters["gems"]["moved"] and not counters["moves_left"]["moved"]
        assert ev["layers"] == {"heuristic": 1}
        assert live.snapshot()["log"][1]["why"] == swap.reason
        # The map: both screens by the name of the panel on top. Step 0 had no decision (a restart), and a restart
        # is not a way from one screen to the other.
        seen = live.snapshot()["map"]
        assert [(s["name"], s["visits"], s["step"]) for s in seen["screens"]] == [("Home", 1, 0), ("Level", 1, 1)]
        assert seen["edges"] == [] and seen["at"] == level.signature
        live.update({"step": 2, "max_steps": 10, "mode": "exploratory", "frame": frame, "state": home,
                     "decision": swap, "new_findings": [], "note": "", "run_dir": None,
                     "screens": 2, "bugs": 0, "cost": 0.0, "escalation_rate": 0.0})
        assert live.snapshot()["map"]["edges"] == [[level.signature, home.signature, 1]]
    finally:
        bridge.close()


def test_a_screen_is_named_after_the_panel_that_is_new_on_it():
    """Object names as Gem-Match3 has them: every canvas has a child "Elements", the level dialog opens inside
    the main menu's canvas."""
    from types import SimpleNamespace as N

    from pixelmind.screen_names import screen_name

    def screen(open_now, *paths, texts=(), board=None):
        return N(texts=list(texts), bridge={"ui": {"screens": open_now, "elements": [{"path": p} for p in paths]},
                                            "board": {"board": board}})

    menu = "Canvas Group/Main Menu Canvas/Elements/Upper Bar/Settings Button"
    known: set[str] = set()
    names = [screen_name(s, known) for s in (
        screen(["Main Menu Canvas/Elements"], menu),
        screen(["SettingsCanvas/Settings Background"], "Canvas Group/SettingsCanvas/Settings Background/Music"),
        screen(["Main Menu Canvas/Elements"], menu, "Canvas Group/Main Menu Canvas/Elements/Level Panel/Banner/Exit"),
        screen(["In Game UI/Elements"], "In Game Canvas Group/In Game UI/Elements/Goals/Goal(Clone)/Text"),
        screen(["In Game UI/Elements"], "In Game Canvas Group/In Game UI/Elements/Goals/Text", board={"rows": 9}),
        screen(["In Game UI/Elements"], texts=["40", "Well Done!"]),
        N(texts=["12"]))]  # no Bridge, no words: the map numbers it
    assert names == ["Main Menu", "Settings", "Level Panel", "In Game", "Board", "Well Done!", ""]


def test_console_runs_a_bridge_game_and_says_when_it_cannot(monkeypatch, tmp_path):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parent))
    from fake_bridge import FakeBridge

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(server, "PROFILES", tmp_path)
    monkeypatch.setattr(server, "live", server.Live())
    c = TestClient(server.app)

    (tmp_path / "nobuild.yaml").write_text("name: nobuild\ndevice: {type: unity, app: /nowhere/Game.app}\n")
    r = c.post("/api/runs", json={"profile": "nobuild.yaml", "strategy": "heuristic"})
    assert r.status_code == 400 and "Game build not found" in r.json()["detail"]
    listed = {p["file"]: p for p in c.get("/api/options").json()["profiles"]}
    assert "Game build not found" in listed["nobuild.yaml"]["problem"]

    bridge = FakeBridge()
    try:
        _unity_profile(tmp_path, bridge.port)
        r = c.post("/api/runs", json={"profile": "bridge.yaml", "strategy": "hierarchical"})
        assert r.status_code == 200
        assert r.json()["strategy"] == "heuristic"  # no key: models are switched off, not failed
        assert c.post("/api/runs", json={"profile": "bridge.yaml"}).status_code == 409  # one run at a time
        deadline = time.time() + 60
        while c.get("/api/live").json()["running"] and time.time() < deadline:
            time.sleep(0.1)
        live = c.get("/api/live").json()
        assert live["error"] is None and not live["running"]
        assert live["event"]["bridge"]["elements"], live["event"]
        assert sum(live["event"]["layers"].values()) >= 30
        assert live["frame_id"] > 0
        assert c.get("/api/live/frame.jpg").headers["content-type"] == "image/jpeg"
        assert any(run["id"] == live["run"] for run in c.get("/api/runs").json())
        # The finished test opens again from its folder and shows what the live page showed.
        past = c.get(f"/api/runs/{live['run']}").json()
        assert past["map"] == live["map"] and past["findings"] == live["findings"] and past["log"][-60:] == live["log"]
        assert past["event"]["layers"] == live["event"]["layers"] and past["event"]["step"] == live["event"]["step"]
        assert not past["running"] and c.get("/api/runs/nothing-here").status_code == 404
    finally:
        bridge.close()


def test_a_unity_game_is_shown_live_between_two_steps(monkeypatch):
    """The console asks the Bridge for frames on its own connection, so the picture moves while the agent thinks."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parent))
    from fake_bridge import FakeBridge

    bridge = FakeBridge()
    try:
        monkeypatch.setattr(server.live, "running", True)
        monkeypatch.setattr(server.live, "stream_port", bridge.port)
        assert server.live.snapshot()["stream"] is True
        assert "threshold" in server.live.snapshot()  # the page draws the bar where the test has it
        frames = server._bridge_frames(bridge.port)
        first, second = next(frames), next(frames)
        assert first[:2] == second[:2] == b"\xff\xd8"  # two JPEG pictures
        frames.close()
        monkeypatch.setattr(server.live, "running", False)
        assert list(server._bridge_frames(bridge.port)) == []  # no test, no picture
        assert TestClient(server.app).get("/api/live/stream").status_code == 404
    finally:
        bridge.close()
