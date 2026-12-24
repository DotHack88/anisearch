# Discord Bot + Notifiche — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Portare AniSearch su Discord: notifica webhook (nuovi episodi, stato monitor, errori scraper) e bot con comandi slash (`/cerca`, `/watchlist`, `/condividi`, `/guarda`, `/nuovo`, `/collega`, `/stacca`), con watchlist legata all'account (opt-in, reversibile) senza toccare il sito.

**Architecture:** Il bot è un processo Python a parte (stesso pattern del monitor: importa `backend.scraper` e `backend.database`) che legge lo stesso DB del backend. I comandi sono thin wrapper su **funzioni pure** in `scripts/discord_bot/logic.py` (costruzione embed, risoluzione utente, diff episodi) — quelle si testano senza un client Discord. Il pairing Discord↔account vive in `backend/discord_link.py` (funzioni su DB + SMTP, riutilizza l'infra email di `auth.py`).

**Tech Stack:** Python, `discord.py` 2.x, SQLModel/async (già in progetto), FastAPI (già in progetto), requests.

**Spec:** `docs/superpowers/specs/2026-12-06-discord-integration-design.md`

## Global Constraints

- **Opt-in e reversibile**: Discord non è imposto; chi non collega usa il sito come oggi. Ogni funzione Discord deve essere disattivabile senza toccare il sito.
- **Nessuna migrazione della watchlist del browser**: la lista dell'account si salva in `Watchlist` con `session_id = user.id` (UUID, formato già valido `^[a-zA-Z0-9\-]{5,64}$`). Le righe del browser (cookie) restano intatte.
- **Discord = canale opzionale**: la logica di business (pairing, watchlist, diff episodi) vive in moduli testabili su DB, non nel client Discord.
- **Comandi slash del server** (guild), non globali.
- **Libreria**: `discord.py` 2.x (scelta del builder, default).
- **Commit style**: prefixo `@feat(discord):` / `@fix(discord):` come nei commit recenti.
- **DB di test**: SQLite in-memory (`aiosqlite`) con `SQLModel.metadata.create_all`, come in `backend/tests`.
- **`DiscordLink`** è una nuova tabella minima (token PK, user_id, email, expires_at) — reversibile (drop).

## Review Focus

Input/failure modes che il design implica ma nessun test esplicito copre — i più probabili a mordere, per prima. Ogni riga ottiene il suo test in chi possiede il codice.

1. **Pairing: codice di un altro email** — `complete_discord_link(discord_id, email_A, code_di_B)` deve rifiutare (nessun cross-linking di watchlist). Test in Task 1.
2. **Codice scaduto** — `complete_discord_link` dopo la scadenza → rifiuto, token eliminato. Test in Task 1.
3. **Idempotenza watchlist** — `save_watchlist(user.id, anime)` due volte → una riga (upsert), non duplicato. Test in Task 5 (usa `db.save_watchlist` esistente; un test che chiama due volte e conta le righe).
4. **`/guarda` con `video_url` mancante/scaduto** — se `Episode.video_url` è vuoto, re-risolve via scraper; se lo scraper fallisce, risponde con messaggio di errore, non traceback. Test in Task 4 (mock scraper).
5. **`/nuovo` su state vecchio (solo conteggi)** — state formato legacy `{id: count}` (niente `ep_ids`) → non crasha, restituisce "nessun dato su nuovi episodi". Test in Task 2.

---

### Task 1: Pairing Discord↔account in backend (`backend/discord_link.py`)

**Files:**
- Create: `backend/discord_link.py`
- Create: `backend/tests/test_discord_link.py`
- Modify: `backend/database.py` (aggiungi classe `DiscordLink` dopo `PasswordReset`, ~line 131)

**Interfaces:**
- Produces (usati da Task 3):
  - `request_discord_code(email: str) -> tuple[Optional[str], str]` — cerca `User` per email; se non esiste o senza email, `(None, "email non trovata")`. Altrimenti genera `token` (secrets.token_urlsafe(8)), salva `DiscordLink`, invia via SMTP se `SMTP_HOST` è set (come in `auth.py:240-268`), e restituisce `(token, "codice inviato")`. In `ENVIRONMENT=development` senza SMTP, restituisce `(token, "codice: <token> (dev)")`.
  - `complete_discord_link(discord_id: str, email: str, code: str) -> Optional[str]` — cerca `DiscordLink` valido (token == code, email == email dell'utente, non scaduto); se valido salva `User.discord_id = discord_id` e elimina il token, restituisce `user.id`. Altrimenti `None`.
  - `resolve_user_by_discord(discord_id: str) -> Optional[dict]` — `User` con `discord_id` → `{"id", "username", "email"}`.
  - `unlink_discord(discord_id: str) -> bool` — azzera `User.discord_id`, `True` se c'era.
- Consumes: `backend.database.engine`, `User`, `DiscordLink` (nuova).

- [ ] **Step 1: Scrivi la classe `DiscordLink` in `backend/database.py`**

Dopo `PasswordReset` (~line 131):

```python
class DiscordLink(SQLModel, table=True):
    token: str = Field(primary_key=True)
    user_id: str = Field(foreign_key="user.id", index=True)
    email: str = Field(index=True)
    expires_at: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
```

- [ ] **Step 2: Scrivi il test `backend/tests/test_discord_link.py`**

Test su DB SQLite in-memory. Helper per creare utente + link. Copia il setup di DB di test da `backend/tests` (engine aiosqlite in-memory + `SQLModel.metadata.create_all`). Copertura:
- `test_complete_link_success`: utente con email; `request_discord_code(email)` → token; `complete_discord_link("discord-123", email, token)` == `user.id`; `resolve_user_by_discord("discord-123")` restituisce quell'utente.
- `test_complete_link_wrong_email_rejected` (Review Focus #1): token emesso per `emailA`; `complete_discord_link("d-1", "emailB", token)` → `None` (e `resolve_user_by_discord("d-1")` resta `None`).
- `test_complete_link_expired_rejected` (Review Focus #2): crea `DiscordLink` con `expires_at` nel passato; `complete_discord_link(...)` → `None`.
- `test_unlink`: dopo link, `unlink_discord("d-1")` → `True`; `resolve_user_by_discord("d-1")` → `None`.
- `test_request_code_unknown_email`: `request_discord_code("nessuno@example.com")` → `(None, ...)`.

- [ ] **Step 3: Fai fallire i test**

Run: `pytest backend/tests/test_discord_link.py -v`
Expected: FAIL (moduli `request_discord_code` ecc. non definiti / tabella assente).

- [ ] **Step 4: Implementa `backend/discord_link.py`**

Funzioni asincrone che usano `engine` + `select`. SMTP: copia il blocco di invio da `auth.py:240-268` (stesso env `SMTP_HOST/PORT/USER/PASS/FROM`). Scadenza default 15 min. Per il test di scadenza, `complete_discord_link` confronta `expires_at` con ora UTC ISO.

- [ ] **Step 5: Fai passare i test**

Run: `pytest backend/tests/test_discord_link.py -v`
Expected: PASS (5 test).

- [ ] **Step 6: Commit**

```bash
git add backend/database.py backend/discord_link.py backend/tests/test_discord_link.py
git commit -m "@feat(discord): add Discord<->account pairing with email-verified code (backend/discord_link.py)"
```

---

### Task 2: Monitor esteso — nuovi episodi, riepilogo, errori (`scripts/monitor_episodes.py`)

**Files:**
- Modify: `scripts/monitor_episodes.py`
- Create: `scripts/tests/test_monitor_logic.py`

**Interfaces:**
- Produces (usati da Task 4 per `/nuovo`): stato su disco `scripts/monitor_state.json` passa al formato
  `{"<anime_id>": {"count": int, "ep_ids": [str, ...]}}` (indietro-compatibile con il formato vecchio `{"<anime_id>": int}` — la lettura deve accettare entrambi).
- Funzioni pure testabili (mossa in `scripts/monitor_episodes.py`, esportate):
  - `diff_new_episodes(prev_state: dict, cur_state: dict) -> dict` → `{"<anime_id>": [new_ep_ids]}` per ogni anime con nuovi ID (solo `ep_ids`; se `prev` è in formato legacy o manca `ep_ids`, quell'anime non compare nel risultato).
  - `build_check_summary(results: list) -> str` → riepilogo "N ok, M mancanti, K errori" (per il webhook di stato).
  - `build_new_episodes_message(new_eps: dict, titles: dict) -> str` → embed/testo per i nuovi episodi.
- Consumes: `AnimeWorldScraper`, `engine`/`Anime` (già nel file), `requests` (già usato per il webhook).

- [ ] **Step 1: Scrivi i test di logica pura `scripts/tests/test_monitor_logic.py`**

Copertura (usa stati di esempio, nessuna DB):
- `test_diff_new_episodes`: prev `{"a1": {"count":2,"ep_ids":["e1","e2"]}}`, cur `{"a1":{"count":3,"ep_ids":["e1","e2","e3"]}}` → `{"a1":["e3"]}`.
- `test_diff_ignores_legacy_state` (Review Focus #5): prev `{"a1": 2}` (int) → risultato `{}` (non crasha, niente "nuovi").
- `test_diff_new_anime`: cur ha un anime assente da prev → tutti i suoi `ep_ids` sono "nuovi".
- `test_build_check_summary`: results con 2 ok, 1 missing, 1 error → la stringa contiene "2 ok", "1", "1" (conteggi).
- `test_build_new_episodes_message`: `{"a1":["e3"]}`, titles `{"a1":"Naruto"}` → contiene "Naruto".

- [ ] **Step 2: Fai fallire i test**

Run: `pytest scripts/tests/test_monitor_logic.py -v`
Expected: FAIL (funzioni non definite).

- [ ] **Step 3: Implementa le funzioni pure in `scripts/monitor_episodes.py`**

`diff_new_episodes`, `build_check_summary`, `build_new_episodes_message`. Poi modifica `check_anime` per restituire `ep_ids` (da `detail["episodes"]` → lista di `id`), e `run_check`/`_save_state` per scrivere il nuovo formato; `_load_state`/lettura accettano sia int (legacy) sia dict.

- [ ] **Step 4: Fai passare i test di logica**

Run: `pytest scripts/tests/test_monitor_logic.py -v`
Expected: PASS (5 test).

- [ ] **Step 5: Estendi `send_alert` con riepilogo + nuovi episodi + errori**

In `send_alert` (oggi solo "mancanti"), aggiungi: (a) `build_check_summary(results)` sempre, (b) `build_new_episodes_message(...)` quando c'è del nuovo (confronto `previous_counts` vs nuovo state), (c) riga errori per i result con `error`. Stesso webhook `ALERT_WEBHOOK`. Mantieni i test di Task 4 del Review Focus già a posto (qui solo il flusso).

Run (sanity, senza webhook): `python -m scripts.monitor_episodes --once` — non deve crashare; con `ALERT_WEBHOOK` vuoto stampa e non posta.
Expected: esce senza errore.

- [ ] **Step 6: Commit**

```bash
git add scripts/monitor_episodes.py scripts/tests/test_monitor_logic.py
git commit -m "@feat(discord): monitor ext - new-episode diff, check summary, scraper errors via webhook"
```

---

### Task 3: Bot scaffold + comandi pairing (`scripts/discord_bot/`)

**Files:**
- Create: `scripts/discord_bot/config.py`
- Create: `scripts/discord_bot/main.py`
- Create: `scripts/discord_bot/logic.py`
- Create: `scripts/discord_bot/requirements.txt`
- Create: `scripts/discord_bot/test_logic.py`

**Interfaces:**
- `config.py` legge env: `BOT_TOKEN`, `GUILD_ID`, `DATABASE_URL` (riutilizza), `ALERT_WEBHOOK`, `FRONTEND_URL`. Esporta costanti.
- `logic.py` (funzioni pure):
  - `resolve_user_id(member) -> str` → `str(member.id)` (id Discord del chiamante).
- `main.py`: `discord.py` `commands.Bot` con intent; al `on_ready` registra i comandi slash come **guild commands** (`bot.tree.add_command(cmd, guilds=Guild)` / o `guild_commands = ...` con `GUILD_ID`). Comandi:
  - `/collega email: str` → `await discord_link.request_discord_code(email)`; reply con il messaggio (in dev mostra il codice).
  - `/collega-verifica email: str, codice: str` → `await complete_discord_link(discord_id, email, codice)`; reply success/errore.
  - `/stacca` → `unlink_discord(discord_id)`.
- Consumes: `backend.discord_link` (Task 1), `discord.py`.
- Produces (per Task 4/5): `main.py` con `Bot` già configurato e pattern `async def cmd(interaction)` + `await interaction.response.send_message(embed=...)`; `logic.resolve_user_id`.

- [ ] **Step 1: Scrivi i test per `logic.resolve_user_id` (`scripts/discord_bot/test_logic.py`)**

Usa un object stub (es. `types.SimpleNamespace(id="42")`) come `member`:
- `test_resolve_user_id`: `resolve_user_id(SimpleNamespace(id="42")) == "42"`.

Run: `pytest scripts/discord_bot/test_logic.py -v`
Expected: FAIL (moduli non creati).

- [ ] **Step 2: Implementa `config.py`, `logic.py`**

`config.py`: costanti da `os.getenv`. `logic.py`: `resolve_user_id`. (Niente client Discord qui → testabile.)

- [ ] **Step 3: Fai passare i test di logic**

Run: `pytest scripts/discord_bot/test_logic.py -v`
Expected: PASS.

- [ ] **Step 4: Scrivi `main.py` + `requirements.txt`**

`main.py`: `Bot(command_prefix="!", intents=...)`, registration guild commands dei 3 comandi pairing, `bot.run(config.BOT_TOKEN)`. `requirements.txt`: `discord.py>=2.4`, `requests`, `sqlmodel`, `aiosqlite` (già nel progetto ma dichiarati per lo script autonomo).

- [ ] **Step 5: Import-sanity (senza token)**

Run: `python -c "import ast; ast.parse(open('scripts/discord_bot/main.py').read()); print('ok')"`
Expected: `ok` (il file è sintatticamente valido; il run reale richiede `BOT_TOKEN`).

- [ ] **Step 6: Commit**

```bash
git add scripts/discord_bot/config.py scripts/discord_bot/logic.py scripts/discord_bot/main.py scripts/discord_bot/requirements.txt scripts/discord_bot/test_logic.py
git commit -m "@feat(discord): bot scaffold + /collega /collega-verifica /stacca (guild slash commands)"
```

---

### Task 4: Comandi di lettura — `/cerca`, `/guarda`, `/nuovo`

**Files:**
- Modify: `scripts/discord_bot/logic.py`
- Modify: `scripts/discord_bot/main.py`
- Modify: `scripts/discord_bot/test_logic.py`

**Interfaces:**
- `logic.py` aggiunge (pure, testabili):
  - `build_search_embed(results: list[dict], limit: int = 5) -> dict` → embed con i primi `limit` risultati (`title`, `image`, link player = `url`); `results` vuoti → embed "niente".
  - `new_episodes_embed(new_eps: dict, titles: dict) -> dict` → embed che elenca anime + nuovi numeri (`e3` → mostra "ep"); `new_eps` vuoto → embed "nessun nuovo episodio".
- In `main.py`, i comandi chiamano lo scraper/monitor:
  - `/cerca titolo: str` → `AnimeWorldScraper().search(titolo, 5)` (thread via `asyncio.to_thread`) → `build_search_embed`.
  - `/guarda anime: str, episodio: int = 1` → `scraper.search(anime, 5)` (thread) → prendi il primo risultato (`id`, `url`, `slug` da `url`), ottieni gli `Episode` (query su `Episode` per `anime_id`, numero `episode`), usa `video_url` in cache; se vuoto → `scraper.get_episode_video_url(ep_id, ep_url, slug)` + `db.update_episode_video_url`; reply embed con l'URL cliccabile. Se fallisce → messaggio di errore (Review Focus #4). (DB: `get_by_id(anime_id)`; no search-by-title in `AnimeDatabase`.)
  - `/nuovo` → leggi `scripts/monitor_state.json`, `diff_new_episodes(prev, cur)` (Task 2) → `new_episodes_embed`.
- Consumes: `backend.scraper.AnimeWorldScraper` (`search`, `get_episode_video_url`), `backend.database` (`AnimeDatabase.get_by_id`, `update_episode_video_url`, `Episode`), `monitor_episodes.diff_new_episodes` (Task 2).

- [ ] **Step 1: Scrivi i test per `build_search_embed` e `new_episodes_embed`**

In `test_logic.py`:
- `test_search_embed_basic`: results `[{"title":"Naruto","image":"http://x/i.png","url":"http://x/watch/naruto"}]` → embed con title "Naruto" e il link.
- `test_search_embed_empty`: `[]` → embed con testo "niente trovato".
- `test_new_episodes_embed`: `{"a1":["e3"]}`, titles `{"a1":"Naruto"}` → contiene "Naruto" e "ep"/"3".
- `test_new_episodes_embed_empty`: `{}` → "nessun nuovo episodio".
- `test_guarda_falls_back_to_scraper` (Review Focus #4): funzione `resolve_video_url(db, scraper, ep)` con `ep.video_url=""` e `scraper.get_episode_video_url` mockato → restituisce l'URL mockato; con fallback che fallisce (`{"video_url":""}`) → restituisce `""` (il comando mostra errore, non crasha).

Run: `pytest scripts/discord_bot/test_logic.py -v`
Expected: nuovi test FAIL.

- [ ] **Step 2: Implementa le funzioni in `logic.py` + wiring comandi in `main.py`**

`build_search_embed`, `new_episodes_embed`, e helper `resolve_video_url(db, scraper, episode) -> str`. In `main.py` i 3 comandi (thread per le chiamate scraper/DB sincroni).

- [ ] **Step 3: Fai passare i test**

Run: `pytest scripts/discord_bot/test_logic.py -v`
Expected: PASS (tutti, inclusi quelli di Task 3).

- [ ] **Step 4: Import-sanity di main.py**

Run: `python -c "import ast; ast.parse(open('scripts/discord_bot/main.py').read()); print('ok')"`
Expected: `ok`.

- [ ] **Step 5: Commit**

```bash
git add scripts/discord_bot/logic.py scripts/discord_bot/main.py scripts/discord_bot/test_logic.py
git commit -m "@feat(discord): /cerca /guarda /nuovo slash commands (embed + video url)"
```

---

### Task 5: Comandi watchlist account-based — `/watchlist`, `/condividi`

**Files:**
- Modify: `scripts/discord_bot/logic.py`
- Modify: `scripts/discord_bot/main.py`
- Modify: `scripts/discord_bot/test_logic.py`

**Interfaces:**
- La watchlist dell'account è `Watchlist` con `session_id = user.id` (Global Constraint). Il bot, dopo `resolve_user_by_discord(discord_id)` (Task 1), usa `db.save_watchlist(user.id, anime_id, ...)`, `db.get_watchlist(user.id)`, `db.remove_watchlist(user.id, anime_id)`.
- `logic.py` aggiunge:
  - `build_watchlist_embed(items: list[dict]) -> dict` → embed con i titoli + status; `items` vuoti → "watchlist vuota".
  - `build_share_embed(items: list[dict], username: str) -> dict` → embed per il `/condividi` (testo: "Watchlist di <username>" + elenco).
- `main.py` comandi:
  - `/watchlist add anime: str` / `/watchlist remove anime: str` / `/watchlist list` → operano su `user.id`; `add`/`remove` risolvono l'anime via `scraper.search(titolo)` (thread) e il primo `id` (no search-by-title nel DB); `list` → `db.get_watchlist(user.id)`.
  - `/condividi canale: str = "#watchlist"` → pubblica `build_share_embed(get_watchlist(user.id))` nel canale (o default).
- Consumes: `backend.database.AnimeDatabase` (`save_watchlist`, `get_watchlist`, `remove_watchlist`), `resolve_user_by_discord` (Task 1).

- [ ] **Step 1: Scrivi i test per i embed + idempotenza watchlist**

In `test_logic.py`:
- `test_watchlist_embed_basic`: `items=[{"title":"Naruto","status":"in_visione"}]` → embed con "Naruto" e "in_visione".
- `test_watchlist_embed_empty`: `[]` → "watchlist vuota".
- `test_share_embed`: `items=[...], username="ema"` → contiene "ema".
- `test_watchlist_upsert_idempotent` (Review Focus #3): su DB di test, `db.save_watchlist(user_id, anime_id)` due volte → `len(db.get_watchlist(user_id)) == 1` per quell'anime. (Richiede DB di test SQLite in-memory; riutilizza il pattern di Task 1.)

Run: `pytest scripts/discord_bot/test_logic.py -v`
Expected: nuovi test FAIL.

- [ ] **Step 2: Implementa embed in `logic.py` + comandi in `main.py`**

`build_watchlist_embed`, `build_share_embed`; i comandi `/watchlist` (subcomandi) e `/condividi` che risolvono `user.id` via `resolve_user_by_discord` prima di toccare il DB.

- [ ] **Step 3: Fai passare i test**

Run: `pytest scripts/discord_bot/test_logic.py -v`
Expected: PASS.

- [ ] **Step 4: Import-sanity di main.py**

Run: `python -c "import ast; ast.parse(open('scripts/discord_bot/main.py').read()); print('ok')"`
Expected: `ok`.

- [ ] **Step 5: Commit**

```bash
git add scripts/discord_bot/logic.py scripts/discord_bot/main.py scripts/discord_bot/test_logic.py
git commit -m "@feat(discord): /watchlist (add/remove/list) + /condividi, account-scoped watchlist"
```

---

## Self-Review notes

- **Spec coverage**: notifica webhook (nuovi/riepilogo/errori) → Task 2; bot pairing → Task 3; `/cerca`,`/guarda`,`/nuovo` → Task 4; `/watchlist`,`/condividi` → Task 5; watchlist account-based senza migrazione → Global Constraint + Task 5; opt-in/reversibile (`/stacca`, nessuna dipendenza del sito) → Task 1+3. Coperto.
- **Left to builder** (dal design): granularità messaggi webhook (Task 2: riepilogo singolo, non un msg per episodio), formato embed (Task 4/5), rate-limit comandi→scraper (Task 4: `asyncio.to_thread` + cache extplay già nello scraper; non aggiungi altri limiti in Fase 1).
- **Type consistency**: `session_id = user.id` usato in Task 5; `diff_new_episodes`/state format condiviso tra Task 2 e 4; `resolve_user_by_discord` (Task 1) usato da Task 3/5.
- **Review Focus → test**: #1,#2 → Task 1; #3 → Task 5; #4 → Task 4; #5 → Task 2.
