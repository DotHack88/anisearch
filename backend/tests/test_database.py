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
from sqlalchemy.pool import StaticPool

from backend import database
from backend.database import AnimeDatabase, Anime, Episode, WatchProgress, Notification


@pytest.fixture
async def db():
    # StaticPool: UNA sola connessione -> UN solo DB in-memory condiviso da
    # session e migration (con il pool default ogni connessione aiosqlite
    # aprirebbe un in-memory DB diverso).
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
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


async def test_purge_generic_episodes_removes_legacy_ep_rows(db):
    """Bug 2026-12-22: i vecchi id episodio generici 'ep-{N}' collidevano
    sulla PK globale (il primo anime indicizzato 'occupava' ep-1...ep-N per
    tutti gli altri -> /episode/{id}/video serviva a tutti lo stesso MP4).
    La migrazione purga le righe 'ep-%' (tutte legacy: il nuovo parser non
    genera mai il prefisso) e gli orfani che le referenziano, lasciando
    intatte le righe con id univoci (short-id / slug-scoped)."""
    from sqlmodel import select

    async with AsyncSession(database.engine) as s:
        s.add(Anime(id="aNHoM", title="Death Note (ITA)",
                    url="https://www.animeworld.ac/play/death-note-ita.aNHoM"))
        s.add(Anime(id="glnZ0", title="Naruto",
                    url="https://www.animeworld.ac/play/naruto.glnZ0"))
        # righe legacy generiche contaminate: ep-1 'occupata' da Death Note
        # (il primo indicizzato), ep-2 invece di Naruto -> le riproduzioni
        # erano incrociate tra anime. Tutte e due devono sparire.
        s.add(Episode(id="ep-1", anime_id="aNHoM", title="1"))
        s.add(Episode(id="ep-2", anime_id="glnZ0", title="2"))
        # righe univoche (formato nuovo) -> devono restare
        s.add(Episode(id="jp3MeY", anime_id="aNHoM", title="1"))
        s.add(Episode(id="super-cube-ugliv2-ep-3", anime_id="glnZ0", title="3"))
        # orfani che referenziano le righe legacy
        s.add(WatchProgress(session_id="s1", anime_id="aNHoM", episode_id="ep-1"))
        s.add(WatchProgress(session_id="s2", anime_id="glnZ0", episode_id="jp3MeY"))  # orfano ma su id valido -> resta
        s.add(Notification(user_id="u1", anime_id="aNHoM", episode_id="ep-2", message="m"))
        await s.commit()

    await db._migrate_purge_generic_episodes()

    async with AsyncSession(database.engine) as s:
        ids = [r for r in (await s.exec(select(Episode.id))).all()]
        assert "jp3MeY" in ids, "riga univoca .ac non deve sparire"
        assert "super-cube-ugliv2-ep-3" in ids, "riga univoca .or.at non deve sparire"
        assert "ep-1" not in ids and "ep-2" not in ids, "righe legacy 'ep-%' vanno purgate"

        wp = [r for r in (await s.exec(select(WatchProgress.episode_id))).all()]
        assert "jp3MeY" in wp, "watch_progress su id valido non deve sparire"
        assert "ep-1" not in wp, "orfano su riga legacy va purgato"

        notif = [r for r in (await s.exec(select(Notification.episode_id))).all()]
        assert "ep-2" not in notif, "notification orfana su riga legacy va purgata"
