"""Funzioni pure del bot AniSearch.

Niente dipendenza dal client Discord: ogni qui' è testabile senza
`discord`. I comandi in `main.py` sono thin wrapper su queste funzioni.
"""


def resolve_user_id(member) -> str:
    """L'id Discord del chiamante, come stringa.

    È la chiave per `resolve_user_by_discord` / `unlink_discord` del
    backend.
    """
    return str(member.id)


def build_search_embed(results: list, limit: int = 5) -> dict:
    """Embed per `/cerca`: primo risultato in testa, link ai player.

    `results` è la forma di `scraper.search` ({title, image, url, ...}).
    Lista vuota -> embed "niente trovato".
    """
    if not results:
        return {
            "title": "Ricerca",
            "description": "Niente trovato.",
            "color": 0x2F3136,
        }

    first = results[0]
    lines = []
    for r in results[:limit]:
        title = r.get("title") or r.get("id") or "s/t"
        year = r.get("year") or ""
        lines.append(f"• **{title}** {('('+year+')') if year else ''}")
    if len(results) > limit:
        lines.append(f"*...e altri {len(results)-limit} risultati*")

    return {
        "title": first.get("title") or "Risultati",
        "description": "\n".join(lines),
        "url": first.get("url") or "",
        "image_url": first.get("image") or "",
        "color": 0x5865F2,
    }


def new_episodes_embed(new_eps: dict, titles: dict) -> dict:
    """Embed per `/nuovo`: anime -> nuovi numeri di episodio.

    `new_eps`: {anime_id: [ep_ids]}; `titles`: {anime_id: titolo}.
    Vuoto -> embed "nessun nuovo episodio".
    """
    if not new_eps:
        return {
            "title": "Nuovi episodi",
            "description": "Nessun nuovo episodio (nessun dato recente).",
            "color": 0x2F3136,
        }

    lines = []
    for anime_id, eps in new_eps.items():
        title = titles.get(anime_id, anime_id)
        shown = ", ".join(str(e) for e in eps[:10])
        more = f" (+{len(eps)-10})" if len(eps) > 10 else ""
        lines.append(f"• **{title}** — ep {shown}{more}")

    return {
        "title": "Nuovi episodi",
        "description": "\n".join(lines),
        "color": 0x57F287,
    }


async def resolve_video_url(db, scraper, ep: dict) -> str:
    """L'URL diretto del video per un episodio.

    Priorità:
    1. `ep['video_url']` già in cache -> torna subito.
    2. Altrimenti risolve via `scraper.get_episode_video_url(ep_id, url)`
       e, se trovato, lo persiste con `db.update_episode_video_url`.
    Ritorna `""` se non risolvibile (il comando mostrerà errore, non crasha).
    """
    cached = ep.get("video_url")
    if cached:
        return cached

    res = scraper.get_episode_video_url(ep.get("id"), ep.get("url"))
    url = (res.get("video_url", "") if isinstance(res, dict) else "") or ""
    if url:
        await db.update_episode_video_url(ep.get("id"), url)
    return url


def build_watchlist_embed(items: list, limit: int = 20) -> dict:
    """Embed per `/watchlist list`: titoli + stato + progresso.

    `items` è la forma di `db.get_watchlist` ({title, watchlist_status, progress, ...}).
    Lista vuota -> embed "watchlist vuota".
    """
    if not items:
        return {
            "title": "Watchlist",
            "description": "Watchlist vuota. Aggiungi qualcosa con /watchlist add.",
            "color": 0x2F3136,
        }

    lines = []
    for it in items[:limit]:
        title = it.get("title") or it.get("id") or "s/t"
        status = it.get("watchlist_status") or "da_guardare"
        progress = it.get("progress")
        prog = f" ({progress}%)" if isinstance(progress, (int, float)) and progress else ""
        lines.append(f"• **{title}** — {status}{prog}")
    if len(items) > limit:
        lines.append(f"*...e altri {len(items)-limit}*")

    return {
        "title": f"Watchlist ({len(items)})",
        "description": "\n".join(lines),
        "color": 0x5865F2,
    }


def build_share_embed(items: list, username: str) -> dict:
    """Embed per `/condividi`: "Watchlist di <username>" + elenco.

    Lista vuota -> embed "watchlist vuota" (niente da condividere).
    """
    base = build_watchlist_embed(items)
    if not items:
        base["title"] = f"Watchlist di {username}"
        return base

    lines = [f"Watchlist di **{username}**:\n"]
    lines += base.get("description", "").split("\n")
    return {
        "title": f"Watchlist di {username}",
        "description": "\n".join(lines),
        "color": 0x57F287,
    }
