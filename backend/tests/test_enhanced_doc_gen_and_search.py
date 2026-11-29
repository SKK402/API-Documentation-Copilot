"""
Comprehensive Tests for Stage 12:
- Enhanced Documentation Generation with all 10 structured technical sections
- Grounding & Critic Verification of detailed documentation
- Server-side Pagination across repository functions, repositories, teams, and changes
- Global Function Search Across All Repositories with workspace isolation
"""
import json
import uuid
import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models.orm.user import User, UserRole
from app.models.orm.repository import Repository, RepositoryStatus
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import GeneratedDoc, DocStatus
from app.models.orm.critic_finding import CriticFinding, ConfidenceLevel
from app.services.ast_parser import FunctionFact, ParameterFact
from app.services.doc_generator import (
    DocGenerator,
    GeneratedDocSchema,
    ParameterDoc,
    ExceptionDoc,
    validate_grounding,
    validate_documentation_quality,
    render_documentation_markdown,
    DocValidationError,
)
from app.services.critic import DocumentationCritic, parse_markdown_documentation
from app.services.llm_client import LLMClient, MockLLMProvider
from app.core.security import create_access_token


@pytest.fixture
def auth_headers_user1():
    token = create_access_token(data={"sub": "00000000-0000-0000-0000-000000000001", "role": "ENGINEER"})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def auth_headers_user2():
    token = create_access_token(data={"sub": "00000000-0000-0000-0000-000000000002", "role": "ENGINEER"})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def auth_headers_admin():
    token = create_access_token(data={"sub": "00000000-0000-0000-0000-000000000099", "role": "ADMIN"})
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# 1. Detailed documentation output
# ---------------------------------------------------------------------------

def test_detailed_documentation_output():
    """Verifies that generated markdown contains all 10 structured technical sections."""
    fact = FunctionFact(
        name="process_payment",
        file_path="billing/payment.py",
        class_name="PaymentGateway",
        parameters=[
            ParameterFact(name="amount", type_annotation="float", default_value=None),
            ParameterFact(name="currency", type_annotation="str", default_value="'USD'"),
            ParameterFact(name="idempotency_key", type_annotation="str", default_value=None),
        ],
        return_type="dict",
        existing_docstring="Processes credit transaction.",
        decorators=["@circuit_breaker"],
        line_start=20,
        line_end=55,
        is_async=True,
        is_method=True,
        source_snippet="async def process_payment(amount: float, currency: str = 'USD', idempotency_key: str = None):\n    pass",
        signature_hash="sig123hash",
        calls=["validate_amount", "execute_charge"],
    )

    doc = GeneratedDocSchema(
        function_name="process_payment",
        description="Processes monetary charges through the integrated payment gateway.",
        overview="Processes monetary charges through the integrated payment gateway with idempotency checks.",
        signature="async def process_payment(amount: float, currency: str = 'USD', idempotency_key: str = None) -> dict",
        parameters=[
            ParameterDoc(name="amount", type="float", default=None, required=True, constraints="Must be > 0", description="Gross charge amount."),
            ParameterDoc(name="currency", type="str", default="'USD'", required=False, description="ISO-4217 currency code."),
            ParameterDoc(name="idempotency_key", type="str", default=None, required=True, description="Unique transaction idempotency key."),
        ],
        return_type="dict",
        return_description="Dictionary containing transaction status and receipt ID.",
        internal_logic=[
            "Validates that charge amount is positive and currency is supported.",
            "Checks idempotency key to prevent double charging.",
            "Dispatches charge request to payment processor.",
        ],
        usage_example="receipt = await PaymentGateway.process_payment(amount=49.99, idempotency_key='k-123')",
        edge_cases=["Duplicate idempotency key returns cached receipt without re-charging."],
        exceptions=[
            ExceptionDoc(exception_type="ValueError", condition="Raised if amount is non-positive.")
        ],
        dependencies=["validate_amount", "execute_charge"],
        side_effects=["Issues external charge transaction request."],
        unknown_fields=[],
        complexity_level="complex",
    )

    md = render_documentation_markdown(doc, fact.to_dict())

    # Verify all 10 required sections
    assert "## Function Overview" in md
    assert "## Description" in md
    assert "## Function Signature" in md
    assert "async def process_payment" in md
    assert "## Parameters" in md
    assert "| Parameter | Type | Default Value | Description |" in md
    assert "`amount`" in md
    assert "`currency`" in md
    assert "## Returns" in md
    assert "- **Return Type:** `dict`" in md
    assert "## Internal Logic" in md
    assert "Validates that charge amount is positive" in md
    assert "## Usage Example" in md
    assert "await PaymentGateway.process_payment" in md
    assert "## Edge Cases" in md
    assert "## Exceptions" in md
    assert "## Dependencies and Related Functions" in md
    assert "## Side Effects and Limitations" in md


