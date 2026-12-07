"""Test per setup_rooms.py — creazione idempotente di stanze + ruolo 🔓 Membro.

RF1: /setup-rooms due volte → 6 stanze totali (la seconda crea 0).
"""
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, str(Path(__file__).parent))

import pytest
from setup_rooms import setup_rooms


def _role(rid, name):
    r = MagicMock()
    r.id = rid
    r.name = name
    return r


@pytest.mark.asyncio
async def test_setup_rooms_persone_partial_no_doppioni():
    """Guild 'parziale' (fetch_guild: text_channels vuoto) — setup_rooms usa
    fetch_channels() (REST) per riconoscere le stanze già presenti e NON
    crea doppioni. (Difetto reale: un driver one-shot ricreava le 6 stanze.)
    """
    guild = MagicMock()
    guild.text_channels = []  # cache vuota (guild parziale)
    role_obj = _role(9999, "🔓 Membro")
    guild.roles = [role_obj]
    guild.create_role = AsyncMock()
    guild.default_role = _role(1, "@everyone")
    guild.get_role = lambda rid: role_obj if rid == 9999 else None
    guild.me = MagicMock()  # bot member (cache piena)

    existing = []
    for name in ("📬 Benvenuto", "📜 Regole", "🔔 Notifiche",
                 "💬 Anime-Talk", "👀 Watchlist", "🔍 Supporto"):
        ch = MagicMock()
        ch.id = name + "-old"
        ch.name = name
        ch.type = MagicMock()
        ch.type == ch.type  # no-op
        existing.append(ch)

    # _existing_channels: text_channels vuoto → fetch_channels()
    # (i channel mock restituiti hanno c.type = discord.ChannelType.text?
    #  nel mock, c.type è un MagicMock; il filtro `c.type == ChannelType.text`
    #  è False → la lista tornerebbe vuota. Facciamo fetch_channels tornare
    #  gli esistenti e NON filtrare: simuliamo il caso in cui il fetch li
    #  ritorna già di tipo testuale. Impostiamo il tipo giustamente.)
    import discord
    for ch in existing:
        ch.type = discord.ChannelType.text
    guild.fetch_channels = AsyncMock(return_value=existing)

    created = []

    async def fake_create(name, **kw):
        created.append(name)
        raise AssertionError("non deve creare nulla")

    guild.create_text_channel = fake_create

    r = await setup_rooms(guild)
    assert r["created_channels"] == []
    assert r["welcome_channel_id"] == "📬 Benvenuto-old"
    assert created == []


@pytest.mark.asyncio
async def test_setup_rooms_idempotente():
    """RF1: due chiamate → 6 stanze create solo la prima (la seconda crea 0)."""
    guild = MagicMock()
    channels = {}
    created = []

    def mk_channel(name):
        ch = MagicMock()
        ch.id = name + "-id"
        ch.name = name
        channels[name] = ch
        return ch

    async def fake_create(name, **kw):
        created.append(name)
        return channels.setdefault(name, mk_channel(name))

    guild.create_text_channel = fake_create
    guild.text_channels = []
    role_obj = _role(9999, "🔓 Membro")
    guild.create_role = AsyncMock(return_value=role_obj)
    guild.roles = []
    guild.default_role = _role(1, "@everyone")
    guild.get_role = lambda rid: role_obj if rid == 9999 else None
    guild.me = MagicMock()

    # Prima chiamata: crea 6 stanze
    r1 = await setup_rooms(guild)
    assert len(r1["created_channels"]) == 6
    assert r1["welcome_channel_id"] == "📬 Benvenuto-id"
    assert r1["role_membro_id"] == "9999"
    # Il mock non si aggiorna da solo: "mischiamo" le stanze create, come
    # farebbe Discord a runtime (guild.text_channels si popola con le nuove).
    guild.text_channels = list(channels.values())

    # Seconda chiamata: 0 stanze (tutte già presenti), ruolo già presente
    guild.roles = [role_obj]
    r2 = await setup_rooms(guild)
    assert r2["created_channels"] == []
    assert len(created) == 6  # nessuna stanza creata due volte


@pytest.mark.asyncio
async def test_setup_rooms_stanze_in_fondo():
    """Le stanze create hanno `position` = fondo (contatore partendo dal
    numero di stanze già presenti) e crescente, così NON saltano in cima.
    """
    guild = MagicMock()
    role_obj = _role(9999, "🔓 Membro")
    guild.roles = [role_obj]
    guild.default_role = _role(1, "@everyone")
    guild.get_role = lambda rid: role_obj if rid == 9999 else None
    guild.me = MagicMock()
    guild.create_role = AsyncMock(return_value=role_obj)

    import discord
    existing = []
    for name in ("📜 Regole", "🔔 Notifiche"):
        ch = MagicMock()
        ch.id = name + "-old"
        ch.name = name
        ch.type = discord.ChannelType.text
        existing.append(ch)
    guild.text_channels = []
    guild.fetch_channels = AsyncMock(return_value=existing)

    positions = []

    async def fake_create(name, **kw):
        ch = MagicMock()
        ch.id = name + "-id"
        ch.name = name
        positions.append(kw.get("position"))
        return ch

    guild.create_text_channel = fake_create
    r = await setup_rooms(guild)
    n_created = len(r["created_channels"])
    assert n_created == 4  # 6 totali - 2 esistenti
    # tutte hanno una position, crescenti, che parte DA DOPO le 2 esistenti
    assert all(isinstance(p, int) for p in positions)
    assert positions == [2, 3, 4, 5]


@pytest.mark.asyncio
async def test_setup_rooms_permessi_stanze_sigillo():
    """Le 3 stanze a sigillo hanno Deny @everyone (read_messages=False) e
    Allow 🔓 Membro (read_messages=True)."""
    guild = MagicMock()
    channels = {}
    role_obj = _role(9999, "🔓 Membro")
    guild.roles = [role_obj]
    guild.default_role = _role(1, "@everyone")
    guild.get_role = lambda rid: role_obj if rid == 9999 else None
    guild.me = MagicMock()

    overwrites_seen = {}

    async def fake_create(name, **kw):
        ch = MagicMock()
        ch.id = name + "-id"
        ch.name = name
        channels[name] = ch
        overwrites_seen[name] = kw.get("overwrites")
        return ch

    guild.create_text_channel = fake_create
    guild.text_channels = []
    guild.create_role = AsyncMock()
    await setup_rooms(guild)

    # Stanza a sigillo: @everyone non vede, 🔓 Membro vede
    locked = overwrites_seen["💬 Anime-Talk"]
    everyone_ow = locked[guild.default_role]
    role_ow = locked[guild.get_role(9999)]
    assert everyone_ow.read_messages is False
    assert everyone_ow.view_channel is False
    assert role_ow.read_messages is True
    assert role_ow.view_channel is True

    # Stanza aperta: @everyone vede
    open_ow = overwrites_seen["📬 Benvenuto"][guild.default_role]
    assert open_ow.read_messages is True
    assert open_ow.send_messages is True
