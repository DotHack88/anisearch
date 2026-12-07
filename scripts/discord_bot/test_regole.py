"""Test unitari di regole.py (state accettazione, embed, pubblicazione pinnata)."""
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import regole


def test_rules_embed_contiene_titolo_e_pulsante() -> None:
    e = regole.rules_embed()
    assert e["title"] == regole.RULES_TITLE
    assert "✅" in e["description"]


def test_accept_embed_prima_volta_vs_gia() -> None:
    first = regole.accept_embed("ema", True)
    again = regole.accept_embed("ema", False)
    assert "presentati" in first["description"].lower()
    assert "già" in again["description"].lower()


@pytest.mark.asyncio
async def test_mark_accepted_prima_true_poi_false(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(regole, "_STATE_FILE", tmp_path / "regole_state.json")
    assert regole.rules_accepted("g1", "u1") is False
    assert regole.mark_accepted("g1", "u1") is True
    assert regole.rules_accepted("g1", "u1") is True
    assert regole.mark_accepted("g1", "u1") is False  # già accettata
    assert regole.accepted_users("g1") == ["u1"]
    assert regole.rules_accepted("g2", "u1") is False  # altra guild


@pytest.mark.asyncio
async def test_publish_rules_pinnata_once(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(regole, "_STATE_FILE", tmp_path / "regole_state.json")

    msg = MagicMock()
    msg.pin = AsyncMock()
    msg.attachments = []

    ch = MagicMock()
    ch.name = "📜 Regole"
    ch.type = MagicMock()
    ch.pins = AsyncMock(return_value=[msg])
    ch.send = AsyncMock(return_value=msg)

    # prima volta: il pinnato NON ha l'embed regole → si pubblica + pin
    msg.embeds = []
    out = await regole.publish_rules(MagicMock(text_channels=[ch]))
    assert out is msg
    ch.send.assert_awaited_once()
    msg.pin.assert_awaited_once()

    # seconda volta: il pinnato HA l'embed regole → niente doppio post
    msg.embeds = [MagicMock(title=regole.RULES_TITLE)]
    out2 = await regole.publish_rules(MagicMock(text_channels=[ch]))
    assert out2 is msg
    assert ch.send.await_count == 1  # invariato


@pytest.mark.asyncio
async def test_publish_rules_canale_mancante_ritorna_none() -> None:
    ch = MagicMock()
    ch.name = "💬 Anime-Talk"
    guild = MagicMock(text_channels=[ch])
    guild.fetch_channels = AsyncMock(return_value=[])
    assert await regole.publish_rules(guild) is None


def test_regole_view_pulsante_persistente() -> None:
    """Il custom_id è fisso (nessun uuid al boot) → sopravvive ai restart."""
    view = regole.RegoleView()
    assert view.timeout is None
    btn = view.children[0]
    assert btn.custom_id == regole.ACCEPT_BUTTON_ID
