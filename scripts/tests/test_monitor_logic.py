"""Logica pura del monitor (senza DB né scraper).

Importata da scripts.monitor_episodes per testare diff/summary/messages
isolati. Le funzioni devono essere pure e non dipendere da I/O.
"""
import pytest

from scripts.monitor_episodes import (
    diff_new_episodes,
    build_check_summary,
    build_new_episodes_message,
)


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
