"""Bot Discord AniSearch — comandi di pairing (Fase 1).

Registra i comandi slash come **guild commands** (visibili subito nel
server, senza attesa di propagazione globale). Ogni comando è un thin
wrapper: la logica di business vive nel backend (`backend.discord_link`)
e in `logic` (funzioni pure).

Per partire serve:
    pip install -r scripts/discord_bot/requirements.txt
    BOT_TOKEN=... GUILD_ID=... DATABASE_URL=... python scripts/discord_bot/main.py
"""
import asyncio
import json
import sys
from pathlib import Path

# I log usano emoji: se stdout è redirect (service, log file) la console
# Windows usa cp1252 e crasha. Forza UTF-8 con fallback.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# Il bot è a parte ma riutilizza il backend: il repo root va sul path.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).parent))  # config, logic

import discord
from discord import app_commands

import config
import logic
from backend import discord_link
from backend.database import AnimeDatabase
from backend.scraper import AnimeWorldScraper
from scripts.monitor_episodes import diff_new_episodes

_SCRAPER = AnimeWorldScraper()
_DB = AnimeDatabase()
# Path di scripts/monitor_state.json (scritto dal monitor del Task 2)
_STATE_FILE = Path(__file__).resolve().parents[1] / "monitor_state.json"


class AniSearchBot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        # Prima super(): il CommandTree serve client.http (setup in Client.__init__)
        super().__init__(intents=intents, command_prefix="!")
        self.tree = app_commands.CommandTree(client=self)

    async def setup_hook(self):
        # Trasforma i comandi del tree in guild commands e li sincronizza.
        guild = discord.Object(id=int(config.GUILD_ID))
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        print(f"✅ Bot pronto. Comandi registrati come guild commands su {config.GUILD_ID}")


bot = AniSearchBot()


@bot.tree.command(name="collega", description="Richiedi il codice per collegare Discord al tuo account AniSearch")
@app_commands.describe(email="La tua email AniSearch")
@app_commands.guild_only()
async def collega(interaction: discord.Interaction, email: str):
    token, message = await discord_link.request_discord_code(email)
    # In dev (SMTP non configurato) `message` contiene il codice; lo mostro
    # in modo effimero così lo leggo. In produzione arriva per email.
    if token is None:
        await interaction.response.send_message(f"❌ {message}", ephemeral=True)
    else:
        await interaction.response.send_message(f"🔗 {message}", ephemeral=True)


@bot.tree.command(name="collega-verifica", description="Completa il collegamento con il codice ricevuto per email")
@app_commands.describe(email="La tua email AniSearch", codice="Il codice di collegamento (6-8 char)")
@app_commands.guild_only()
async def collega_verifica(interaction: discord.Interaction, email: str, codice: str):
    discord_id = logic.resolve_user_id(interaction.user)
    user_id = await discord_link.complete_discord_link(discord_id, email, codice)
    if user_id:
        await interaction.response.send_message(
            f"✅ Discord collegato al tuo account AniSearch. Ora /watchlist e /guarda sono tuoi.",
            ephemeral=True,
        )
    else:
        await interaction.response.send_message(
            "❌ Codice non valido o scaduto. Ricontrolla, o riprova /collega.",
            ephemeral=True,
        )


@bot.tree.command(name="stacca", description="Togli il collegamento Discord dal tuo account AniSearch")
@app_commands.guild_only()
async def stacca(interaction: discord.Interaction):
    discord_id = logic.resolve_user_id(interaction.user)
    ok = await discord_link.unlink_discord(discord_id)
    if ok:
        await interaction.response.send_message("✅ Discord staccato dal tuo account.", ephemeral=True)
    else:
        await interaction.response.send_message("Non c'era un account collegato a questo Discord.", ephemeral=True)


