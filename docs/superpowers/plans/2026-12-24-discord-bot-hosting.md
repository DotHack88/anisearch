# Plan — Bot Discord 24/7 su Render

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Il bot Discord AniSearch gira sempre online su Render (servizio
`anisearch-bot`), senza dipendere dal PC locale, e si mantiene sveglia col
keepalive GitHub.

**Architecture:** Nuovo `Dockerfile.bot` (solo Python, niente nginx) che
installa i requirements di backend + bot e fa girare
`scripts/discord_bot/main.py`. Lo stesso processo avvia anche un server
HTTP `GET /health` su porta 8080 (uvicorn, in-process, gateato da
`HOST_MODE=1`) che il workflow `render_keepalive.yml` pinga ogni 10 min.
I merge su `main` triggerano il deploy Render.

**Tech Stack:** Python 3.13, discord.py 2.x, uvicorn[standard] (già dipendente
del backend), Docker, Render free tier, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-24-discord-bot-hosting-design.md`

## Global Constraints

- Base image `python:3.13-slim` (coerente col Dockerfile principale).
- Nessun secret in repo: `BOT_TOKEN`, `GUILD_ID`, `DATABASE_URL`,
  `ALERT_WEBHOOK`, `ADMIN_TOKEN`, `JWT_SECRET` vivono solo nel tab
  Environment di Render (valori già nel `.env` locale gitignored).
- `HOST_MODE` non impostato/falso ⇒ comportamento identico a oggi
  (bot puro, zero HTTP): il dev locale non fa più crash se la 8080 è in uso.
- `FRONTEND_URL` su Render = `https://anisearch-eta.vercel.app`
  (default in config.py è `http://localhost:5173`).
- I test nuovi vivono in `scripts/discord_bot/` e girano col venv locale
  (`pytest scripts/discord_bot/`); CI (`backend_tests.yml`) non tocca
  quella cartella: non modificare il workflow di test.

## Review Focus

1. **`HOST_MODE` assente in locale** → il bot parte senza mai tentare la
   bind della 8080: coperto dal Task 1 (`test_host_mode_absent`).
2. **`BOT_TOKEN` vuoto** (shell env vince su `.env` per dotenv
   `override=False`) → exit con messaggio, non traceback: coperto dal
   Task 1 (`test_exit_without_token`).
3. **Porta 8080 occupata in locale** (HOST_MODE=1 ma in uso) → il
   server HTTP non parte, il bot continua a girare senza /health e lo
   dichiara nei log (comportamento codificato nel Task 1; non testato in
   CI, verifica manuale).
4. **Token Discord invalido/revoked** → `bot.start()` solleva, il
   processo esce → Render lo riavvia (crash-loop fino al fix); accettato
   e dichiarato: non gestire in codice.
5. **URL keepalive del bot**: fino a quando il servizio Render non è
   stato creato, `render_keepalive.yml` contiene il nome segnaposto
   `anisearch-bot.onrender.com` — il Task 3 chiede di sostituirlo con il
   nome reale dopo la creazione del servizio.

---

### Task 1: `HOST_MODE` + health endpoint in-process nel bot

**Files:**
- Modify: `scripts/discord_bot/config.py`
- Modify: `scripts/discord_bot/main.py` (solo coda `__main__` + import)
- Test: `scripts/discord_bot/test_host_mode.py` (nuovo)

**Interfaces:**
- Consuma: `config.BOT_TOKEN` (esistente), `bot` (istanza `AniSearchBot`,
  esistente in main.py), `backend` requirements (fastapi/uvicorn già
  installati nel venv locale e nel Dockerfile.bot del Task 2).
- Produce: `config.HOST_MODE: bool` — letto da `HOST_MODE` nell'env
  (verità per `"1"|"true"|"yes"` case-insensitive, altrimenti false).

- [ ] **Step 1: Write the failing tests**

`scripts/discord_bot/test_host_mode.py`:

