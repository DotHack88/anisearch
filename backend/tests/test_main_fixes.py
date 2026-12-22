"""Test di regressione P0: /episode/{id}/download e chiave del rate-limit.

1. download_episode usava `episode_url`/`anime_slug` che non esistono nel suo
   scope (variabili locali di episode_video) -> NameError -> 500 -> download offline rotti.
   Fix: come in episode_video, leggere l'ep dal DB ed estrarre lo slug.

2. Il rate-limit keyava su get_remote_address: dietro nginx/proxy tutti i client
   sono "127.0.0.1" -> 60 richieste/min per l'intero servizio.
   Fix: get_client_ip legge X-Forwarded-For (prima voce = client reale).
"""
import httpx
import pytest
from unittest.mock import MagicMock

from backend import main as backend_main


class FakeDB:
    def __init__(self):
        self.updated = []
        self.episodes = {
            "p5uzx": {
                "id": "p5uzx",
                "url": "https://www.animeworld.ac/play/naruto.glnZ0/p5uzx",
                "video_url": None,
            },
            "ep-1": {
                "id": "ep-1",
                "url": "https://animeworld.or.at/watch/super-cube-ugliv2/ep-1",
                "video_url": None,
            },
        }

    async def get_episode(self, episode_id):
        return self.episodes.get(episode_id)

    async def update_episode_video_url(self, episode_id, video_url):
        self.updated.append((episode_id, video_url))


class FakeScraper:
    def __init__(self):
        self.calls = []

    def get_episode_video_url(self, episode_id, episode_url=None, anime_slug=None):
        self.calls.append((episode_id, episode_url, anime_slug))
        return {"video_url": "https://example.com/v.mp4"}


@pytest.fixture
async def client(monkeypatch):
    fake_db = FakeDB()
    fake_scraper = FakeScraper()
    monkeypatch.setattr(backend_main, "db", fake_db)
    monkeypatch.setattr(backend_main, "scraper", fake_scraper)

    # Niente rete nel test: testa di Content-Length finta e stream finto
    fake_head = MagicMock()
    fake_head.status_code = 200
    fake_head.headers = {}
    monkeypatch.setattr("requests.head", lambda *a, **k: fake_head)

    class _FakeStreamResp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size=64 * 1024):
            yield b"video-bytes"

    fake_get_cm = MagicMock()
    fake_get_cm.__enter__ = lambda self: _FakeStreamResp()
    fake_get_cm.__exit__ = lambda *a: False
    monkeypatch.setattr("requests.get", lambda *a, **k: fake_get_cm)

    transport = httpx.ASGITransport(app=backend_main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        ac.db, ac.scraper = fake_db, fake_scraper
        yield ac


async def test_download_episode_resolves_url_from_db(client):
    """p5uzx: lo scraper riceve l'URL episodio dal DB (oggi: NameError -> 500)."""
    r = await client.get("/episode/p5uzx/download")
    assert r.status_code == 200, f"expected 200, got {r.status_code}: {r.text[:200]}"
    assert client.scraper.calls == [
        ("p5uzx", "https://www.animeworld.ac/play/naruto.glnZ0/p5uzx", None)
    ]


async def test_download_episode_extracts_slug_from_or_at_url(client):
    """ep-1 (or.at /watch/{slug}/ep-N): lo slug va estratto per la chiave di cache."""
    r = await client.get("/episode/ep-1/download")
    assert r.status_code == 200
    assert client.scraper.calls == [
        ("ep-1", "https://animeworld.or.at/watch/super-cube-ugliv2/ep-1", "super-cube-ugliv2")
    ]


def test_rate_limit_key_uses_forwarded_client_ip():
    """X-Forwarded-For presente -> client reale (prima voce), non l'IP del proxy."""
    from backend.main import get_client_ip

    req = MagicMock()
    req.headers = {"X-Forwarded-For": "203.0.113.7, 10.0.0.1"}
    req.client.host = "127.0.0.1"
    assert get_client_ip(req) == "203.0.113.7"


def test_rate_limit_key_falls_back_to_remote_address():
    """Senza X-Forwarded-For -> indirizzo remoto (comportamento di prima)."""
    from backend.main import get_client_ip

    req = MagicMock()
    req.headers = {}
    req.client.host = "8.8.4.4"
    assert get_client_ip(req) == "8.8.4.4"
