"""Pairing Discord<->account AniSearch.

Chi usa Discord (il bot) non ha per default accesso alla watchlist del
sito: la watchlist "dell'account" è la tabella ``Watchlist`` salvata con
``session_id = user.id``. Per collegare l'account Discord a un profilo
AniSearch esiste questo flow, opt-in e reversibile:

1. ``request_discord_code(email)`` emette un codice (token) valido 15 min
   e, se l'infra email (SMTP) è configurata, lo invia via email.
2. ``complete_discord_link(discord_id, email, code)`` conferma: verifica
   che il codice appartenga a ``email`` (niente cross-linking) e sia
   valido, poi salva ``User.discord_id``.
3. ``resolve_user_by_discord`` / ``unlink_discord`` usano il collegamento.

Tutto opera su ``engine`` a call-time (per i test) e riutilizza le
variabili ``SMTP_*`` già usate in ``auth.py``.
"""
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from backend import database
from backend.database import User, DiscordLink

CODE_TTL_MINUTES = 15


def _engine():
    """engine letto a call-time, così i test possono sostituirlo."""
    return database.engine


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _norm_email(email: str) -> str:
    """Normalizza per il confronto: Postgres è case-sensitive su `=` e gli
    spazi residui (copia-incolla) farebbero fallire il match. Le email nel
    DB possono avere casing diverso (es. `Tidus291@…`): lowercase+strip."""
    return email.strip().lower()


def _send_email_smtp(to: str, body: str) -> bool:
    """Invia l'email via SMTP se configurato. Ritorna True se spedita."""
    smtp_host = os.getenv("SMTP_HOST")
    if not smtp_host:
        return False
    import smtplib
    from email.mime.text import MIMEText

    smtp_port = int(os.getenv("SMTP_PORT", 587))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASS", "")
    from_addr = os.getenv("SMTP_FROM", smtp_user)

    msg = MIMEText(body)
    msg["Subject"] = "AniSearch – Collegamento Discord"
    msg["From"] = from_addr
    msg["To"] = to
    try:
        with smtplib.SMTP(smtp_host, smtp_port) as server:
            server.starttls()
            if smtp_user:
                server.login(smtp_user, smtp_pass)
            server.sendmail(from_addr, [to], msg.as_string())
        return True
    except Exception:
        return False


async def request_discord_code(email: str) -> tuple[Optional[str], str]:
    """Emette il codice di collegamento per ``email``.

    Ritorna ``(token, message)``. Se l'email non corrisponde a un utente,
    ``(None, "email non trovata")``. La ricerca è case-insensitive e
    ignora spazi residui (vedi ``_norm_email``).
    """
    email = _norm_email(email)
    token = secrets.token_urlsafe(8)
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=CODE_TTL_MINUTES)).isoformat()
    link = DiscordLink(token=token, user_id="", email=email, expires_at=expires_at)

    async with AsyncSession(_engine()) as s:
        user = (
            await s.exec(select(User).where(func.lower(User.email) == email))
        ).first()
        if not user:
            return None, "email non trovata"
        link.user_id = user.id
        s.add(link)
        await s.commit()

    body = (
        f"Hai richiesto di collegare Discord al tuo account AniSearch.\n\n"
        f"Codice di collegamento (valido {CODE_TTL_MINUTES} minuti):\n\n"
        f"  {token}\n\n"
        f"In Discord esegui /collega-verifica con la tua email e questo codice.\n"
        f"Se non hai richiesto questa operazione, ignora questa email.\n\n"
        f"– Il Team AniSearch"
    )
    sent = _send_email_smtp(email, body)
    if sent:
        return token, "codice inviato"
    if os.getenv("ENVIRONMENT") == "development":
        return token, f"codice: {token} (dev)"
    # SMTP non configurato e non dev: il codice è comunque emesso (lo mostra
    # chi lo sta sviluppando); in produzione va messo SMTP_HOST.
    return token, "codice emesso (SMTP non configurato)"


async def complete_discord_link(discord_id: str, email: str, code: str) -> Optional[str]:
    """Conferma il collegamento. Ritorna l'``user.id`` se valido, else None."""
    email = _norm_email(email)
    now_iso = _utc_now_iso()
    async with AsyncSession(_engine()) as s:
        link = (
            (await s.exec(select(DiscordLink).where(DiscordLink.token == code)))
        ).first()
        if not link:
            return None
        # Il codice deve appartenere all'email specificata e non essere scaduto.
        # link.email è normalizzato alla creazione, confronto su normalizzato.
        if link.email != email or link.expires_at < now_iso:
            await s.delete(link)
            await s.commit()
            return None

        user = (await s.exec(select(User).where(User.id == link.user_id))).first()
        if not user:
            await s.delete(link)
            await s.commit()
            return None
        user_id = user.id  # catturato prima del commit (expire_on_commit)
        user.discord_id = discord_id
        s.add(user)
        await s.delete(link)
        await s.commit()
        return user_id


async def resolve_user_by_discord(discord_id: str) -> Optional[dict]:
    """Ritorna ``{"id","username","email"}`` dell'utente collegato a Discord, else None."""
    async with AsyncSession(_engine()) as s:
        user = (await s.exec(select(User).where(User.discord_id == discord_id))).first()
        if not user:
            return None
        return {"id": user.id, "username": user.username, "email": user.email}


async def unlink_discord(discord_id: str) -> bool:
    """Azzera ``User.discord_id``. Ritorna True se l'utente era collegato."""
    async with AsyncSession(_engine()) as s:
        user = (await s.exec(select(User).where(User.discord_id == discord_id))).first()
        if not user or not user.discord_id:
            return False
        user.discord_id = None
        s.add(user)
        await s.commit()
        return True
