"""Stanza AFK per inattivi vocali — logica pura (testabile senza client).

Chi non riceve eventi di voce (giunte, cambi stanza, 'stava parlando') per
AFK_TIMEOUT secondi nella stanza AFK (speak negato a livello di canale,
`afk_overwrites`). Il wiring live (ensure al boot + task afk_sweep + reset
su on_voice_state_update) vive in `main.py`, stesso schema di `voicer.py`.
"""
import discord

import sections

# --- Costanti (piano/spec) ---
AFK_CHANNEL_NAME = "🌙 AFK"
AFK_TIMEOUT = 600    # 10 min di inattività vocale
SWEEP_INTERVAL = 30  # ogni 30s lo sweep scandisce le stanze vocali


def afk_overwrites() -> dict:
    """Overwrite per la stanza AFK: `@everyone` -> speak negato, connect ok.

    Key fissa `@everyone`: `translate_afk_overwrites` la traduce in
    `guild.default_role` prima di `channel.edit(overwrites=...)`.
    """
    return {"@everyone": discord.PermissionOverwrite(speak=False, connect=True)}


def translate_afk_overwrites(guild, raw: dict) -> dict:
    """Traduce le overwrites pure (`afk_overwrites()`) in forma Discord:
    la key `@everyone` diventa `guild.default_role`. Puro: testabile con
    guild stub (nessun client)."""
    return {guild.default_role: perm for perm in raw.values()}


async def ensure_afk_channel(guild):
    """La stanza AFK, usandola se esiste (per nome normalizzato) o
    creandola in fondo. Applica le permission AFK (speak negato) in ogni
    caso: idempotente. REST `fetch_channels()` — la cache di una guild
    'parziale' (fetch_guild) vede zero canali e creerebbe un doppio."""
    ows = translate_afk_overwrites(guild, afk_overwrites())
    channels = await guild.fetch_channels()
    voice = [c for c in channels if c.type == discord.ChannelType.voice]
    found = find_afk_channel(voice, 0)  # afk_id sconosciuto -> per nome
    if found is not None:
        await found.edit(overwrites=ows, reason="AFK: speak negato a @everyone")
        return found
    return await guild.create_voice_channel(
        AFK_CHANNEL_NAME, position=len(channels), overwrites=ows,
        reason="Stanza AFK per inattivi vocali (in fondo)",
    )


def is_afk_channel(channel, afk_id) -> bool:
    """True se `channel` è la stanza AFK (per id, o per nome se afk_id sconosciuto)."""
    if channel is None:
        return False
    if afk_id:
        return channel.id == afk_id
    return sections.norm_name(channel.name) == sections.norm_name(AFK_CHANNEL_NAME)


def needs_move(last_active, now: float, timeout: int) -> bool:
    """True se l'utente è inattivo da più di `timeout` s.

    `last_active` None (primo giro a bot ripartito): registrare, non spostare.
    """
    if last_active is None:
        return False
    return (now - last_active) >= timeout


def reset_active(last_active, now: float) -> float:
    """Nuovo `last_active` dopo un evento di voce: monotono (max), niente rewind.

    Eventi in ritardo non riportano indietro il timer; `None` -> `now`.
    """
    if last_active is None:
        return now
    return max(last_active, now)


def find_afk_channel(channels, afk_id):
    """La stanza AFK tra `channels`: prima per id, poi per nome normalizzato.

    `channels`: iterable di voice channels (il wiring filtra per tipo).
    """
    for ch in channels:
        if is_afk_channel(ch, afk_id):
            return ch
    return None


# Ri-ensure rate-limited: al massimo ogni 20 cicli (= 20 × 30s = 10 min),
# non a ogni sweep (niente martellare REST se la stanza resta assente).
REENSURE_EVERY = 20


def reensure_due(disarmed_cycles: int, every: int = REENSURE_EVERY) -> bool:
    """Ogni `every` cicli di disarm, tenta il ri-ensure della stanza AFK
    (cancellata dall'admin → auto-ripristino senza attendere un deploy)."""
    return disarmed_cycles > 0 and disarmed_cycles % every == 0


def should_reset_voice_event(before, after, afk_id) -> bool:
    """True se un evento di voce deve RESETTARE il timer AFK dell'utente.

    Il move effettuato dal bot stesso (prima in una stanza vera, ora nella
    stanza AFK) NON è attività dell'utente → False. Ogni altro cambio
    (uscita da AFK, giunta da fuori, toggle nella stessa stanza, uscita
    da tutte) → True. Se `afk_id` è sconosciuto (falsy) il guard è
    inattivo: sempre True (il sweep è comunque disarmato).

    `before`/`after`: voice state discord.py (member + .channel).
    """
    if not afk_id:
        return True
    a, b = after.channel, before.channel
    moved_into_afk = (
        a is not None and a.id == afk_id
        and b is not None and b.id != afk_id
    )
    return not moved_into_afk


def record_activity(last_active: dict, members, now: float) -> None:
    """Registra l'ora di ingresso per i membri in voce NON ancora tracciati
    (solo chi non ha ancora una entry): a bot ripartito il primo sweep
    REGISTRA, non sposta (timeout completo). Chi ha già una entry non viene
    mai toccato — il reset del timer è solo su eventi di voce reali
    (`reset_active` in `on_voice_state_update`), altrimenti lo sweep
    stesso cancellerebbe i timer e la feature non funzionerebbe mai."""
    for user_id, is_bot, channel in members:
        if is_bot or channel is None:
            continue
        last_active.setdefault(user_id, now)


def plan_sweep(members, afk_id, last_active: dict, now: float, timeout: int) -> list:
    """Chi spostare in AFK al prossimo giro: lista di user_id (str), in ordine.

    `members`: tuple `(user_id, member_bot, channel)` — salta bot, chi non è
    in voce, chi è già in AFK; sposta solo chi ha `needs_move` True (con
    `last_active` popolato: a bot ripartito il primo giro non sposta nessuno).
    """
    to_move = []
    for user_id, is_bot, channel in members:
        if is_bot or channel is None:
            continue
        if is_afk_channel(channel, afk_id):
            continue
        if needs_move(last_active.get(user_id), now, timeout):
            to_move.append(user_id)
    return to_move
