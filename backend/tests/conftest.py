import os
import sys
import asyncio
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

# Ensure test environment variables
os.environ["ENVIRONMENT"] = "testing"
os.environ["SECRET_KEY"] = "test-secret-key-for-unit-testing-32-chars-minimum"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["SYNC_DATABASE_URL"] = "sqlite:///:memory:"
os.environ["GITHUB_WEBHOOK_SECRET"] = ""

from app.core.config import settings
settings.ENVIRONMENT = "testing"
settings.DATABASE_URL = "sqlite+aiosqlite:///:memory:"
settings.SYNC_DATABASE_URL = "sqlite:///:memory:"
settings.GITHUB_WEBHOOK_SECRET = ""

from app.main import app as fastapi_app
from app.db.base import Base
from app.db.session import get_db
from app.core.security import get_current_active_user, get_current_user

# In-memory SQLite async engine for tests
test_engine = create_async_engine(
    "sqlite+aiosqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = async_sessionmaker(
    test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

import app.db.session as session_mod
session_mod.engine = test_engine
session_mod.AsyncSessionLocal = TestingSessionLocal
import app.services.ingestion_service as ingestion_mod
ingestion_mod.AsyncSessionLocal = TestingSessionLocal


@pytest_asyncio.fixture(scope="function")
async def db_session():
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with TestingSessionLocal() as session:
        import uuid
        from app.models.orm.user import User, UserRole
        # Ensure system user exists for foreign keys
        system_user = User(
            id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
            email="system@api-copilot.internal",
            hashed_password="system-password-hash",
            full_name="System Administrator",
            role=UserRole.ADMIN,
            is_active=True,
        )
        session.add(system_user)
        await session.commit()
        yield session

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture(scope="function")
async def client(db_session):
    async def override_get_db():
        yield db_session

    async def override_get_current_user():
        from app.models.orm.user import User, UserRole
        from datetime import datetime, timezone
        import uuid
        return User(
            id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
            email="system@api-copilot.internal",
            hashed_password="system-password-hash",
            full_name="System Administrator",
            role=UserRole.ADMIN,
            is_active=True,
            created_at=datetime.now(timezone.utc),
        )

    fastapi_app.dependency_overrides[get_db] = override_get_db
    fastapi_app.dependency_overrides[get_current_active_user] = override_get_current_user
    fastapi_app.dependency_overrides[get_current_user] = override_get_current_user
    transport = ASGITransport(app=fastapi_app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    fastapi_app.dependency_overrides.clear()
