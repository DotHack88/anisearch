"""Immagine + messaggio di benvenuto PINNATI in cima a #📬 Benvenuto.

Contratto Pinned (2026-12-22): la lista Pinned di Discord mette in cima il
pin PIÙ RECENTE. Questo modulo si occupa SOLO di garantire che la coppia
(immagine welcome.png + embed di benvenuto) esista e sia pinnata, in
ordine di flusso immagine-PRIMA/testo-DOPO. L'ordine "immagini in cima a
tutta la lista Pinned" (banner di sezione, regole, testi...) è compito
di `pinned.ensure_images_on_top`, eseguito al boot del bot.

Uso: `publish_welcome(guild, image_path)` dal setup_hook di main.py.
Testabile senza client (vedi test_welcome.py).
"""
from pathlib import Path

import discord

from config import EMBED_COLOR

IMAGE_FILENAME = "welcome.png"
WELCOME_TITLE = "⛩️ Benvenuto su AniSearch"


def welcome_embed() -> dict:
    """Embed del messaggio di benvenuto (testo pinnato sotto l'immagine)."""
    return {
        "title": WELCOME_TITLE,
        "description": (
            "🍥 Il rito di passaggio: leggi le regole in `#📜 Regole` e premi ✅, "
            "poi presentati qui — nome + l'anime della tua vita — e sbloccherai "
            "le stanze a sigillo. Le uscite arrivano in `#🔔 Notifiche`. "
            "Inizia la maratona! 🎬"
        ),
        "color": EMBED_COLOR,
        "footer": {"text": "AniSearch · Rito di Passaggio"},
    }


def _find_welcome_channel(channels: list):
    from sections import norm_name
    return next((c for c in channels if norm_name(c.name) == "benvenuto"), None)


async def publish_welcome(guild, image_path: Path) -> dict:
    """Pubblica (una volta) immagine + messaggio benvenuto, PINNATI, in
    #📬 Benvenuto (immagine PRIMA nel flusso, testo DOPO). Idempotente:
    se la coppia è già pinnata non rispedisce niente.

    Ritorna {"image_pinned", "message_pinned"} — False se la stanza manca
    (/setup-rooms ancora da fare); "image_pinned" False anche se il file
    immagine non c'è.
    """
    channels = list(guild.text_channels)
    if not channels:
        channels = [c for c in await guild.fetch_channels() if c.type == discord.ChannelType.text]
    ch = _find_welcome_channel(channels)
    if ch is None:
        return {"image_pinned": False, "message_pinned": False}

    pins = await ch.pins(limit=50)
    img_msg = next((m for m in pins if any(att.filename == IMAGE_FILENAME for att in m.attachments)), None)
    txt_msg = next((m for m in pins if any(getattr(e, "title", None) == WELCOME_TITLE for e in m.embeds)), None)

    # Caso senza immagine: al più pubblico il testo (una volta), nient'altro.
    # (discord.py: send() non accetta `reason` — l'audit log è solo per le
    #  operazioni su canali/ruoli, non per i nuovi messaggi.)
    if not Path(image_path).exists():
        if txt_msg is None:
            msg = await ch.send(embed=discord.Embed.from_dict(welcome_embed()))
            await msg.pin()
        return {"image_pinned": False, "message_pinned": True}

    if img_msg is None or txt_msg is None:
        # Coppia incompleta: cancello i frammenti e ripubblica la coppia
        # intera (immagine IN ALTO nel flusso). L'ordine "immagine in cima
        # alla Pinned" lo garantisce pinned.ensure_images_on_top al boot.
        for m in (img_msg, txt_msg):
            if m is not None:
                try:
                    await m.delete()
                except Exception:
                    pass
        img_msg = await ch.send(
            content="",
            file=discord.File(str(image_path), filename=IMAGE_FILENAME),
        )
        txt_msg = await ch.send(
            embed=discord.Embed.from_dict(welcome_embed()),
        )
        await txt_msg.pin()
        await img_msg.pin()
        return {"image_pinned": True, "message_pinned": True}

    # Coppia completa e pinnata: nient'altro da fare (idempotenza).
    return {"image_pinned": True, "message_pinned": True}
