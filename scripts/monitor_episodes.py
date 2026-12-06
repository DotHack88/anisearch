#!/usr/bin/env python3
"""AnimeEpisode Monitor - Checks episode counts and sends alerts."""
import os
import sys
import json
import time
import asyncio
from pathlib import Path
from datetime import datetime
from typing import Optional

sys.path.insert(0, str(Path(__file__).parent.parent))

try:
    from backend.scraper import AnimeWorldScraper
    from backend.database import engine, Anime
    from sqlmodel.ext.asyncio.session import AsyncSession
    from sqlmodel import select
except ImportError as e:
    print(f"Import error: {e}")
    sys.exit(1)


# ---------- Logica pura (esportata per i test) ----------
# State format:
#   nuovo:  {"<anime_id>": {"count": int, "ep_ids": [str, ...]}}
#   legacy: {"<anime_id>": int}   (accettato in lettura)


def diff_new_episodes(prev_state: dict, cur_state: dict) -> dict:
    """Ritorna {"<anime_id>": [nuovi ep_ids]} per gli anime con episodi nuovi.

    Un anime compare nel risultato solo se ``prev_state`` ne ha i ``ep_ids``
    (formato nuovo). Se l'entry di prev è legacy (int) o manca ``ep_ids``,
    quell'anime NON compare (non si può sapere cosa è "nuovo"). Un anime
    assente da prev_state è considerato "tutto nuovo" (il primo check).
    """
    new_eps: dict = {}
    for anime_id, cur in cur_state.items():
        cur_ids = (cur or {}).get("ep_ids") if isinstance(cur, dict) else None
        if cur_ids is None:
            continue
        if anime_id not in prev_state:
            # Anime nuovo (primo check): tutti i suoi ep_ids sono nuovi
            new_eps[anime_id] = list(cur_ids)
            continue
        prev_entry = prev_state[anime_id]
        prev_ids = prev_entry.get("ep_ids") if isinstance(prev_entry, dict) else None
        if prev_ids is None:
            # Prev legacy (int): non sappiamo cosa è nuovo -> ignoriamo
            continue
        prev_set = set(prev_ids)
        added = [e for e in cur_ids if e not in prev_set]
        if added:
            new_eps[anime_id] = added
    return new_eps


def build_check_summary(results: list) -> str:
    """Riepilogo "N ok, M mancanti, K errori" per il webhook di stato."""
    ok = sum(1 for r in results if r.get("status") == "ok")
    missing = sum(1 for r in results if r.get("status") == "missing")
    errors = sum(1 for r in results if r.get("status") == "error" or "error" in r)
    lines = [f"Monitor: {len(results)} controllati"]
    lines.append(f"- ok: {ok}")
    if missing:
        lines.append(f"- mancanti: {missing}")
    if errors:
        lines.append(f"- errori: {errors}")
    return "\n".join(lines)


def build_new_episodes_message(new_eps: dict, titles: dict) -> str:
    """Testo per i nuovi episodi. ``new_eps``: {anime_id: [ep_ids]}; vuoto -> 'nessun nuovo'."""
    if not new_eps:
        return "Nessun nuovo episodio."
    lines = ["🆕 **Nuovi episodi**"]
    for anime_id, eps in new_eps.items():
        title = titles.get(anime_id, anime_id)
        shown = ", ".join(str(e) for e in eps[:10])
        more = f" (+{len(eps)-10})" if len(eps) > 10 else ""
        lines.append(f"- **{title}**: ep {shown}{more}")
    return "\n".join(lines)


