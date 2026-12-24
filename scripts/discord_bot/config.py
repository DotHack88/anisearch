"""Configurazione del bot Discord AniSearch (variabili d'ambiente).

Legge da shell env e dal `.env` della root del repo (stesso file usato
dal backend): `BOT_TOKEN` e `GUILD_ID` possono quindi stare in `.env`,
senza essere esportati a ogni avvio. Le shell env vincono su `.env`.
"""
import os
from pathlib import Path

# .env della root (genitore di scripts/) + scripts/discord_bot/.env (opzionale)
for _env in (
    Path(__file__).resolve().parents[2] / ".env",
    Path(__file__).resolve().parents[0] / ".env",
):
    if _env.exists():
        from dotenv import load_dotenv
        load_dotenv(_env, override=False)

# Credenziali Discord
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
GUILD_ID = os.getenv("GUILD_ID", "")

# Hosting Render: quando HOST_MODE=1/true/yes il bot avvia anche un
# server /health su :8080 (keepalive del piano free Render). Locale:
# assente/false ⇒ bot puro, senza alcun bind di porta.
HOST_MODE = os.getenv("HOST_MODE", "").strip().lower() in ("1", "true", "yes")

# Il bot riutilizza il DB del backend
DATABASE_URL = os.getenv("DATABASE_URL", "")

# Notifiche / frontend
ALERT_WEBHOOK = os.getenv("ALERT_WEBHOOK", "")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173")

# Rito di Passaggio
MIN_PRESENTATION_WORDS = int(os.getenv("MIN_PRESENTATION_WORDS", "3"))
EMBED_COLOR = 0x57F287  # verde AniSearch, già usato nei comandi slash
