# Design — Stanza AFK: inattivi vocali → AFK, microfono bloccato

Data: 2026-12-25 · Feature del bot Discord AniSearch (repo `scripts/discord_bot/`)

## Intent / why

Gli utenti che restano in una stanza vocale ma non parlano (telefono spento,
sballo, in pausa) occupano le stanze vere. Il bot deve spostarli in una stanza
**AFK** dedicata dove il microfono non funziona, così le stanze vocali restano
vive.

## Goals

- Inattività = **nessun evento di voce join/lascia/cambio stanza/silenzia**
  per **X minuti** → l'utente viene spostato nella stanza AFK.
- Nella stanza AFK il microfono è bloccato **a livello di canale**
  (permesso Speak negato a `@everyone`), non come mute utente: chi ci entra
  non può parlare, e non c'è modo di "sbloccarsi" standoci dentro.
- Setup idempotente: se la stanza AFK non esiste, il bot la crea al boot.

## Limite documentato (decisione del 2026-12-25)

**Il "parla continuamente" non è tracciato.** La gateway di Discord riporta
solo eventi di voce join/leave/move/mute (evento `speaking=True` richiede una
connessione voce UDP per regione + dipendenza `davey` — incompatibile col
free tier Render che deve restare addormentabile). Conseguenza accettata:
un gruppo nella **stessa** stanza che continua a parlare da più di
`AFK_TIMEOUT` senza muoversi viene spostato in AFK a microfono spento.
Verifica live post-deploy da includere: "restare 10 min a parlare in una
stanza fissa → NON dovrei essere spostato (limitation nota, comportamento
atteso = spostamento)".

## Non-goals / anti-goals

- Niente tracking di attività testuale (la definizione scelta è A, solo voce).
- Niente configurabilità a runtime: timeout e nome sono costanti del modulo.
- Niente notifica all'utente quando viene spostato (resta silenzioso, come
  merita 😄).
- Niente stato persistente su disco: se il bot restarta, i timer ripartono.

## Approaches (cosa considerato)

1. **Sweeper del bot (scelto)** — timer in memoria + scan ogni 30 s. Stesso
   pattern del progetto (logica pura in `voicer.py` + wiring in `main.py`),
   zero dipendenze nuove, il bot gira sempre acceso su Render (keepalive).
2. **Timeout idle nativo di Discord** — Discord cambia solo lo stato AFK
   (icona), non sposta utenti di canale. Non risolve il problema.
3. **Multi-segnale (voce + messaggi)** — più completo ma più complesso e
   fuori scope: l'utente ha scelto A.

## Design (come la costruisco)

### `scripts/discord_bot/afk.py` — logica pura (testabile)

- `AFK_CHANNEL_NAME = "🌙 AFK"`
- `AFK_TIMEOUT = 600` (10 min, default) · `SWEEP_INTERVAL = 30` s
- `is_afk_channel(channel, afk_id) -> bool`
- `needs_move(last_active: float, now: float, timeout: int) -> bool`
- regola di reset (documentata qui, implementata nel wiring): un utente è
  "attivo" se **giunge / lascia / cambia** una stanza vocale oppure se
  riceve un evento `speaking=True`. Il bot, quando fa lui il move in AFK,
  **non** resetta il timer di quell'utente (il move è un effetto, non una
  scelta dell'utente).

### Wiring in `scripts/discord_bot/main.py`

- **`_ensure_afk()`** in `setup_hook`: cerca la stanza vocale AFK (nome
  normalizzato, pattern `_ensure_lobby` via REST `fetch_channels()`); se
  esiste (nel server attuale: ID `1585765596660760747`, categoria
  `1585765694752952361`) la usa, altrimenti la crea (position in fondo).
  Enforce le permission (speak negato `@everyone`, connect permesso) sia
  nella stanza trovata che in quella creata, idempotente. Memora
  `self._afk_id`.
- **Task `afk_sweep()`** avviato su `on_ready` (una sola istanza): ogni
  30 s, per ogni membro non-bot della guild con `.voice` in una stanza
  diversa dall'AFK, se `needs_move()` → `member.move_to(afk_channel)`.
- **`on_voice_state_update`** (esteso, accanto alla logica voicer):
  reset `last_active[user] = now` su ogni event di voce che non sia il
  move effettuato dallo stesso sweeper.
- **Restart del bot**: `last_active` parte vuoto → al primo sweep, gli
  utenti già in stanza ricevono `last_active = now` (timeout completo,
  niente sweep immediato a bot ripartito).

### Test

- `test_afk.py`: `needs_move`, `is_afk_channel`, regola di reset sui
  synthetic voice state — stesso pattern di `test_voicer.py` (logica pura,
  senza client).

## Call del builder (da controllare)

- **Timeout 10 minuti** (costante `AFK_TIMEOUT`); scan ogni 30 s.
- **Nome stanza**: `🌙 AFK`, senza categoria, creata in fondo (position).
- **La lobby `➕ | Nuova Stanza` NON è esclusa**: chi aspetta silenzioso in
  lobby per 10 min finisce in AFK (regola uguale per tutti). Se preferisci
  escluderla, è una riga.
- **Spostamento silenzioso**: nessuna notifica al membro né log su
  canale (solo print nei log del bot).
- **Membro non in cache**: saltato da quel giro di sweep (non crash).

## Deploy

Flusso abituale del progetto (memoria: fix → commit su `feature/discord-bot`
→ deploy Render `anisearch-bot` → verifica): nessun nuovo env var, nessuna
nuova dipendenza; le permission del bot già bastano (Manage Voice States /
Move Members, usate dal voicer esistente). La stanza AFK viene creata
al primo boot post-deploy (idempotente).