# ---------------------------------------------------------------------------
# 2. Missing-source information is not fabricated
# ---------------------------------------------------------------------------

def test_missing_source_information_is_not_fabricated():
    """Unannotated parameters and return types must remain 'Unknown' without fabricated types."""
    fact = FunctionFact(
        name="untyped_helper",
        file_path="utils/helper.py",
        class_name=None,
        parameters=[
            ParameterFact(name="data", type_annotation=None, default_value=None),
        ],
        return_type=None,
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=4,
        is_async=False,
        is_method=False,
        source_snippet="def untyped_helper(data):\n    return data\n",
        signature_hash="untyped123",
        calls=[],
    )

    # Valid doc keeping missing types Unknown
    valid_doc = GeneratedDocSchema(
        function_name="untyped_helper",
        description="Helper function that returns passed data without modification.",
        parameters=[
            ParameterDoc(name="data", type="Unknown", default=None, description="Input payload"),
        ],
        return_type="Unknown",
        return_description="Unmodified input payload",
        unknown_fields=["Parameter 'data' type unannotated", "Return type unannotated"],
    )
    validate_grounding(fact.to_dict(), valid_doc)

    # Hallucinated doc claiming data is a dict
    hallucinated_doc = GeneratedDocSchema(
        function_name="untyped_helper",
        description="Helper function.",
        parameters=[
            ParameterDoc(name="data", type="dict", default=None, description="Fabricated dict!"),
        ],
        return_type="dict",
    )
    with pytest.raises(DocValidationError) as exc:
        validate_grounding(fact.to_dict(), hallucinated_doc)
    assert "must be 'Unknown'" in str(exc.value)


# ---------------------------------------------------------------------------
# 3. Parameter and return type grounding
# ---------------------------------------------------------------------------

def test_parameter_and_return_type_grounding():
    """Rejects documentation with invented parameters or mismatched return types."""
    fact = FunctionFact(
        name="calc",
        file_path="math.py",
        class_name=None,
        parameters=[
            ParameterFact(name="x", type_annotation="int", default_value=None),
        ],
        return_type="int",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=3,
        is_async=False,
        is_method=False,
        source_snippet="def calc(x: int) -> int: return x * 2",
        signature_hash="calc1",
        calls=[],
    )

    bad_param_doc = GeneratedDocSchema(
        function_name="calc",
        description="Doubles input integer.",
        parameters=[
            ParameterDoc(name="x", type="int", default=None),
            ParameterDoc(name="y", type="int", default="0"),  # Invented parameter!
        ],
        return_type="int",
    )
    with pytest.raises(DocValidationError) as exc:
        validate_grounding(fact.to_dict(), bad_param_doc)
    assert "Invented parameter name 'y'" in str(exc.value)