```python
"""Config HOST_MODE + exit senza token (hosting Render)."""
import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
REPO_ROOT = Path(__file__).resolve().parents[2]

@pytest.mark.parametrize("val,expected", [
    ("1", True), ("true", True), ("YES", True),
    ("0", False), ("", False), ("false", False),
])
def test_host_mode_parse(monkeypatch, val, expected):
    if val:
        monkeypatch.setenv("HOST_MODE", val)
    else:
        monkeypatch.delenv("HOST_MODE", raising=False)
    import config
    importlib.reload(config)
    assert config.HOST_MODE is expected

def test_host_mode_absent(monkeypatch):
    monkeypatch.delenv("HOST_MODE", raising=False)
    import config
    importlib.reload(config)
    assert config.HOST_MODE is False

def test_exit_without_token():
    # La shell env (BOT_TOKEN="") batte il .env locale (dotenv override=False)
    env = {**os.environ, "BOT_TOKEN": "", "GUILD_ID": "0", "HOST_MODE": "0"}
    p = subprocess.run(
        [sys.executable, "scripts/discord_bot/main.py"],
        env=env, capture_output=True, text=True, timeout=60, cwd=REPO_ROOT,
    )
    assert p.returncode != 0
    assert "BOT_TOKEN" in (p.stderr or "") + (p.stdout or "")
```

- [ ] **Step 2: Run tests to verify they fail**

Run (venv locale): `python -m pytest scripts/discord_bot/test_host_mode.py -q`
Expected: `test_host_mode_*` fail (AttributeError su `config.HOST_MODE`);
`test_exit_without_token` PASS già (l'exit c'è oggi) o FAIL se il
subprocess parte il bot — comunque deve PASSare alla fine.

- [ ] **Step 3: Implement `config.HOST_MODE` in `scripts/discord_bot/config.py`**

Dopo il blocco `GUILD_ID`:

```python
# Hosting Render: quando HOST_MODE=1/true/yes il bot avvia anche un
# server /health su :8080 (keepalive piano free). Locale: assente/false
# ⇒ bot puro, senza alcun bind di porta.
HOST_MODE = os.getenv("HOST_MODE", "").strip().lower() in ("1", "true", "yes")
```

- [ ] **Step 4: Riscrivi la coda di `scripts/discord_bot/main.py`**

Import da aggiungere in cima (insieme a quelli già presenti:
`asyncio`, `sys`, `Path`): `import time`, e `from typing import
Optional` (solo se manca già nel file).

Sostituire i `if __name__ == "__main__":` attuali (check token +
`bot.run`) con:

```python
if __name__ == "__main__":
    if not config.BOT_TOKEN:
        raise SystemExit(
            "BOT_TOKEN non impostato. Esegui: "
            "BOT_TOKEN=... GUILD_ID=... python main.py"
        )

    async def _run():
        health: Optional["Server"] = None
        if config.HOST_MODE:
            # Render free tier: senza traffico l'istanza addormenta. /health
            # sul 8080 (ping del workflow render_keepalive.yml) la tiene
            # sveglia. In locale la porta può essere già occupata: in quel
            # caso uvicorn logga l'errore di bind e il bot continua senza
            # l'endpoint, come da contratto HOST_MODE.
            from fastapi import FastAPI

            from uvicorn.config import Config
            from uvicorn.server import Server

            health_app = FastAPI()

            @health_app.get("/health")
            async def _health() -> dict:
                return {"bot_connected": not bot.is_closed, "ts": time.time()}

            health = Server(Config(health_app, host="0.0.0.0", port=8080, log_level="warning"))
            asyncio.get_running_loop().create_task(health.serve())
            print("keepalive: /health in ascolto su :8080")

        async with bot:
            await bot.start(config.BOT_TOKEN)

        # bot.start() ritorna solo alla chiusura del websocket: spegnere il
        # server /health prima di uscire (Render lo considera down).
        if health is not None:
            health.should_exit = True

    asyncio.run(_run())
```

Nota per l'implementatore: `async with bot` esegue `setup_hook`
(sync comandi, schema DB, room) alla login e `close()` alla uscita —
stesso lifecycle di `bot.run()` di oggi ma dentro il loop già aperto,
necessario per far convivere il task uvicorn.

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest scripts/discord_bot/test_host_mode.py scripts/discord_bot/test_logic.py -q`
Expected: tutti PASS (test_logic di regressione, il bot resta importabile).

- [ ] **Step 6: Verifica manuale locale (opzionale ma raccomandata)**

Run: `HOST_MODE=1 BOT_TOKEN=... GUILD_ID=... python scripts/discord_bot/main.py`
poi in un altro terminale: `curl -s http://localhost:8080/health`
Expected: `{"bot_connected": true, "ts": ...}`; i comandi slash
rispondono. Poi CTRL-C: exit pulita. Se la 8080 è occupata: log di
errore bind ma il bot resta funzionante.

