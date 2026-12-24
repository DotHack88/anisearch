# Rito di Passaggio — design (short)

## Intent / why

Un nuovo iscritto deve **presentarsi** in `#📬 Benvenuto` perché il bot gli conceda il ruolo `🔓 Membro`; fino ad allora vede solo le stanze "aperte", e appena sbloccato vede tutte le altre. Il bot parla con voce **otaku di casa**: caldo, nerd, un emoji (🍥 🎬 ⚡) nelle risposte chiave. Non è un gate invisibile: il Rito è pubblico, chi lo fa lo sa.

## Non-goals / anti-goals

- **Niente quiz** nativo di Discord (Onboarding del Developer Portal). Il Rito è bot-managed, non una pipeline Discord.
- **Niente moderazione umana**: il bot sblocca da solo, nessun admin in mezzo.
- **Niente cancellazione / ban** da parte del bot (anche se ha Amministratore, è permissivo per il gating non per la moderazione).

## Constraints

- **Intent privilegiati** attivi nel Developer Portal: **Server Members** + **Message Content** (niente Presence). Senza di essi il Rito non funziona.
- **Permessi del bot nel server** (già applicati con `permissions=268553270`): Amministratore → include Gestire ruoli / Gestire canali / Visualizzare canali / Invia messaggi / Incorpora link / Leggere cronologia.
- **Ruolo `🔓 Membro`**: il bot lo **crea** (idempotente: se esiste già col nome esatto, riutilizza l'ID; se no lo crea sopra @everyone). Il ruolo ha permessi `0` (è il *gate*, non un ruolo che dà privilegi). Le stanze a sigillo hanno `Allow: 🔓 Membro` e `Deny: @everyone`.
- **Il ruolo è sopra @everyone** nella gerarchia del server; il bot ha un ruolo superiore per poter assegnare il ruolo.

## Approaches (2, scartata la 1)

- ~~**A. Onboarding nativo Discord** (Developer Portal → Onboarding)~~: fa quiz → ruoli da solo, non "scrivi un messaggio". **Scartata.**
- **B. Bot-managed** (la scelta): intent Member → saluta in `#📬 Benvenuto`. Intent Message Content → intercetta il primo messaggio dell'utente lì. Se il messaggio ha almeno `MIN_PRESENTATION_WORDS = 3` parole, assegna `🔓 Membro` e pubblica l'embed "Sigillo rotto 🎬". **Scelta.**

## Design — stanze

`/setup-rooms` (comando admin del bot, guild-only) crea **solo le stanze mancanti**, in ordine:

| Nome | Chi la vede |
|---|---|
| `📬 Benvenuto` | @everyone (aperta) |
| `📜 Regole` | @everyone, solo lettura (bot ci scrive le regole) |
| `🔔 Notifiche` | @everyone, solo lettura (avvisi bot: nuovi episodi, errori) |
| `💬 Anime-Talk` | solo `🔓 Membro` |
| `👀 Watchlist` | solo `🔓 Membro` (canale-meta per `/condividi`) |
| `🔍 Supporto` | solo `🔓 Membro` |

Per le stanze a sigillo: `Allow: 🔓 Membro`, `Deny: @everyone` (il "sblocco": chi ha il ruolo le vede e ci entra). `📬 Benvenuto` + `📜 Regole` + `🔔 Notifiche` restano a @everyone.

## Design — flusso Rito (il cuore)

1. **`on_member_join(member)`**: se la stanza di Benvenuto esiste, il bot ci posta l'embed otaku di benvenuto ("Eccoci, {nome}! 🍥 …presentati qui sotto…").
2. **`on_message(message)`**: se il canale è quello di Benvenuto (ID memorizzato da `/setup-rooms` in `guild_state.json`):
   - ignora `message.author.bot`
   - ignora se l'autore **ha già** il ruolo `🔓 Membro` (idempotenza)
   - se `len(message.content.split()) < MIN_PRESENTATION_WORDS` → rispondi *"Senti, {nome}, dammi almeno 3 parole…"* (non sblocca)
   - se ok → `await member.add_roles(role_membro)` → embed *"Sigillo rotto 🎬, {nome}. …"*
3. **Idempotenza**: chi ha già il ruolo e riscrive in Benvenuto riceve *"Sei già uno dei nostri, {nome}. 🍥 Torna in `#💬 Anime-Talk` o `#🔍 Supporto`."*

## Design — voce otaku (le 4 risposte)

1. **Join**: *"Eccoci, {nome}! 🍥 Benvenuto su AniSearch. Rito di passaggio: presentati qui sotto — un messaggio, il tuo nome e l'anime che ti ha salvato la vita. Appena lo leggo, ti sblocco tutto il server. Iniziamo la maratona!"*
2. **Sigillo rotto**: *"Sigillo rotto 🎬, {nome}. Stanza dopo stanza, ci sei dentro. Da ora sei dei nostri."*
3. **Presentazione corta**: *"Senti, {nome}, dammi almeno 3 parole: nome + l'anime che ti ha fatto innamorare. 🍥"*
4. **Già Membro**: *"Sei già uno dei nostri, {nome}. 🍥 Torna in `#💬 Anime-Talk` o in `#🔍 Supporto`."*

Le risposte dei comandi slash (`/cerca`, `/guarda`…) **non** cambiano ora (otukizzazione opzionale, YAGNI qui).

## Lasciato al builder

- **Nome ruolo**: `🔓 Membro` (esatto, con emoji). Esiste → riutilizza l'ID; no → crealo, permessi `0`.
- **ID canale Benvenuto**: memorizzato in `scripts/discord_bot/guild_state.json` per `on_message` (l'ID è stabile, il nome no). Se manca, il Rito si disattiva silenziosamente (no crash).
- **`MIN_PRESENTATION_WORDS`**: default `3`, in `config.py`.
- **Embed color**: `0x57F287` (verde AniSearch), già usato in `main.py`.