# ---------------------------------------------------------------------------
# 4. Critic validation of detailed documentation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_critic_validation_detailed_documentation():
    """Critic flags documentation claiming unsupported side effects or dependencies."""
    fact = FunctionFact(
        name="pure_calculation",
        file_path="calc.py",
        class_name=None,
        parameters=[ParameterFact(name="n", type_annotation="int", default_value=None)],
        return_type="int",
        existing_docstring=None,
        decorators=[],
        line_start=1,
        line_end=5,
        is_async=False,
        is_method=False,
        source_snippet="def pure_calculation(n: int) -> int:\n    return n * 42\n",
        signature_hash="pure123",
        calls=[],
    )

    # Markdown claiming database write and network call when code is pure
    bad_md = (
        "# `pure_calculation`\n\n"
        "**File:** `calc.py` (Lines 1–5)  \n"
        "**Verified AST Signature:** `pure123`\n\n"
        "## Function Overview\nComputes math and stores to database.\n\n"
        "## Description\nComputes math and stores to database.\n\n"
        "## Parameters\n"
        "| Parameter | Type | Default Value | Description |\n"
        "| :--- | :--- | :--- | :--- |\n"
        "| `n` | `int` | *None* | Input number |\n\n"
        "## Returns\n- **Return Type:** `int`\n- **Description:** Result\n\n"
        "## Side Effects and Limitations\n"
        "- Database write: persists transaction record to sql database.\n"
        "- Network call: dispatches telemetry webhook.\n"
    )

    critic = DocumentationCritic()
    result = await critic.verify(fact, bad_md)

    assert result.confidence == ConfidenceLevel.LOW
    assert len(result.unsupported_claims) >= 1
    assert any("database" in c.explanation.lower() or "side effect" in c.claim.lower() for c in result.unsupported_claims)


