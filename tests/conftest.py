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
