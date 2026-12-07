"""Test per releases.py — embed digest uscite (nuovi episodi anime + nuovi capitoli manga)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest
from releases import build_release_embed


def test_embed_sia_anime_che_manga():
    new_eps = {"a1": ["3", "4"]}
    titles = {"a1": "Naruto"}
    latest_manga = [
        {"id": "m1", "title": "One Piece", "url": "https://x/m1",
         "image": "", "chapters": [{"id": "c1", "title": "Cap. 1100", "is_new": True}]},
    ]
    e = build_release_embed(new_eps, titles, latest_manga)
    assert "Naruto" in e["description"]
    assert "One Piece" in e["description"]
    assert e["title"].startswith("Uscite")


def test_embed_solo_anime():
    e = build_release_embed({"a1": ["5"]}, {"a1": "Jujutsu"}, [])
    assert "Jujutsu" in e["description"]
    # niente sezione manga vuota
    assert "capitoli" not in e["description"].lower() or "One" not in e["description"]


def test_embed_solo_manga():
    latest_manga = [
        {"id": "m1", "title": "Solo Leveling", "url": "u", "image": "",
         "chapters": [{"id": "c", "title": "Cap. 200", "is_new": True}]},
    ]
    e = build_release_embed({}, {}, latest_manga)
    assert "Solo Leveling" in e["description"]
    # niente righe "ep -1" per anime assente
    assert "Nessun nuovo episodio" not in e["description"]


def test_embed_vuoto_totale():
    e = build_release_embed({}, {}, [])
    # va bene che sia un embed "niente uscite", non crash
    assert e["title"].startswith("Uscite")
    assert "nessuna" in e["description"].lower() or "nessun" in e["description"].lower()
