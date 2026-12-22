"""Test per banners.publish_banner — banner-immagine pinnato in cima a un
canale, idempotente. Testabile senza client (mock di TextChannel).
"""
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, str(Path(__file__).parent))

import pytest
import banners


def _msg(attachments=()):
    m = MagicMock()
    m.attachments = attachments
    m.pin = AsyncMock()
    m.filename = None
    return m


def _att(fname, size=None):
    a = MagicMock()
    a.filename = fname
    if size is not None:
        a.size = size
    else:
        del a.size  # attachment senza size (mock legacy / payload assente)
    return a


@pytest.mark.asyncio
async def test_publish_banner_sostituisce_banner_obsoleto(tmp_path, monkeypatch):
    """Se il file PNG è stato rigenerato (size diversa da quella pinnata)
    -> il vecchio post viene CANCELLATO e ripubblicato (altrimenti il
    banner vecchio resterebbe per sempre: l'idempotenza era per nome file)."""
    png = tmp_path / "banner_regole.png"
    png.write_bytes(b"x" * 99999)  # nuovo banner, dimensione diversa
    monkeypatch.setattr(banners, "OUT_DIR", tmp_path)

    # pin esistente: banner vecchio (size 14419 = il file vecchio)
    old_msg = _msg([_att("banner_regole.png", size=14419)])
    old_msg.delete = AsyncMock()
    ch = MagicMock()
    ch.pins = AsyncMock(return_value=[old_msg])
    sent = []
    new_msg = _msg([_att("banner_regole.png", size=99999)])
    async def fake_send(**kw):
        sent.append(kw)
        return new_msg
    ch.send = fake_send

    ok = await banners.publish_banner(ch, "banner_regole.png")
    assert ok is True
    old_msg.delete.assert_awaited_once()
    assert len(sent) == 1  # banner nuovo ripubblicato
    new_msg.pin.assert_awaited_once()


@pytest.mark.asyncio
async def test_publish_banner_nessuna_sostituzione_se_file_identico(tmp_path, monkeypatch):
    """Size del file == size dell'attachment pinnato -> banner attuale,
    niente post/cancellazioni (idempotenza vera)."""
    png = tmp_path / "banner_regole.png"
    data = b"x" * 5000
    png.write_bytes(data)
    monkeypatch.setattr(banners, "OUT_DIR", tmp_path)

    pinned_msg = _msg([_att("banner_regole.png", size=len(data))])
    ch = MagicMock()
    ch.pins = AsyncMock(return_value=[pinned_msg])
    ch.send = AsyncMock()

    ok = await banners.publish_banner(ch, "banner_regole.png")
    assert ok is True
    ch.send.assert_not_awaited()
    pinned_msg.delete.assert_not_called()


@pytest.mark.asyncio
async def test_publish_banner_crea_e_pinna_se_manca(tmp_path, monkeypatch):
    """Se il banner NON è pinnato → lo pubblica (send) e lo pinnà (pin)."""
    png = tmp_path / "banner_regole.png"
    png.write_bytes(b"x")
    monkeypatch.setattr(banners, "OUT_DIR", tmp_path)

    ch = MagicMock()
    ch.pins = AsyncMock(return_value=iter([]))
    sent = []
    returned_msg = _msg([_att("banner_regole.png")])
    async def fake_send(**kw):
        sent.append(kw)
        return returned_msg
    ch.send = fake_send

    ok = await banners.publish_banner(ch, "banner_regole.png")
    assert ok is True
    assert len(sent) == 1
    assert sent[0]["file"].filename == "banner_regole.png"
    assert sent[0]["file"].fp.read() == b"x"
    sent[0]["file"].close()
    returned_msg.pin.assert_awaited_once()


@pytest.mark.asyncio
async def test_publish_banner_idempotente_se_gia_pinnato(tmp_path, monkeypatch):
    """Se il banner è già pinnato nel canale → non ridoppia."""
    png = tmp_path / "banner_regole.png"
    png.write_bytes(b"x")
    monkeypatch.setattr(banners, "OUT_DIR", tmp_path)

    ch = MagicMock()
    ch.pins = AsyncMock(return_value=iter([_msg([_att("banner_regole.png")])]))
    ch.send = AsyncMock()

    ok = await banners.publish_banner(ch, "banner_regole.png")
    assert ok is True
    ch.send.assert_not_awaited()  # niente doppio post


@pytest.mark.asyncio
async def test_publish_banner_false_se_file_manca(tmp_path, monkeypatch):
    """Se il PNG non è stato generato → ritorna False e non postò."""
    monkeypatch.setattr(banners, "OUT_DIR", tmp_path)  # dir vuota
    ch = MagicMock()
    ch.pins = AsyncMock(return_value=iter([]))
    ch.send = AsyncMock()
    ok = await banners.publish_banner(ch, "banner_mancante.png")
    assert ok is False
    ch.send.assert_not_awaited()