- [ ] **Step 7: Commit**

```bash
git add scripts/discord_bot/config.py scripts/discord_bot/main.py scripts/discord_bot/test_host_mode.py
git commit -m "@feat(discord): HOST_MODE + /health su :8080 per il keepalive Render (in-process, opzionale)"
```

---

### Task 2: `Dockerfile.bot`

**Files:**
- Create: `Dockerfile.bot` (root del repo)

**Interfaces:**
- Consuma: `backend/requirements.txt` (già pinna fastapi + uvicorn[standard]
  ==0.30.6), `scripts/discord_bot/requirements.txt` (discord.py, …),
  `scripts/` (main.py, bot modules, assets), `backend/` (importati dal
  bot via sys.path).
- Produce: immagine che esposta `:8080` (health) e fa girare il bot in
  foreground; Render la usa come DockerfilePath del servizio.

- [ ] **Step 1: Write `Dockerfile.bot`**

```dockerfile
# ============================================================
# AniSearch Discord Bot — servizio Render (anisearch-bot)
# ============================================================
# Solo il bot: niente frontend/nginx. Stesso processo che il dev
# usa in locale (python scripts/discord_bot/main.py), ma con
# HOST_MODE=1 che aggiunge /health su :8080 per il keepalive
# del piano free Render.

FROM python:3.13-slim

# curl per il HEALTHCHECK; ca-certificates già in slim.
RUN apt-get update && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dipendenze (layer cachato: cambia solo quando i pin cambiano)
COPY backend/requirements.txt ./requirements_backend.txt
COPY scripts/discord_bot/requirements.txt ./requirements_bot.txt
RUN pip install --no-cache-dir -r requirements_backend.txt -r requirements_bot.txt

# Codice
COPY backend/ ./backend/
COPY scripts/ ./scripts/

# Hosting Render: health endpoint attivo; locale (HOST_MODE assente) no.
ENV HOST_MODE=1
ENV PYTHONUNBUFFERED=1
# I secrets (BOT_TOKEN, GUILD_ID, DATABASE_URL, ALERT_WEBHOOK,
# ADMIN_TOKEN, JWT_SECRET) vivono nel tab Environment di Render, mai qui.

EXPOSE 8080

HEALTHCHECK \
  --interval=30s \
  --timeout=5s \
  --start-period=90s \
  --retries=3 \
  CMD curl -sf http://localhost:8080/health || exit 1

CMD ["python", "scripts/discord_bot/main.py"]
```

- [ ] **Step 2: Verifica build (se Docker disponibile in locale)**

Run: `docker build -f Dockerfile.bot -t anisearch-bot .`
Expected: build pulita. Poi `docker run --rm -e BOT_TOKEN=x -e GUILD_ID=0 anisearch-bot`
Expected: exit con il messaggio `BOT_TOKEN non impostato` (o crash per
token invalido se BOT_TOKEN non vuoto) — dimostra che imports e
runtime sono sani. Se Docker non è disponibile, saltare: Render
rileva il problema al primo deploy (si vede nei log).

- [ ] **Step 3: Commit**

```bash
git add Dockerfile.bot
git commit -m "@feat(discord): Dockerfile.bot per il servizio Render (bot + /health :8080)"
```

---

### Task 3: Keepalive Render esteso al bot

**Files:**
- Modify: `.github/workflows/render_keepalive.yml`

**Interfaces:**
- Consuma: il workflow esistente (ping `anisearch-8jph` ogni 10 min).
- Produce: uno step aggiuntivo "Ping the bot service" che fa `curl` a
  `https://<NOME-SERVIZIO-BOT>.onrender.com/health` con 2 retry (stesso
  pattern del backend). **`<NOME-SERVIZIO-BOT>` va sostituito col nome
  reale dopo il Task 4** (Render assegna `anisearch-<suffix>`, non
  necessariamente `anisearch-bot`).

- [ ] **Step 1: Aggiungere lo step**

Dopo lo step "Ping the Render service" (stesso job `ping`), inserire:

```yaml
      - name: Ping the bot service
        run: |
          for i in 1 2 3; do
            code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 90 \
              "https://ANISEARCH-BOT-REALE.onrender.com/health")
            echo "bot attempt $i => HTTP $code"
            [ "$code" = "200" ] && break
            sleep 10
          done
          [ "$code" = "200" ] || (echo "::error::Bot keep-alive failed" && exit 1)
```

