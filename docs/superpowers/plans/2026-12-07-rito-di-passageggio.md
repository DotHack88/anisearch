# Rito di Passaggio — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un nuovo iscritto entra → lo saluta il bot in `#📬 Benvenuto` → presenta sé in modo otaku → il bot gli sblocca il ruolo `🔓 Membro` → le stanze a sigillo diventano accessibili. Le stanze hanno emoji e sono create da `/setup-rooms`.

**Architecture:** discord.py `Client` (già esistente in `scripts/discord_bot/main.py`) con due nuovi handler: `on_member_join` (saluto) e `on_message` (controllo presentazione → assestamento ruolo). Il comando `/setup-rooms` (guild-only) crea le 6 stanze (idempotente) e salva l'ID di `#📬 Benvenuto` in `guild_state.json` per il riferimento stabile che `on_message` usa. La logica di controllo presentazione/ruolo vive in `scripts/discord_bot/rito.py` (funzioni pure, testabili). `config.py` porta `MIN_PRESENTATION_WORDS`.

**Tech Stack:** discord.py ≥ 2.4 (Client, app_commands, `guild.create_role`, `guild.create_text_channel`, `discord.PermissionOverwrite`), sqlmodel già in uso, pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-rito-di-passageggio-design.md`

## Global Constraints

- **Nome ruolo**: `🔓 Membro` (esatto, con emoji 🔓).
- **Config key**: `MIN_PRESENTATION_WORDS` default `3`, letto da `config.py` (`os.getenv`), così si cambia senza toccare il flow.
- **Colore embed**: `0x57F287` (verde AniSearch), già usato in `main.py`.
- **Stato file**: `scripts/discord_bot/guild_state.json` (JSON) — scritto solo da `/setup-rooms`, letto da `on_message`. Se manca, il Rito è disattivato (silently no-op, non crasha).
- **Niente commit in questo step**: tutto resta locale. Commit solo su richiesta esplicita dell'utente.
- **Intent**: Server Members + Message Content sono spuntati nel Developer Portal (fatto dall'utente il 2026-12-07). **Ma** il client deve anche sottoscriverli nel codice: Task 3 Step 0 (`intents.members = True`, `intents.message_content = True`). Senza, il Rito tace in silenzio (RF7).
- **Il bot non deve fare `respond` su un messaggio già risposto** (niente loop). Il ruolo assegnato una volta vale per sempre (idempotenza: se l'utente ha già `🔓 Membro`, `on_message` non lo risblocca).

## Review Focus

- **RF1 — Lo script `/setup-rooms` deve essere idempotente** (non duplica le stanze, non duplica il ruolo). Se le stanze esistono già col nome esatto, le riutilizza; se no, le crea. Test: su DB Discord finto (mock di `guild.create_text_channel` che registra i nomi già creati), `/setup-rooms` due volte → 6 stanze totali, non 12.
- **RF2 — La stanza `#📬 Benvenuto` va trovata per ID (stabile), non per nome.** Il nome può essere rinominato da un admin; l'ID è stabile. `on_message` usa l'ID memorizzato in `guild_state.json`, non il nome.
- **RF3 — `on_message` non deve rispondere a bot o a sé stesso** (evita il loop: se il bot scrive in `#📬 Benvenuto`, `on_message` non lo tratta come presentazione).
- **RF4 — Presentazione troppo corta (0-2 parole):** il bot non sblocca, risponde con "dammi almeno 3 parole" (test: un messaggio di 2 parole → ruolo NON assegnato, embed breve).
- **RF5 — Utente che ha già il ruolo e riscrive in `#📬 Benvenuto`:** non risblocca, non duplica, risponde "Sei già uno dei nostri" (test: `member.add_roles` non viene chiamato se il ruolo c'è già).
- **RF6 — `MIN_PRESENTATION_WORDS = 3` è il default** (e non 1: 1 parola come "ciao" sbloccherebbe chiunque, rendendo il gate inutile). Test: default = 3, e un messaggio da esattamente 3 parole → sblocca; 2 parole → no.
- **RF7 — Intent accesi solo nel Developer Portal ma NON nel codice:** il client non li sottoscrive, `on_member_join`/`on_message` restano inerti, **nessun errore viene emesso** → il Rito tace. Fix: Task 3 Step 0 (due righe `intents.members/message_content = True`). Verifica: dopo il riavvio, il log del bot deve mostrare `Intents(members=True, message_content=True)` (o il join event arriva davvero).

---

## Task 1: `rito.py` — la logica pura (controlla presentazione, assegna ruolo)

**Files:**
- Create: `scripts/discord_bot/rito.py`
- Create: `scripts/discord_bot/test_rito.py`

**Interfaces:**
- Produces:
  - `MIN_PRESENTATION_WORDS` (int, default 3) — letto da `config.py`, **importato da `rito.py`** (la riga `from config import MIN_PRESENTATION_WORDS` è nel modulo, così i test possono fare `monkeypatch` se serve)
  - `class GuildRito:`
    - `__init__(self, guild, welcome_channel_id: str, ruolo_membro_id: str)` — `guild` è il `discord.Guild` (non il bot, la guild)
    - `async def on_member_join(self, member) -> Optional[discord.Embed]` — ritorna l'embed di benvenuto da postare in `#📬 Benvenuto` (None se il canale non è trovato per ID, il chiamante decide se fare no-op)
    - `async def on_message_in_welcome(self, member, message: str) -> tuple[Optional[discord.Embed], bool]` — ritorna `(embed_da_postare, ruolo_assegnato)`. `embed_da_postare` è `None` se niente da postare (es. membro ha già il ruolo, oppure il messaggio è vuoto). `ruolo_assegnato=True` se il ruolo è stato appena assegnato (il chiamante può loggare). Il modulo **fa** la chiamata a `member.add_roles`; **non** fa la chiamata a `channel.send`.
    - `async def _ensure_role_membro(self) -> str` — idempotente: se il ruolo `🔓 Membro` esiste in `guild.roles`, ritorna `self._role_id`; se manca lo crea con permessi `0` e ritorna l'ID del nuovo ruolo.

- Consumes:
  - `config.py` → `MIN_PRESENTATION_WORDS`, `EMBED_COLOR = 0x57F287` (da aggiungere nel Step 2 di questo Task).

- [ ] **Step 1: Scrivi i test per `rito.py` (5 test)**

```python
# scripts/discord_bot/test_rito.py
"""Test unitari di rito.py. Mockiamo guild/membro per isolare la logica pura."""
import pytest
from unittest.mock import AsyncMock, MagicMock, call
from rito import GuildRito


def _guild_membro(membro_id="1", has_role=False):
    """Costruttore per test: un membro che non ha/ha il ruolo 🔓 Membro."""
    guild = MagicMock()
    # ruoli: 0 = @everyone, 1 = 🔓 Membro
    guild.roles = [
        MagicMock(id=0, name="@everyone", permissions=None, position=0),
        MagicMock(id=1, name="🔓 Membro", permissions=None, position=5),
    ]
    guild.get_role = lambda rid: next((r for r in guild.roles if r.id == rid), None)

    membro = MagicMock()
    membro.id = membro_id
    membro.display_name = "ema"
    membro.bot = False
    membro.roles = [MagicMock(id=1, name="🔓 Membro")] if has_role else []
    add_calls = []
    membro.add_roles = AsyncMock(side_effect=lambda *roles, **kw: add_calls.append(roles))
    membro._add_calls = add_calls  # per assert
    guild.create_role = AsyncMock(return_value=MagicMock(id=1, name="🔓 Membro"))
    return guild, membro


@pytest.mark.asyncio
async def test_presentation_ok_sblocca_role():
    """RF4/RF6: 3+ parole e ruolo mancante → embed sigillo-rotto + add_roles chiamata."""
    guild, membro = _guild_membro(has_role=False)
    r = GuildRito(guild, welcome_channel_id="100", ruolo_membro_id="1")
    embed, assegnato = await r.on_message_in_welcome(membro, "Ciao, sono ema, amo Jujutsu Kaisen")
    assert assegnato is True
    assert embed is not None
    assert "ema" in embed.title
    assert "Sigillo rotto" in embed.title
    membro.add_roles.assert_awaited_once()


@pytest.mark.asyncio
async def test_presentation_troppo_corta_non_sblocca():
    """RF4: 0-2 parole → embed breve (dammi 3 parole) + ruolo NON assegnato."""
    guild, membro = _guild_membro(has_role=False)
    r = GuildRito(guild, welcome_channel_id="100", ruolo_membro_id="1")
    embed, assegnato = await r.on_message_in_welcome(membro, "ciao")
    assert assegnato is False
    assert embed is not None
    assert "almeno 3 parole" in embed.description
    assert membro._add_calls == []  # add_roles non chiamata


@pytest.mark.asyncio
async def test_presentazione_di_borda():
    """RF5: 2 parole → non sblocca (non è 'già membro', è presentazione corta)."""
    guild, membro = _guild_membro(has_role=False)
    r = GuildRito(guild, welcome_channel_id="100", ruolo_membro_id="1")
    embed, assegnato = await r.on_message_in_welcome(membro, "ciao, ema")
    assert assegnato is False
    assert embed is not None
    assert "almeno 3 parole" in embed.description


@pytest.mark.asyncio
async def test_membro_gia_sbloccato_ignora_presentation():
    """RF5: ha già il ruolo → embed 'Sei già uno dei nostri', add_roles NON chiamata."""
    guild, membro = _guild_membro(has_role=True)
    r = GuildRito(guild, welcome_channel_id="100", ruolo_membro_id="1")
    embed, assegnato = await r.on_message_in_welcome(membro, "ciao sono ema amo Naruto")
    assert assegnato is False
    assert embed is not None
    assert "Sei già uno dei nostri" in embed.title
    assert membro._add_calls == []


@pytest.mark.asyncio
async def test_join_restituisce_embed_di_benvenuto():
    """Il join → embed otaku di benvenuto (test: ritorna embed con il nome e 🍥)."""
    guild, membro = _guild_membro(has_role=False)
    r = GuildRito(guild, welcome_channel_id="100", ruolo_membro_id="1")
    embed = await r.on_member_join(membro)
    assert embed is not None
    assert "ema" in embed.title
    assert "🍥" in embed.description


@pytest.mark.asyncio
async def test_ruolo_mancante_venne_creato_once():
    """RF1: se il ruolo 🔓 Membro NON esiste, on_message_in_welcome lo crea (call a create_role)."""
    guild, membro = _guild_membro(has_role=False)
    # il ruolo in questo scenario NON è in guild.roles: forzata la creazione
    guild.roles = [MagicMock(id=0, name="@everyone")]
    r = GuildRito(guild, welcome_channel_id="100", ruolo_membro_id="1")
    embed, assegnato = await r.on_message_in_welcome(membro, "ciao sono ema")
    assert assegnato is True
    guild.create_role.assert_awaited()
    assert "Sigillo rotto" in embed.title
```

Run: `pytest scripts/discord_bot/test_rito.py -v`
Expected: **FAIL** — `ModuleNotFoundError: rito` (il modulo non esiste ancora).

- [ ] **Step 2: Aggiungi le costanti in `config.py`**

Aggiungi alla fine di `scripts/discord_bot/config.py`:
```python
# Rito di Passaggio
MIN_PRESENTATION_WORDS = int(os.getenv("MIN_PRESENTATION_WORDS", "3"))
EMBED_COLOR = 0x57F287  # verde AniSearch, già usato nei comandi slash
```

- [ ] **Step 3: Implementa `scripts/discord_bot/rito.py`**

Una classe `GuildRito` con i 3 metodi (`on_member_join`, `on_message_in_welcome`, `_ensure_role_membro`) come da interfaccia sopra. Pseudocodice del corpo (i nomi di embed e le frasi esatte sono le 4 del spec):

```python
import json
import os
from pathlib import Path
from typing import Optional, Tuple

import discord

from config import MIN_PRESENTATION_WORDS, EMBED_COLOR

_STATE_FILE = Path(__file__).resolve().parent / "guild_state.json"

_ROLE_NAME = "🔓 Membro"


class GuildRito:
    def __init__(self, guild, welcome_channel_id: str, ruolo_membro_id: str):
        self._guild = guild
        self._welcome_id = welcome_channel_id
        self._role_id = ruolo_membro_id
        self._role_ensured = False

    def _find_role(self) -> Optional[discord.Role]:
        return next((r for r in self._guild.roles if r.name == _ROLE_NAME), None)

    async def _ensure_role_membro(self) -> str:
        """Ritorna l'ID del ruolo, creandolo se manca (idempotente)."""
        if self._find_role():
            return self._role_id
        role = await self._guild.create_role(
            name=_ROLE_NAME,
            permissions=discord.Permissions.none(),
            reason="Rito di Passaggio: ruolo di accesso alle stanze a sigillo",
        )
        self._role_id = str(role.id)
        return self._role_id

    async def on_member_join(self, member) -> Optional[discord.Embed]:
        """Embed di benvenuto da postare in #📬 Benvenuto. None se il canale è assente."""
        ch = self._guild.get_channel(int(self._welcome_id)) if self._welcome_id else None
        if ch is None:
            return None
        return discord.Embed(
            title=f"Benvenuto, {member.display_name}!",
            description=(
                "🍥 Rito di passaggio: presentati qui sotto — "
                "un messaggio, il tuo nome e l'anime che ti ha salvato la vita. "
                f"Appena lo leggo, ti sblocco tutto il server. Iniziamo la maratona!"
            ),
            color=EMBED_COLOR,
        )

    async def on_message_in_welcome(self, member, message: str) -> Tuple[Optional[discord.Embed], bool]:
        """Ritorna (embed_da_postare, ruolo_assegnato). Chiamare DOPO aver filtrato
        message.author.bot (vedi on_message in main.py)."""
        if self._find_role() and any(r.name == _ROLE_NAME for r in member.roles):
            return discord.Embed(
                title="Sei già uno dei nostri, " + member.display_name,
                description="🍥 Torna in `#💬 Anime-Talk` o in `#🔍 Supporto`.",
                color=EMBED_COLOR,
            ), False

        words = len(message.split())
        if words < MIN_PRESENTATION_WORDS:
            return discord.Embed(
                title=f"Senti, {member.display_name}…",
                description=(
                    f"Dammi almeno {MIN_PRESENTATION_WORDS} parole: "
                    "nome + l'anime che ti ha fatto innamorare. 🍥"
                ),
                color=EMBED_COLOR,
            ), False

        role_id = await self._ensure_role_membro()
        role = self._guild.get_role(int(role_id))
        await member.add_roles(role, reason="Rito di Passaggio: presentazione accettata")
        return discord.Embed(
            title=f"Sigillo rotto 🎬, {member.display_name}",
            description="Stanza dopo stanza, ci sei dentro. Da ora sei dei nostri.",
            color=EMBED_COLOR,
        ), True


