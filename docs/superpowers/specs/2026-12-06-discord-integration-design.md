# Design — Integrazione Discord per AniSearch (Fase 1)

Data: 2026-12-06

## Intent & Why

Portare AniSearch su Discord come hub operativo: notifiche (nuovi episodi, stato
monitor, errori scraper) in un canale dedicato e un bot con comandi slash per
ricerca, watchlist, link a episodi. Il server Discord esiste già; non c'è
nulla di collegato.

## Goals

- **Notifiche webhook** su `#notifiche`: nuovi episodi, esito del check
  monitor ("N ok, M mancanti"), errori scraper.
- **Bot slash commands** (testuale, senza interattive):
  - `/cerca <titolo>` → embed con anime + link player
  - `/watchlist add|remove|list [anime]` → legge/scrive la watchlist
    dell'utente AniSearch collegato al suo account Discord
  - `/condividi [canale]` → pubblica la propria watchlist in un canale
  - `/guarda <anime> [episodio]` → URL diretto del video (mp4/m3u8)
  - `/nuovo` → anime con nuovi episodi (dallo state del monitor)
- **Watchlist per utente**: salvata nel profilo AniSearch (tabella
  `Watchlist` già esistente in `backend/database.py`), non in stato locale
  del bot. Il bot risolve Discord user → profilo AniSearch.

## Non-goals (Fase 1)

- No interattive Discord (bottoni, modali) — rimandato.
- No download di file sul PC (l'approccio "scarica e salva" è a parte).
- No login OAuth Discord completo: lo stub `/auth/discord/login` resta;
  la Fase 1 usa un pairing manuale user↔progetto (vedi Constraints).
- No streaming video dentro Discord (non supportato); i link si aprono
  nel browser.

## Constraints & Chiamate del Designer

- **Scaricare = link diretto**: i comandi restituiscono l'URL del video;
  chi vuole il file lo prende con un riplayer.
- **Connessione user↔profilo**: il comando `/collega` associa l'account
  Discord al profilo AniSearch esistente salvando `User.discord_id`
  (campo già in `database.py:57`). La Fase 1 usa un **pairing via
  codice email**: l'utente richiede il collegamento, riceve un codice
  via email (infra SMTP già esistente per il reset password,
  `backend/auth.py`), lo conferma in Discord. Senza verifica chiunque
  potrebbe "rubare" la watchlist di un altro. L'OAuth vero è Fase 2.
- **Watchlist Discord = lista dell'account (opzione A, opt-in)**: le righe
  della tabella `Watchlist` sono keyed su `session_id`, una stringa
  `^[a-zA-Z0-9\-]{5,64}$`. Un ID utente (UUID, 36 char) ci rientra. La
  lista usata dal bot è quindi salvata nella *stessa* tabella con
  `session_id = user.id` (la "lista dell'account"), distinta dalla lista
  del browser (cookie). **Nessun cambio schema, nessuna migrazione**, il
  sito web resta intatto per chi non usa Discord.
- **Discord è un canale opzionale**: non tutti hanno Discord, non tutti
  lo collegano. Il collegamento parte da richiesta utente (`/collega`)
  ed è reversibile (`/stacca` rimuove `User.discord_id`). Chi non
  collega usa il sito come oggi, zero impatto.
- **`/nuovo` = globale**: elenca TUTTI gli anime del DB con nuovi
  episodi (non intersezione con la watchlist). Il monitor passa a
  salvare anche gli **ID episodio** (non solo conteggi) per
  rilevare il "nuovo".
- **`/guarda`**: usa `Episode.video_url` in cache se valida,
  altrimenti ri-risolve via scraper (rate-limited).
- **Comandi slash del server** (guild), visibili subito, non globali.
- **Hosting del bot**: processi Python a parte (stesso ambiente del
  monitor, es. cron/VPS), non su Vercel.
- **Libreria Discord**: da scegliere (discord.py vs python-discord) —
  chiamata del builder.

## Approaches (come costruito)

1. **Solo webhook** — più veloce, ma niente comandi. Scartato: l'utente
   vuole i comandi.
2. **Bot testuale (slash commands) + webhook esteso** — ✅ scelt
   o. Completo per la Fase 1; le interattive si aggiungono dopo.
3. **Bot con interattive** (bottoni, modali) — troppo ingombrante per
   iniziare; rimandato a una fase successiva.

Ragione della scelta: punto 2 copre tutti i requisiti dichiarati
(notifiche + ricerca + watchlist + link episodi) con il minimo.

## Struttura di implementazione

- `scripts/discord_bot/` — bot (main.py, comandi, risolve user→profilo
  tramite `User.discord_id`).
- `scripts/monitor_episodes.py` — esteso: oltre a "mancanti", manda
  riepilogo check + errori scraper allo stesso webhook.
- `backend/database.py` — **nessun cambio schema**: la lista dell'account
  è salvata in `Watchlist` con `session_id = user.id` (UUID, formato già
  valido); `User.discord_id` già presente. Eventuale helper per
  risoluzione user→profilo.
- Stato "nuovi episodi": `monitor_state.json` (già esiste) + confronto
  per il comando `/nuovo`.

## Left to the Builder

- Scelta libreria Discord (discord.py è il default ragionevole).
- Granularità messaggi webhook (1 messaggio per episodio vs riepilogo).
- Formato embed dei comandi.
- Rate limiting dei comandi verso lo scraper.
