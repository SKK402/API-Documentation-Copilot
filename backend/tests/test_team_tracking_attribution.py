"""
Comprehensive Test Suite for Stage 11:
Team-Level Change Tracking, Developer Attribution, and Repository Activity Intelligence.
"""
import uuid
import datetime
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models.orm.user import User, UserRole
from app.models.orm.repository import Repository, RepositoryStatus
from app.models.orm.team import Team, TeamMembership, TeamRepositoryOwnership
from app.models.orm.change_event import ChangeEvent, ChangedFile, FunctionChangeRecord, ChangeAttribution
from app.services.codeowners_parser import CodeownersParser, CodeownersRule
from app.services.team_service import TeamService
from app.services.ast_change_detector import ASTChangeDetector, FileChangeDetail, FunctionChangeDetail
from app.services.change_tracker_service import ChangeTrackerService
from app.services.ast_parser import FunctionFact, ParameterFact


# ---------------------------------------------------------------------------
# 1. CODEOWNERS Parsing Tests
# ---------------------------------------------------------------------------

def test_codeowners_parser_rules():
    content = """
    # Global owners
    * @org/core-leads
    
    # Specific directories
    backend/ @org/backend-team @alice
    frontend/ @org/frontend-team
    payment/ @org/payments-team
    infrastructure/ @org/devops-team
    
    # Specific file override
    backend/sensitive.py @security-team
    """
    parser = CodeownersParser(content)
    assert len(parser.rules) == 6

    # Test directory match
    assert parser.find_owners("backend/app/main.py") == ["@org/backend-team", "@alice"]
    assert parser.find_owners("frontend/src/App.jsx") == ["@org/frontend-team"]
    assert parser.find_owners("payment/checkout.py") == ["@org/payments-team"]
    assert parser.find_owners("infrastructure/docker.yml") == ["@org/devops-team"]
    
    # Test specific file override (precedence: later rule wins)
    assert parser.find_owners("backend/sensitive.py") == ["@security-team"]

    # Test fallback to root wildcard
    assert parser.find_owners("README.md") == ["@org/core-leads"]


# ---------------------------------------------------------------------------
# 2. Team Service & Ownership Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_team_service_crud_and_attribution(db_session: AsyncSession):
    service = TeamService(db_session)

    # 1. Create teams
    backend_team = await service.create_team(name="Backend Team", slug="backend-team")
    frontend_team = await service.create_team(name="Frontend Team", slug="frontend-team")
    assert backend_team.id is not None
    assert frontend_team.slug == "frontend-team"

    # 2. Add members
    m1 = await service.add_team_member(
        team_id=backend_team.id,
        github_username="octocat",
        github_user_id="583231",
        display_name="The Octocat",
    )
    assert m1.github_username == "octocat"

    # 3. Add path ownership rules
    test_repo_id = uuid.uuid4()
    r1 = await service.add_repository_ownership(
        team_id=backend_team.id,
        repository_id=test_repo_id,
        path_pattern="backend/*",
        ownership_source="REPO_PATH_RULE",
        priority=10,
    )
    r2 = await service.add_repository_ownership(
        team_id=frontend_team.id,
        repository_id=test_repo_id,
        path_pattern="frontend/*",
        ownership_source="REPO_PATH_RULE",
        priority=10,
    )
    assert r1.path_pattern == "backend/*"
    assert r2.path_pattern == "frontend/*"

    # 4. Resolve attribution for a backend file by path
    attr1 = await service.resolve_attribution(
        repository_id=test_repo_id,
        file_path="backend/app/api.py",
        developer_username="octocat",
    )
    assert attr1["primary_team_id"] == backend_team.id
    assert attr1["team_name"] == "Backend Team"
    assert attr1["ownership_source"] == "REPO_PATH_RULE"

    # 5. Resolve attribution for a frontend file by path
    attr2 = await service.resolve_attribution(
        repository_id=test_repo_id,
        file_path="frontend/src/index.js",
        developer_username="octocat",
    )
    assert attr2["primary_team_id"] == frontend_team.id
    assert attr2["team_name"] == "Frontend Team"
    # Notice: Developer is from backend team, so backend team should be in additional_team_names!
    assert "Backend Team" in attr2["additional_team_names"]

    # 6. Resolve unmapped file for unmapped developer -> 'Team not identified'
    attr3 = await service.resolve_attribution(
        repository_id=test_repo_id,
        file_path="misc/unknown.txt",
        developer_username="unknown_dev",
    )
    assert attr3["team_name"] == "Team not identified"
    assert attr3["primary_team_id"] is None
    assert attr3["ownership_source"] == "UNIDENTIFIED"


# ---------------------------------------------------------------------------
# 3. AST Change Detector Tests
# ---------------------------------------------------------------------------

