"""Bot Discord AniSearch — comandi di pairing (Fase 1).

Registra i comandi slash come **guild commands** (visibili subito nel
server, senza attesa di propagazione globale). Ogni comando è un thin
wrapper: la logica di business vive nel backend (`backend.discord_link`)
e in `logic` (funzioni pure).

Per partire serve:
    pip install -r scripts/discord_bot/requirements.txt
    BOT_TOKEN=... GUILD_ID=... DATABASE_URL=... python scripts/discord_bot/main.py
"""
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Optional

# I log usano emoji: se stdout è redirect (service, log file) la console
# Windows usa cp1252 e crasha. Forza UTF-8 con fallback.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# Il bot è a parte ma riutilizza il backend: il repo root va sul path.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).parent))  # config, logic

import discord
from discord import app_commands

import config
import logic
from backend import discord_link
from backend.database import AnimeDatabase
from backend.scraper import AnimeWorldScraper
from scripts.monitor_episodes import diff_new_episodes

import afk

from rito import GuildRito, _state as rito_state, write_state as rito_write_state
from setup_rooms import setup_rooms
from tickets import ticket_embed, ticket_close_embed, thread_name, save_state as ticket_save, close_state as ticket_close, load_state as ticket_state
from releases import build_release_embed
import banners
import regole
import sections
import voicer
import welcome
import pinned

# Immagine del benvenuto (04 "Sigillo"): generata in out/welcome/, qui il
# copy che il bot usa per il pin e l'allegato del messaggio di join.
_WELCOME_IMAGE = Path(__file__).resolve().parent / "assets" / "welcome.png"

_SCRAPER = AnimeWorldScraper()
_DB = AnimeDatabase()
# Path di scripts/monitor_state.json (scritto dal monitor del Task 2)
_STATE_FILE = Path(__file__).resolve().parents[1] / "monitor_state.json"