# ---------------------------------------------------------------------------
# 5. Pagination metadata
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pagination_metadata(client: AsyncClient, db_session: AsyncSession, auth_headers_user1):
    """Verifies standard pagination response structure: items, total, page, page_size, total_pages, has_next, has_previous."""
    user_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    repo = Repository(
        id=uuid.uuid4(),
        name="pagination-repo",
        git_url=f"https://github.com/user1/pagination-repo-{uuid.uuid4().hex[:6]}.git",
        owner_id=user_id,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    # Create 25 functions
    for i in range(25):
        fn = Function(
            id=uuid.uuid4(),
            repository_id=repo.id,
            name=f"func_{i:02d}",
            file_path="main.py",
            signature_hash=f"sig_{i}",
            parameters=[],
            line_start=i * 5,
            line_end=i * 5 + 4,
            status=FunctionStatus.APPROVED,
        )
        db_session.add(fn)
    await db_session.commit()

    # Request page 1 with page_size=10
    resp = await client.get(
        f"/api/v1/repositories/{repo.id}/functions?page=1&page_size=10",
        headers=auth_headers_user1,
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["total"] == 25
    assert data["page"] == 1
    assert data["page_size"] == 10
    assert data["total_pages"] == 3
    assert data["has_next"] is True
    assert data["has_previous"] is False
    assert len(data["items"]) == 10

    # Request page 2 with page_size=10
    resp2 = await client.get(
        f"/api/v1/repositories/{repo.id}/functions?page=2&page_size=10",
        headers=auth_headers_user1,
    )
    data2 = resp2.json()
    assert data2["page"] == 2
    assert data2["has_next"] is True
    assert data2["has_previous"] is True
    assert len(data2["items"]) == 10

    # Request page 3 with page_size=10
    resp3 = await client.get(
        f"/api/v1/repositories/{repo.id}/functions?page=3&page_size=10",
        headers=auth_headers_user1,
    )
    data3 = resp3.json()
    assert data3["page"] == 3
    assert data3["has_next"] is False
    assert data3["has_previous"] is True
    assert len(data3["items"]) == 5


# ---------------------------------------------------------------------------
# 6. Page boundaries and empty results
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_page_boundaries_and_empty_results(client: AsyncClient, db_session: AsyncSession, auth_headers_user1):
    """Out-of-range pages return empty items array gracefully without crashing."""
    user_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    repo = Repository(
        id=uuid.uuid4(),
        name="boundary-repo",
        git_url=f"https://github.com/user1/boundary-repo-{uuid.uuid4().hex[:6]}.git",
        owner_id=user_id,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.commit()

    # Empty repository
    resp_empty = await client.get(
        f"/api/v1/repositories/{repo.id}/functions?page=1&page_size=10",
        headers=auth_headers_user1,
    )
    assert resp_empty.status_code == 200
    data_empty = resp_empty.json()
    assert data_empty["items"] == []
    assert data_empty["total"] == 0
    assert data_empty["total_pages"] == 0
    assert data_empty["has_next"] is False
    assert data_empty["has_previous"] is False

    # Out of range page (page 999)
    resp_out = await client.get(
        f"/api/v1/repositories/{repo.id}/functions?page=999&page_size=10",
        headers=auth_headers_user1,
    )
    assert resp_out.status_code == 200
    data_out = resp_out.json()
    assert data_out["items"] == []
    assert data_out["page"] == 999
    assert data_out["has_next"] is False


# ---------------------------------------------------------------------------
# 7. Page size maximum enforcement
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_page_size_maximum_enforcement(client: AsyncClient, db_session: AsyncSession, auth_headers_user1):
    """Enforces maximum page_size of 100 via 422 Unprocessable Entity."""
    user_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    repo = Repository(
        id=uuid.uuid4(),
        name="max-size-repo",
        git_url=f"https://github.com/user1/max-size-repo-{uuid.uuid4().hex[:6]}.git",
        owner_id=user_id,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.commit()

    # Page size > 100 must be rejected
    resp = await client.get(
        f"/api/v1/repositories/{repo.id}/functions?page=1&page_size=150",
        headers=auth_headers_user1,
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# 8. Sorting and filtering in pagination
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_sorting_and_filtering(client: AsyncClient, db_session: AsyncSession, auth_headers_user1):
    """Tests sorting by name ascending/descending and status filtering."""
    user_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    repo = Repository(
        id=uuid.uuid4(),
        name="sort-repo",
        git_url=f"https://github.com/user1/sort-repo-{uuid.uuid4().hex[:6]}.git",
        owner_id=user_id,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    fn_a = Function(id=uuid.uuid4(), repository_id=repo.id, name="alpha_func", file_path="a.py", signature_hash="h1", line_start=1, line_end=5, status=FunctionStatus.APPROVED)
    fn_z = Function(id=uuid.uuid4(), repository_id=repo.id, name="zeta_func", file_path="z.py", signature_hash="h2", line_start=10, line_end=15, status=FunctionStatus.STALE)
    db_session.add_all([fn_a, fn_z])
    await db_session.commit()

    # Sort name asc
    resp_asc = await client.get(
        f"/api/v1/repositories/{repo.id}/functions?page=1&page_size=10&sort_by=name&sort_order=asc",
        headers=auth_headers_user1,
    )
    items_asc = resp_asc.json()["items"]
    assert items_asc[0]["name"] == "alpha_func"
    assert items_asc[1]["name"] == "zeta_func"

    # Sort name desc
    resp_desc = await client.get(
        f"/api/v1/repositories/{repo.id}/functions?page=1&page_size=10&sort_by=name&sort_order=desc",
        headers=auth_headers_user1,
    )
    items_desc = resp_desc.json()["items"]
    assert items_desc[0]["name"] == "zeta_func"
    assert items_desc[1]["name"] == "alpha_func"

    # Status filter STALE
    resp_stale = await client.get(
        f"/api/v1/repositories/{repo.id}/functions?page=1&page_size=10&status=STALE",
        headers=auth_headers_user1,
    )
    items_stale = resp_stale.json()["items"]
    assert len(items_stale) == 1
    assert items_stale[0]["name"] == "zeta_func"


# ---------------------------------------------------------------------------
# 9, 10, 11. Exact, partial, and case-insensitive function search
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_exact_partial_and_case_insensitive_search(client: AsyncClient, db_session: AsyncSession, auth_headers_user1):
    """Verifies exact, partial, and case-insensitive matching across repositories."""
    user_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    repo = Repository(
        id=uuid.uuid4(),
        name="search-tests-repo",
        git_url=f"https://github.com/user1/search-tests-{uuid.uuid4().hex[:6]}.git",
        owner_id=user_id,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="compute_order_total",
        file_path="billing/checkout.py",
        signature_hash="sig-order-1",
        parameters=[{"name": "items", "type": "list"}, {"name": "discount_code", "type": "str"}],
        line_start=12,
        line_end=40,
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn)
    await db_session.commit()

    # Exact search
    res_exact = await client.get(
        "/api/v1/functions/search?q=compute_order_total",
        headers=auth_headers_user1,
    )
    assert res_exact.status_code == 200
    exact_data = res_exact.json()
    assert exact_data["total"] >= 1
    assert any(item["name"] == "compute_order_total" for item in exact_data["items"])

    # Partial search
    res_part = await client.get(
        "/api/v1/functions/search?q=order_total",
        headers=auth_headers_user1,
    )
    assert res_part.status_code == 200
    part_data = res_part.json()
    assert any(item["name"] == "compute_order_total" for item in part_data["items"])

    # Case-insensitive search
    res_case = await client.get(
        "/api/v1/functions/search?q=COMPUTE_ORDER",
        headers=auth_headers_user1,
    )
    assert res_case.status_code == 200
    case_data = res_case.json()
    assert any(item["name"] == "compute_order_total" for item in case_data["items"])


# ---------------------------------------------------------------------------
# 12. Duplicate function names across repositories
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_duplicate_function_names_across_repositories(client: AsyncClient, db_session: AsyncSession, auth_headers_user1):
    """When multiple repositories contain identical function names, each result clearly identifies repository."""
    user_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    repo_fe = Repository(
        id=uuid.uuid4(),
        name="frontend-app",
        git_url=f"https://github.com/user1/frontend-app-{uuid.uuid4().hex[:6]}.git",
        owner_id=user_id,
        status=RepositoryStatus.READY,
    )
    repo_be = Repository(
        id=uuid.uuid4(),
        name="backend-app",
        git_url=f"https://github.com/user1/backend-app-{uuid.uuid4().hex[:6]}.git",
        owner_id=user_id,
        status=RepositoryStatus.READY,
    )
    db_session.add_all([repo_fe, repo_be])
    await db_session.flush()

    fn_fe = Function(id=uuid.uuid4(), repository_id=repo_fe.id, name="validate_token", file_path="auth/token.js", signature_hash="s1", line_start=1, line_end=10, status=FunctionStatus.APPROVED)
    fn_be = Function(id=uuid.uuid4(), repository_id=repo_be.id, name="validate_token", file_path="auth/jwt.py", signature_hash="s2", line_start=20, line_end=35, status=FunctionStatus.APPROVED)
    db_session.add_all([fn_fe, fn_be])
    await db_session.commit()

    resp = await client.get("/api/v1/functions/search?q=validate_token", headers=auth_headers_user1)
    assert resp.status_code == 200
    data = resp.json()
    matches = [i for i in data["items"] if i["name"] == "validate_token"]
    assert len(matches) == 2
    repo_names = {m["repository_name"] for m in matches}
    assert "frontend-app" in repo_names
    assert "backend-app" in repo_names
    repo_ids = {m["repository_id"] for m in matches}
    assert str(repo_fe.id) in repo_ids
    assert str(repo_be.id) in repo_ids


# ---------------------------------------------------------------------------
# 13. Search pagination
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_search_pagination(client: AsyncClient, db_session: AsyncSession, auth_headers_user1):
    """Search results support page and page_size server-side pagination."""
    user_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    repo = Repository(
        id=uuid.uuid4(),
        name="search-paging-repo",
        git_url=f"https://github.com/user1/search-paging-{uuid.uuid4().hex[:6]}.git",
        owner_id=user_id,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    unique_prefix = f"paged_{uuid.uuid4().hex[:6]}"
    for i in range(15):
        fn = Function(
            id=uuid.uuid4(),
            repository_id=repo.id,
            name=f"{unique_prefix}_fn_{i}",
            file_path="service.py",
            signature_hash=f"hash_{i}",
            line_start=i * 10,
            line_end=i * 10 + 8,
            status=FunctionStatus.APPROVED,
        )
        db_session.add(fn)
    await db_session.commit()

    # Search page 1 with page_size=5
    resp1 = await client.get(
        f"/api/v1/functions/search?q={unique_prefix}&page=1&page_size=5",
        headers=auth_headers_user1,
    )
    data1 = resp1.json()
    assert data1["total"] == 15
    assert data1["page"] == 1
    assert data1["total_pages"] == 3
    assert data1["has_next"] is True
    assert len(data1["items"]) == 5

    # Search page 2
    resp2 = await client.get(
        f"/api/v1/functions/search?q={unique_prefix}&page=2&page_size=5",
        headers=auth_headers_user1,
    )
    data2 = resp2.json()
    assert data2["page"] == 2
    assert data2["has_next"] is True
    assert data2["has_previous"] is True
    assert len(data2["items"]) == 5


# ---------------------------------------------------------------------------
# 14. Repository filtering in global search
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_repository_filtering_in_search(client: AsyncClient, db_session: AsyncSession, auth_headers_user1):
    """Supplying repository_id scopes global search strictly to that repository."""
    user_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    repo1 = Repository(
        id=uuid.uuid4(),
        name="scoped-repo-1",
        git_url=f"https://github.com/user1/scoped-1-{uuid.uuid4().hex[:6]}.git",
        owner_id=user_id,
        status=RepositoryStatus.READY,
    )
    repo2 = Repository(
        id=uuid.uuid4(),
        name="scoped-repo-2",
        git_url=f"https://github.com/user1/scoped-2-{uuid.uuid4().hex[:6]}.git",
        owner_id=user_id,
        status=RepositoryStatus.READY,
    )
    db_session.add_all([repo1, repo2])
    await db_session.flush()

    search_key = f"scoped_target_{uuid.uuid4().hex[:6]}"
    fn1 = Function(id=uuid.uuid4(), repository_id=repo1.id, name=f"{search_key}_one", file_path="r1.py", signature_hash="s1", line_start=1, line_end=5, status=FunctionStatus.APPROVED)
    fn2 = Function(id=uuid.uuid4(), repository_id=repo2.id, name=f"{search_key}_two", file_path="r2.py", signature_hash="s2", line_start=1, line_end=5, status=FunctionStatus.APPROVED)
    db_session.add_all([fn1, fn2])
    await db_session.commit()

    # Filter by repo1
    resp = await client.get(
        f"/api/v1/functions/search?q={search_key}&repository_id={repo1.id}",
        headers=auth_headers_user1,
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["name"] == f"{search_key}_one"
    assert items[0]["repository_id"] == str(repo1.id)


# ---------------------------------------------------------------------------
# 15. Workspace isolation in global search
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_workspace_isolation_in_search(client: AsyncClient, db_session: AsyncSession):
    """User 1 cannot discover functions belonging to User 2's repositories."""
    from app.main import app as fastapi_app
    from app.core.security import get_current_active_user

    user1 = User(
        id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        email="user1@example.com",
        role=UserRole.ENGINEER,
        is_active=True,
    )
    user2 = User(
        id=uuid.UUID("00000000-0000-0000-0000-000000000002"),
        email="user2@example.com",
        role=UserRole.ENGINEER,
        is_active=True,
    )

    secret_key = f"confidential_{uuid.uuid4().hex[:6]}"

    repo1 = Repository(
        id=uuid.uuid4(),
        name="user1-open-repo",
        git_url=f"https://github.com/user1/open-{uuid.uuid4().hex[:6]}.git",
        owner_id=user1.id,
        status=RepositoryStatus.READY,
    )
    repo2 = Repository(
        id=uuid.uuid4(),
        name="user2-private-repo",
        git_url=f"https://github.com/user2/private-{uuid.uuid4().hex[:6]}.git",
        owner_id=user2.id,
        status=RepositoryStatus.READY,
    )
    db_session.add_all([repo1, repo2])
    await db_session.flush()

    fn2 = Function(
        id=uuid.uuid4(),
        repository_id=repo2.id,
        name=f"{secret_key}_calc",
        file_path="secret.py",
        signature_hash="s-sec",
        line_start=1,
        line_end=5,
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn2)
    await db_session.commit()

    # User 1 searches for secret_key -> must return 0 results
    fastapi_app.dependency_overrides[get_current_active_user] = lambda: user1
    resp_user1 = await client.get(f"/api/v1/functions/search?q={secret_key}")
    assert resp_user1.status_code == 200
    assert resp_user1.json()["total"] == 0

    # User 2 searches for secret_key -> discovers function
    fastapi_app.dependency_overrides[get_current_active_user] = lambda: user2
    resp_user2 = await client.get(f"/api/v1/functions/search?q={secret_key}")
    assert resp_user2.status_code == 200
    assert resp_user2.json()["total"] == 1


# ---------------------------------------------------------------------------
# 16. Unauthorized repository search
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_unauthorized_repository_search(client: AsyncClient, db_session: AsyncSession):
    """Querying search with repository_id belonging to another user raises 403 Forbidden."""
    from app.main import app as fastapi_app
    from app.core.security import get_current_active_user

    user1 = User(
        id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        email="user1@example.com",
        role=UserRole.ENGINEER,
        is_active=True,
    )
    user2 = User(
        id=uuid.UUID("00000000-0000-0000-0000-000000000002"),
        email="user2@example.com",
        role=UserRole.ENGINEER,
        is_active=True,
    )

    repo2 = Repository(
        id=uuid.uuid4(),
        name="user2-forbidden-repo",
        git_url=f"https://github.com/user2/forbidden-{uuid.uuid4().hex[:6]}.git",
        owner_id=user2.id,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo2)
    await db_session.commit()

    # User 1 attempts to query user2's repository
    fastapi_app.dependency_overrides[get_current_active_user] = lambda: user1
    resp = await client.get(f"/api/v1/functions/search?repository_id={repo2.id}")
    assert resp.status_code == 403
    assert "Forbidden" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# 17. Function detail navigation IDs
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_function_detail_navigation_ids(client: AsyncClient, db_session: AsyncSession, auth_headers_user1):
    """Search results contain valid UUIDs for function and repository matching navigation routes."""
    user_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    repo = Repository(
        id=uuid.uuid4(),
        name="nav-repo",
        git_url=f"https://github.com/user1/nav-{uuid.uuid4().hex[:6]}.git",
        owner_id=user_id,
        status=RepositoryStatus.READY,
    )
    db_session.add(repo)
    await db_session.flush()

    fn = Function(
        id=uuid.uuid4(),
        repository_id=repo.id,
        name="target_nav_fn",
        file_path="nav/core.py",
        signature_hash="nav123",
        line_start=15,
        line_end=30,
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn)
    await db_session.commit()

    search_resp = await client.get(
        "/api/v1/functions/search?q=target_nav_fn",
        headers=auth_headers_user1,
    )
    assert search_resp.status_code == 200
    items = search_resp.json()["items"]
    assert len(items) >= 1
    item = items[0]

    # Verify navigation URL targets work
    fn_detail_resp = await client.get(
        f"/api/v1/repositories/{item['repository_id']}/functions/{item['id']}",
        headers=auth_headers_user1,
    )
    assert fn_detail_resp.status_code == 200
    fn_detail = fn_detail_resp.json()
    assert fn_detail["name"] == "target_nav_fn"
