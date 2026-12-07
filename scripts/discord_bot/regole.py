"""Regole di AniSearch — messaggio pinnato + pulsante ✅ + state accettazione.

Il "sigillo sulle regole": finché l'utente non preme **✅ Ho letto e accetto**
in `#📜 Regole`, il Rito (rito.py) NON sblocca il ruolo 🔓 Membro. Stesso
pattern dei banner (banners.py): messaggio pinnato in cima alla stanza,
idempotente.

Qui vive la logica pura (testabile senza client): `rules_embed`,
`mark_accepted`, `rules_accepted`, `accept_embed`, `publish_rules`.
Il pulsante è PERSISTENTE (`RegoleView`, timeout=None, custom_id fisso):
va registrato UNA SOLA VOLTA in setup_hook di main.py (`bot.add_view`),
così sopravvive ai restart del bot.
"""
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import discord

from config import EMBED_COLOR

_STATE_FILE = Path(__file__).resolve().parent / "regole_state.json"
# {guild_id: {user_id: "<ts accettazione iso>"}}

RULES_TITLE = "📜 Regole di AniSearch"
ACCEPT_BUTTON_ID = "regole_accetto"


def rules_embed() -> dict:
    """Embed delle regole da pinnare in #📜 Regole (voce otaku, breve)."""
    desc = (
        "📜 Le regole del server — una volta e basta:\n\n"
        "• **Spoiler:** avvisali sempre con `SPOILER` (o vai in `#💬 Anime-Talk`).\n"
        "• **Solo AniSearch:** per guardare usi il catalogo AniSearch; "
        "niente link pirata né richieste di link.\n"
        "• **Rispetto:** niente hate, off-topic pesanti o NSFW.\n"
        "• **Supporto:** problemi a `/guarda` o `/cerca`? Apri **/ticket** in `#🔍 Supporto`.\n"
        "• **Sigillo:** presentati in `#📬 Benvenuto` (nome + l'anime della tua vita) "
        "per le stanze a sigillo.\n\n"
        "Premi ✅ qui sotto: l'accettazione è l'ultimo passo del Rito di Passaggio. 🍥"
    )
    return {
        "title": RULES_TITLE,
        "description": desc,
        "color": EMBED_COLOR,
        "footer": {"text": "AniSearch · Rito di Passaggio"},
    }


def accept_embed(display_name: str, first: bool) -> dict:
    """Conferma effimera dopo il click sul pulsante."""
    if first:
        desc = (
            "Regole accettate ✅\n"
            f"Ora presentati in `#📬 Benvenuto` — nome + l'anime della tua vita — "
            "e sblocco il sigillo. 🍥"
        )
        title = f"Benvenuto nel rito, {display_name}"
    else:
        desc = "Le avevi già accettate — niente da fare. ✅"
        title = f"Grazie, {display_name}"
    return {"title": title, "description": desc, "color": EMBED_COLOR}


# --- State accettazione (stesso pattern atomico di tickets/rito) ---

def _state() -> dict:
    if not _STATE_FILE.exists():
        return {}
    try:
        return json.loads(_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(s: dict) -> None:
    import os
    import tempfile
    data = json.dumps(s, indent=2, ensure_ascii=False)
    _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(_STATE_FILE.parent), prefix=".regole.", text=True)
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


def rules_accepted(guild_id: str, user_id: str) -> bool:
    """L'utente ha già premuto ✅? (Il Rito sblocca il ruolo solo se True.)"""
    return user_id in _state().get(guild_id, {})


def mark_accepted(guild_id: str, user_id: str) -> bool:
    """Registra l'accettazione. Ritorna True se era la PRIMA volta."""
    s = _state()
    g = s.setdefault(str(guild_id), {})
    if str(user_id) in g:
        return False
    g[str(user_id)] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _save(s)
    return True


def accepted_users(guild_id: str) -> list:
    return sorted(_state().get(str(guild_id), {}))


# --- View pulsante persistente (una istanza registrata in setup_hook) ---

class RegoleView(discord.ui.View):
    """timeout=None: il pulsante sopravvive ai restart del bot.
    Va aggiunta UNA SOLA VOLTA: `bot.add_view(regole.RegoleView())`."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Ho letto e accetto",
        style=discord.ButtonStyle.success,
        custom_id=ACCEPT_BUTTON_ID,
        emoji="✅",
    )
    async def accetta(self, interaction: discord.Interaction, button: "discord.ui.Button"):
        gid = str(interaction.guild.id)
        uid = str(interaction.user.id)
        first = mark_accepted(gid, uid)
        embed = discord.Embed.from_dict(accept_embed(interaction.user.display_name, first))
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def publish_rules(guild) -> "discord.Message | None":
    """Pubblica (una volta) il messaggio regole PINNATO in #📜 Regole.

    Idempotente: se un pinnato ha già l'embed delle regole, non raddoppia.
    Ritorna None se la stanza non esiste (bot appena partito, /setup-rooms
    ancora da fare) — niente crash.
    """
    from sections import norm_name

    channels = list(guild.text_channels)
    if not channels:
        channels = [c for c in await guild.fetch_channels() if c.type == discord.ChannelType.text]
    ch = next((c for c in channels if norm_name(c.name) == "regole"), None)
    if ch is None:
        return None
    for msg in await ch.pins(limit=50):
        if any(getattr(e, "title", None) == RULES_TITLE for e in msg.embeds):
            return msg
    msg = await ch.send(
        embed=discord.Embed.from_dict(rules_embed()),
        view=RegoleView(),
        reason="Regole AniSearch (pulsante di accettazione)",
    )
    await msg.pin()
    return msg
