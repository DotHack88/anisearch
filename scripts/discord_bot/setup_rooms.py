"""Creazione idempotente delle 6 stanze di AniSearch + ruolo 🔓 Membro.

Le 3 "aperte" sono a @everyone (Regole/Notifiche solo-lettura); le 3 a
sigillo hanno Deny @everyone e Allow 🔓 Membro. Chiamata da /setup-rooms
(main.py); testabile senza client (vedi test_setup_rooms.py).

Robustezza a guild "parziale" (fetch_guild, cache vuota):
- i canali esistenti si rilevano con `fetch_channels()` (REST) se
  `guild.text_channels` è vuoto — così `/setup-rooms` resta idempotente
  anche da un driver one-shot.
- `guild.me` può essere None su una guild senza cache: in quel caso
  omettiamo l'overwrite del bot (il bot ha Amministratore e scrive
  comunque). Niente crash su target None.

Posizionamento: le stanze nuove vengono create IN FONDO
(`position = len(existing) + indice`), così non saltano in cima come fa
Discord di default.
"""
import discord

_ROLE_NAME = "🔓 Membro"

# (nome, aperto_a_tutti, solo_lettura)
ROOMS = [
    ("📬 Benvenuto", True, False),
    ("📜 Regole", True, True),
    ("🔔 Notifiche", True, True),
    ("💬 Anime-Talk", False, False),
    ("👀 Watchlist", False, False),
    ("🔍 Supporto", False, False),
]


def _norm(name):
    """Normalizzazione per il confronto col nome REALE Discord.

    Discord sanitizza i nomi dei canali (lowercase + spazi → '-'):
    '📬 Benvenuto' diventa '📬-benvenuto'. Su un re-run il nome richiesto
    NON matcherebbe quello salvato → stanze duplicate. Confrontiamo la
    forma normalizzata (lower + spazi→'-') da entrambe le parti; su un
    nome già sanificato è identico.
    """
    return name.lower().replace(" ", "-")


def _find_channel(channels, name):
    """Il primo canale (in `channels`) con nome normalizzato == `name`, o None."""
    target = _norm(name)
    return next((c for c in channels if _norm(c.name) == target), None)


def _find_role(guild):
    return next((r for r in guild.roles if r.name == _ROLE_NAME), None)


async def _existing_channels(guild):
    """Canali testuali esistenti: cache se popolata, altrimenti REST."""
    if guild.text_channels:
        return list(guild.text_channels)
    try:
        all_channels = await guild.fetch_channels()
        return [c for c in all_channels if c.type == discord.ChannelType.text]
    except Exception:
        return []


async def setup_rooms(guild) -> dict:
    """Ritorna {"welcome_channel_id", "role_membro_id", "created_channels"}."""
    existing = await _existing_channels(guild)

    existing_role = _find_role(guild)
    if existing_role:
        role_obj = existing_role
        role_id = str(existing_role.id)
    else:
        role_obj = await guild.create_role(
            name=_ROLE_NAME,
            permissions=discord.Permissions.none(),
            reason="Rito di Passaggio: ruolo di accesso alle stanze a sigillo",
        )
        role_id = str(role_obj.id)

    # @everyone: default_role se popolato, altrimenti get_role(guild.id).
    everyone = guild.default_role or guild.get_role(guild.id)

    # Bot member: presente solo se la guild ha la cache piena (bot reale).
    bot_member = guild.me

    created = []
    welcome = _find_channel(existing, "📬 Benvenuto")
    # Le stanze nuove vanno IN FONDO: partono dal numero di stanze già
    # esistenti (index di fondo, crescente), così non saltano in cima.
    position = len(existing)
    for name, aperto, solo_lettura in ROOMS:
        if _find_channel(existing, name):
            continue
        overwrites = {}
        if bot_member is not None:
            overwrites[bot_member] = discord.PermissionOverwrite(
                send_messages=True, read_messages=True, view_channel=True,
            )
        if aperto:
            overwrites[everyone] = discord.PermissionOverwrite(
                read_messages=True,
                send_messages=not solo_lettura,
                view_channel=True,
            )
        else:
            overwrites[everyone] = discord.PermissionOverwrite(
                read_messages=False, send_messages=False, view_channel=False,
            )
            # L'oggetto ruolo (role_obj), non guild.get_role(): appena dopo
            # create_role la cache ruoli è stantia e get_role tornerebbe None.
            overwrites[role_obj] = discord.PermissionOverwrite(
                read_messages=True, send_messages=True, view_channel=True,
            )
        ch = await guild.create_text_channel(
            name, overwrites=overwrites, position=position, reason="Rito di Passaggio",
        )
        position += 1
        created.append(name)
        if name == "📬 Benvenuto":
            welcome = ch  # l'oggetto appena creato

    return {
        "welcome_channel_id": str(welcome.id) if welcome else "",
        "role_membro_id": role_id,
        "created_channels": created,
    }