def _state():
    """Leggi lo state del monitor (wrapper {prev,cur,titles}). Robusto ai formati."""
    if not _STATE_FILE.exists():
        return {}, {}, {}
    try:
        data = json.loads(_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}, {}, {}
    if isinstance(data, dict) and "cur" in data:
        return data.get("prev") or {}, data.get("cur") or {}, data.get("titles") or {}
    # legacy flat {id: {...}} -> tutto in cur, nessun prev
    return {}, data, {}


@bot.tree.command(name="cerca", description="Cerca un anime sul catalogo")
@app_commands.describe(titolo="Il titolo da cercare")
@app_commands.guild_only()
async def cerca(interaction: discord.Interaction, titolo: str):
    await interaction.response.defer()
    results = await asyncio.to_thread(_SCRAPER.search, titolo, 5)
    embed_dict = logic.build_search_embed(results)
    embed = discord.Embed.from_dict({k: v for k, v in embed_dict.items() if v is not None})
    if results and results[0].get("image"):
        embed.set_thumbnail(url=results[0]["image"])
    await interaction.followup.send(embed=embed)


@bot.tree.command(name="guarda", description="Link diretto al video di un episodio")
@app_commands.describe(anime="Titolo dell'anime", episodio="Numero di episodio (default 1)")
@app_commands.guild_only()
async def guarda(interaction: discord.Interaction, anime: str, episodio: int = 1):
    await interaction.response.defer()
    try:
        results = await asyncio.to_thread(_SCRAPER.search, anime, 5)
        if not results:
            await interaction.followup.send(f"❌ Nessun anime trovato per «{anime}».", ephemeral=True)
            return
        first = results[0]
        detail = await asyncio.to_thread(_SCRAPER.get_anime_detail, first["url"])
        eps = detail.get("episodes", [])
        # cerca l'episodio per numero (campi "number" dell'parser, o index)
        ep = None
        for e in eps:
            num = str(e.get("number", "")).strip()
            if num == str(episodio):
                ep = e
                break
        if ep is None:
            await interaction.followup.send(
                f"❌ Episodio {episodio} non trovato per «{first.get('title')}».",
                ephemeral=True,
            )
            return
        video_url = await logic.resolve_video_url(_DB, _SCRAPER, ep)
        if not video_url:
            await interaction.followup.send(
                "⚠️ Non sono riuscito a risolvere l'URL del video (scraping fallito o link scaduto).",
                ephemeral=True,
            )
            return
        e = discord.Embed(
            title=f"▶ {first.get('title')} — ep {ep.get('number', episodio)}",
            url=video_url,
            description=f"Apri il video diretto (mp4/m3u8):\n{video_url}",
            color=0x57F287,
        )
        if first.get("image"):
            e.set_image(first["image"])
        await interaction.followup.send(embed=e, ephemeral=True)
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore su /guarda: {str(exc)[:200]}", ephemeral=True)


@bot.tree.command(name="nuovo", description="Anime con nuovi episodi (da ultimo check del monitor)")
@app_commands.guild_only()
async def nuovo(interaction: discord.Interaction):
    prev, cur, titles = _state()
    new_eps = diff_new_episodes(prev, cur)
    embed = logic.new_episodes_embed(new_eps, titles)
    await interaction.response.send_message(embed=discord.Embed.from_dict({k: v for k, v in embed.items() if v is not None}))


# ---- Watchlist (account-based, opt-in via /collega) ----
_UNLINKED = "❌ Prima collega Discord: esegui /collega, poi /collega-verifica."


async def _require_user(interaction):
    """L'utente AniSearch collegato a questo Discord (o None se non collegato)."""
    discord_id = logic.resolve_user_id(interaction.user)
    return await discord_link.resolve_user_by_discord(discord_id)


async def _ensure_anime(result: dict) -> None:
    """Upsert una riga Anime minima (id/title/url/image) per il risultato.

    La tabella Watchlist ha FK su Anime.id: su un DB fresco (o se lo scraper
    restituisce uno slug non ancora indicizzato) l'inserimento di una
    watchlist fallirebbe per FK (Postgres) o resterebbe invisibile (SQLite,
    join interno). `add_batch(mode='ignore')` crea la riga se manca.
    """
    await _DB.add_batch([result], mode="ignore")


