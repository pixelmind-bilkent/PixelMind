"""End-to-end: real OCR + agent loop + oracles + report on the fake game. ~10 s."""

import json
from pathlib import Path

import pytest

from pixelmind.agent import Agent
from pixelmind.config import Invariant, Profile
from pixelmind.perception import Perception


@pytest.fixture(scope="module")
def perception():
    return Perception()


def run(tmp_path, perception, bugs, steps=40):
    p = Profile(name="e2e", modes=["exploratory"], output_dir=str(tmp_path),
                invariants=[Invariant(name="buy", after_action="BUY",
                                      expr="after.coins < before.coins or before.coins < 30")])
    p.device.type, p.device.bugs, p.device.settle_seconds = "fake", bugs, 0
    p.decision.strategy = "heuristic"
    p.budget.max_steps = steps
    return Agent(p, perception=perception).run()


def test_clean_game_has_no_findings(tmp_path, perception):
    res = run(tmp_path, perception, [])
    assert res.findings == []
    assert res.summary["screens"] >= 6
    out = Path(res.dir)
    assert {"actions.jsonl", "summary.json", "report.md", "junit.xml", "findings.json"} <= {
        f.name for f in out.iterdir()}


def test_crash_is_reported_with_repro_steps(tmp_path, perception):
    res = run(tmp_path, perception, ["crash_level2"])
    crashes = [f for f in res.findings if f.oracle == "crash"]
    assert crashes, res.findings
    assert any("LEVEL 2" in s for s in crashes[0].repro_steps)
    assert (Path(res.dir) / crashes[0].video).exists()
    saved = json.loads((Path(res.dir) / "findings.json").read_text())
    assert saved[0]["oracle"] == "crash"


def test_report_is_written_when_the_device_drops(tmp_path, perception):
    """A phone unplugged mid-run (WDA ReadError) must still leave summary.json behind."""
    from pixelmind.device.fake import FakeGameDevice

    p = Profile(name="drop", modes=["exploratory"], output_dir=str(tmp_path))
    p.device.type, p.device.settle_seconds = "fake", 0
    p.decision.strategy = "heuristic"
    p.budget.max_steps = 30
    dev = FakeGameDevice([])
    real, calls = dev.screenshot, {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] > 5:
            raise ConnectionResetError(54, "Connection reset by peer")
        return real()

    dev.screenshot = flaky
    agent = Agent(p, device=dev, perception=perception)
    res = agent.run()
    assert agent.error and "connection lost" in res.summary["stop_reason"]
    assert json.loads((Path(res.dir) / "summary.json").read_text())["steps"] >= 4
