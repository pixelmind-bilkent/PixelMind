"""The web console starts a test, streams it, and lists it afterwards."""

import time

from fastapi.testclient import TestClient

from pixelmind import server


def test_console_runs_a_test_end_to_end(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    c = TestClient(server.app)
    profiles = {p["file"] for p in c.get("/api/options").json()["profiles"]}
    assert "fakegame.yaml" in profiles

    r = c.post("/api/runs", json={"profile": "fakegame.yaml", "strategy": "hierarchical"})
    assert r.json()["strategy"] == "heuristic"  # no key: models are switched off, not failed
    assert c.post("/api/runs", json={"profile": "fakegame.yaml"}).status_code == 409

    deadline = time.time() + 120
    while c.get("/api/live").json()["running"] and time.time() < deadline:
        time.sleep(0.2)
    live = c.get("/api/live").json()
    assert live["error"] is None and live["frame_id"] > 0
    assert c.get("/api/live/frame.jpg").headers["content-type"] == "image/jpeg"
    assert any(run["id"] == live["run"] for run in c.get("/api/runs").json())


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
    finally:
        bridge.close()


def test_console_runs_a_bridge_game_and_says_when_it_cannot(monkeypatch, tmp_path):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parent))
    from fake_bridge import FakeBridge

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
        assert c.post("/api/runs", json={"profile": "bridge.yaml"}).status_code == 200
        deadline = time.time() + 60
        while c.get("/api/live").json()["running"] and time.time() < deadline:
            time.sleep(0.1)
        live = c.get("/api/live").json()
        assert live["error"] is None and not live["running"]
        assert live["event"]["bridge"]["elements"], live["event"]
        assert sum(live["event"]["layers"].values()) >= 30
    finally:
        bridge.close()
