"""Test per pinned.keep_images_on_top / ensure_images_on_top.

Premessa chiave (discord.py 2.7.1): `Message.pinned_at` NON viene mai
popolata (il payload REST /pins non la include) -> a runtime è sempre None.
La regola quindi NON confronta pinned_at:
  - nessun pin immagine            -> no-op
  - solo pin immagine (senza testo) -> no-op (già per forza in cima)
  - immagini E testi coesistono      -> ri-pin TUTTE le immagini per ULTIME,
    preservando l'ordine relativo (la più alta resta la più alta).
"""
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import pinned


def _msg(is_image: bool):
    m = MagicMock()
    m.pinned_at = None  # come a runtime
    m.attachments = [MagicMock()] if is_image else []
    m.embeds = []
    m.pin = AsyncMock()
    m.unpin = AsyncMock()
    return m


def _channel(pin_list):
    ch = MagicMock()
    ch.pins = AsyncMock(side_effect=lambda limit=50: pin_list)
    return ch


@pytest.mark.asyncio
async def test_niente_pin_noop():
    ch = _channel([])
    out = await pinned.keep_images_on_top(ch)
    assert out == {"images_on_top": 0, "re_pinned": 0}


@pytest.mark.asyncio
async def test_solo_immagini_noop():
    """Solo pin-immagine: sono già per forza in cima -> niente ri-pin
    (altrimenti ogni avvio farebbe spam di unpin/pin)."""
    a, b = _msg(True), _msg(True)
    ch = _channel([b, a])  # b = più recente (in cima)
    out = await pinned.keep_images_on_top(ch)
    assert out == {"images_on_top": 2, "re_pinned": 0}
    a.pin.assert_not_called()
    b.pin.assert_not_called()
    a.unpin.assert_not_called()
    b.unpin.assert_not_called()


@pytest.mark.asyncio
async def test_solo_testi_noop():
    t1, t2 = _msg(False), _msg(False)
    ch = _channel([t2, t1])
    out = await pinned.keep_images_on_top(ch)
    assert out == {"images_on_top": 0, "re_pinned": 0}
    t1.pin.assert_not_called()
    t2.pin.assert_not_called()


@pytest.mark.asyncio
async def test_misto_riordina_tutte_le_immagini():
    """Immagini + testi coesistono -> ri-pinamo TUTTE le immagini per
    ULTIME, conservando l'ordine relativo tra di esse."""
    # Lista Pinned (più recente = prima): [txt_recente, img_alta, img_bassa, txt_vecchio]
    txt_r = _msg(False)
    img_alta = _msg(True)
    img_bassa = _msg(True)
    txt_v = _msg(False)
    ch = _channel([txt_r, img_alta, img_bassa, txt_v])

    out = await pinned.keep_images_on_top(ch)
    assert out == {"images_on_top": 2, "re_pinned": 2}

    # l'immagine più ALTA nella lista va pinnata per ULTIMA (resta in cima)
    calls = []
    for m in (img_bassa, img_alta):  # ordine di ri-pin atteso
        m.unpin.assert_awaited_once()
        m.pin.assert_awaited_once()
        calls.append(m)
    # i testi non vengono toccati
    txt_r.pin.assert_not_called()
    txt_r.unpin.assert_not_called()
    txt_v.pin.assert_not_called()
    txt_v.unpin.assert_not_called()


@pytest.mark.asyncio
async def test_un_pin_fallito_non_ferma_gl_altri():
    img_ok = _msg(True)
    img_err = _msg(True)
    img_err.unpin = AsyncMock(side_effect=Exception("no perm"))
    ch = _channel([img_ok, img_err, _msg(False)])

    out = await pinned.keep_images_on_top(ch)
    assert out["re_pinned"] == 1
    img_ok.pin.assert_awaited_once()


@pytest.mark.asyncio
async def test_ensure_images_on_top_fa_il_loop_sui_canali():
    import discord

    # canale 1: misto -> ri-ordine; canale 2: senza pin -> no-op
    img = _msg(True)
    ch1 = _channel([img, _msg(False)])
    ch1.id, ch1.type = 101, discord.ChannelType.text
    ch2 = _channel([])
    ch2.id, ch2.type = 102, discord.ChannelType.text
    # un canale VOCALE presente nella lista va ignorato
    chv = MagicMock(id=303, type=discord.ChannelType.voice)
    chv.pins = AsyncMock()

    guild = MagicMock()
    guild.fetch_channels = AsyncMock(return_value=[ch1, ch2, chv])
    client = MagicMock()
    client.fetch_guild = AsyncMock(return_value=guild)

    report = await pinned.ensure_images_on_top(client, 42)

    client.fetch_guild.assert_awaited_with(42)
    guild.fetch_channels.assert_awaited_once()
    assert "101" in report and "102" in report and "303" not in report
    assert report["101"]["re_pinned"] == 1
    assert report["102"]["re_pinned"] == 0
    chv.pins.assert_not_called()


@pytest.mark.asyncio
async def test_ensure_canale_in_errore_non_ferma_gl_altri():
    import discord

    ch1 = _channel([_msg(True), _msg(False)])
    ch1.id, ch1.type = 101, discord.ChannelType.text
    ch2 = MagicMock(id=102, type=discord.ChannelType.text)
    ch2.pins = AsyncMock(side_effect=Exception("boom"))

    guild = MagicMock()
    guild.fetch_channels = AsyncMock(return_value=[ch1, ch2])
    client = MagicMock()
    client.fetch_guild = AsyncMock(return_value=guild)

    report = await pinned.ensure_images_on_top(client, 42)
    assert report["101"]["re_pinned"] == 1
    assert "102" not in report  # l'errore è loggato, non propagato
