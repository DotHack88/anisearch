# Design — Bot Discord AniSearch 24/7 su Render

Data: 2026-12-24 · Branch di lavoro: `feature/discord-bot` → merge su `main`

## Intent

Tenere il bot Discord (comandi slash, rito di passaggio, ticket, lobby vocale,
banner pinnati) sempre online, senza dipendere dal PC locale del dev.
Oggi gira solo via `python scripts/discord_bot/main.py` con token in `.env`.

## Approaches

| # | Opzione | Esito |
|---|---------|-------|
| A | **Render, secondo servizio `anisearch-bot`** | **Scelta.** Stesso repo/team del backend (`anisearch-8jph`), log+env già noti, deploy automatico su push a main. Piano free → keepalive necessario (si riuscirà il ping di `render_keepalive.yml`). |
| B | Vercel Daemons (beta) | 24/7 su Vercel, ma beta per worker WS long-running; meno collaudato di Render per websocket Discord aperti per ore. |
| C | Locale (NSSM/schedulatore) | Non è 24/7: scende a PC spento. Scartata. |

## Design (opzione A)

### 1. Merge su main

`main` ⊂ `feature/discord-bot` (fast-forward, zero conflitti) → merge FF.
Il servizio Render del bot **guarda `main`** (come il backend attuale); la
branch resta il posto dove si sviluppa, poi si mergea.

### 2. Nuovo `Dockerfile.bot`

- Base `python:3.13-slim` (come il Dockerfile principale, meno nginx).
- Installa `backend/requirements.txt` (già include `uvicorn[standard]==0.30.6`)
  + `scripts/discord_bot/requirements.txt` (discord.py, python-dotenv, …).
- Copia `backend/`, `scripts/`, `run_backend.py`-like non serve: il solo entry
  è il bot.
- CMD: `python scripts/discord_bot/main.py` con la piccola modifica sotto.

### 3. Keepalive: health endpoint nel processo del bot

Il free tier di Render addormenta senza traffico. Nel processo del bot si fa
girare **entrambi**: il client Discord e un server HTTP su porta 8080 (uvicorn
con FastAPI già dipendente del backend) che risponde `/health` → 200.
Due processi non serve: un asyncio event loop basta (uvicorn task +
`bot.run()` sono entrambi coroutine-friendly; se necessario, il server HTTP
gira come task parallela nello stesso loop).

`render_keepalive.yml` esteso: oltre al ping di `/api/status` del backend,
ping `https://anisearch-bot.onrender.com/health` ogni 10 min (stesso job,
stessa cadenza, secondo URL — o secondo job; decisione: stesso job,
sequenza di due ping, così un solo run fa da watchdog per entrambi).

### 4. Env su Render (tab Environment del nuovo servizio)

| Variabile | Da dove |
|-----------|---------|
| `BOT_TOKEN` | `.env` locale (token Developer Portal) |
| `GUILD_ID` | `.env` locale |
| `DATABASE_URL` | stesso Neon Postgres del backend (`anisearch-8jph`) |
| `ALERT_WEBHOOK` (opz.) | `.env.monitor.example` / secrets GitHub |
| `FRONTEND_URL` | `https://anisearch-eta.vercel.app` |
| `ADMIN_TOKEN`, `JWT_SECRET` | quelli già sul servizio backend (import backend/discord_link) |

Nessun secret committato: solo nell'env management di Render.
(`.env` è gitignored; i valori si copiano una tantum dalla console.)

### 5. Trade-off accettati (disk effimero)

I file di stato `scripts/monitor_state.json` (diff episodi), lo stato del rito
e dei ticket sono su volume disco del container: **spariscono a ogni deploy**
del bot. Conseguenze:

- `monitor_state.json` → la prima diff post-deploy tratta tutto come "nuovo"
  → un /annuncia-uscite doppiato subito dopo il deploy. Accettabile (si fa il
  digest a mano via comando slash, non in cron).
- Stato rito/tickets → le sessioni in corso si resettano al deploy. Raro:
  i deploy del bot sono rari rispetto alla vita del rito.

Se diventa problema: persistire lo stato su Neon (tabella `bot_state`), ma
fuori scope qui — si valuta dopo.

### 6. Verifica

- `curl https://anisearch-bot.onrender.com/health` → 200.
- Log Render del servizio: bot connesso, guild commands sincronizzati
  (stessa riga che si vede in locale), nessuna eccezione al boot.
- Nel server Discord: bot **online**, `/nuovo` e `/annuncia-uscite` rispondono.
- Spegne il bot locale: il bot di Render resta in piedi (verifica che il
  vecchio processo locale sia chiuso prima della prima accensione, altrimenti
  i due client con lo stesso token si disconnesso a vicenda).

## Non-goals

- Stato persistente su Neon (valutato in §5).
- Cron in-process per `annuncia-uscite` (resta comando slash manuale, come
  oggi).
- Cambiare la branch protetta del bot: `feature/discord-bot` resta la
  branch di sviluppo, main è il trigger di deploy.