class EpisodeMonitor:
    def __init__(self, alert_threshold=5):
        self.scraper = AnimeWorldScraper()
        self.alert_threshold = alert_threshold
        self.discord_webhook = os.getenv("ALERT_WEBHOOK")
        self.state_file = Path(__file__).parent / "monitor_state.json"
        self.previous_counts = self._load_state()
    
    def _load_state(self):
        """Read the previous run's state.

        Returns the flat {anime_id: {count, ep_ids}} "previous" dict.
        Accepts both the new wrapper format {"prev","cur","titles"} (written by
        ``_save_state`` below) and the legacy flat {id: int} / {id: {...}} form.
        """
        if self.state_file.exists():
            try:
                data = json.loads(self.state_file.read_text(encoding="utf-8"))
            except Exception:
                return {}
            if isinstance(data, dict) and "cur" in data:
                return data.get("cur") or {}
            return data if isinstance(data, dict) else {}
        return {}

    def _save_state(self, prev: dict, cur: dict, titles: dict) -> None:
        """Persist the state as a wrapper the bot (/nuovo) can diff against.

        - ``prev``: the state read before this check (for next run's "was that new?")
        - ``cur``: the state produced by this check
        - ``titles``: {anime_id: title} for the new-episode message
        """
        self.state_file.write_text(
            json.dumps({"prev": prev, "cur": cur, "titles": titles}, indent=2, ensure_ascii=False)
        )
    
    async def check_anime(self, anime_id, anime_title):
        """Check episodes for one anime."""
        try:
            async with AsyncSession(engine) as session:
                result = await session.exec(select(Anime).where(Anime.id == anime_id))
                anime = result.one_or_none()
            
            if not anime:
                return {"id": anime_id, "title": anime_title, "status": "not_in_db"}
            
            detail = self.scraper.get_anime_detail(anime.url)
            eps = detail.get("episodes", [])
            count = len(eps)
            ep_ids = [e.get("id") for e in eps if e.get("id")]

            prev = self.previous_counts.get(anime_id)
            prev_count = prev.get("count") if isinstance(prev, dict) else prev
            changed = "CHANGED" if prev_count is not None and prev_count != count else ""

            return {
                "id": anime_id,
                "title": anime_title,
                "episode_count": count,
                "ep_ids": ep_ids,
                "previous_count": prev_count,
                "status": "ok" if count >= self.alert_threshold else "missing",
                "changed": changed,
            }
        except Exception as e:
            return {"id": anime_id, "title": anime_title, "error": str(e)[:50]}
    
    async def run_check(self):
        """Run full check and return results."""
        print(f"[{datetime.now()}] Starting episode check...")
        print(f"Using domain: {self.scraper.BASE_URL}")
        
        try:
            async with AsyncSession(engine) as session:
                result = await session.exec(select(Anime))
                animes = result.all()
        except Exception as e:
            print(f"DB Error: {e}")
            return []
        
        results = []
        missing = []
        
        for i, anime in enumerate(animes):
            r = await self.check_anime(anime.id, anime.title)
            results.append(r)
            if r.get("status") == "missing":
                missing.append(r)

            if (i + 1) % 500 == 0:
                print(f"  Progress: {i+1}/{len(animes)}, Missing: {len(missing)}")
            time.sleep(0.05)  # Rate limiting

        cur_state = {
            r["id"]: {"count": r.get("episode_count", 0), "ep_ids": r.get("ep_ids", [])}
            for r in results if "episode_count" in r
        }
        titles = {r["id"]: r.get("title", r["id"]) for r in results}
        self._save_state(self.previous_counts, cur_state, titles)

        print(f"\nResults: {len(results)} checked, {len(missing)} with missing episodes")
        return results
    
    def send_alert(self, results):
        """Post riepilogo del check a Discord: stato, nuovi episodi, mancanti, errori.

        Sempre che ``ALERT_WEBHOOK`` sia configurato (stato del monitor),
        non solo quando c'è del "mancante".
        """
        titles = {r["id"]: r.get("title", r["id"]) for r in results}

        # Stato correntemente salvato (da results) e precedente (caricato a init)
        cur_state = {
            r["id"]: {"count": r.get("episode_count", 0), "ep_ids": r.get("ep_ids", [])}
            for r in results if "episode_count" in r
        }
        new_eps = diff_new_episodes(self.previous_counts, cur_state)

        errors = [r for r in results if "error" in r]
        missing = [r for r in results if r.get("status") == "missing"]

        msg = "🚨 **AniSearch Monitor**\n\n"
        msg += build_check_summary(results) + "\n\n"
        msg += build_new_episodes_message(new_eps, titles) + "\n\n"

        if missing:
            msg += f"**{len(missing)} anime con episodi mancanti** (< {self.alert_threshold} ep)\n"
            for r in missing[:15]:
                change = f" ({r['previous_count']}→{r['episode_count']})" if r.get('changed') else ""
                title = r.get('title', r['id'])[:40]
                msg += f"- **{title}**: {r['episode_count']} ep{change}\n"
            if len(missing) > 15:
                msg += f"*...e altri {len(missing)-15}*\n"

        if errors:
            msg += f"\n⚠️ **{len(errors)} errori scraper**\n"
            for r in errors[:10]:
                title = r.get('title', r['id'])[:30]
                msg += f"- **{title}**: {r['error']}\n"

        print(f"\n{'='*50}")
        print(msg)

        if not self.discord_webhook:
            return

        try:
            import requests
            requests.post(self.discord_webhook, json={"content": msg}, timeout=15)
            print("✅ Alert inviato a Discord")
        except Exception as e:
            print(f"❌ Errore invio Discord: {e}")


async def main():
    import asyncio
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=3600)
    parser.add_argument("--threshold", type=int, default=5)
    args = parser.parse_args()
    
    monitor = EpisodeMonitor(alert_threshold=args.threshold)
    
    while True:
        results = await monitor.run_check()
        monitor.send_alert(results)
        
        if args.once:
            break
        
        print(f"\nNext check in {args.interval}s...")
        await asyncio.sleep(args.interval)


if __name__ == "__main__":
    asyncio.run(main())
