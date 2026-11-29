import uuid
from datetime import datetime, timezone
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.orm.user import User, UserRole
from app.models.orm.repository import Repository, RepositoryStatus
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import GeneratedDoc, DocStatus
from app.models.orm.critic_finding import CriticFinding, ConfidenceLevel
from app.models.orm.staleness_flag import StalenessFlag
from app.core.security import get_current_active_user, get_current_user
from app.main import app as fastapi_app
from httpx import AsyncClient, ASGITransport


@pytest.mark.asyncio
async def test_dashboard_real_metrics_calculation(client, db_session: AsyncSession):
    admin_id = uuid.UUID("00000000-0000-0000-0000-000000000001")

    # 1. Create a Repository
    repo = Repository(
        id=uuid.uuid4(),
        owner_id=admin_id,
        name="test-repo-analytics",
        git_url="https://github.com/example/test-repo-analytics",
        default_branch="main",
        status=RepositoryStatus.READY,
        function_count=2,
        doc_coverage_pct=100.0,
        last_scanned_at=datetime.now(timezone.utc),
    )
    db_session.add(repo)
    await db_session.flush()

    # 2. Create 2 Functions
    fn1 = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="calc_total",
        file_path="billing/calc.py",
        signature_hash="hash-1",
        line_start=1,
        line_end=10,
        status=FunctionStatus.APPROVED,
    )
    fn2 = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="format_name",
        file_path="utils/format.py",
        signature_hash="hash-2",
        line_start=1,
        line_end=5,
        status=FunctionStatus.REVIEW,
    )
    db_session.add_all([fn1, fn2])
    await db_session.flush()

    # 3. Create Generated Docs
    doc1 = GeneratedDoc(
        id=uuid.uuid4(),
        function_id=fn1.id,
        content_markdown="# calc_total doc",
        status=DocStatus.VERIFIED,
        model_used="test-llm",
    )
    doc2 = GeneratedDoc(
        id=uuid.uuid4(),
        function_id=fn2.id,
        content_markdown="# format_name doc",
        status=DocStatus.READY,
        model_used="test-llm",
    )
    db_session.add_all([doc1, doc2])
    await db_session.flush()

    # 4. Create Critic Findings
    cf1 = CriticFinding(
        id=uuid.uuid4(),
        generated_doc_id=doc1.id,
        confidence=ConfidenceLevel.HIGH,
        unsupported_claims=[],
        total_claims=10,
        supported_claims_count=10,
    )
    cf2 = CriticFinding(
        id=uuid.uuid4(),
        generated_doc_id=doc2.id,
        confidence=ConfidenceLevel.MEDIUM,
        unsupported_claims=["Claim about disk write"],
        total_claims=10,
        supported_claims_count=9,
    )
    db_session.add_all([cf1, cf2])
    await db_session.flush()

    # 5. Create Staleness Flag
    stale = StalenessFlag(
        id=uuid.uuid4(),
        function_id=fn2.id,
        new_signature_hash="new-hash-fn2",
        old_signature="format_name(s: str) -> str",
        new_signature="format_name(s: str, upper: bool = False) -> str",
        change_description="Added upper parameter",
        is_resolved=False,
    )
    db_session.add(stale)
    await db_session.commit()

    # Call Dashboard Analytics API
    response = await client.get("/api/v1/analytics/dashboard")
    assert response.status_code == 200
    data = response.json()

    assert data["total_repositories"] >= 1
    assert data["total_functions"] == 2
    assert data["total_generated_docs"] == 2
    assert data["doc_coverage_pct"] == 100.0
    assert data["verified_docs_count"] >= 1
    assert data["confidence_distribution"]["HIGH"] >= 1
    assert data["confidence_distribution"]["MEDIUM"] >= 1
    assert data["unsupported_claims_count"] >= 1
    assert data["stale_docs_count"] == 1
    assert len(data["recent_scans"]) >= 1
    assert data["recent_scans"][0]["name"] == "test-repo-analytics"
    assert len(data["recent_activity"]) >= 1


@pytest.mark.asyncio
async def test_dashboard_tenant_isolation(db_session: AsyncSession):
    # Create two users: Engineer A and Engineer B
    user_a = User(
        id=uuid.uuid4(),
        email="eng_a@example.com",
        hashed_password="hash",
        full_name="Engineer A",
        role=UserRole.ENGINEER,
        is_active=True,
    )
    user_b = User(
        id=uuid.uuid4(),
        email="eng_b@example.com",
        hashed_password="hash",
        full_name="Engineer B",
        role=UserRole.ENGINEER,
        is_active=True,
    )
    db_session.add_all([user_a, user_b])
    await db_session.flush()

    # Repo for user A
    repo_a = Repository(
        id=uuid.uuid4(),
        owner_id=user_a.id,
        name="repo-user-a",
        git_url="https://github.com/example/repo-user-a",
        status=RepositoryStatus.READY,
    )
    # Repo for user B
    repo_b = Repository(
        id=uuid.uuid4(),
        owner_id=user_b.id,
        name="repo-user-b",
        git_url="https://github.com/example/repo-user-b",
        status=RepositoryStatus.READY,
    )
    db_session.add_all([repo_a, repo_b])
    await db_session.commit()

    # Engineer A client
    fastapi_app.dependency_overrides[get_current_active_user] = lambda: user_a
    fastapi_app.dependency_overrides[get_current_user] = lambda: user_a

    transport = ASGITransport(app=fastapi_app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        res = await ac.get("/api/v1/analytics/dashboard")
        assert res.status_code == 200
        data = res.json()
        # Engineer A must only see their 1 repository, not user B's
        assert data["total_repositories"] == 1

    fastapi_app.dependency_overrides.clear()
