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
from pathlib import Path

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
        self.tree = app_commands.CommandTree(client=self)
        super().__init__(intents=intents, command_prefix="!")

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
async def collega(interaction: app_commands.Interaction, email: str):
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
async def collega_verifica(interaction: app_commands.Interaction, email: str, codice: str):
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
async def stacca(interaction: app_commands.Interaction):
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
async def cerca(interaction: app_commands.Interaction, titolo: str):
    await interaction.response.defer()
    results = await asyncio.to_thread(_SCRAPER.search, titolo, 5)
    embed_dict = logic.build_search_embed(results)
    if results and results[0].get("image"):
        embed_dict["image_url"] = results[0]["image"]
    embed = discord.Embed.from_dict({k: v for k, v in embed_dict.items() if v is not None})
    await interaction.followup.send(embed=embed)


@bot.tree.command(name="guarda", description="Link diretto al video di un episodio")
@app_commands.describe(anime="Titolo dell'anime", episodio="Numero di episodio (default 1)")
@app_commands.guild_only()
async def guarda(interaction: app_commands.Interaction, anime: str, episodio: int = 1):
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
async def nuovo(interaction: app_commands.Interaction):
    prev, cur, titles = _state()
    new_eps = diff_new_episodes(prev, cur)
    embed = logic.new_episodes_embed(new_eps, titles)
    await interaction.response.send_message(embed=discord.Embed.from_dict({k: v for k, v in embed.items() if v is not None}))


if __name__ == "__main__":
    if not config.BOT_TOKEN:
        raise SystemExit("BOT_TOKEN non impostato. Esegui: BOT_TOKEN=... GUILD_ID=... python main.py")
    bot.run(config.BOT_TOKEN)
