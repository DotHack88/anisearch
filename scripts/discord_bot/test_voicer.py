"""Test per voicer.py — logica pura della lobby vocale '➕ Nuova Stanza'.

Entro nella lobby -> il bot genera una stanza privata e mi ci sposta.
Quando la stanza privata si svuota -> viene cancellata.
Testabile con stati fittizi (niente client Discord).
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))

import voicer
from voicer import should_spawn, should_cleanup, room_name, LOBBY_NAME


def _state(channel_id=None, user_id="u1", bot=False, display="ema"):
    """Uno voice_state fittizio (.channel e .member accessibili come in discord.py)."""
    member = SimpleNamespace(id=user_id, bot=bot, display_name=display)
    channel = SimpleNamespace(id=channel_id) if channel_id is not None else None
    return SimpleNamespace(member=member, channel=channel)


def test_spawn_quando_entro_nella_lobby():
    lobby = 100
    before = _state(channel_id=None)          # prima non era in nessuna stanza
    after = _state(channel_id=lobby)         # ora è nella lobby
    assert should_spawn(before, after, lobby) is True


def test_no_spawn_quando_esplo_la_lobby():
    lobby = 100
    before = _state(channel_id=lobby)        # era nella lobby
    after = _state(channel_id=200)           # ora in un'altra
    assert should_spawn(before, after, lobby) is False


def test_no_spawn_bot():
    lobby = 100
    before = _state(channel_id=None, bot=True)
    after = _state(channel_id=lobby, bot=True)
    assert should_spawn(before, after, lobby) is False


def test_no_spawn_spostamento_tra_due_stanze_non_lobby():
    lobby = 100
    before = _state(channel_id=200)
    after = _state(channel_id=300)
    assert should_spawn(before, after, lobby) is False


def test_room_name_sanitized():
    n = room_name("Ema\nUguoni\t!!")
    assert n.startswith("🎵")
    assert "\n" not in n and "\t" not in n
    assert len(n) <= 40


def test_room_name_default():
    assert room_name("").startswith("🎵")
    assert "stanza" in room_name("").lower() or "private" in room_name("").lower()


def test_cleanup_stanza_privata_vuota():
    # 500 è una stanza che il bot ha creato (registrata) ed è vuota -> si cancella
    assert should_cleanup(500, [], known_private_ids={500, 501}) is True


def test_no_cleanup_con_persone():
    # 500 registrata ma ci sono ancora dentro -> non si tocca
    assert should_cleanup(500, ["u1", "u2"], known_private_ids={500, 501}) is False


def test_no_cleanup_stanza_non_registrata():
    # 100 è la lobby (o una stanza che il bot non ha creato): mai cancellata
    assert should_cleanup(100, [], known_private_ids={500, 501}) is False


def test_lobby_name():
    assert LOBBY_NAME.startswith("➕")
