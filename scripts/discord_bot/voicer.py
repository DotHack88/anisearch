"""Lobby vocale '➕ | Nuova Stanza' — stanze vocali private on-demand.

Entro nella lobby → il bot genera una stanza privata e mi ci sposta.
Quando una stanza che il bot ha creato si svuota → la cancella.
La logica pura vive qui (testabile senza client); il wiring live è in
`main.py` (on_voice_state_update + on_channel_delete).

La lobby NON è mai cancellata: è una stanza fissa che il bot gestisce
registrando in `_PRIVATE_ROOMS` solo quelle che crea al volo.
"""
import re

LOBBY_NAME = "➕ | Nuova Stanza"


def _clean(raw: str) -> str:
    raw = re.sub(r"[\n\t]+", " ", raw or "")
    return re.sub(r"\s+", " ", raw).strip()


def room_name(display_name: str) -> str:
    """Nome della stanza privata: '🎵 <nome>' sanificato (max 40, niente newline)."""
    n = _clean(display_name)
    n = n[:24].strip() or "stanza privata"
    return f"🎵 {n}"[:40]


def should_spawn(before, after, lobby_id: int) -> bool:
    """True se un utente (non bot) è appena entrato nella lobby: generarne una.

    `before`/`after` sono voice_state discord.py (member + channel).
    """
    if after.member.bot:
        return False
    if after.channel is None or after.channel.id != lobby_id:
        return False
    # già nella lobby prima -> non ri-generare
    if before.channel is not None and before.channel.id == lobby_id:
        return False
    return True


def should_cleanup(channel_id: int, members: list, known_private_ids: set) -> bool:
    """True se una stanza generata dal bot (registrata) è vuota → cancellare.

    La lobby e le stanze che il bot non ha creato NON rientrano mai qui.
    """
    if channel_id not in known_private_ids:
        return False
    return len(members) == 0
