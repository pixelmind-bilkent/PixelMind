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
