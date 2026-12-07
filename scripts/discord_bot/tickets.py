"""Sistema ticket per #🔍-supporto — logica pura.

Il ticket si apre come **thread** sul messaggio del richiedente: niente
canale dedicato da creare/gestire (più pulito, niente spam di stanze).
Qui vivono le parti testabili (embed, nome thread, state). Il comando
`/ticket` e `/chiudi-ticket` in main.py sono i thin wrapper.
"""
import json
import re
from pathlib import Path

from config import EMBED_COLOR

_STATE_FILE = Path(__file__).resolve().parent / "tickets_state.json"
# {user_id: thread_id} — un ticket aperto per persona


def _state() -> dict:
    if not _STATE_FILE.exists():
        return {}
    try:
        return json.loads(_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(s: dict) -> None:
    """Scrittura atomica dello state ticket (temp + os.replace)."""
    import os
    import tempfile
    data = json.dumps(s, indent=2, ensure_ascii=False)
    _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(_STATE_FILE.parent), prefix=".tickets.", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, _STATE_FILE)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_state(user_id: str, thread_id: str) -> None:
    s = _state()
    s[user_id] = thread_id
    _save(s)


def close_state(user_id: str) -> None:
    s = _state()
    s.pop(user_id, None)
    _save(s)


def load_state() -> dict:
    return _state()


def ticket_embed(author: str, motivo: str) -> dict:
    """Embed di apertura ticket (voce otaku)."""
    desc = (
        f"Ticket aperto da **{author}**.\n"
        f"**Motivo:** {motivo or '_non indicato_'}\n\n"
        "Un operatore arriva. Nel frattempo, descrivi il problema qui "
        "con tutti i dettagli che hai (screenshot ok).\n"
        "Quando è risolto, usa **/chiudi-ticket** per chiuderlo. 🍥"
    )
    return {"title": "Ticket", "description": desc, "color": EMBED_COLOR}


def ticket_close_embed(author: str) -> dict:
    return {
        "title": "Ticket chiuso",
        "description": f"Grazie, **{author}** — ticket chiuso. 🍥 Se serve ancora, ne apri un altro.",
        "color": 0x2F3136,
    }


def thread_name(motivo: str, maxlen: int = 50) -> str:
    """Nome thread ticket: '🔍-<motivo pulito>', sanitizzato per Discord.

    Discord: niente newline, lunghezza taggata (qui il cap è 50 con emoji).
    """
    raw = motivo or "richiesta supporto"
    raw = re.sub(r"[\n\t]+", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip().lower()
    raw = raw[:maxlen - 4]
    name = f"🔍-{raw}"
    # emoji conta come 1 nel cap visivo ma come 2-3 code point: tagghiamo a 50
    return name[:50]