class AniSearchBot(discord.Client):
    def __init__(self):
        # Intent: oltre a quelli default, Rito di Passaggio ha bisogno di
        # Server Members (on_member_join) e Message Content (on_message in
        # #📬 Benvenuto). Devono essere accesi sia nel Developer Portal
        # (privilegiati, il bot deve averli "permessi") sia qui, altrimenti
        # il client non li sottoscrive e gli eventi non arrivano mai.
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        # Prima super(): il CommandTree serve client.http (setup in Client.__init__)
        super().__init__(intents=intents, command_prefix="!")
        self.tree = app_commands.CommandTree(client=self)
        # Lobby vocale '➕ | Nuova Stanza': registro gli ID delle stanze
        # vocali private generate al volo (solo quelle vanno cancellate a
        # svuoto; la lobby no). Inizialmente vuota; popolate in setup_hook.
        self._private_rooms = {}      # room_id (int) -> owner_user_id (str)
        self._lobby_id = None        # id della lobby '➕ | Nuova Stanza'
        self._afk_id = None          # id della stanza AFK (ensure_afk_channel)
        self._afk_last_active = {}   # user_id (str) -> ts ultimo evento di voce
        self._afk_sweep_task = None  # task afk_sweep (avviato in on_ready)
        self._afk_disarmed_cycles = 0  # cicli da disarmato (re-ensure rate-limited)

    async def setup_hook(self):
        # Tabelli DB (create_all) incluse quelle usate solo dal pairing
        # (DiscordLink): _ensure_init() crea solo ciò che manca, è idempotente.
        await _DB.ensure_schema()
        # Lobby vocale '➕ | Nuova Stanza': localizzala (o creala) e
        # memorizzane l'ID per on_voice_state_update.
        await self._ensure_lobby()
        # Pulsante ✅ persistente delle regole: va registrato UNA SOLA VOLTA
        # al boot (timeout=None) così sopravvive ai restart del bot.
        self.add_view(regole.RegoleView())
        # Trasforma i comandi del tree in guild commands e li sincronizza.
        guild = discord.Object(id=int(config.GUILD_ID))
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        # Il `discord.Object` non ha cache dei canali: regole/benvenuto
        # leggono guild.text_channels, quindi qui serve la guild REALE
        # (fetch_guild + cache, come in _ensure_lobby). Senza il fetch il
        # publish falliva silenziosamente al boot ("'Object' has no
        # attribute 'text_channels'").
        real_guild = await self.fetch_guild(int(config.GUILD_ID))
        # Pubblica (una volta, pinnata) le regole in #📜 Regole: il gate del
        # Rito (regole_accepted) le presuppone. Idempotente.
        try:
            await regole.publish_rules(real_guild)
        except Exception as exc:
            print(f"⚠️ Regole non pubblicate (stanza mancante?): {exc}")
        # Stanza AFK per inattivi vocali: usala se esiste (match per nome
        # normalizzato), creala in fondo se no; aplica le permission (speak
        # negato a @everyone) in ogni caso. Idempotente. Se fallisce,
        # _afk_id resta None → lo sweep (task 3) si disarma.
        try:
            self._afk_id = (await afk.ensure_afk_channel(real_guild)).id
            print(f"🌙 Stanza AFK pronta (id {self._afk_id})")
        except Exception as exc:
            self._afk_id = None
            print(f"⚠️ AFK non pronto (sweep disarmato): {exc}")
        # Benvenuto pinnato in #📬 Benvenuto: PRIMA l'immagine, POI il
        # messaggio (ordine dei pin = ordine di lettura). Idempotente.
        try:
            await welcome.publish_welcome(real_guild, _WELCOME_IMAGE)
        except Exception as exc:
            print(f"⚠️ Benvenuto non pubblicato (stanza mancante?): {exc}")
        # Banner-immagine di sezione pinnati in cima al primo canale di ogni
        # sezione (stesso passo di /organizza, idempotente: un banner già
        # pinnato non viene riduplicato). Attenzione: la guild di
        # fetch_guild è "parziale" (cache canali vuoti), quindi i piani si
        # costruiscono sui canali REST, non su real_guild.text_channels.
        try:
            fetched = await real_guild.fetch_channels()
            cats_norm = {sections.norm_name(c.name) for c in fetched
                         if c.type == discord.ChannelType.category}
            text_chans = [c for c in fetched if c.type == discord.ChannelType.text]
            # Attenzione: categorie e canali possono avere lo stesso nome
            # normalizzato ('🔴 REGOLE' e '📜 Regole' -> entrambi 'regole'):
            # il piano canali si costruisce SOLO sui testuali, altrimenti la
            # categoria "ruberebbe" il nome e publish_banner ci cadrebbe sopra
            # (CategoryChannel non ha .pins()).
            chans_norm = {sections.norm_name(c.name) for c in text_chans}
            chan_by_norm = {sections.norm_name(c.name): c for c in text_chans}
            for op in sections.plan_layout(cats_norm, chans_norm):
                if op.get("kind") != "banner":
                    continue
                chan = chan_by_norm.get(op["channel"])
                if chan is not None:
                    await banners.publish_banner(chan, op["banner"])
        except Exception as exc:
            print(f"⚠️ Banner sezioni non pubblicati: {exc}")
        # Le immagini pinnate (benvenuto + banner di sezione) restano IN CIMA
        # alla lista Pinned di ogni canale: ri-pinnate per ultime. Idempotente.
        try:
            await pinned.ensure_images_on_top(self, config.GUILD_ID)
        except Exception as exc:
            print(f"⚠️ Ripin immagini non riuscito (manca perm. Pinned?): {exc}")
        print(f"✅ Bot pronto. Comandi registrati come guild commands su {config.GUILD_ID}")

    async def _ensure_lobby(self):
        """Assicura il canale vocale '➕ | Nuova Stanza'. Idempotente.

        `fetch_guild` restituisce una guild 'parziale' (voice_channels vuoto):
        se la cercassi lì, a ogni avvio ne creerei una di più. Uso
        `fetch_channels()` (REST) per vedere quante lobby esistono davvero.
        La creazione è IN FONDO (position = numero di canali già presenti).
        """
        guild = await self.fetch_guild(int(config.GUILD_ID))
        channels = await guild.fetch_channels()
        target = sections.norm_name(voicer.LOBBY_NAME)
        for ch in channels:
            if ch.type == discord.ChannelType.voice and sections.norm_name(ch.name) == target:
                self._lobby_id = ch.id
                print(f"➕ Lobby vocale esistente: {ch.name} ({ch.id})")
                return
        lobby = await guild.create_voice_channel(
            voicer.LOBBY_NAME, position=len(channels),
            reason="Lobby Stanza on-demand (in fondo)",
        )
        self._lobby_id = lobby.id
        print(f"➕ Lobby vocale creata: {lobby.name} ({lobby.id})")

    async def on_voice_state_update(self, member, before, after):
        """Lobby '➕ | Nuova Stanza': entra -> stanza privata; si svuota -> cancella.
        + AFK: ogni evento di voce (NON-bot) reset il timer inattività
        dell'utente, eccetto il move effettuato dallo stesso sweep."""
        guild = after.guild
        # AFK: reset del timer su ogni cambio di voce di un membro non-bot.
        # NON reset quando il bot ha appena spostato l'utente IN AFK (prima è
        # una stanza vera, ora è AFK): quel move è l'effetto dello sweep, non
        # una scelta dell'utente (funzione pura: afk.should_reset_voice_event).
        # Guild-scoping: track solo la guild del server configurato (niente
        # noise se il bot viene invitato altrove).
        if (
            not member.bot
            and guild is not None
            and guild.id == int(config.GUILD_ID)
            and self._afk_id is not None
            and afk.should_reset_voice_event(before, after, self._afk_id)
        ):
            uid = str(member.id)
            self._afk_last_active[uid] = afk.reset_active(
                self._afk_last_active.get(uid), time.time())
        # Lobby: entra -> genera stanza privata; si svuota -> la cancella.
        if not self._lobby_id or member.bot:
            return
        # SPAWN: è entrato nella lobby (prima non c'era).
        if voicer.should_spawn(before, after, self._lobby_id):
            try:
                # La stanza on-demand va IN FONDO: position = numero di
                # canali già nella guild (cache; se vuota, REST one-shot).
                n_channels = len(guild.channels) or len(await guild.fetch_channels())
                room = await guild.create_voice_channel(
                    voicer.room_name(member.display_name),
                    position=n_channels,
                    user_limit=0,
                    reason=f"Stanza on-demand per {member} (in fondo)",
                )
                self._private_rooms[room.id] = str(member.id)
                await member.move_to(room, reason="Generata da ➕ Nuova Stanza")
            except Exception as exc:
                print(f"voicer spawn err: {exc}")
        # CLEANUP: è uscito da una stanza che il bot ha creato e si è svuotata.
        if after.channel is None or after.channel.id not in self._private_rooms:
            return
        if before.channel is None or before.channel.id != after.channel.id:
            return
        room_members = [m for m in after.channel.members if not m.bot]
        if voicer.should_cleanup(after.channel.id, room_members, set(self._private_rooms)):
            try:
                await after.channel.delete(reason="Stanza on-demand vuota")
            except Exception:
                pass
            self._private_rooms.pop(after.channel.id, None)

    # ---- AFK: sweep degli inattivi vocali ----

    async def afk_sweep(self):
        """Ogni SWEEP_INTERVAL secondi: chi non ha prodotto eventi di voce
        per AFK_TIMEOUT viene spostato nella stanza AFK. Il primo giro dopo
        un restart REGISTRA gli orari (niente sweep immediato su chi è già
        dentro); chi il bot ha lui stesso spostato in AFK non riceve reset
        (il move è effetto, non scelta — see on_voice_state_update)."""
        while True:
            await asyncio.sleep(afk.SWEEP_INTERVAL)
            try:
                guild = self.get_guild(int(config.GUILD_ID))
                if guild is None:
                    continue
                if self._afk_id is None:
                    # Disarmato (ensure fallito a boot o stanza cancellata):
                    # ri-ensure rate-limited (ogni ~10 min) → auto-ripristino
                    # senza attendere un deploy.
                    self._afk_disarmed_cycles += 1
                    if afk.reensure_due(self._afk_disarmed_cycles):
                        try:
                            chan = await afk.ensure_afk_channel(guild)
                            self._afk_id = chan.id
                            self._afk_disarmed_cycles = 0
                            print(f"🌙 AFK ri-pronta in sweep: {chan.name} ({chan.id})")
                        except Exception as exc:
                            print(f"afk re-ensure err: {exc}")
                    continue
                afk_chan = guild.get_channel(self._afk_id)
                if afk_chan is None:
                    # Cancellata dall'admin: disarmo; il ri-ensure rate-limited
                    # nei cicli successivi la ripristina (~10 min).
                    self._afk_id = None
                    continue
                members = [(str(m.id), m.bot, vc)
                           for vc in guild.voice_channels for m in vc.members]
                afk.record_activity(self._afk_last_active, members, time.time())
                to_move = afk.plan_sweep(
                    members, self._afk_id, self._afk_last_active,
                    time.time(), afk.AFK_TIMEOUT)
                for uid in to_move:
                    member = guild.get_member(int(uid))
                    if member is None:
                        continue  # cache parziale: salta questo giro
                    await member.move_to(
                        afk_chan, reason="AFK: inattivo vocale > 10 min")
                    print(f"🌙 AFK: spostato {member} (inattivo > {afk.AFK_TIMEOUT // 60} min)")
            except Exception as exc:
                print(f"afk_sweep err: {exc}")

    async def on_ready(self):
        """Avvia lo sweep una sola volta, dopo la connessione."""
        if self._afk_sweep_task is None or self._afk_sweep_task.done():
            self._afk_sweep_task = asyncio.create_task(self.afk_sweep())
            print(f"🌙 afk_sweep avviato (scan ogni {afk.SWEEP_INTERVAL}s, "
                  f"timeout {afk.AFK_TIMEOUT // 60} min)")

    async def close(self):
        """Client.close + cancella lo sweep (discord.py chiama close() alla
        chiusura di `async with bot`)."""
        if self._afk_sweep_task is not None:
            self._afk_sweep_task.cancel()
        await super().close()

    # ---- Rito di Passaggio: eventi ----

    @staticmethod
    def _welcome_id(state: dict) -> int:
        """ID int del canale Benvenuto dallo state, o 0 se assente/'' (sentinel).

        `setup_rooms` può salvare welcome_channel_id="" se la stanza non è
        risolvibile; `int("")` crasherebbe gli handler (RF review #5).
        """
        raw = state.get("welcome_channel_id", "")
        return int(raw) if raw else 0

    def _regole_gate(self, guild_id: str):
        """Callabile (user_id_str) -> bool per il Rito: True solo se l'utente
        ha premuto ✅ sulle regole (regole.py). Legato alla guild corrente."""
        def gate(user_id: str) -> bool:
            return regole.rules_accepted(guild_id, user_id)
        return gate

    async def on_member_join(self, member):
        state = rito_state().get("guilds", {}).get(str(config.GUILD_ID), {})
        if not state:
            return  # Rito disattivato (niente /setup-rooms fatto)
        guild = self.get_guild(int(config.GUILD_ID))
        if guild is None:
            return
        w_id = self._welcome_id(state)
        if not w_id:
            return
        rito = GuildRito(guild, str(w_id), state["role_membro_id"],
                         regole_accepted=self._regole_gate(str(config.GUILD_ID)))
        embed = await rito.on_member_join(member)
        if embed:
            ch = guild.get_channel(w_id)
            if ch:
                await ch.send(embed=embed)

    async def on_message(self, message):
        # RF3: niente bot né sé stessi
        if message.author.bot:
            return
        state = rito_state().get("guilds", {}).get(str(config.GUILD_ID), {})
        if not state:
            return
        w_id = self._welcome_id(state)
        if not w_id or message.channel_id != w_id:
            return
        guild = message.guild
        rito = GuildRito(guild, str(w_id), state["role_membro_id"],
                          regole_accepted=self._regole_gate(str(config.GUILD_ID)))
        member = message.author
        embed, _asignato = await rito.on_message_in_welcome(member, message.content)
        if embed:
            await message.reply(embed=embed, mention_author=True)


