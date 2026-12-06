"""Logica pura del monitor (senza DB né scraper).

Importata da scripts.monitor_episodes per testare diff/summary/messages
isolati. Le funzioni devono essere pure e non dipendere da I/O.
"""
import pytest

from scripts.monitor_episodes import (
    diff_new_episodes,
    build_check_summary,
    build_new_episodes_message,
    EpisodeMonitor,
)


def _make_monitor(tmp_path):
    """EpisodeMonitor puntato su uno state file in tmp (niente file reale)."""
    mon = EpisodeMonitor.__new__(EpisodeMonitor)  # niente __init__ (niente scraper)
    mon.state_file = tmp_path / "state.json"
    return mon


def test_diff_new_episodes():
    prev = {"a1": {"count": 2, "ep_ids": ["e1", "e2"]}}
    cur = {"a1": {"count": 3, "ep_ids": ["e1", "e2", "e3"]}}
    assert diff_new_episodes(prev, cur) == {"a1": ["e3"]}


def test_diff_ignores_legacy_state():
    # prev in formato legacy {id: int} (niente ep_ids) -> nessun "nuovo", no crash
    prev = {"a1": 2}
    cur = {"a1": {"count": 3, "ep_ids": ["e1", "e2", "e3"]}}
    assert diff_new_episodes(prev, cur) == {}


def test_diff_new_anime():
    # anime presente solo in cur -> tutti i suoi ep_ids sono nuovi
    prev = {"a1": {"count": 1, "ep_ids": ["e1"]}}
    cur = {"a2": {"count": 2, "ep_ids": ["f1", "f2"]}}
    assert diff_new_episodes(prev, cur) == {"a2": ["f1", "f2"]}


def test_build_check_summary():
    results = [
        {"status": "ok"},
        {"status": "ok"},
        {"status": "missing"},
        {"status": "error", "error": "boom"},
    ]
    s = build_check_summary(results)
    assert "2" in s and "1" in s
    # deve nominare le categorie
    assert "ok" in s


def test_build_new_episodes_message():
    new_eps = {"a1": ["e3"]}
    titles = {"a1": "Naruto"}
    msg = build_new_episodes_message(new_eps, titles)
    assert "Naruto" in msg


def test_two_consecutive_runs_only_genuinely_new(tmp_path):
    """Regressione C1/I1: il reader deve saggiare il wrapper, così il secondo
    check diffa solo l'effettivo nuovo, non tutto di nuovo."""
    mon1 = _make_monitor(tmp_path)
    mon1.previous_counts = {}  # primo check: niente "precedente"
    cur1 = {"a1": {"count": 3, "ep_ids": ["e1", "e2", "e3"]}}
    # primo check: tutto "nuovo"
    assert diff_new_episodes(mon1.previous_counts, cur1) == {"a1": ["e1", "e2", "e3"]}
    mon1._save_state(mon1.previous_counts, cur1, {"a1": "Naruto"})

    # secondo check: il monitor rilegge lo stato (ora in formato wrapper)
    mon2 = _make_monitor(tmp_path)
    mon2.previous_counts = mon2._load_state()
    assert mon2.previous_counts == cur1  # il reader ha saggiato il wrapper
    cur2 = {"a1": {"count": 4, "ep_ids": ["e1", "e2", "e3", "e4"]}}
    assert diff_new_episodes(mon2.previous_counts, cur2) == {"a1": ["e4"]}

