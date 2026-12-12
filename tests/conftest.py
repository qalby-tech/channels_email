import importlib
import os
import sys

import pytest
from fastapi.testclient import TestClient

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GOOD = {
    "SMTP__HOST": "smtp.example.com",
    "SMTP__PORT": "587",
    "SMTP__SENDER": "admin@live-llm.com",
}


@pytest.fixture
def load(monkeypatch, tmp_path):
    """Import the app afresh under the given environment; returns (client, modules)."""

    def _load(env: dict[str, str]):
        for key in list(os.environ):
            if key.startswith("SMTP__") or key in ("SMTP", "SEND_TOKEN"):
                monkeypatch.delenv(key, raising=False)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        # No stray .env from the working directory.
        monkeypatch.chdir(tmp_path)
        if ROOT not in sys.path:
            sys.path.insert(0, ROOT)
        mods = {}
        for name in ("settings", "mailer", "main"):
            if name in sys.modules:
                mods[name] = importlib.reload(sys.modules[name])
            else:
                mods[name] = importlib.import_module(name)
        return TestClient(mods["main"].app), mods

    return _load
