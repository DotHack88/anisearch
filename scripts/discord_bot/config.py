"""Configurazione del bot Discord AniSearch (variabili d'ambiente)."""
import os

# Credenziali Discord
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
GUILD_ID = os.getenv("GUILD_ID", "")

# Il bot riutilizza il DB del backend
DATABASE_URL = os.getenv("DATABASE_URL", "")

# Notifiche / frontend
ALERT_WEBHOOK = os.getenv("ALERT_WEBHOOK", "")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173")
