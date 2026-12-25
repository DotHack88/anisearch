"""Test per il wiring stanza AFK — helper puri (niente client Discord).

`translate_afk_overwrites` e `ensure_afk_channel` vivono in afk.py, NON in
main.py: `import main` istanzia scraper/DB (HTTP al boot) e renderebbe i
test lenti/flaky offline (nessun test esistente importa main; solo
smoke_test.py, live).
"""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, str(Path(__file__).parent))

import discord
import afk


def test_translate_afk_overwrites_targets_everyone_role():
    guild = SimpleNamespace(default_role=MagicMock(id=1))  # la key va in un dict: deve essere hashable
    out = afk.translate_afk_overwrites(guild, afk.afk_overwrites())
    assert list(out.keys()) == [guild.default_role]
    assert out[guild.default_role].speak is False
    assert out[guild.default_role].connect is True


def test_translate_afk_overwrites_empty_raw():
    guild = SimpleNamespace(default_role=MagicMock(id=1))
    assert afk.translate_afk_overwrites(guild, {}) == {}


def _guild_stub(voice, all_channels):
    guild = MagicMock()
    guild.default_role = MagicMock()  # hashable: chiave del dict overwrites
    guild.fetch_channels = AsyncMock(return_value=all_channels)
    return guild


def _voice_chan(cid, name="AFK"):
    ch = MagicMock()
    ch.id = cid
    ch.name = name
    ch.type = discord.ChannelType.voice
    ch.edit = AsyncMock()
    return ch


def _text_chan(cid, name="x"):
    ch = MagicMock()
    ch.id = cid
    ch.name = name
    ch.type = discord.ChannelType.text
    return ch


async def test_ensure_afk_channel_found_applies_overwrites():
    """Stanza AFK già esistente → si usa, permission applicate (idempotente)."""
    found = _voice_chan(123)
    guild = _guild_stub(voice=[found], all_channels=[_text_chan(1), found])
    chan = await afk.ensure_afk_channel(guild)
    assert chan is found
    found.edit.assert_awaited_once()
    kw = found.edit.await_args.kwargs
    assert kw["overwrites"] == {guild.default_role: discord.PermissionOverwrite(speak=False, connect=True)}


async def test_ensure_afk_channel_missing_creates_in_bottom():
    """Stanza AFK assente → create_voice_channel in fondo, con overwrites."""
    guild = _guild_stub(voice=[], all_channels=[_text_chan(1), _text_chan(2)])
    new = _voice_chan(999)
    guild.create_voice_channel = AsyncMock(return_value=new)
    chan = await afk.ensure_afk_channel(guild)
    assert chan is new
    guild.create_voice_channel.assert_awaited_once()
    args, kwargs = guild.create_voice_channel.await_args
    assert args[0] == "🌙 AFK"
    assert kwargs["position"] == 2  # in fondo: numero di canali già presenti
    assert kwargs["overwrites"] == {guild.default_role: discord.PermissionOverwrite(speak=False, connect=True)}


async def test_ensure_afk_channel_name_match_is_normalized():
    """La stanza esistente si chiama 'AFK' (senza emoji): il match è per
    nome normalizzato, non letterale."""
    found = _voice_chan(1585765596660760747, "AFK")
    guild = _guild_stub(voice=[found], all_channels=[found])
    chan = await afk.ensure_afk_channel(guild)
    assert chan is found
