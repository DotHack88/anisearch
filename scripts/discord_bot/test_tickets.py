"""Test per tickets.py — logica pura del sistema ticket (embed + nome thread + state)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest
from tickets import ticket_embed, ticket_close_embed, thread_name, load_state


def test_ticket_embed_contiene_autore_e_motivo():
    e = ticket_embed("ema", "Problema con /guarda")
    assert e["title"] == "Ticket"
    assert "ema" in e["description"]
    assert "Problema con /guarda" in e["description"]
    assert "chiudi" in e["description"].lower()  # istruisce a chiudere


def test_ticket_embed_motivo_vuoto():
    e = ticket_embed("ema", "")
    assert "ema" in e["description"]
    # anche senza motivo deve restare un embed valido
    assert e["title"] == "Ticket"


def test_ticket_close_embed():
    e = ticket_close_embed("ema")
    assert "ema" in e["description"]
    assert "chiuso" in e["description"].lower() or "grazie" in e["description"].lower()


def test_thread_name_sanitized():
    # Discord: thread name senza newline, maxlength ~40 (tag emoji + motivo)
    n = thread_name("Problema\ngrave\tcon /guarda!!")
    assert "\n" not in n and "\t" not in n
    assert n.startswith("🔍")
    assert len(n) <= 50


def test_thread_name_troncato():
    n = thread_name("un motivo lunghissimo che va ben oltre i limiti del thread name")
    assert len(n) <= 50


def test_load_state_assente_torna_vuoto(tmp_path, monkeypatch):
    # puntiamo lo state file su un path che non esiste
    import tickets
    monkeypatch.setattr(tickets, "_STATE_FILE", tmp_path / "nessuno.json")
    assert load_state() == {}
