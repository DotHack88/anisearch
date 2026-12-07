"""Immagine + messaggio di benvenuto PINNATI in cima a #📬 Benvenuto.

Stesso pattern di `banners.publish_banner` e `regola.publish_rules`:
una volta, pinnati, idempotente. Ordine di pubblicazione: **PRIMA**
l'immagine, **POI** il messaggio — così, quando qualcuno apre i Pinned,
la foto sta sopra il testo (come fanno i banner di /organizza).

Uso: `publish_welcome(guild, image_path)` dal setup_hook di main.py
(dopo /setup-rooms, quando la stanza #📬 Benvenuto esiste).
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
    """Pubblica (una volta) immagine + messaggio benvenuto, PINNATI, in #📬 Benvenuto.

    Ordine garantito nel flusso del canale: **l'immagine è IN ALTO (sopra) e
    il testo è SOTTO** — l'immagine viene pubblicata PRIMA del testo, quindi
    in ordine cronologico (e di scroll-up) sta al di sopra.

    Auto-riordino: se esiste già una coppia pinnata nell'ordine SBAGLIATO
    (testo sopra immagine, es. post di vecchie versioni) o incompleta, la
    rimuove e ripubblica la coppia nel verso giusto (solo se il file
    immagine esiste). Idempotente quando l'ordine è già corretto.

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
    img_ts = getattr(img_msg, "timestamp", None)
    txt_ts = getattr(txt_msg, "timestamp", None)
    wrong_order = bool(img_msg and txt_msg and img_ts and txt_ts and img_ts > txt_ts)

    has_img = Path(image_path).exists()

    # Caso senza immagine: al più pubblico il testo (una volta), nient'altro.
    if not has_img:
        if txt_msg is None:
            msg = await ch.send(embed=discord.Embed.from_dict(welcome_embed()),
                                reason="Benvenuto AniSearch: testo (pinnato)")
            await msg.pin()
        return {"image_pinned": False, "message_pinned": True}

    # Immagine disponibile: lo stato finale deve essere IMG → TESTO.
    # Se manca uno dei due o l'immagine è PIÙ RECENTE del testo (quindi in
    # basso nel flusso), rimuovo la coppia vecchia e la ripublicco in ordine.
    if not (img_msg and txt_msg and not wrong_order):
        for m in (img_msg, txt_msg):
            if m is not None:
                try:
                    await m.delete(reason="Riordino benvenuto: immagine sopra, testo sotto")
                except Exception:
                    pass
        msg = await ch.send(
            content="",
            file=discord.File(str(image_path), filename=IMAGE_FILENAME),
            reason="Benvenuto AniSearch: immagine (in testa, pinnata)",
        )
        await msg.pin()
        msg = await ch.send(
            embed=discord.Embed.from_dict(welcome_embed()),
            reason="Benvenuto AniSearch: testo (sotto l'immagine, pinnato)",
        )
        await msg.pin()
    return {"image_pinned": True, "message_pinned": True}
