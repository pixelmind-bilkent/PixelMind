"""Tests run without the OpenRouter key, also on a laptop that has one in `.env`.

With the key, a test that runs a profile with the hierarchical strategy can call the paid models. On 20 Dec
2026 the usage of the team key rose by about $0.009 during one `pytest -q` on a laptop with the key in `.env`.
With this fixture the usage did not change.
"""

import pytest


@pytest.fixture(autouse=True)
def no_model_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    # The command line reads `.env` in the working directory, which would put the key back.
    monkeypatch.setattr("pixelmind.cli._load_dotenv", lambda: None)


@pytest.fixture(autouse=True)
def runs_in_tmp(monkeypatch, tmp_path):
    """Runs a test makes go to its tmp folder, not to `runs/`: the console's Past tests listed every
    `pytest -q` as a test named "bridge" (21 of them on 20 Dec 2026), burying the real ones."""
    from pixelmind import report, server

    runs = tmp_path / "runs"
    runs.mkdir()
    init = report.RunRecorder.__init__

    def to_tmp(self, out_root, *args, **kwargs):
        init(self, str(runs) if str(out_root) == "runs" else out_root, *args, **kwargs)

    monkeypatch.setattr(report.RunRecorder, "__init__", to_tmp)
    monkeypatch.setattr(server, "RUNS", runs)  # the console lists and serves runs from there too