Sostituire `ANISEARCH-BOT-REALE` col nome reale del servizio (Task 4).
Il nome va anche commentato in cima al workflow (una riga) così chi
cambia il servizio lo trova.

- [ ] **Step 2: Commit**

```bash
git add .github/workflows/render_keepalive.yml
git commit -m "@feat(cicd): keepalive ping anche per il servizio Render del bot Discord"
```

---

### Task 4: Merge su `main` + creazione servizio Render

**Files:**
- Nessun file: operazioni git + console Render (manuali).

**Interfaces:**
- Consuma: le commit del Task 1-3 su `feature/discord-bot`.
- Produce: `main` aggiornato (fast-forward) → Render deploya
  `anisearch-bot`.

- [ ] **Step 1: Merge e push**

```bash
git checkout main
git merge --ff-only feature/discord-bot
git push origin main
git checkout feature/discord-bot
```

Expected: `main` avanza fino alla commit del Task 3, zero conflitti
(fast-forward).

- [ ] **Step 2: Creare il servizio Render (dashboard)**

Console Render → New → **Blueprint** (o New → Web Service):
- Repo: stesso repo GitHub (auto-detect)
- Branch: `main`
- Tipo: **Web Service**
- Plan: **Free** (512 MB)
- Root Directory: `/`
- **Dockerfile Path: `Dockerfile.bot`**
- Start Command: lasciare vuoto (il Dockerfile ha la CMD)
- Public Port: **8080**
- Auto-Deploy: attivo (guarda main)
- Environment:
  - `HOST_MODE=1`
  - `BOT_TOKEN`, `GUILD_ID`, `DATABASE_URL`, `ALERT_WEBHOOK`,
    `ADMIN_TOKEN`, `JWT_SECRET` → **copiati dalla console del servizio
    backend `anisearch-8jph`** (stessi valori del `.env` locale;
    `DATABASE_URL` è lo stesso Neon Postgres)
  - `FRONTEND_URL=https://anisearch-eta.vercel.app`

Attenzione: il nome reale assegnato a `anisearch-bot` serve al Task 3
(se il Task 3 è già stato committato col segnaposto, aggiornare l'URL
e fare un altro commit + push).

- [ ] **Step 3: Attendere il deploy**

~1-2 min: la build Docker parte su `main`. I 502 nei primi `curl` sono
la build/deploy in corso (pattern già noto col backend).

---

### Task 5: Verifica online + spegnere il bot locale

**Files:**
- Nessuno.

- [ ] **Step 1: Chiudere il bot locale**

Il processo locale `python scripts/discord_bot/main.py` (se in piedi)
va **terminato PRIMA** della prima accensione Render: due client col
stesso token si scambiano disconnect a vicenda. (Task manager /
`Get-Process python | Where-Object ...` o chiuderlo dalla shell in cui
gira.)

- [ ] **Step 2: Health endpoint**

```bash
curl -s https://<NOME>.onrender.com/health
```
Expected: `{"bot_connected": true, ...}`.

- [ ] **Step 3: Log Render del servizio bot**

Atteso: nessun traceback; riga del boot con la sync dei guild commands
(como `The bot is now run under Discord`/`synced X commands` a seconda
della versione di discord.py). Errori in cima:
`ModuleNotFoundError` → manca COPY (Task 2); `asyncpg`/`OperationalError`
→ `DATABASE_URL` non copiato bene; `PrivilegedIntentsRequired` → gli
intent members/message_content non sono abilitati sul Developer
Portal (già lo erano per il run locale: non dovrebbe succedere).

- [ ] **Step 4: Verifica funzionale su Discord**

Nel server: bot online (non "idle" a singhiozzo), `/nuovo` e
`/annuncia-uscite` rispondono. Poi, a bot locale chiuso, attendere
>15 min e verificare che il bot **resti** online (keepalive in azione)
oppure controllare che il workflow keepalive faccia 200 sul ping del bot.

- [ ] **Step 5: Aggiornare la memoria di progetto** (per il flusso
  futuro: il bot ora ha un host Render; stato su disco effimero →
  reset post-deploy).

---

## Ordine di esecuzione

Task 1 → 2 → 3 → 4 → 5, in sequenza. I Task 1-3 producono le commit
che il Task 4 spinge su main.
