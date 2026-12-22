"""Test di regressione per le scritture su Episode (update_episode_video_url).

Ispirato al bug in produzione (Render, 2026-12-21):
    [ERROR] Error video p5uzx: name 'update' is not defined
`update` (SQLAlchemy) era usato ma mai importato in backend/database.py,
quindi OGNI episodio il cui URL video doveva essere risolto e scritto
in DB generava un 500 ("Errore durante il recupero del flusso video"),
mentre gli episodi già in cache andavano bene.
"""
import pytest
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlalchemy.ext.asyncio import create_async_engine

from backend import database
from backend.database import AnimeDatabase, Anime, Episode


@pytest.fixture
async def db():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    real = database.engine
    database.engine = engine

    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    yield AnimeDatabase()

    database.engine = real
    await engine.dispose()


async def _seed_episode(db: AnimeDatabase, episode_id: str = "p5uzx", anime_id: str = "glnZ0") -> None:
    async with AsyncSession(database.engine) as s:
        s.add(Anime(id=anime_id, title="Naruto", url="https://www.animeworld.ac/play/naruto.glnZ0"))
        s.add(Episode(id=episode_id, anime_id=anime_id,
                      url="https://www.animeworld.ac/play/naruto.glnZ0/p5uzx"))
        await s.commit()


async def test_update_episode_video_url_persists_url(db):
    await _seed_episode(db, episode_id="p5uzx")

    await db.update_episode_video_url("p5uzx", "https://example.com/naruto_ep1.mp4")

    ep = await db.get_episode("p5uzx")
    assert ep is not None
    assert ep.get("video_url") == "https://example.com/naruto_ep1.mp4"


async def test_update_episode_video_url_stamps_video_url_at(db):
    """P1: la cache video ha un timestamp per il TTL (altrimenti un URL
    morto resterebbe servito all'infinito)."""
    await _seed_episode(db, episode_id="p5uzx")

    await db.update_episode_video_url("p5uzx", "https://example.com/naruto_ep1.mp4")

    ep = await db.get_episode("p5uzx")
    assert ep.get("video_url_at") is not None
    # deve essere una ISO datetime parseabile
    from datetime import datetime
    datetime.fromisoformat(ep["video_url_at"])
