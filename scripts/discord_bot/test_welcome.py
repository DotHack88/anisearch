"""Test unitari di welcome.py (ordine immagine-sopra/testo-sotto, idempotenza)."""
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import welcome


def _msg(filename=None, title=None):
    m = MagicMock()
    m.pin = AsyncMock()
    m.delete = AsyncMock()
    m.attachments = [MagicMock(filename=filename)] if filename else []
    m.embeds = [MagicMock(title=title)] if title else []
    return m


def _channel():
    """Canale-mock: pins() ritorna 'pinned' (mutabile dal test); send()
    aggiunge messaggi vivi con allegati/embed reali."""
    ch = MagicMock()
    ch.name = "📬 Benvenuto"
    pinned = []

    def _fake_send(**kw):
        m = MagicMock()
        m.pin = AsyncMock()
        m.delete = AsyncMock()
        m.timestamp = None
        m.attachments = [MagicMock(filename=kw["file"].filename)] if "file" in kw else []
        m.embeds = [kw["embed"]] if "embed" in kw else []
        pinned.append(m)
        return m

    ch.send = AsyncMock(side_effect=_fake_send)
    ch.pins = AsyncMock(side_effect=lambda limit=50: pinned)
    return ch, pinned


@pytest.mark.asyncio
async def test_ordine_immagine_in_testo_sotto(tmp_path) -> None:
    img = tmp_path / "w.png"
    img.write_bytes(b"x")
    ch, pinned = _channel()
    out = await welcome.publish_welcome(MagicMock(text_channels=[ch]), img)
    assert out == {"image_pinned": True, "message_pinned": True}
    assert len(pinned) == 2
    # il PRIMO post è l'immagine (allegato welcome.png), il SECONDO l'embed
    assert pinned[0].attachments and pinned[0].attachments[0].filename == welcome.IMAGE_FILENAME
    assert pinned[1].embeds and pinned[1].embeds[0].title == welcome.WELCOME_TITLE
    assert pinned[0].pin.await_count == 1
    assert pinned[1].pin.await_count == 1
    # ri-publish con ordine corretto: zero post, zero pin in più
    await welcome.publish_welcome(MagicMock(text_channels=[ch]), img)
    assert len(pinned) == 2


@pytest.mark.asyncio
async def test_ordine_sbagliato_riordina(tmp_path) -> None:
    """Testo PIÙ RECENTE di immagine (sopra) → si rimuove e si riordina
    immagine-sopra/testo-sotto (il caso dello screenshot)."""
    img = tmp_path / "w.png"
    img.write_bytes(b"x")
    ch, pinned = _channel()
    old_img = _msg(filename=welcome.IMAGE_FILENAME)
    old_txt = _msg(title=welcome.WELCOME_TITLE)
    old_img.timestamp = datetime(2026, 12, 7, 1, 12)  # immagine vecchia
    old_txt.timestamp = datetime(2026, 12, 7, 0, 44)   # testo... più vecchio?
    # ordine sbagliato = immagine PIÙ RECENTE del testo (quindi sotto)
    old_img.timestamp = datetime(2026, 12, 7, 1, 12)
    old_txt.timestamp = datetime(2026, 12, 7, 0, 44)
    pinned.extend([old_txt, old_img])  # flusso: testo sopra, immagine sotto
    out = await welcome.publish_welcome(MagicMock(text_channels=[ch]), img)
    assert out == {"image_pinned": True, "message_pinned": True}
    old_img.delete.assert_awaited_once()
    old_txt.delete.assert_awaited_once()
    assert len(pinned) == 4  # 2 vecchi (da togliere) + 2 nuovi
    new_img, new_txt = pinned[2], pinned[3]
    assert new_img.attachments[0].filename == welcome.IMAGE_FILENAME
    assert new_txt.embeds[0].title == welcome.WELCOME_TITLE


@pytest.mark.asyncio
async def test_canale_mancante_nessun_crash() -> None:
    ch = MagicMock()
    ch.name = "💬 Anime-Talk"
    guild = MagicMock(text_channels=[ch])
    out = await welcome.publish_welcome(guild, Path("non_esiste_x.png"))
    assert out == {"image_pinned": False, "message_pinned": False}


@pytest.mark.asyncio
async def test_immagine_mancante_solo_testo() -> None:
    ch, pinned = _channel()
    out = await welcome.publish_welcome(MagicMock(text_channels=[ch]), Path("nope.png"))
    assert out["image_pinned"] is False
    assert out["message_pinned"] is True
    assert len(pinned) == 1
    assert pinned[0].embeds[0].title == welcome.WELCOME_TITLE