# --- State file (ID di #📬 Benvenuto e ruolo, scritti da /setup-rooms) ---

def _state() -> dict:
    """Lettura robusta di guild_state.json. Ritorna dict vuoto se assente/corrotto."""
    if not _STATE_FILE.exists():
        return {}
    try:
        return json.loads(_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_state(guild_id: str, welcome_channel_id: str, role_membro_id: str) -> None:
    """Idempotente: salva solo i campi che /setup-rooms ha risolto su questa guild."""
    state = _state()
    state.setdefault("guilds", {})[guild_id] = {
        "welcome_channel_id": welcome_channel_id,
        "role_membro_id": role_membro_id,
    }
    _STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
```

- [ ] **Step 4: Fai passare i test**

Run: `pytest scripts/discord_bot/test_rito.py -v`
Expected: **PASS** (6 test).

- [ ] **Step 5: Sanity-check import**

Run: `python -c "import ast; ast.parse(open('scripts/discord_bot/rito.py', encoding='utf-8').read()); print('ok')"`
Expected: `ok`.

---

## Task 2: `/setup-rooms` — crea le 6 stanze + ruolo `🔓 Membro` (idempotente)

**Files:**
- Modify: `scripts/discord_bot/main.py` (nuovo comando slash `/setup-rooms`)
- Modify: `scripts/discord_bot/test_rito.py` (aggiunta del test RF1: `/setup-rooms` due volte → 6 stanze, non 12 — mock di `guild.create_text_channel`/`create_role`)

**Interfaces:**
- Consumes: `rito.write_state(guild_id, welcome_channel_id, role_membro_id)` (Task 1).
- Produces: il comando `/setup-rooms` (admin-only, guild-only) che:
  - crea le 6 stanze (nome esatto del spec) se mancanti, con permessi corretti (le 3 "aperte" a @everyone; le 3 a sigillo con `Allow: 🔓 Membro`, `Deny: @everyone`)
  - assicura il ruolo `🔓 Membro` (creandolo se manca)
  - salva i due ID in `guild_state.json` per la guild corrente
  - risponde con un embed otaku (es. *"Tutte le stanze sono pronte 🏯, {autore}."*)

- [ ] **Step 1: Scrivi il test RF1 (idempotenza di `/setup-rooms`)**

La funzione `setup_rooms` va isolata in `scripts/discord_bot/setup_rooms.py` (testabile senza client Discord), importata da `main.py`. Test in un file a parte (mock pesante):
```python
# scripts/discord_bot/test_setup_rooms.py
import pytest
from unittest.mock import AsyncMock, MagicMock
from setup_rooms import setup_rooms


@pytest.mark.asyncio
async def test_setup_rooms_idempotente():
    """RF1: due chiamate → 6 stanze create solo la prima (la seconda crea 0)."""
    guild = MagicMock()
    channels = {}
    created = []

    def mk_channel(name):
        ch = MagicMock()
        ch.id = name + "-id"
        ch.name = name  # _find_channel matcha per .name
        channels[name] = ch
        return ch

    async def fake_create(name, **kw):
        created.append(name)
        return channels.setdefault(name, mk_channel(name))

    guild.create_text_channel = fake_create
    guild.text_channels = []
    guild.create_role = AsyncMock(return_value=MagicMock(id=9999, name="🔓 Membro"))
    guild.roles = []
    guild.default_role = MagicMock(id=1, name="@everyone")
    role_obj = MagicMock(id=9999, name="🔓 Membro")
    guild.get_role = lambda rid: role_obj if rid == 9999 else None

    # Prima chiamata: crea 6 stanze
    r1 = await setup_rooms(guild)
    assert len(r1["created_channels"]) == 6
    assert r1["welcome_channel_id"] == "📬 Benvenuto-id"
    assert r1["role_membro_id"] == "9999"
    # Il mock non si aggiorna da solo: gli "mischiamo" le stanze create, come
    # farebbe Discord a runtime (guild.text_channels si popola con le nuove).
    guild.text_channels = list(channels.values())

    # Seconda chiamata: 0 stanze (tutte già presenti), ruolo già presente
    guild.roles = [role_obj]
    r2 = await setup_rooms(guild)
    assert r2["created_channels"] == []
    assert len(created) == 6  # nessuna stanza creata due volte
```

Run: `pytest scripts/discord_bot/test_setup_rooms.py -v`
Expected: **FAIL** — `setup_rooms` non esiste.

- [ ] **Step 2: Implementa `setup_rooms.py`**

```python
"""Creazione idempotente delle 6 stanze di AniSearch + ruolo 🔓 Membro.
Le 3 "aperte" sono a @everyone; le 3 a sigillo hanno Allow 🔓 Membro,
Deny @everyone.
"""
import discord

_ROLE_NAME = "🔓 Membro"

ROOMS = [
    # (nome, aperto_a_tutti, read_only)
    ("📬 Benvenuto", True, False),
    ("📜 Regole", True, True),
    ("🔔 Notifiche", True, True),
    ("💬 Anime-Talk", False, False),
    ("👀 Watchlist", False, False),
    ("🔍 Supporto", False, False),
]


def _find_channel(guild, name):
    return next((c for c in guild.text_channels if c.name == name), None)


def _find_role(guild):
    return next((r for r in guild.roles if r.name == _ROLE_NAME), None)


async def setup_rooms(guild) -> dict:
    """Ritorna {"welcome_channel_id", "role_membro_id", "created_channels"}."""
    existing_role = _find_role(guild)
    if existing_role:
        role_id = str(existing_role.id)
    else:
        role = await guild.create_role(
            name=_ROLE_NAME,
            permissions=discord.Permissions.none(),
            reason="Rito di Passaggio: ruolo di accesso alle stanze a sigillo",
        )
        role_id = str(role.id)

    allow_role_id = int(role_id)
    created = []
    for name, aperto, solo_lettura in ROOMS:
        if _find_channel(guild, name):
            continue
        overwrites = {
            guild.me: discord.PermissionOverwrite(send_messages=True, read_messages=True),
        }
        if aperto:
            overwrites[guild.default_role] = discord.PermissionOverwrite(
                read_messages=True,
                send_messages=not solo_lettura,
                view_channel=True,
            )
        else:
            overwrites[guild.default_role] = discord.PermissionOverwrite(
                read_messages=False, send_messages=False, view_channel=False,
            )
            overwrites[guild.get_role(allow_role_id)] = discord.PermissionOverwrite(
                read_messages=True, send_messages=True, view_channel=True,
            )
        ch = await guild.create_text_channel(name, overwrites=overwrites, reason="Rito di Passaggio")
        created.append(name)

    welcome = _find_channel(guild, "📬 Benvenuto")
    return {
        "welcome_channel_id": str(welcome.id) if welcome else "",
        "role_membro_id": role_id,
        "created_channels": created,
    }
```

- [ ] **Step 3: Fai passare i test**

Run: `pytest scripts/discord_bot/test_setup_rooms.py scripts/discord_bot/test_rito.py -v`
Expected: **PASS**.

- [ ] **Step 4: Aggiungi il comando `/setup-rooms` in `main.py`**

```python
from setup_rooms import setup_rooms
import rito as rito_mod


@bot.tree.command(name="setup-rooms", description="Crea le stanze di AniSearch (comando admin)")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def setup_rooms_cmd(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    try:
        result = await setup_rooms(interaction.guild)
        rito_mod.write_state(
            str(interaction.guild.id),
            result["welcome_channel_id"],
            result["role_membro_id"],
        )
        n = len(result["created_channels"])
        msg = f"Tutte pronte 🏯: {n} nuove stanze." if n else "Tutto già presente (niente creato)."
        await interaction.followup.send(
            f"✅ {msg} Ruolo `🔓 Membro` attivo.",
            ephemeral=True,
        )
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore su /setup-rooms: {str(exc)[:200]}", ephemeral=True)
```

- [ ] **Step 5: Commit (locale, niente push)**

```bash
git add scripts/discord_bot/setup_rooms.py scripts/discord_bot/test_setup_rooms.py scripts/discord_bot/main.py
git commit -m "@feat(discord): /setup-rooms - 6 stanze emoji + ruolo 🔓 Membro, idempotente"
```

---

## Task 3: `on_member_join` + `on_message` in `main.py` (il Rito in azione)

**Files:**
- Modify: `scripts/discord_bot/main.py` (aggiungi i due handler, usa `GuildRito` + `rito._state()`)

**Interfaces:**
- Consumes: `GuildRito` (Task 1), `rito._state()` (Task 1), `setup_rooms` (Task 2 — già eseguita una volta su questo server).
- **Intents**: il Rito non muore se gli intent sono solo nel Developer Portal: **il codice deve abbonarvisi**. `Intents.default()` (odierno) non li include. Senza questa riga `on_member_join`/`on_message` non ricevono MAI l'evento e il Rito tace in silenzio (nessun errore).

- [ ] **Step 0: Abilita gli intent privilegiati nel codice (`main.py` → `__init__`)**

In `AniSearchBot.__init__`, dopo `intents = discord.Intents.default()`:

```python
intents = discord.Intents.default()
# Rito di Passaggio: gli intent devono essere accesi DUE volte:
# (a) nel Developer Portal (Server Members + Message Content),
# (b) qui nel codice, o il client non li sottoscrive e gli eventi non arrivano mai.
intents.members = True          # on_member_join
intents.message_content = True   # on_message (la presentazione in #📬 Benvenuto)
```

- [ ] **Step 1: Aggiungi i due handler a `AniSearchBot`**

```python
from rito import GuildRito, _state as rito_state
from config import GUILD_ID as _GUILD_ID


class AniSearchBot(discord.Client):
    # … (invariato) …

    async def on_member_join(self, member):
        state = rito_state().get("guilds", {}).get(str(_GUILD_ID), {})
        if not state:
            return  # Rito disattivato (niente /setup-rooms fatto)
        guild = self.get_guild(int(_GUILD_ID))
        if guild is None:
            return
        rito = GuildRito(guild, state["welcome_channel_id"], state["role_membro_id"])
        embed = await rito.on_member_join(member)
        if embed:
            ch = guild.get_channel(int(state["welcome_channel_id"]))
            if ch:
                await ch.send(embed=embed)

    async def on_message(self, message):
        # RF3: niente bot né sé stessi
        if message.author.bot:
            return
        state = rito_state().get("guilds", {}).get(str(_GUILD_ID), {})
        if not state or message.channel_id != int(state["welcome_channel_id"]):
            return
        guild = message.guild
        rito = GuildRito(guild, state["welcome_channel_id"], state["role_membro_id"])
        member = message.author
        embed, _asignato = await rito.on_message_in_welcome(member, message.content)
        if embed:
            await message.reply(embed=embed, mention_author=True)
```

- [ ] **Step 2: Import-sanity**

Run: `python -c "import ast; ast.parse(open('scripts/discord_bot/main.py', encoding='utf-8').read()); print('ok')"`
Expected: `ok`.

- [ ] **Step 3: Test di smoke (locale)**

Riavvia il bot in background e:
1. Esegui `/setup-rooms` in Discord → verifica che le 6 stanze (con emoji) compaiono e che il ruolo `🔓 Membro` esiste.
2. Entra in un canale a sigillo (es. `💬 Anime-Talk`) **prima** di fare il Rito → non dovresti vedere la stanza (o non potresti entrare).
3. In `#📬 Benvenuto`, un utente (tu, o un amico) scrive "Ciao, sono ema, amo Jujutsu Kaisen" → il bot risponde "Sigillo rotto 🎬" → il ruolo `🔓 Membro` è assegnato → le 3 stanze a sigillo si sbloccano.

Se tutto ok, commit (locale, niente push):
```bash
git add scripts/discord_bot/main.py
git commit -m "@feat(discord): on_member_join + on_message - Rito di Passaggio attivo"
```

---

## Self-Review notes

- **Spec coverage**: stanze+emoji (Task 2), Rito join+presentazione (Task 1+3), state file (Task 1 `write_state`, Task 2 lo scrive, Task 3 lo legge), voce otaku (Task 1, le 4 frasi del spec), idempotenza ruoli+stanze (Task 1 test `ruolo_mancante` + Task 2 RF1), `MIN_PRESENTATION_WORDS` (Task 1 step 2), intent nel codice (Task 3 step 0 + RF7). Coperto.
- **Review Focus pinned**: RF1 → Task 2 step 1; RF2 → Task 3 step 1 (ID da `_state()`, non nome); RF3 → Task 3 step 1 (`if message.author.bot: return`); RF4/RF6 → Task 1 test `troppo_corta` + `di_borda`; RF5 → Task 1 test `già_sbloccato`; RF7 → Task 3 step 0 (check log: il bot deve partire senza errori ed emettere l'event di join al test live).
- **Types**: `setup_rooms` → `{"welcome_channel_id", "role_membro_id", "created_channels"}` (nominale, non int); `write_state` consuma gli stessi campi; `GuildRito(guild, welcome_channel_id: str, ruolo_membro_id: str)` coerente tra Task 1/3.
- **Non coperto (fuori da questo piano)**: otukizzazione risposte di `/cerca`/`/guarda`; pagine ToS/Privacy (altro sotto-progetto, già discusso ma non qui).
- **Nota smoke**: `/setup-rooms` si esegue una volta in Discord (admin); per il test end-to-end del Rito basta che l'utente scriva la presentazione in `#📬 Benvenuto` (il path `on_message` è quello principale; `on_member_join` si verifica con un altro iscritto).