bot = AniSearchBot()


@bot.tree.command(name="collega", description="Richiedi il codice per collegare Discord al tuo account AniSearch")
@app_commands.describe(email="La tua email AniSearch")
@app_commands.guild_only()
async def collega(interaction: discord.Interaction, email: str):
    # defer() subito: l'ACK a Discord parte prima del DB, così non si vede
    # mai "L'applicazione non ha risposto" (connessioni DB lente/morte).
    await interaction.response.defer(ephemeral=True)
    try:
        token, message = await discord_link.request_discord_code(email)
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore DB durante /collega: {str(exc)[:200]}", ephemeral=True)
        return
    # In dev (SMTP non configurato) `message` contiene il codice; lo mostro
    # in modo effimero così lo leggo. In produzione arriva per email.
    if token is None:
        await interaction.followup.send(f"❌ {message}", ephemeral=True)
    else:
        await interaction.followup.send(f"🔗 {message}", ephemeral=True)


@bot.tree.command(name="collega-verifica", description="Completa il collegamento con il codice ricevuto per email")
@app_commands.describe(email="La tua email AniSearch", codice="Il codice di collegamento (6-8 char)")
@app_commands.guild_only()
async def collega_verifica(interaction: discord.Interaction, email: str, codice: str):
    await interaction.response.defer(ephemeral=True)
    try:
        discord_id = logic.resolve_user_id(interaction.user)
        user_id = await discord_link.complete_discord_link(discord_id, email, codice)
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore DB durante /collega-verifica: {str(exc)[:200]}", ephemeral=True)
        return
    if user_id:
        await interaction.followup.send(
            "✅ Discord collegato al tuo account AniSearch. Ora /watchlist e /guarda sono tuoi.",
            ephemeral=True,
        )
    else:
        await interaction.followup.send(
            "❌ Codice non valido o scaduto. Ricontrolla, o riprova /collega.",
            ephemeral=True,
        )


