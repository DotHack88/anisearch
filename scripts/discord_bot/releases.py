"""Digest uscite per #🔔-notifiche — logica pura (embed).

Combina in un unico embed:
- i nuovi episodi anime (diff del monitor, `new_eps` {anime_id: [ep_ids]})
- i nuovi capitoli manga (homepage MangaWorld, `latest_manga`)

Le funzioni che POPOLANO questi input (scraping/diff) restano nel
chiamante; qui si decide solo come appare il digest.
"""
from config import EMBED_COLOR

MAX_ITEMS = 8  # righe per sezione (non inondare il canale)


def _anime_lines(new_eps: dict, titles: dict) -> list:
    lines = []
    for anime_id, eps in new_eps.items():
        title = titles.get(anime_id, anime_id)
        shown = ", ".join(str(e) for e in eps[:6])
        more = f" (+{len(eps) - 6})" if len(eps) > 6 else ""
        lines.append(f"• **{title}** — ep {shown}{more}")
        if len(lines) >= MAX_ITEMS:
            break
    return lines


def _manga_lines(latest_manga: list) -> list:
    lines = []
    for m in latest_manga:
        title = m.get("title") or m.get("id") or "s/t"
        chaps = m.get("chapters") or []
        new = [c for c in chaps if c.get("is_new")] or chaps[:1]
        shown = ", ".join((c.get("title") or c.get("id") or "") for c in new[:4])
        shown = shown or "nuovi capitoli"
        lines.append(f"• **{title}** — {shown}")
        if len(lines) >= MAX_ITEMS:
            break
    return lines


def build_release_embed(new_eps: dict, titles: dict, latest_manga: list) -> dict:
    """Embed digest uscite per il canale notifiche."""
    a = _anime_lines(new_eps or {}, titles or {})
    m = _manga_lines(latest_manga or [])

    if not a and not m:
        return {
            "title": "Uscite AniSearch",
            "description": "Nessuna uscita recente (anime o manga).\nRiconta in un po' 🍥",
            "color": 0x2F3136,
        }

    desc = []
    if a:
        desc.append("📺 **Nuovi episodi anime**")
        desc += a
    if m:
        desc.append("📖 **Nuovi capitoli manga**")
        desc += m

    return {
        "title": "Uscite AniSearch",
        "description": "\n".join(desc),
        "color": EMBED_COLOR,
    }