_watchlist = app_commands.Group(name="watchlist", description="La tua watchlist AniSearch (per account)")


@_watchlist.command(name="add", description="Aggiungi un anime alla tua watchlist")
@app_commands.describe(anime="Titolo dell'anime da aggiungere")
@app_commands.guild_only()
async def watchlist_add(interaction: discord.Interaction, anime: str):
    user = await _require_user(interaction)
    if not user:
        await interaction.response.send_message(_UNLINKED, ephemeral=True)
        return
    await interaction.response.defer()
    results = await asyncio.to_thread(_SCRAPER.search, anime, 5)
    if not results:
        await interaction.followup.send(f"❌ Nessun anime trovato per «{anime}».", ephemeral=True)
        return
    first = results[0]
    await _ensure_anime(first)
    await _DB.save_watchlist(user["id"], first["id"])
    await interaction.followup.send(f"✅ Aggiunto **{first.get('title') or first['id']}** alla tua watchlist.")


@_watchlist.command(name="remove", description="Rimuovi un anime dalla tua watchlist")
@app_commands.describe(anime="Titolo dell'anime da rimuovere")
@app_commands.guild_only()
async def watchlist_remove(interaction: discord.Interaction, anime: str):
    user = await _require_user(interaction)
    if not user:
        await interaction.response.send_message(_UNLINKED, ephemeral=True)
        return
    await interaction.response.defer()
    results = await asyncio.to_thread(_SCRAPER.search, anime, 5)
    if not results:
        await interaction.followup.send(f"❌ Nessun anime trovato per «{anime}».", ephemeral=True)
        return
    first = results[0]
    await _DB.remove_watchlist(user["id"], first["id"])
    await interaction.followup.send(f"✅ Rimosso **{first.get('title') or first['id']}** dalla tua watchlist.")


@_watchlist.command(name="list", description="La tua watchlist AniSearch")
@app_commands.guild_only()
async def watchlist_list(interaction: discord.Interaction):
    user = await _require_user(interaction)
    if not user:
        await interaction.response.send_message(_UNLINKED, ephemeral=True)
        return
    await interaction.response.defer()
    items = await _DB.get_watchlist(user["id"])
    embed = logic.build_watchlist_embed(items)
    await interaction.followup.send(embed=discord.Embed.from_dict({k: v for k, v in embed.items() if v is not None}))


bot.tree.add_command(_watchlist)


@bot.tree.command(name="condividi", description="Pubblica la tua watchlist in un canale")
@app_commands.describe(canale="Nome del canale di destinazione (default: #watchlist)")
@app_commands.guild_only()
async def condividi(interaction: discord.Interaction, canale: str = "watchlist"):
    user = await _require_user(interaction)
    if not user:
        await interaction.response.send_message(_UNLINKED, ephemeral=True)
        return
    items = await _DB.get_watchlist(user["id"])
    embed = logic.build_share_embed(items, user["username"])
    payload = discord.Embed.from_dict({k: v for k, v in embed.items() if v is not None})

    target = None
    for c in interaction.guild.text_channels:
        if c.name in (canale, f"#{canale}"):
            target = c
            break
    if target:
        await target.send(embed=payload)
        await interaction.response.send_message(f"✅ Watchlist pubblicata su **#{target.name}**.", ephemeral=True)
    else:
        await interaction.response.send_message(f"⚠️ Canale «{canale}» non trovato, la pubblico qui.", ephemeral=True)
        await interaction.followup.send(embed=payload)


if __name__ == "__main__":
    if not config.BOT_TOKEN:
        raise SystemExit("BOT_TOKEN non impostato. Esegui: BOT_TOKEN=... GUILD_ID=... python main.py")
    bot.run(config.BOT_TOKEN)
