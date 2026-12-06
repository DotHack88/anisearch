"""Test per le funzioni pure del bot AniSearch (senza client Discord)."""
import sys
from pathlib import Path
from types import SimpleNamespace

# scripts/discord_bot non è un package: aggiungo la dir al path per `import logic`.
sys.path.insert(0, str(Path(__file__).parent))

import pytest
from sqlmodel import SQLModel
from sqlalchemy.ext.asyncio import create_async_engine

import logic
from logic import (
    resolve_user_id,
    build_search_embed,
    new_episodes_embed,
    resolve_video_url,
    build_watchlist_embed,
    build_share_embed,
)


def test_resolve_user_id():
    member = SimpleNamespace(id="42")
    assert resolve_user_id(member) == "42"


# ---- build_search_embed ----
def test_search_embed_basic():
    results = [{"title": "Naruto", "image": "http://x/i.png", "url": "http://x/watch/naruto"}]
    e = build_search_embed(results)
    assert e["title"] == "Naruto"
    assert e.get("url") == "http://x/watch/naruto"


def test_search_embed_empty():
    e = build_search_embed([])
    assert "niente trovato" in e.get("description", "").lower()


# ---- new_episodes_embed ----
def test_new_episodes_embed():
    e = new_episodes_embed({"a1": ["e3"]}, {"a1": "Naruto"})
    desc = e.get("description", "")
    assert "Naruto" in desc
    assert ("ep" in desc.lower()) and ("3" in desc)


def test_new_episodes_embed_empty():
    e = new_episodes_embed({}, {"a1": "Naruto"})
    assert "nessun nuovo" in e.get("description", "").lower()


# ---- resolve_video_url (Review Focus #4) ----
async def test_guarda_falls_back_to_scraper():
    ep = {"id": "e9", "url": "u", "video_url": ""}

    def get_ok(ep_id, url=None):
        return {"video_url": "http://v", "error": ""}

    db = SimpleNamespace()
    async def _upd(eid, url):
        db.upd = (eid, url)
    db.update_episode_video_url = _upd
    scraper = SimpleNamespace(get_episode_video_url=get_ok)

    assert await resolve_video_url(db, scraper, ep) == "http://v"
    assert db.upd == ("e9", "http://v")


async def test_guarda_fallback_failure_returns_empty():
    ep = {"id": "e9", "url": "u", "video_url": ""}

    def get_fail(ep_id, url=None):
        return {"video_url": "", "error": "nope"}

    db = SimpleNamespace()
    called = {"v": False}
    async def _upd(eid, url):
        called["v"] = True
    db.update_episode_video_url = _upd
    scraper = SimpleNamespace(get_episode_video_url=get_fail)

    assert await resolve_video_url(db, scraper, ep) == ""
    assert called["v"] is False


async def test_guarda_uses_cached_video_url():
    ep = {"id": "e1", "url": "u", "video_url": "http://cached"}
    db = SimpleNamespace()
    scraper = SimpleNamespace()
    out = await resolve_video_url(db, scraper, ep)
    assert out == "http://cached"


# ---- build_watchlist_embed / build_share_embed ----
def test_watchlist_embed_basic():
    items = [{"title": "Naruto", "watchlist_status": "in_visione", "progress": 50}]
    e = build_watchlist_embed(items)
    desc = e.get("description", "")
    assert "Naruto" in desc
    assert "in_visione" in desc


def test_watchlist_embed_empty():
    e = build_watchlist_embed([])
    assert "watchlist vuota" in e.get("description", "").lower()


def test_share_embed():
    items = [{"title": "Naruto", "watchlist_status": "in_visione"}]
    e = build_share_embed(items, "ema")
    desc = e.get("description", "")
    assert "ema" in desc


# ---- idempotenza watchlist su DB in-memory (Review Focus #3) ----
@pytest.fixture
async def db():
    from backend import database
    from backend.database import Anime

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    real = database.engine
    database.engine = engine
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    # Un anime di riferimento (FK di Watchlist.anime_id)
    from sqlmodel.ext.asyncio.session import AsyncSession
    async with AsyncSession(engine) as s:
        from sqlmodel import select
        # se manca, crea un anime minimale
        anime = Anime(id="anime-1", title="Naruto", url="http://x/watch/naruto")
        s.add(anime)
        await s.commit()

    yield

    database.engine = real
    await engine.dispose()


async def test_watchlist_upsert_idempotent(db):
    from backend.database import AnimeDatabase

    db_obj = AnimeDatabase()
    user_id = "user-1"
    await db_obj.save_watchlist(user_id, "anime-1")
    await db_obj.save_watchlist(user_id, "anime-1")

    items = await db_obj.get_watchlist(user_id)
    assert len(items) == 1
    assert items[0]["id"] == "anime-1"
