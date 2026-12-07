"""Smoke test live del bot (da lanciare solo a token+GUILD_ID a disposizione).

Verifica che il bot: (1) fa login, (2) sincronizza i comandi slash sul
server, (3) li elenca. Esce subito dopo (niente loop infinito).

Uso:
    set BOT_TOKEN=... && set GUILD_ID=...
    python scripts/discord_bot/smoke_test.py
"""
import asyncio
import sys
from pathlib import Path

# I print contengono emoji: forza UTF-8 (la console Windows usa cp1252 se redirect)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).parent))

# config legge .env del repo (fallback) e le shell env (precedenza).
import config

TOKEN = config.BOT_TOKEN
GUILD_ID = config.GUILD_ID

if not TOKEN or not GUILD_ID:
    sys.exit("Manca BOT_TOKEN e/o GUILD_ID. Mettili in .env (root del repo) "
             "oppure nella shell:\n  set BOT_TOKEN=... && set GUILD_ID=...\n"
             "poi: python scripts/discord_bot/smoke_test.py")

import discord
from discord import app_commands


async def main():
    intents = discord.Intents.default()
    client = discord.Client(intents=intents)
    tree = app_commands.CommandTree(client=client)

    # Registra i comandi (importa main per gli @bot.tree.command, poi copia
    # quelli del tree di main nel nostro)
    import main  # registra i comandi su main.bot.tree
    for cmd in list(main.bot.tree.get_commands(guild=None)):
        tree.add_command(cmd)

    await client.login(TOKEN)
    guild = discord.Object(id=int(GUILD_ID))
    tree.copy_global_to(guild=guild)
    synced = await tree.sync(guild=guild)
    print(f"✅ Login ok come {client.user}")
    print(f"✅ Sincronizzati {len(synced)} comandi slash sul server {GUILD_ID}:")
    for c in synced:
        print(f"   /{c.name}  {c.description or ''}")
    await client.close()
    print("👋 Disconnesso. Smoke test completato.")


if __name__ == "__main__":
    asyncio.run(main())
