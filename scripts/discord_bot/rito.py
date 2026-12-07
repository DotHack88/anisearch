"""Rito di Passaggio — logica pura (controlla presentazione, assegna il ruolo 🔓 Membro).

Separata da main.py per essere testabile senza un client Discord:
`GuildRito` riceve `guild` e fa la chiamata `member.add_roles`, ma **non**
scrive sui canali (decide solo quale embed va pubblicato; main.py lo fa).

`_state()` / `write_state()` gestiscono `guild_state.json`: l'ID della stanza
di Benvenuto (stabile, non il nome) e l'ID del ruolo 🔓 Membro, scritti una
volta da `/setup-rooms` (vedi setup_rooms.py) e letti da `on_message`.
Se lo state è assente, il Rito è disattivato silenziosamente (niente crash).
"""
import json
from pathlib import Path
from typing import Optional, Tuple

import discord

from config import MIN_PRESENTATION_WORDS, EMBED_COLOR

_STATE_FILE = Path(__file__).resolve().parent / "guild_state.json"

_ROLE_NAME = "🔓 Membro"


class GuildRito:
    def __init__(self, guild, welcome_channel_id: str, ruolo_membro_id: str,
                 regole_accepted=None):
        """`regole_accepted`: callabile (user_id_str) -> bool. Il Rito sblocca
        il ruolo 🔓 Membro SOLO se ha dato True per l'utente (pulsante
        #📜 Regole, regola.py); None = gate disattivato (comportamento legacy).
        """
        self._guild = guild
        self._welcome_id = welcome_channel_id
        self._role_id = ruolo_membro_id
        self._regole_accepted = regole_accepted

    def _find_role(self) -> Optional[discord.Role]:
        return next((r for r in self._guild.roles if r.name == _ROLE_NAME), None)

    async def _ensure_role_membro(self) -> str:
        """Ritorna l'ID del ruolo 🔓 Membro, creandolo se manca (idempotente)."""
        if self._find_role():
            return self._role_id
        role = await self._guild.create_role(
            name=_ROLE_NAME,
            permissions=discord.Permissions.none(),
            reason="Rito di Passaggio: ruolo di accesso alle stanze a sigillo",
        )
        self._role_id = str(role.id)
        return self._role_id

    async def on_member_join(self, member) -> Optional[discord.Embed]:
        """Embed di benvenuto da postare in #📬 Benvenuto. None se la stanza manca."""
        ch = self._guild.get_channel(int(self._welcome_id)) if self._welcome_id else None
        if ch is None:
            return None
        return discord.Embed(
            title=f"Benvenuto, {member.display_name}!",
            description=(
                "🍥 Rito di passaggio: presentati qui sotto — "
                "un messaggio, il tuo nome e l'anime che ti ha salvato la vita. "
                f"Appena lo leggo, ti sblocco tutto il server. Iniziamo la maratona!"
            ),
            color=EMBED_COLOR,
        )

    async def on_message_in_welcome(self, member, message: str) -> Tuple[Optional[discord.Embed], bool]:
        """Ritorna (embed_da_postare, ruolo_assegnato).

        Chiamare DOPO aver filtrato `message.author.bot` (vedi on_message in main.py).
        `embed_da_postare` è None solo se niente ha da dirsi; `ruolo_assegnato=True`
        se il ruolo è stato appena concesso.
        """
        if self._find_role() and any(r.name == _ROLE_NAME for r in member.roles):
            return discord.Embed(
                title=f"Sei già uno dei nostri, {member.display_name}",
                description="🍥 Torna in `#💬 Anime-Talk` o in `#🔍 Supporto`.",
                color=EMBED_COLOR,
            ), False

        # Gate regole (PRIMO passo del Rito): il Rito sblocca il ruolo SOLO se
        # l'utente ha premuto ✅ su #📜 Regole (regola.py). `None` = spento
        # (comportamento legacy, usato dai test senza gate).
        if self._regole_accepted is not None and not self._regole_accepted(str(member.id)):
            return discord.Embed(
                title=f"Quasi, {member.display_name} — manca un passo 🔒",
                description=(
                    "Prima leggi le regole in `#📜 Regole` e premi **✅ Ho letto e accetto** "
                    "— poi torna qui e presentati (nome + l'anime della tua vita), "
                    "e il sigillo si sbloccherà. 🍥"
                ),
                color=EMBED_COLOR,
            ), False

        words = len(message.split())
        if words < MIN_PRESENTATION_WORDS:
            return discord.Embed(
                title=f"Senti, {member.display_name}…",
                description=(
                    f"Dammi almeno {MIN_PRESENTATION_WORDS} parole: "
                    "nome + l'anime che ti ha fatto innamorare. 🍥"
                ),
                color=EMBED_COLOR,
            ), False

        role_id = await self._ensure_role_membro()
        role = self._guild.get_role(int(role_id))
        await member.add_roles(role, reason="Rito di Passaggio: presentazione accettata")
        return discord.Embed(
            title=f"Sigillo rotto 🎬, {member.display_name}",
            description="Stanza dopo stanza, ci sei dentro. Da ora sei dei nostri.",
            color=EMBED_COLOR,
        ), True


# --- State file (ID di #📬 Benvenuto e ruolo, scritti da /setup-rooms) ---

def _state() -> dict:
    """Lettura robusta di guild_state.json. Ritorna dict vuoto se assente/corrotto."""
    if not _STATE_FILE.exists():
        return {}
    try:
        return json.loads(_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_state(guild_id: str, welcome_channel_id: str, role_membro_id: str) -> None:
    """Idempotente: salva i campi risolti da /setup-rooms per questa guild.

    Scrittura atomica (temp file + os.replace): se il processo muore a metà
    non resta un JSON mezzo scritto che farebbe tacere il Rito al prossimo avvio.
    """
    import os
    import tempfile
    state = _state()
    state.setdefault("guilds", {})[guild_id] = {
        "welcome_channel_id": welcome_channel_id,
        "role_membro_id": role_membro_id,
    }
    data = json.dumps(state, indent=2, ensure_ascii=False)
    _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(_STATE_FILE.parent), prefix=".guild_state.", text=True)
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
