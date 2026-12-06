import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlalchemy.ext.asyncio import create_async_engine

from backend import database
from backend.database import User, DiscordLink
from backend.discord_link import (
    request_discord_code,
    complete_discord_link,
    resolve_user_by_discord,
    unlink_discord,
)

# No SMTP in test (avoid real email) and no dev token leak
os.environ.pop("SMTP_HOST", None)
os.environ.pop("ENVIRONMENT", None)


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

    yield database

    database.engine = real
    await engine.dispose()


async def _make_user(email: str = "a@x.com", username: str = "a") -> User:
    user = User(id="u-1", email=email, username=username)
    async with AsyncSession(database.engine) as s:
        s.add(user)
        await s.commit()
        await s.refresh(user)
    return user


async def test_complete_link_success(db):
    user = await _make_user()
    token, _msg = await request_discord_code(user.email)
    assert token is not None

    linked_user_id = await complete_discord_link("discord-123", user.email, token)
    assert linked_user_id == user.id

    resolved = await resolve_user_by_discord("discord-123")
    assert resolved is not None
    assert resolved["id"] == user.id
    assert resolved["email"] == user.email


async def test_complete_link_wrong_email_rejected(db):
    await _make_user(email="a@x.com")
    # Token emesso per a@x.com
    token, _ = await request_discord_code("a@x.com")
    assert token is not None

    # Chiama con un'altra email: il token non vale per emailB
    result = await complete_discord_link("d-1", "b@x.com", token)
    assert result is None
    assert await resolve_user_by_discord("d-1") is None


async def test_complete_link_expired_rejected(db):
    user = await _make_user(email="c@x.com")
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    link = DiscordLink(token="oldtok", user_id=user.id, email=user.email, expires_at=past)
    async with AsyncSession(database.engine) as s:
        s.add(link)
        await s.commit()

    result = await complete_discord_link("d-2", user.email, "oldtok")
    assert result is None
    assert await resolve_user_by_discord("d-2") is None


async def test_unlink(db):
    user = await _make_user()
    token, _ = await request_discord_code(user.email)
    assert await complete_discord_link("d-3", user.email, token) == user.id

    assert await unlink_discord("d-3") is True
    assert await resolve_user_by_discord("d-3") is None


async def test_request_code_unknown_email(db):
    await _make_user(email="known@x.com")
    token, msg = await request_discord_code("nessuno@example.com")
    assert token is None