@bot.tree.command(name="stacca", description="Togli il collegamento Discord dal tuo account AniSearch")
@app_commands.guild_only()
async def stacca(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    try:
        discord_id = logic.resolve_user_id(interaction.user)
        ok = await discord_link.unlink_discord(discord_id)
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore DB durante /stacca: {str(exc)[:200]}", ephemeral=True)
        return
    if ok:
        await interaction.followup.send("✅ Discord staccato dal tuo account.", ephemeral=True)
    else:
        await interaction.followup.send("Non c'era un account collegato a questo Discord.", ephemeral=True)


def _state():
    """Leggi lo state del monitor (wrapper {prev,cur,titles}). Robusto ai formati."""
    if not _STATE_FILE.exists():
        return {}, {}, {}
    try:
        data = json.loads(_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}, {}, {}
    if isinstance(data, dict) and "cur" in data:
        return data.get("prev") or {}, data.get("cur") or {}, data.get("titles") or {}
    # legacy flat {id: {...}} -> tutto in cur, nessun prev
    return {}, data, {}


@bot.tree.command(name="cerca", description="Cerca un anime sul catalogo")
@app_commands.describe(titolo="Il titolo da cercare")
@app_commands.guild_only()
async def cerca(interaction: discord.Interaction, titolo: str):
    await interaction.response.defer()
    results = await asyncio.to_thread(_SCRAPER.search, titolo, 5)
    embed_dict = logic.build_search_embed(results)
    embed = discord.Embed.from_dict({k: v for k, v in embed_dict.items() if v is not None})
    if results and results[0].get("image"):
        embed.set_thumbnail(url=results[0]["image"])
    await interaction.followup.send(embed=embed)


@bot.tree.command(name="guarda", description="Link diretto al video di un episodio")
@app_commands.describe(anime="Titolo dell'anime", episodio="Numero di episodio (default 1)")
@app_commands.guild_only()
async def guarda(interaction: discord.Interaction, anime: str, episodio: int = 1):
    await interaction.response.defer()
    try:
        results = await asyncio.to_thread(_SCRAPER.search, anime, 5)
        if not results:
            await interaction.followup.send(f"❌ Nessun anime trovato per «{anime}».", ephemeral=True)
            return
        first = results[0]
        detail = await asyncio.to_thread(_SCRAPER.get_anime_detail, first["url"])
        eps = detail.get("episodes", [])
        # cerca l'episodio per numero (campi "number" dell'parser, o index)
        ep = None
        for e in eps:
            num = str(e.get("number", "")).strip()
            if num == str(episodio):
                ep = e
                break
        if ep is None:
            await interaction.followup.send(
                f"❌ Episodio {episodio} non trovato per «{first.get('title')}».",
                ephemeral=True,
            )
            return
        video_url = await logic.resolve_video_url(_DB, _SCRAPER, ep)
        if not video_url:
            await interaction.followup.send(
                "⚠️ Non sono riuscito a risolvere l'URL del video (scraping fallito o link scaduto).",
                ephemeral=True,
            )
            return
        e = discord.Embed(
            title=f"▶ {first.get('title')} — ep {ep.get('number', episodio)}",
            url=video_url,
            description=f"Apri il video diretto (mp4/m3u8):\n{video_url}",
            color=0x57F287,
        )
        if first.get("image"):
            e.set_image(first["image"])
        await interaction.followup.send(embed=e, ephemeral=True)
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore su /guarda: {str(exc)[:200]}", ephemeral=True)


@bot.tree.command(name="nuovo", description="Anime con nuovi episodi (da ultimo check del monitor)")
@app_commands.guild_only()
async def nuovo(interaction: discord.Interaction):
    # defer() subito: l'ACK a Discord parte prima del lavoro, così non si
    # vede "L'applicazione non ha risposto" se il read dello state (disco
    # Render effimero, lento al cold start) o l'event loop sono lenti.
    await interaction.response.defer()
    try:
        prev, cur, titles = await asyncio.to_thread(_state)
        new_eps = diff_new_episodes(prev, cur)
        embed = logic.new_episodes_embed(new_eps, titles)
        await interaction.followup.send(
            embed=discord.Embed.from_dict({k: v for k, v in embed.items() if v is not None})
        )
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore su /nuovo: {str(exc)[:200]}", ephemeral=True)


# ---- Watchlist (account-based, opt-in via /collega) ----
_UNLINKED = "❌ Prima collega Discord: esegui /collega, poi /collega-verifica."


async def _require_user(interaction):
    """L'utente AniSearch collegato a questo Discord (o None se non collegato)."""
    discord_id = logic.resolve_user_id(interaction.user)
    return await discord_link.resolve_user_by_discord(discord_id)


async def _ensure_anime(result: dict) -> None:
    """Upsert una riga Anime minima (id/title/url/image) per il risultato.

    La tabella Watchlist ha FK su Anime.id: su un DB fresco (o se lo scraper
    restituisce uno slug non ancora indicizzato) l'inserimento di una
    watchlist fallirebbe per FK (Postgres) o resterebbe invisibile (SQLite,
    join interno). `add_batch(mode='ignore')` crea la riga se manca.
    """
    await _DB.add_batch([result], mode="ignore")


_watchlist = app_commands.Group(name="watchlist", description="La tua watchlist AniSearch (per account)")


@_watchlist.command(name="add", description="Aggiungi un anime alla tua watchlist")
@app_commands.describe(anime="Titolo dell'anime da aggiungere")
@app_commands.guild_only()
async def watchlist_add(interaction: discord.Interaction, anime: str):
    await interaction.response.defer(ephemeral=True)
    try:
        user = await _require_user(interaction)
        if not user:
            await interaction.followup.send(_UNLINKED, ephemeral=True)
            return
        results = await asyncio.to_thread(_SCRAPER.search, anime, 5)
        if not results:
            await interaction.followup.send(f"❌ Nessun anime trovato per «{anime}».", ephemeral=True)
            return
        first = results[0]
        await _ensure_anime(first)
        await _DB.save_watchlist(user["id"], first["id"])
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore durante /watchlist add: {str(exc)[:200]}", ephemeral=True)
        return
    await interaction.followup.send(f"✅ Aggiunto **{first.get('title') or first['id']}** alla tua watchlist.")


@_watchlist.command(name="remove", description="Rimuovi un anime dalla tua watchlist")
@app_commands.describe(anime="Titolo dell'anime da rimuovere")
@app_commands.guild_only()
async def watchlist_remove(interaction: discord.Interaction, anime: str):
    await interaction.response.defer(ephemeral=True)
    try:
        user = await _require_user(interaction)
        if not user:
            await interaction.followup.send(_UNLINKED, ephemeral=True)
            return
        results = await asyncio.to_thread(_SCRAPER.search, anime, 5)
        if not results:
            await interaction.followup.send(f"❌ Nessun anime trovato per «{anime}».", ephemeral=True)
            return
        first = results[0]
        await _DB.remove_watchlist(user["id"], first["id"])
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore durante /watchlist remove: {str(exc)[:200]}", ephemeral=True)
        return
    await interaction.followup.send(f"✅ Rimosso **{first.get('title') or first['id']}** dalla tua watchlist.")


@_watchlist.command(name="list", description="La tua watchlist AniSearch")
@app_commands.guild_only()
async def watchlist_list(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    try:
        user = await _require_user(interaction)
        if not user:
            await interaction.followup.send(_UNLINKED, ephemeral=True)
            return
        items = await _DB.get_watchlist(user["id"])
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore DB durante /watchlist list: {str(exc)[:200]}", ephemeral=True)
        return
    embed = logic.build_watchlist_embed(items)
    await interaction.followup.send(embed=discord.Embed.from_dict({k: v for k, v in embed.items() if v is not None}))


bot.tree.add_command(_watchlist)


@bot.tree.command(name="condividi", description="Pubblica la tua watchlist in un canale")
@app_commands.describe(canale="Nome del canale di destinazione (default: #watchlist)")
@app_commands.guild_only()
async def condividi(interaction: discord.Interaction, canale: str = "watchlist"):
    await interaction.response.defer(ephemeral=True)
    try:
        user = await _require_user(interaction)
        if not user:
            await interaction.followup.send(_UNLINKED, ephemeral=True)
            return
        items = await _DB.get_watchlist(user["id"])
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore DB durante /condividi: {str(exc)[:200]}", ephemeral=True)
        return
    embed = logic.build_share_embed(items, user["username"])
    payload = discord.Embed.from_dict({k: v for k, v in embed.items() if v is not None})

    target = None
    # Discord sanitizza i nomi dei canali (lower + spazi → '-') e /setup-rooms
    # li crea con emoji: "👀-watchlist". Il confronto va fatto sulla forma
    # normalizzata (senza emoji), altrimenti il default "watchlist" non matcha
    # mai e /condividi pubblica sempre "qui".
    def _canon(name: str) -> str:
        import re
        s = re.sub(r"[^\w\s-]", "", name)  # via emoji e altro non-word
        return s.strip().lower().replace(" ", "-")

    want = _canon(canale)
    for c in interaction.guild.text_channels:
        if _canon(c.name) == want or _canon(c.name) == _canon(f"#{canale}"):
            target = c
            break
    if target:
        await target.send(embed=payload)
        await interaction.followup.send(f"✅ Watchlist pubblicata su **#{target.name}**.", ephemeral=True)
    else:
        await interaction.followup.send(f"⚠️ Canale «{canale}» non trovato, la pubblico qui.", ephemeral=True)
        await interaction.followup.send(embed=payload)


@bot.tree.command(name="setup-rooms", description="Crea le stanze di AniSearch + ruolo 🔓 Membro (admin)")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def setup_rooms_cmd(interaction: discord.Interaction):
    """Idempotente: crea solo le stanze/ruolo che mancano, poi salva gli ID
    in guild_state.json così on_message/on_member_join sanno dove operare."""
    await interaction.response.defer(ephemeral=True)
    try:
        result = await setup_rooms(interaction.guild)
        rito_write_state(
            str(interaction.guild.id),
            result["welcome_channel_id"],
            result["role_membro_id"],
        )
        n = len(result["created_channels"])
        if n:
            await interaction.followup.send(
                f"✅ Stanze pronte 🏯: create {n} ({', '.join(result['created_channels'])}). "
                "Ruolo `🔓 Membro` attivo: chi si presenta in `#📬 Benvenuto` lo sblocca tutto.",
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                "✅ Tutto già presente (niente creato). Ruolo `🔓 Membro` attivo.",
                ephemeral=True,
            )
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore su /setup-rooms: {str(exc)[:200]}", ephemeral=True)


@bot.tree.command(name="organizza", description="Riordina le stanze nelle 4 sezioni: banner in cima, categorie + stanze in fondo (admin)")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def organizza(interaction: discord.Interaction):
    """Applica (idempotente) il piano di `sections.plan_layout` nel suo ordine:

      1. **banner** — immagine pinnata in cima al primo canale della sezione
         (primo messaggio del canale → resta in cima sopra qualsiasi testo);
      2. **categorie** — le 4 sezioni mancanti, create IN FONDO al server;
      3. **move** — ogni stanza Rito IN FONDO alla sua categoria.

    La lobby vocale è garantita da _ensure_lobby (setup_hook).
    """
    await interaction.response.defer(ephemeral=True)
    try:
        guild = interaction.guild
        # `plan_layout` riceve nomi normalizzati e restituisce le op IN
        # ORDINE DI APPLICAZIONE (banner → create_category → move).
        cats_norm = {sections.norm_name(c.name) for c in guild.categories}
        chans_norm = {sections.norm_name(c.name) for c in guild.text_channels}
        plan = sections.plan_layout(cats_norm, chans_norm)

        # mappa chiave → categoria (creata qui o già esistente)
        cat_by_key = {sections.norm_name(c.name): c for c in guild.categories}
        # mappa chiave canale → TextChannel
        chan_by_norm = {sections.norm_name(c.name): c for c in guild.text_channels}

        created, moved, bannered = [], [], []

        for op in plan:
            kind = op["kind"]
            if kind == "create_category":
                cat = await guild.create_category(
                    op["name"], position=op["position"], reason="Sezione AniSearch (in fondo)",
                )
                cat_by_key[op["key"]] = cat
                created.append(op["name"])
                # aggiorna la mappa dei canali: la categoria nuova non contiene
                # ancora nulla (il move ci arriva dopo), ma il counter di
                # bottom per categoria parte da 0 → ok.
            elif kind == "banner":
                chan = chan_by_norm.get(op["channel"])
                if chan is None:
                    continue
                if await banners.publish_banner(chan, op["banner"]):
                    bannered.append(op["banner"])
            else:  # "move"
                target_key = op["category"]
                target = cat_by_key.get(target_key)
                chan = chan_by_norm.get(op["channel"])
                if target is None or chan is None:
                    continue
                if chan.parent_id == target.id:
                    continue  # già nella categoria (idempotenza)
                # edit(category=target) SENZA position: PATCH /channels con
                # solo parent_id → Discord ALLOGA IL CANALE IN FONDO alla
                # nuova categoria (comportamento API documentato). Niente
                # position: quella è un indice GLOBALE del bucket dei canali
                # testuali (bulk_channel_update), non un indice dentro la
                # categoria — passarla sbagliata sposterà la stanza in cima.
                await chan.edit(category=target, reason=f"Sezione {target.name}")
                moved.append(chan.name)

        # Le immagini pinnate (banner di sezione) restano IN CIMA alla lista
        # Pinned di ogni canale: ri-pinnate per ultime. Idempotente.
        for op in plan:
            if op.get("kind") == "banner":
                chan = chan_by_norm.get(op["channel"])
                if chan is not None:
                    await pinned.keep_images_on_top(chan)

        msg = (f"✅ Sezioni pronte. Banner: {bannered or 'nessuno'}; "
               f"categorie create: {created or 'nessuna'}; "
               f"canali sistemati in fondo: {moved or 'nessuno'}.")
        await interaction.followup.send(msg, ephemeral=True)
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore su /organizza: {str(exc)[:200]}", ephemeral=True)


# ---- Supporto: ticket (threads su #🔍-supporto) + notifiche uscite ----

def _find_room_norm(guild, canon: str):
    """Trova una stanza Rito per nome normalizzato (Discord lo sanitizza:
    '🔍 Supporto' → '🔍-supporto'). Confronto senza emoji + lower + spazi→-."""
    import re
    for c in guild.text_channels:
        s = re.sub(r"[^\w\s-]", "", c.name)  # via emoji/caratteri non-word
        if s.strip().lower().replace(" ", "-") == canon:
            return c
    return None


@bot.tree.command(name="ticket", description="Apri un ticket di supporto in #🔍 Supporto")
@app_commands.describe(motivo="Motivo del ticket (es. problema con /guarda)")
@app_commands.guild_only()
async def ticket(interaction: discord.Interaction, motivo: str = ""):
    await interaction.response.defer(ephemeral=True)
    # uno solo per persona (idempotenza)
    if str(interaction.user.id) in ticket_state():
        await interaction.followup.send("Hai già un ticket aperto. Chivilo con **/chiudi-ticket** quando è risolto. 🍥", ephemeral=True)
        return
    support = _find_room_norm(interaction.guild, "supporto")
    if support is None:
        await interaction.followup.send("⚠️ Stanza `#🔍 Supporto` non trovata (lanci /setup-rooms?)", ephemeral=True)
        return
    # Thread autonomo nella stanza Supporto (niente aggancio a un messaggio).
    # auto_archive_duration in MINUTI: 480 = 1 giorno (niente enum da importare).
    try:
        th = await support.create_thread(
            name=thread_name(motivo),
            auto_archive_duration=480,
            invitable=False,
            reason=f"Ticket di {interaction.user}",
        )
    except Exception as exc:
        await interaction.followup.send(f"❌ Non sono riuscito ad aprire il ticket: {str(exc)[:150]}", ephemeral=True)
        return
    embed = discord.Embed.from_dict(ticket_embed(interaction.user.display_name, motivo))
    await th.send(embed=embed)
    ticket_save(str(interaction.user.id), str(th.id))
    await interaction.followup.send(f"✅ Ticket aperto: **#{th.name}** in `#🔍 Supporto`. Un operatore arriva.", ephemeral=True)


@bot.tree.command(name="chiudi-ticket", description="Chiudi il tuo ticket di supporto")
@app_commands.guild_only()
async def chiudi_ticket(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    uid = str(interaction.user.id)
    thread_id = ticket_state().get(uid)
    if not thread_id:
        await interaction.followup.send("Non hai un ticket aperto. 🍥", ephemeral=True)
        return
    thread = interaction.guild.get_thread(int(thread_id))
    if thread is None:
        for t in interaction.guild.threads:
            if str(t.id) == thread_id:
                thread = t
                break
    if thread is not None and not thread.archived:
        try:
            await thread.edit(archived=True, reason=f"Ticket chiuso da {interaction.user}")
        except Exception:
            pass
    ticket_close(uid)
    embed = discord.Embed.from_dict(ticket_close_embed(interaction.user.display_name))
    await interaction.followup.send(embed=embed, ephemeral=True)


@bot.tree.command(name="annuncia-uscite", description="Pubblica le uscite (nuovi episodi + capitoli) in #🔔 Notifiche")
@app_commands.guild_only()
async def annuncia_uscite(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    try:
        # anime: diff del monitor (stesso stato di /nuovo)
        prev, cur, titles = _state()
        new_eps = diff_new_episodes(prev, cur)
        # manga: homepage MangaWorld (thread per non bloccare il loop)
        from backend.manga_scraper import MangaWorldScraper
        _MANGA = MangaWorldScraper()
        latest_manga = await asyncio.to_thread(_MANGA.get_latest_chapters)
        digest = build_release_embed(new_eps, titles, latest_manga)
        embed = discord.Embed.from_dict(digest)
        notif = _find_room_norm(interaction.guild, "notifiche")
        if notif is None:
            await interaction.followup.send("⚠️ Stanza `#🔔 Notifiche` non trovata.", ephemeral=True)
            return
        await notif.send(embed=embed)
        await interaction.followup.send("📡 Uscite pubblicate in `#🔔 Notifiche`. 🍥", ephemeral=True)
    except Exception as exc:
        await interaction.followup.send(f"❌ Errore su /annuncia-uscite: {str(exc)[:200]}", ephemeral=True)


if __name__ == "__main__":
    if not config.BOT_TOKEN:
        raise SystemExit(
            "BOT_TOKEN non impostato. Esegui: "
            "BOT_TOKEN=... GUILD_ID=... python main.py"
        )

    async def _run():
        health = None
        if config.HOST_MODE:
            # Render free tier: senza traffico l'istanza addormenta. /health
            # su :8080 (p ding del workflow render_keepalive.yml) la tiene
            # sveglia. In locale la porta può essere già occupata: in quel
            # caso uvicorn logga l'errore di bind e il bot continua senza
            # l'endpoint (contratto HOST_MODE).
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

        # async with bot: setup_hook alla login (sync comandi, schema DB,
        # room) e close() all'uscita — stesso lifecycle di bot.run(), ma
        # dentro il loop già aperto così convive col task uvicorn.
        async with bot:
            await bot.start(config.BOT_TOKEN)

        # bot.start() ritorna solo alla chiusura del websocket: spegnere il
        # server /health prima di uscire (Render lo vede down).
        if health is not None:
            health.should_exit = True

    asyncio.run(_run())
