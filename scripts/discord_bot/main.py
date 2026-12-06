"""Bot Discord AniSearch — comandi di pairing (Fase 1).

Registra i comandi slash come **guild commands** (visibili subito nel
server, senza attesa di propagazione globale). Ogni comando è un thin
wrapper: la logica di business vive nel backend (`backend.discord_link`)
e in `logic` (funzioni pure).

Per partire serve:
    pip install -r scripts/discord_bot/requirements.txt
    BOT_TOKEN=... GUILD_ID=... DATABASE_URL=... python scripts/discord_bot/main.py
"""
import sys
from pathlib import Path

# Il bot è a parte ma riutilizza il backend: il repo root va sul path.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).parent))  # config, logic

import discord
from discord import app_commands

import config
import logic
from backend import discord_link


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


if __name__ == "__main__":
    if not config.BOT_TOKEN:
        raise SystemExit("BOT_TOKEN non impostato. Esegui: BOT_TOKEN=... GUILD_ID=... python main.py")
    bot.run(config.BOT_TOKEN)
