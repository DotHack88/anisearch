"""Config HOST_MODE + exit senza token (hosting Render)."""
import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("val,expected", [
    ("1", True),
    ("true", True),
    ("YES", True),
    ("0", False),
    ("", False),
    ("false", False),
])
def test_host_mode_parse(monkeypatch, val, expected):
    if val:
        monkeypatch.setenv("HOST_MODE", val)
    else:
        monkeypatch.delenv("HOST_MODE", raising=False)
    import config
    importlib.reload(config)
    assert config.HOST_MODE is expected


def test_host_mode_absent(monkeypatch):
    monkeypatch.delenv("HOST_MODE", raising=False)
    import config
    importlib.reload(config)
    assert config.HOST_MODE is False


def test_exit_without_token():
    # La shell env (BOT_TOKEN="") batte il .env locale (dotenv override=False)
    env = {**os.environ, "BOT_TOKEN": "", "GUILD_ID": "0", "HOST_MODE": "0"}
    p = subprocess.run(
        [sys.executable, "scripts/discord_bot/main.py"],
        env=env, capture_output=True, text=True, timeout=60, cwd=REPO_ROOT,
    )
    assert p.returncode != 0
    assert "BOT_TOKEN" in (p.stderr or "") + (p.stdout or "")
