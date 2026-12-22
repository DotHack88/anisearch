"""Test unitari di welcome.py.

Contratto (2026-12-22): `publish_welcome` si occupa SOLO di garantire che
la coppia (immagine welcome.png + embed di benvenuto) esista e sia pinnata,
in ordine di flusso immagine-PRIMA/testo-DOPO. È idempotente: se la coppia
è già pinnata non rispedisce niente.

L'ordine "immagini in cima alla lista Pinned (sopra a testi e banner)" è
compito di `pinned.ensure_images_on_top` (vedi test_pinned.py), NON di qui.
"""
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import welcome


def _channel(seq=None):
    """Canale-mock: pins() ritorna 'pinned' (mutabile); send() aggiunge
    messaggi vivi; `seq` registra l'ordine delle pin sul testo/immagine."""
    ch = MagicMock()
    ch.name = "📬 Benvenuto"
    pinned = []

    def _fake_send(**kw):
        m = MagicMock()
        m.delete = AsyncMock()
        m.pinned_at = None
        m.timestamp = None
        m.attachments = [MagicMock(filename=kw["file"].filename)] if "file" in kw else []
        m.embeds = [kw["embed"]] if "embed" in kw else []
        tag = "img" if kw.get("embed") is None else "txt"

        def _pin(*a, **k):
            if seq is not None:
                seq.append(f"pin:{tag}")

        m.pin = AsyncMock(side_effect=_pin)
        pinned.append(m)
        return m

    ch.send = AsyncMock(side_effect=_fake_send)
    ch.pins = AsyncMock(side_effect=lambda limit=50: pinned)
    return ch, pinned


def _old_msg(kind):
    """Messaggio già pinnato (immagine o testo) ritrovato in pins()."""
    m = MagicMock()
    m.delete = AsyncMock()
    m.pinned_at = None
    if kind == "img":
        m.attachments = [MagicMock(filename=welcome.IMAGE_FILENAME)]
        m.embeds = []
    else:
        m.attachments = []
        m.embeds = [MagicMock(title=welcome.WELCOME_TITLE)]
    return m


@pytest.mark.asyncio
async def test_canale_vuoto_crea_coppia(tmp_path) -> None:
    img = tmp_path / "w.png"
    img.write_bytes(b"x")
    seq = []
    ch, pinned = _channel(seq)
    out = await welcome.publish_welcome(MagicMock(text_channels=[ch]), img)
    assert out == {"image_pinned": True, "message_pinned": True}
    assert len(pinned) == 2
    # flusso: immagine PRIMA, testo DOPO
    assert pinned[0].attachments[0].filename == welcome.IMAGE_FILENAME
    assert pinned[1].embeds[0].title == welcome.WELCOME_TITLE
    # entrambi pinnati (ordine di pin: testo prima, immagine dopo -> immagine
    # più recente = in cima, coerente con pinned.ensure_images_on_top)
    assert seq == ["pin:txt", "pin:img"]
    # ri-publish: coppia già pinnata -> zero post
    await welcome.publish_welcome(MagicMock(text_channels=[ch]), img)
    assert ch.send.await_count == 2
    assert seq == ["pin:txt", "pin:img"]


@pytest.mark.asyncio
async def test_idempotente_coppia_gia_pinnata(tmp_path) -> None:
    img = tmp_path / "w.png"
    img.write_bytes(b"x")
    ch, pinned = _channel()
    pinned.extend([_old_msg("img"), _old_msg("txt")])
    out = await welcome.publish_welcome(MagicMock(text_channels=[ch]), img)
    assert out == {"image_pinned": True, "message_pinned": True}
    ch.send.assert_not_awaited()  # niente post
    assert len(pinned) == 2


@pytest.mark.asyncio
async def test_coppia_incompleta_ripubblica(tmp_path) -> None:
    img = tmp_path / "w.png"
    img.write_bytes(b"x")
    ch, pinned = _channel()
    old_txt = _old_msg("txt")
    old_txt.delete = AsyncMock()
    pinned.append(old_txt)  # c'è solo il testo, manca l'immagine
    out = await welcome.publish_welcome(MagicMock(text_channels=[ch]), img)
    assert out == {"image_pinned": True, "message_pinned": True}
    old_txt.delete.assert_awaited_once()
    # vecchio txt + nuova img + nuovo txt
    assert len(pinned) == 3
    assert pinned[1].attachments[0].filename == welcome.IMAGE_FILENAME
    assert pinned[2].embeds[0].title == welcome.WELCOME_TITLE


@pytest.mark.asyncio
async def test_canale_mancante_nessun_crash() -> None:
    ch = MagicMock()
    ch.name = "💬 Anime-Talk"
    guild = MagicMock(text_channels=[ch])
    out = await welcome.publish_welcome(guild, Path("non_esiste_x.png"))
    assert out == {"image_pinned": False, "message_pinned": False}


@pytest.mark.asyncio
async def test_immagine_mancante_solo_testo(tmp_path) -> None:
    ch, pinned = _channel()
    out = await welcome.publish_welcome(MagicMock(text_channels=[ch]), Path("nope.png"))
    assert out["image_pinned"] is False
    assert out["message_pinned"] is True
    assert len(pinned) == 1
    assert pinned[0].embeds[0].title == welcome.WELCOME_TITLE
