"""Helper condiviso: tenere le immagini PINNATE in cima alla lista Pinned
di un canale.

Discord ordina la lista Pinned con il più RECENTE pinnato in CIMA. Qui il
pin più recente NON è leggibile (discord.py non popola `Message.pinned_at`:
il payload REST `/pins` non lo include e nessuna chiamata lo setta), quindi
non possiamo decidere "l'immagine è già in cima?" confrontando i
pinned_at. Usiamo invece l'unico segnale affidabile:

  - Nessun pin immagine            -> nient'altro da fare.
  - Solo pin immagine (niente testo) -> le immagini sono già per forza in
    cima -> no-op (niente spam di unpin/pin a ogni avvio).
  - Coesistono immagine E testo    -> non sappiamo se l'immagine sta sopra
    o sotto: ri-piniamo TUTTE le immagini per ULTIME (unpin+pin, che
    aggiorna il pinned_at lato Discord). L'ordine relativo tra le immagini
    si preserva ri-pinnando dalla più bassa alla più alta.

È auto-riparante: se qualcuno pinnasse un testo dopo le immagini, al
prossimo avvio le immagini tornerebbero sopra.

Uso: `ensure_images_on_top(client, guild_id)` nel `setup_hook` di main.py
(dopo i publish di benvenuto/regole/banner). Testabile senza client
(vedi test_pinned.py).
"""
import logging

logger = logging.getLogger(__name__)

# Discord ne tiene ~50 per canale
PIN_LIMIT = 50


def _is_image_msg(m) -> bool:
    """Messaggio pinnato che contiene un'immagine: ha allegati."""
    try:
        return bool(list(m.attachments))
    except Exception:
        return False


async def keep_images_on_top(channel, limit: int = PIN_LIMIT) -> dict:
    """Garantisce che le immagini pinnate di `channel` stiano in CIMA alla
    lista Pinned (sopra a qualunque pin di testo).

    `channel.pins()` restituisce i pin dall'ULTIMO pinnato (cima) in giù.
    Ritorna {"images_on_top": n_immagini, "re_pinned": n_riordini}.
    """
    pins = list(await channel.pins(limit=limit))
    images = [m for m in pins if _is_image_msg(m)]
    texts = [m for m in pins if not _is_image_msg(m)]

    if not images or not texts:
        # o niente immagini, o solo immagini (già in cima): niente da fare.
        return {"images_on_top": len(images), "re_pinned": 0}

    # Coesistono testo e immagine: ri-piniamo le immagini per ULTIME.
    # `images` è nell'ordine della lista Pinned (cima->basso), quindi
    # images[0] è la più in alto. Per preservarne l'ordine ri-piniamo
    # dall'ultima (più in basso) alla prima (più in alto): l'immagine più
    # alta è la ULTIMA a ri-pinarsi -> resta in cima.
    re_pinned = 0
    for img in reversed(images):
        try:
            await img.unpin(reason="Ordine Pinned: immagine sopra ogni cosa")
            await img.pin(reason="Ordine Pinned: immagine sopra ogni cosa")
            re_pinned += 1
        except Exception as exc:  # permessi / limite pin: salta senza far cadere il boot
            logger.warning(f"Re-pin immagine fallito: {exc}")
    return {"images_on_top": len(images), "re_pinned": re_pinned}


async def ensure_images_on_top(client, guild_id: int) -> dict:
    """All'avvio del bot: su OGNI canale testuale della guild, le immagini
    pinnate restano in cima (benvenuto + banner di sezione + qualunque
    altro pin immagine). Chiamare nel `setup_hook`, dopo i singoli publish.

    `client`: il client Discord (serve a fetchare la guild e i canali).
    Ritorna il report {channel_id: keep_images_on_top}.
    """
    import discord
    guild = await client.fetch_guild(int(guild_id))
    # `fetch_guild` restituisce una guild "parziale" (canali in cache vuoti):
    # uso fetch_channels() (REST), come fa _ensure_lobby.
    channels = [c for c in await guild.fetch_channels()
                if c.type == discord.ChannelType.text]
    report = {}
    for ch in channels:
        try:
            report[str(ch.id)] = await keep_images_on_top(ch)
        except Exception as exc:
            logger.warning(f"ensure_images_on_top: canale {getattr(ch, 'id', '?')} -> {exc}")
    return report
