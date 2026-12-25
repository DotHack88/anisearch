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

import time

import discord
import afk


def test_sweep_move_does_not_reset_timer():
    # Il move in AFK è un effetto del bot: l'utente spostato NON riceve
    # reset_active (restano fuori dal timer; quando tornerà a parlare in
    # una stanza normale, on_voice_state_update lo resetterà di nuovo).
    got = afk.reset_active(100.0, time.time())
    assert got >= 100.0


def test_record_activity_registers_first_sweep_without_moves():
    """A bot ripartito, il primo sweep REGISTRA l'ora per chi è in stanza
    (timeout completo, non sweep immediato): senza questo passo last_active
    resterebbe vuoto per chi non produce eventi di voce e la feature
    non funzionerebbe mai."""
    members = [("u1", False, SimpleNamespace(id=1, name="S")),
               ("u2", False, SimpleNamespace(id=2, name="AFK"))]
    last = {}
    afk.record_activity(last, members, now=100.0)
    assert last == {"u1": 100.0, "u2": 100.0}
    # Primo giro → nessun move:
    assert afk.plan_sweep(members, 0, last, now=100.0, timeout=600) == []


def test_record_activity_keeps_existing_recent_entries():
    members = [("u1", False, SimpleNamespace(id=1, name="S"))]
    last = {"u1": 50.0}  # entry più recente del `now` dello sweep
    afk.record_activity(last, members, now=10.0)
    assert last == {"u1": 50.0}  # mai un rewind del timer


def _st(ch_id):
    """Uno voice_state fittizio (.channel) come in on_voice_state_update."""
    ch = SimpleNamespace(id=ch_id, name=f"vc{ch_id}") if ch_id is not None else None
    return SimpleNamespace(channel=ch)


def test_should_reset_voice_event_cases():
    """Regola di reset: il move del bot IN AFK non è attività dell'utente;
    ogni altro cambio di voce (uscita da AFK, giunta da fuori, toggle mute
    nella stessa stanza) lo è."""
    afk_id = 7
    assert afk.should_reset_voice_event(_st(1), _st(7), afk_id) is False  # bot move IN AFK
    assert afk.should_reset_voice_event(_st(7), _st(1), afk_id) is True   # uscita da AFK
    assert afk.should_reset_voice_event(_st(None), _st(1), afk_id) is True  # giunta da fuori
    assert afk.should_reset_voice_event(_st(1), _st(1), afk_id) is True     # stessa stanza (mute)
    assert afk.should_reset_voice_event(_st(None), _st(None), afk_id) is True  # uscita da tutte
    # afk_id sconosciuto (falsy): guard inattiva → sempre reset
    assert afk.should_reset_voice_event(_st(1), _st(7), 0) is True


def test_reensure_due_rate_limit():
    """Ri-ensure (stanza AFK cancellata) al massimo ogni `every` cicli:
    feature auto-ripristina senza aspettare un deploy, ma non martella REST."""
    assert afk.reensure_due(0, 20) is False   # ancora da disarmare
    assert afk.reensure_due(1, 20) is False
    assert afk.reensure_due(19, 20) is False
    assert afk.reensure_due(20, 20) is True    # ogni 20 cicli
    assert afk.reensure_due(40, 20) is True
    assert afk.reensure_due(21, 20) is False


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