def test_ast_change_detector_add_and_remove():
    old_code = """
def existing_func(a: int) -> int:
    return a * 2
"""
    new_code = """
def existing_func(a: int) -> int:
    return a * 2

def new_func(b: str) -> str:
    return b.upper()
"""
    detail = ASTChangeDetector.analyze_file_changes("service.py", old_code, new_code)
    assert detail.change_type == "MODIFIED"
    assert len(detail.function_changes) == 1
    fc = detail.function_changes[0]
    assert fc.function_name == "new_func"
    assert fc.change_type == "ADDED"
    assert fc.new_signature == "def new_func(b: str) -> str"


def test_ast_change_detector_parameter_and_signature_change():
    old_code = """
def process_data(val: int) -> bool:
    return val > 0
"""
    new_code = """
async def process_data(val: int, timeout: float = 5.0) -> bool:
    return val > 0
"""
    detail = ASTChangeDetector.analyze_file_changes("process.py", old_code, new_code)
    assert len(detail.function_changes) == 1
    fc = detail.function_changes[0]
    assert fc.function_name == "process_data"
    assert fc.change_type in ("PARAMETER_CHANGE", "MODIFIED", "ASYNC_CHANGE")
    assert fc.is_formatting_only is False
    assert any(p["name"] == "timeout" and p["change"] == "ADDED" for p in fc.changed_parameters)


def test_ast_change_detector_formatting_only_and_line_shift():
    # 1. Shifting line numbers due to added comments above should NOT count as modified
    old_code = """
def calculate(x: int) -> int:
    return x + 1
"""
    new_code = """
# Adding some comments
# and more lines above

def calculate(x: int) -> int:
    return x + 1
"""
    detail = ASTChangeDetector.analyze_file_changes("calc.py", old_code, new_code)
    # The function itself is identical; line numbers shifting must NOT trigger function modification!
    assert len(detail.function_changes) == 0

    # 2. Pure formatting/whitespace inside function body
    old_func = """
def format_me(a, b):
    return a + b
"""
    new_func = """
def format_me(a, b):
    # Added comment inside
    return   a  +  b
"""
    detail2 = ASTChangeDetector.analyze_file_changes("fmt.py", old_func, new_func)
    assert len(detail2.function_changes) == 1
    fc2 = detail2.function_changes[0]
    assert fc2.is_formatting_only is True
    assert fc2.change_type == "FORMATTING_ONLY"


