"""Test per afk.py — stanza AFK per inattivi vocali (logica pura, niente client).

Chi non riceve eventi di voce per AFK_TIMEOUT (600s) finisce nella stanza
AFK (speak negato a livello di canale). Testabile con stati fittizi.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))

import afk


def ch(cid, name="x"):
    return SimpleNamespace(id=cid, name=name)


def test_needs_move_timeout():
    assert afk.needs_move(0.0, 600, 600) is True
    assert afk.needs_move(10.0, 100, 600) is False


def test_needs_move_no_entry_records_not_moves():
    assert afk.needs_move(None, 999999, 600) is False  # primo giro: niente sweep a bot ripartito


def test_reset_active_late_event_cannot_go_backwards():
    assert afk.reset_active(50.0, 10.0) == 50.0
    assert afk.reset_active(10.0, 50.0) == 50.0
    assert afk.reset_active(None, 50.0) == 50.0


def test_is_afk_channel_by_id():
    assert afk.is_afk_channel(ch(7, "🌙 AFK"), 7) is True
    assert afk.is_afk_channel(ch(9, "🌙 AFK"), 7) is False
    assert afk.is_afk_channel(None, 7) is False


def test_is_afk_channel_by_name_when_id_unknown():
    assert afk.is_afk_channel(ch(7, "🌙-AFK"), 0) is True  # 0 falsy → confronto per nome normalizzato
    assert afk.is_afk_channel(ch(7, "Lobby"), 0) is False


def test_find_afk_channel_by_id_then_by_name():
    chans = [ch(3, "Lobby"), ch(4, "🌙-AFK")]
    assert afk.find_afk_channel(chans, 4).id == 4
    assert afk.find_afk_channel(chans, 0).id == 4  # per nome (afk_id sconosciuto → 0)
    assert afk.find_afk_channel([ch(3, "Lobby")], 0) is None


def test_plan_sweep():
    members = [
        ("u1", False, ch(1, "Stanza")),   # inattivo → spostare
        ("u2", False, ch(2, "🌙-AFK")),   # già in AFK → salta
        ("u3", True,  ch(3, "Stanza")),   # bot → salta
        ("u4", False, None),              # non in voce → salta
        ("u5", False, ch(5, "Stanza")),   # attivo (recente) → no
    ]
    last = {"u1": 0.0, "u5": 590.0}
    got = afk.plan_sweep(members, 0, last, now=650.0, timeout=600)
    assert got == ["u1"]


def test_plan_sweep_empty_last_active_is_first_sweep_no_move():
    got = afk.plan_sweep([("u1", False, ch(1, "S"))], 0, {}, now=999999.0, timeout=600)
    assert got == []  # a bot ripartito: registro, non sposto


def test_afk_overwrites():
    ow = afk.afk_overwrites()
    everyone = next(iter(ow.values()))
    assert everyone.speak is False
    assert everyone.connect is True