# ---------------------------------------------------------------------------
# 4. Change Tracker Service Ingestion & Attribution Overrides
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_change_tracker_ingestion_and_override(db_session: AsyncSession):
    # Setup test repo
    test_user_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    repo = Repository(
        name="test-repo",
        git_url="https://github.com/org/test-repo.git",
        owner_id=test_user_id,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.commit()
    await db_session.refresh(repo)

    team_service = TeamService(db_session)
    core_team = await team_service.create_team(name="Core Team", slug="core-team")
    await team_service.add_repository_ownership(
        team_id=core_team.id,
        repository_id=repo.id,
        path_pattern="core/*",
    )

    tracker = ChangeTrackerService(db_session)

    # 1. Ingest ChangeEvent
    delivery_id = f"test-delivery-{uuid.uuid4()}"
    event = await tracker.get_or_create_change_event(
        repository_id=repo.id,
        event_type="PUSH",
        repository_name="org/test-repo",
        delivery_id=delivery_id,
        commit_sha="abcd1234ef5678",
        github_username="dev_alice",
        developer_name="Alice Developer",
        commit_author_name="Alice Developer",
        commit_author_email="alice@example.com",
        summary="Added core payment processor",
    )
    assert event.id is not None

    # Test idempotency: re-sending same delivery_id returns existing record
    dup_event = await tracker.get_or_create_change_event(
        repository_id=repo.id,
        event_type="PUSH",
        repository_name="org/test-repo",
        delivery_id=delivery_id,
    )
    assert dup_event.id == event.id

    # 2. Record File & Function Changes
    old_file = "def process(): pass"
    new_file = "def process(amount: float): pass"
    fchange = ASTChangeDetector.analyze_file_changes("core/processor.py", old_file, new_file)

    files = await tracker.record_file_and_function_changes(
        change_event=event,
        file_changes=[fchange],
        doc_impact_map={
            "core/processor.py:process": {
                "became_stale": True,
                "regenerated": True,
                "new_confidence": "HIGH",
            }
        },
    )
    assert len(files) == 1

    # Query function change records
    fn_stmt = select(FunctionChangeRecord).where(FunctionChangeRecord.changed_file_id == files[0].id)
    fn_res = await db_session.execute(fn_stmt)
    fn_changes = list(fn_res.scalars().all())
    assert len(fn_changes) == 1
    assert fn_changes[0].function_name == "process"
    assert fn_changes[0].documentation_became_stale is True

    # Verify attribution
    stmt_attr = select(ChangeAttribution).where(ChangeAttribution.change_event_id == event.id)
    attr_res = await db_session.execute(stmt_attr)
    attrs = list(attr_res.scalars().all())
    assert len(attrs) >= 1
    primary = attrs[0]
    assert primary.team_name == "Core Team"
    assert primary.is_manual_override is False

    # 3. Manual Override with Audit Trail
    override_team = await team_service.create_team(name="Security Squad", slug="sec-squad")
    updated_attr = await team_service.override_attribution(
        attribution_id=primary.id,
        new_team_id=override_team.id,
        new_team_name="Security Squad",
        changed_by_user_id=test_user_id,
        reason="Security squad owns the core crypto routines per RFC-109",
    )
    assert updated_attr.team_name == "Security Squad"
    assert updated_attr.is_manual_override is True
    assert updated_attr.ownership_source == "MANUAL_OVERRIDE"

    # Verify audit log
    audit_logs = await team_service.get_attribution_audit_trail(primary.id)
    assert len(audit_logs) == 1
    assert audit_logs[0].previous_team_name == "Core Team"
    assert audit_logs[0].new_team_name == "Security Squad"
    assert "RFC-109" in audit_logs[0].reason


# ---------------------------------------------------------------------------
# 5. REST API Endpoints Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_teams_and_changes_api(client: AsyncClient, db_session: AsyncSession):
    # 1. Create team via API
    res = await client.post("/api/v1/teams", json={
        "name": "Payments API Team",
        "description": "Squad managing payments",
    })
    assert res.status_code == 201
    team_data = res.json()
    team_id = team_data["id"]
    assert team_data["name"] == "Payments API Team"

    # 2. Add member
    res_mem = await client.post(f"/api/v1/teams/{team_id}/members", json={
        "github_username": "bob_pay",
        "display_name": "Bob Builder",
        "role": "LEAD",
    })
    assert res_mem.status_code == 201
    assert res_mem.json()["github_username"] == "bob_pay"

    # 3. List teams
    res_list = await client.get("/api/v1/teams")
    assert res_list.status_code == 200
    assert any(t["name"] == "Payments API Team" for t in res_list.json())

    # 4. List changes
    res_changes = await client.get("/api/v1/changes")
    assert res_changes.status_code == 200
    assert isinstance(res_changes.json(), list)

    # 5. Team Activity Analytics Endpoint
    res_analytics = await client.get("/api/v1/analytics/team-activity")
    assert res_analytics.status_code == 200
    analytics_json = res_analytics.json()
    assert "total_teams" in analytics_json
    assert "changes_per_team" in analytics_json
    assert "functions_modified_per_team" in analytics_json
    assert "stale_docs_per_team" in analytics_json
    assert "doc_updates_count" in analytics_json


@pytest.mark.asyncio
async def test_multi_team_pr_and_webhook_handling(client: AsyncClient, db_session: AsyncSession):
    # 1. Setup repo and teams
    test_user_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    repo = Repository(
        name="fullstack-app",
        git_url="https://github.com/myorg/fullstack-app.git",
        owner_id=test_user_id,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.commit()
    await db_session.refresh(repo)

    team_service = TeamService(db_session)
    be_team = await team_service.create_team(name="Backend Squad", slug="backend-squad")
    fe_team = await team_service.create_team(name="Frontend Squad", slug="frontend-squad")

    await team_service.add_repository_ownership(
        team_id=be_team.id,
        repository_id=repo.id,
        path_pattern="backend/*",
        ownership_source="CODEOWNERS",
    )
    await team_service.add_repository_ownership(
        team_id=fe_team.id,
        repository_id=repo.id,
        path_pattern="frontend/*",
        ownership_source="CODEOWNERS",
    )

    # 2. Simulate PR touching both backend and frontend directories
    tracker = ChangeTrackerService(db_session)
    pr_event = await tracker.get_or_create_change_event(
        repository_id=repo.id,
        event_type="PULL_REQUEST",
        repository_name="myorg/fullstack-app",
        delivery_id="delivery-pr-99",
        pull_request_number=99,
        pull_request_title="Feature: fullstack payments flow",
        github_username="fullstack_dev",
        developer_name="Fullstack Dev",
        pr_author_username="fullstack_dev",
        github_org="myorg",
    )

    be_diff = ASTChangeDetector.analyze_file_changes(
        "backend/pay.py",
        "def pay(): pass",
        "def pay(token: str): pass",
    )
    fe_diff = ASTChangeDetector.analyze_file_changes(
        "frontend/pay.js",
        "function pay() {}",
        "function pay(token) {}",
    )

    await tracker.record_file_and_function_changes(
        change_event=pr_event,
        file_changes=[be_diff, fe_diff],
    )

    # Verify both teams were attributed separately
    stmt_attr = select(ChangeAttribution).where(ChangeAttribution.change_event_id == pr_event.id)
    attr_res = await db_session.execute(stmt_attr)
    all_attrs = list(attr_res.scalars().all())
    team_names = {a.team_name for a in all_attrs}
    assert "Backend Squad" in team_names
    assert "Frontend Squad" in team_names

    # 3. Simulate PR merged webhook event
    pr_closed_payload = {
        "action": "closed",
        "repository": {"name": "fullstack-app", "owner": {"login": "myorg"}},
        "pull_request": {
            "number": 99,
            "title": "Feature: fullstack payments flow",
            "body": "PR description",
            "merged": True,
            "merged_at": "2026-11-28T12:00:00Z",
            "user": {"login": "fullstack_dev", "id": 12345},
            "head": {"sha": "head99sha"},
            "base": {"sha": "base99sha"},
        },
    }
    wh_resp = await client.post(
        "/api/v1/github/webhook",
        json=pr_closed_payload,
        headers={"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": "delivery-pr-closed-99"},
    )
    assert wh_resp.status_code == 200
    assert wh_resp.json()["status"] == "processed"
    assert wh_resp.json()["merged"] is True

    # 4. Simulate PR review webhook event
    review_payload = {
        "action": "submitted",
        "repository": {"name": "fullstack-app", "owner": {"login": "myorg"}},
        "pull_request": {"number": 99},
        "review": {
            "user": {"login": "code_reviewer_1"},
            "state": "APPROVED",
            "body": "LGTM! Verified changes and documentation.",
        },
    }
    rev_resp = await client.post(
        "/api/v1/github/webhook",
        json=review_payload,
        headers={"X-GitHub-Event": "pull_request_review", "X-GitHub-Delivery": "delivery-rev-1"},
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["status"] == "processed"

    # 5. Fetch change detail via API
    detail_res = await client.get(f"/api/v1/changes/{pr_event.id}")
    assert detail_res.status_code == 200
    d_json = detail_res.json()
    assert d_json["pull_request_number"] == 99
    assert len(d_json["changed_files"]) == 2
    assert len(d_json["reviews"]) >= 1
    assert d_json["reviews"][0]["reviewer_username"] == "code_reviewer_1"
    assert d_json["reviews"][0]["review_state"] == "APPROVED"


@pytest.mark.asyncio
async def test_workspace_isolation_for_repository_changes(client: AsyncClient, db_session: AsyncSession):
    # Create two users
    owner1_id = uuid.uuid4()
    owner2_id = uuid.uuid4()

    u1 = User(
        id=owner1_id,
        email="dev1@example.com",
        hashed_password="pw",
        role=UserRole.ENGINEER,
    )
    u2 = User(
        id=owner2_id,
        email="dev2@example.com",
        hashed_password="pw",
        role=UserRole.ENGINEER,
    )
    db_session.add_all([u1, u2])

    repo1 = Repository(
        id=uuid.uuid4(),
        name="private-repo-1",
        git_url="https://github.com/myorg/private-repo-1.git",
        owner_id=owner1_id,
        status=RepositoryStatus.READY,
    )
    repo2 = Repository(
        id=uuid.uuid4(),
        name="private-repo-2",
        git_url="https://github.com/myorg/private-repo-2.git",
        owner_id=owner2_id,
        status=RepositoryStatus.READY,
    )
    db_session.add_all([repo1, repo2])
    await db_session.commit()

    # Create change event for repo2
    tracker = ChangeTrackerService(db_session)
    await tracker.get_or_create_change_event(
        repository_id=repo2.id,
        event_type="PUSH",
        repository_name="myorg/private-repo-2",
        commit_sha="repo2sha123",
    )

    # Authenticate as owner1 (engineer)
    from app.main import app as fastapi_app
    from app.core.security import get_current_active_user

    async def override_user():
        return u1

    fastapi_app.dependency_overrides[get_current_active_user] = override_user

    # Owner1 attempts to access repo2's changes -> 403 Forbidden!
    forbidden_res = await client.get(f"/api/v1/repositories/{repo2.id}/changes")
    assert forbidden_res.status_code == 403
    assert "Forbidden" in forbidden_res.json()["detail"]

    # Owner1 accesses repo1's changes -> 200 OK
    ok_res = await client.get(f"/api/v1/repositories/{repo1.id}/changes")
    assert ok_res.status_code == 200
    assert ok_res.json() == []

    # Reset override
    fastapi_app.dependency_overrides.pop(get_current_active_user, None)

