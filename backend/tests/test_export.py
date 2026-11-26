"""
Unit and integration tests for Stage 9: Documentation Export and Publishing.
Covers:
- Markdown export structure (individual function, selected functions, entire repository)
- Parameter tables, types, defaults, returns, exceptions, usage examples, source links
- OpenAPI 3.0 JSON specification generation grounded in route evidence
- OpenAPI spec validation against official OpenAPI 3.0 schema
- Missing route evidence handling (no fabricated endpoints)
- Publication-grade PDF verification report generation
- Verification statistics consistency (coverage, stale flags, confidence distribution)
- Empty repository exports
- Workspace isolation and permission enforcement (401, 403, 404)
- Large repository export performance
- Download response headers (Content-Type, Content-Disposition)
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List

import pytest
from httpx import AsyncClient
from openapi_spec_validator import validate
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.orm.critic_finding import ConfidenceLevel, CriticFinding
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import DocStatus, GeneratedDoc
from app.models.orm.repository import Repository, RepositoryStatus
from app.models.orm.staleness_flag import StalenessFlag
from app.models.orm.user import User, UserRole
from app.services.ast_parser import parse_file
from app.services.export_service import ExportService


# ---------------------------------------------------------------------------
# Test Fixtures & Helpers
# ---------------------------------------------------------------------------

@pytest.fixture
def auth_headers_engineer():
    token = create_access_token(
        data={"sub": "00000000-0000-0000-0000-000000000001", "email": "test@example.com", "role": "ENGINEER"}
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def auth_headers_other_user():
    token = create_access_token(
        data={"sub": "00000000-0000-0000-0000-000000000002", "email": "other@example.com", "role": "ENGINEER"}
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def auth_headers_admin():
    token = create_access_token(
        data={"sub": "00000000-0000-0000-0000-000000000003", "email": "admin@example.com", "role": "ADMIN"}
    )
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# 1. Markdown Export Unit Tests
# ---------------------------------------------------------------------------

def test_export_function_markdown_structure():
    """Validates individual function Markdown contains all required sections, tables, and badges."""
    fn = Function(
        id=uuid.uuid4(),
        name="calculate_tax",
        file_path="billing/calculator.py",
        class_name="TaxService",
        line_start=20,
        line_end=45,
        signature_hash="hash123",
        parameters=[
            {"name": "subtotal", "type": "float", "default": None},
            {"name": "rate", "type": "float", "default": "0.15"},
        ],
        return_type="float",
        existing_docstring="Calculates regional tax for given subtotal.",
        status=FunctionStatus.APPROVED,
        source_snippet="def calculate_tax(subtotal: float, rate: float = 0.15) -> float:\n    return subtotal * rate",
    )

    doc = GeneratedDoc(
        id=uuid.uuid4(),
        function_id=fn.id,
        content_markdown="# Tax\n\n## Description\nCalculates tax.\n",
        raw_json={
            "overview": "Computes applicable sales tax based on order subtotal.",
            "parameters": [
                {"name": "subtotal", "description": "Order price before taxes."},
                {"name": "rate", "description": "Effective tax rate fraction."},
            ],
            "return_value": {"description": "Total calculated tax amount."},
            "exceptions": [{"type": "ValueError", "condition": "If rate is negative."}],
            "usage_examples": [
                {"title": "Basic calculation", "code": "tax = calculate_tax(100.0, 0.08)\nassert tax == 8.0"}
            ],
        },
        model_used="gpt-4",
        status=DocStatus.VERIFIED,
    )

    critic = CriticFinding(
        id=uuid.uuid4(),
        generated_doc_id=doc.id,
        confidence=ConfidenceLevel.HIGH,
        unsupported_claims=[],
    )

    md = ExportService.export_function_markdown(fn, doc, critic)

    # 1. Header & Badges
    assert "# `TaxService.calculate_tax`" in md
    assert "🟢 Verified (High Confidence)" in md
    assert "`APPROVED`" in md
    assert "`billing/calculator.py` (Lines 20–45)" in md

    # 2. Description
    assert "Computes applicable sales tax" in md

    # 3. Parameters Table
    assert "| Parameter | Type | Default | Description |" in md
    assert "| `subtotal` | `float` | *None* | Order price before taxes. |" in md
    assert "| `rate` | `float` | `0.15` | Effective tax rate fraction. |" in md

    # 4. Return description
    assert "- **Type:** `float`" in md
    assert "- **Description:** Total calculated tax amount." in md

    # 5. Exceptions table
    assert "## Exceptions" in md
    assert "| `ValueError` | If rate is negative. |" in md

    # 6. Usage examples
    assert "## Usage Examples" in md
    assert "### Basic calculation" in md
    assert "assert tax == 8.0" in md

    # 7. Source snippet
    assert "## Source Implementation" in md
    assert "def calculate_tax" in md


def test_export_function_markdown_with_unsupported_claims_warning():
    """Warns user in Markdown when critic has flagged unsupported claims."""
    fn = Function(
        id=uuid.uuid4(),
        name="process_crypto",
        file_path="pay/crypto.py",
        class_name=None,
        line_start=1,
        line_end=10,
        signature_hash="hash456",
        parameters=[],
        return_type="None",
        status=FunctionStatus.FLAGGED,
    )

    doc = GeneratedDoc(
        id=uuid.uuid4(),
        function_id=fn.id,
        content_markdown="# Crypto",
        raw_json={"overview": "Processes Bitcoin and Ethereum transfers."},
        model_used="gpt-4",
    )

    critic = CriticFinding(
        id=uuid.uuid4(),
        generated_doc_id=doc.id,
        confidence=ConfidenceLevel.LOW,
        unsupported_claims=[
            {"claim": "Processes Ethereum transfers", "explanation": "Source only contains mock comments."}
        ],
    )

    md = ExportService.export_function_markdown(fn, doc, critic)
    assert "🔴 Low Confidence" in md
    assert "⚠️ Critic Findings & Unsupported Claims" in md
    assert "Processes Ethereum transfers" in md
    assert "Source only contains mock comments" in md


def test_export_repository_markdown_structure():
    """Verifies full repository Markdown contains overview, table of contents, and all functions."""
    repo = Repository(
        id=uuid.uuid4(),
        name="ecommerce-core",
        git_url="https://github.com/myorg/ecommerce-core.git",
        default_branch="main",
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        status=RepositoryStatus.READY,
        doc_coverage_pct=90.0,
    )

    fn1 = Function(
        id=uuid.uuid4(),
        name="get_cart",
        file_path="cart/service.py",
        class_name=None,
        line_start=10,
        line_end=20,
        signature_hash="h1",
        parameters=[],
        return_type="dict",
        status=FunctionStatus.APPROVED,
    )
    fn2 = Function(
        id=uuid.uuid4(),
        name="checkout",
        file_path="cart/service.py",
        class_name=None,
        line_start=25,
        line_end=40,
        signature_hash="h2",
        parameters=[],
        return_type="bool",
        status=FunctionStatus.APPROVED,
    )

    md = ExportService.export_repository_markdown(repo, [fn1, fn2])

    assert "# ecommerce-core — API Documentation" in md
    assert "## 📊 Repository Overview" in md
    assert "https://github.com/myorg/ecommerce-core.git" in md
    assert "## 📑 Table of Contents" in md
    assert "[get_cart](#get_cart)" in md
    assert "[checkout](#checkout)" in md
    assert "# Module: `cart/service.py`" in md
    assert "# `get_cart`" in md
    assert "# `checkout`" in md


# ---------------------------------------------------------------------------
# 2. OpenAPI JSON Specification Generation & Validation Tests
# ---------------------------------------------------------------------------

def test_export_repository_openapi_with_route_evidence():
    """Generates valid OpenAPI 3.0 specification from grounded FastAPI/Flask route decorators."""
    repo = Repository(
        id=uuid.uuid4(),
        name="users-api",
        git_url="https://github.com/myorg/users-api.git",
        default_branch="main",
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
    )

    fn = Function(
        id=uuid.uuid4(),
        name="get_user_profile",
        file_path="api/users.py",
        class_name=None,
        line_start=15,
        line_end=30,
        signature_hash="h3",
        decorators=['@router.get("/users/{user_id}")'],
        parameters=[
            {"name": "user_id", "type": "int", "default": None},
            {"name": "include_details", "type": "bool", "default": "False"},
        ],
        return_type="dict",
        existing_docstring="Returns user profile by ID.",
        source_snippet='@router.get("/users/{user_id}")\ndef get_user_profile(user_id: int, include_details: bool = False) -> dict:\n    pass',
    )

    spec = ExportService.export_repository_openapi(repo, [fn])

    # 1. Spec Root
    assert spec["openapi"] == "3.0.3"
    assert spec["info"]["title"] == "users-api API"
    assert "/users/{user_id}" in spec["paths"]

    # 2. Endpoint Operation
    op = spec["paths"]["/users/{user_id}"]["get"]
    assert op["summary"] == "Get User Profile"
    assert "Returns user profile" in op["description"]

    # 3. Path & Query Parameters
    params = op["parameters"]
    path_param = next(p for p in params if p["name"] == "user_id")
    assert path_param["in"] == "path"
    assert path_param["required"] is True
    assert path_param["schema"]["type"] == "integer"

    query_param = next(p for p in params if p["name"] == "include_details")
    assert query_param["in"] == "query"
    assert query_param["required"] is False
    assert query_param["schema"]["type"] == "boolean"

    # 4. Valid OpenAPI Specification Validation
    validate(spec)


def test_export_repository_openapi_post_request_body():
    """Generates requestBody for POST endpoints accepting payload/schema objects."""
    repo = Repository(
        id=uuid.uuid4(),
        name="items-service",
        git_url="https://github.com/myorg/items-service.git",
        default_branch="main",
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
    )

    fn = Function(
        id=uuid.uuid4(),
        name="create_item",
        file_path="api/items.py",
        class_name=None,
        line_start=1,
        line_end=15,
        signature_hash="h4",
        decorators=['@app.post("/items")'],
        parameters=[
            {"name": "payload", "type": "ItemCreateSchema", "default": None},
        ],
        return_type="ItemResponse",
        source_snippet='@app.post("/items")\ndef create_item(payload: ItemCreateSchema) -> ItemResponse:\n    pass',
    )

    spec = ExportService.export_repository_openapi(repo, [fn])
    assert "/items" in spec["paths"]
    op = spec["paths"]["/items"]["post"]
    assert "requestBody" in op
    assert op["requestBody"]["required"] is True
    assert "application/json" in op["requestBody"]["content"]

    # Validates against official OpenAPI schema
    validate(spec)


def test_export_repository_openapi_without_routes_does_not_fabricate_endpoints():
    """Explicitly reports missing route evidence and avoids inventing fake endpoints."""
    repo = Repository(
        id=uuid.uuid4(),
        name="math-lib",
        git_url="https://github.com/myorg/math-lib.git",
        default_branch="main",
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
    )

    fn = Function(
        id=uuid.uuid4(),
        name="matrix_multiply",
        file_path="linear/matrix.py",
        class_name=None,
        line_start=1,
        line_end=10,
        signature_hash="h5",
        decorators=[],  # No HTTP routes
        parameters=[{"name": "a", "type": "list"}, {"name": "b", "type": "list"}],
        return_type="list",
        source_snippet="def matrix_multiply(a: list, b: list) -> list:\n    return []",
    )

    spec = ExportService.export_repository_openapi(repo, [fn])
    assert spec["paths"] == {}
    assert "x-missing-route-evidence" in spec["info"]
    assert "No supported HTTP route definitions" in spec["info"]["x-missing-route-evidence"]

    # Still valid OpenAPI document structure
    validate(spec)


# ---------------------------------------------------------------------------
# 3. PDF Verification Report Tests
# ---------------------------------------------------------------------------

def test_generate_pdf_verification_report_content():
    """Generates valid, non-empty PDF verification report containing metrics and findings."""
    repo = Repository(
        id=uuid.uuid4(),
        name="payment-gateway",
        git_url="https://github.com/org/payment-gateway.git",
        default_branch="production",
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        status=RepositoryStatus.READY,
        doc_coverage_pct=100.0,
    )

    fn1 = Function(
        id=uuid.uuid4(),
        name="charge_card",
        file_path="stripe.py",
        class_name="PaymentService",
        line_start=10,
        line_end=50,
        signature_hash="h_card",
        status=FunctionStatus.APPROVED,
    )
    fn2 = Function(
        id=uuid.uuid4(),
        name="refund_charge",
        file_path="stripe.py",
        class_name="PaymentService",
        line_start=55,
        line_end=80,
        signature_hash="h_refund",
        status=FunctionStatus.STALE,
    )

    doc1 = GeneratedDoc(
        id=uuid.uuid4(),
        function_id=fn1.id,
        content_markdown="# Charge",
        model_used="gpt-4",
    )
    critic1 = CriticFinding(
        id=uuid.uuid4(),
        generated_doc_id=doc1.id,
        confidence=ConfidenceLevel.HIGH,
        unsupported_claims=[],
    )

    doc2 = GeneratedDoc(
        id=uuid.uuid4(),
        function_id=fn2.id,
        content_markdown="# Refund",
        model_used="gpt-4",
    )
    critic2 = CriticFinding(
        id=uuid.uuid4(),
        generated_doc_id=doc2.id,
        confidence=ConfidenceLevel.LOW,
        unsupported_claims=[{"claim": "Auto-initiates bank ACH", "explanation": "No ACH client found."}],
    )

    pdf_bytes = ExportService.generate_pdf_verification_report(
        repository=repo,
        functions=[fn1, fn2],
        docs_map={str(fn1.id): doc1, str(fn2.id): doc2},
        critic_map={str(doc1.id): critic1, str(doc2.id): critic2},
        stale_count=1,
    )

    assert isinstance(pdf_bytes, bytes)
    assert len(pdf_bytes) > 1000
    assert pdf_bytes.startswith(b"%PDF-")


def test_generate_pdf_for_empty_repository():
    """Generates valid PDF verification report for empty repository with 0 functions."""
    repo = Repository(
        id=uuid.uuid4(),
        name="empty-codebase",
        git_url="https://github.com/org/empty.git",
        default_branch="main",
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
    )

    pdf_bytes = ExportService.generate_pdf_verification_report(
        repository=repo,
        functions=[],
    )
    assert isinstance(pdf_bytes, bytes)
    assert len(pdf_bytes) > 500
    assert pdf_bytes.startswith(b"%PDF-")


# ---------------------------------------------------------------------------
# 4. API Endpoints Integration Tests & Download Headers
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_api_export_function_markdown(client: AsyncClient, db_session: AsyncSession, auth_headers_engineer):
    """Tests GET /api/v1/export/functions/{id}/markdown with content headers."""
    repo = Repository(
        name="api-export-repo",
        git_url="https://github.com/test-org/api-export-repo.git",
        default_branch="main",
        status=RepositoryStatus.READY,
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
    )
    db_session.add(repo)
    await db_session.flush()

    fn = Function(
        repository_id=repo.id,
        name="authenticate_user",
        file_path="auth/jwt.py",
        signature_hash="hash_auth",
        line_start=10,
        line_end=30,
        parameters=[{"name": "token", "type": "str", "default": None}],
        return_type="dict",
        existing_docstring="Validates JWT token.",
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn)
    await db_session.commit()

    resp = await client.get(f"/api/v1/export/functions/{fn.id}/markdown", headers=auth_headers_engineer)
    assert resp.status_code == 200
    assert "text/markdown" in resp.headers["content-type"]
    assert 'attachment; filename="authenticate_user.md"' in resp.headers["content-disposition"]
    assert "# `authenticate_user`" in resp.text
    assert "Validates JWT token" in resp.text


@pytest.mark.asyncio
async def test_api_export_repository_markdown_get(client: AsyncClient, db_session: AsyncSession, auth_headers_engineer):
    """Tests GET /api/v1/export/repositories/{id}/markdown."""
    repo = Repository(
        name="full-export-repo",
        git_url="https://github.com/test-org/full-export-repo.git",
        default_branch="main",
        status=RepositoryStatus.READY,
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
    )
    db_session.add(repo)
    await db_session.flush()

    fn = Function(
        repository_id=repo.id,
        name="sync_records",
        file_path="sync/worker.py",
        signature_hash="hash_sync",
        line_start=1,
        line_end=20,
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn)
    await db_session.commit()

    resp = await client.get(f"/api/v1/export/repositories/{repo.id}/markdown", headers=auth_headers_engineer)
    assert resp.status_code == 200
    assert "text/markdown" in resp.headers["content-type"]
    assert 'attachment; filename="full-export-repo-docs.md"' in resp.headers["content-disposition"]
    assert "# full-export-repo — API Documentation" in resp.text
    assert "sync_records" in resp.text


@pytest.mark.asyncio
async def test_api_export_selective_markdown_post(client: AsyncClient, db_session: AsyncSession, auth_headers_engineer):
    """Tests POST /api/v1/export/markdown with selective function filtering."""
    repo = Repository(
        name="selective-repo",
        git_url="https://github.com/test-org/selective-repo.git",
        default_branch="main",
        status=RepositoryStatus.READY,
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
    )
    db_session.add(repo)
    await db_session.flush()

    fn_keep = Function(
        repository_id=repo.id,
        name="included_function",
        file_path="module.py",
        signature_hash="h_inc",
        line_start=1,
        line_end=5,
        status=FunctionStatus.APPROVED,
    )
    fn_skip = Function(
        repository_id=repo.id,
        name="excluded_function",
        file_path="module.py",
        signature_hash="h_exc",
        line_start=6,
        line_end=10,
        status=FunctionStatus.APPROVED,
    )
    db_session.add_all([fn_keep, fn_skip])
    await db_session.commit()

    payload = {
        "repository_id": str(repo.id),
        "function_ids": [str(fn_keep.id)],
        "include_stale": True,
    }
    resp = await client.post("/api/v1/export/markdown", json=payload, headers=auth_headers_engineer)
    assert resp.status_code == 200
    assert "included_function" in resp.text
    assert "excluded_function" not in resp.text


@pytest.mark.asyncio
async def test_api_export_repository_openapi(client: AsyncClient, db_session: AsyncSession, auth_headers_engineer):
    """Tests GET /api/v1/export/repositories/{id}/openapi.json with grounded schema."""
    repo = Repository(
        name="openapi-repo",
        git_url="https://github.com/test-org/openapi-repo.git",
        default_branch="main",
        status=RepositoryStatus.READY,
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
    )
    db_session.add(repo)
    await db_session.flush()

    fn = Function(
        repository_id=repo.id,
        name="get_order",
        file_path="routes/orders.py",
        signature_hash="h_order",
        line_start=10,
        line_end=25,
        decorators=['@router.get("/orders/{order_id}")'],
        parameters=[{"name": "order_id", "type": "int", "default": None}],
        return_type="dict",
        source_snippet='@router.get("/orders/{order_id}")\ndef get_order(order_id: int) -> dict:\n    pass',
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn)
    await db_session.commit()

    resp = await client.get(f"/api/v1/export/repositories/{repo.id}/openapi.json", headers=auth_headers_engineer)
    assert resp.status_code == 200
    assert "application/json" in resp.headers["content-type"]
    assert 'attachment; filename="openapi-repo-openapi.json"' in resp.headers["content-disposition"]

    spec = resp.json()
    assert spec["openapi"] == "3.0.3"
    assert "/orders/{order_id}" in spec["paths"]
    validate(spec)


@pytest.mark.asyncio
async def test_api_export_repository_pdf_report(client: AsyncClient, db_session: AsyncSession, auth_headers_engineer):
    """Tests GET /api/v1/export/repositories/{id}/report.pdf with PDF headers."""
    repo = Repository(
        name="pdf-report-repo",
        git_url="https://github.com/test-org/pdf-report-repo.git",
        default_branch="main",
        status=RepositoryStatus.READY,
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
    )
    db_session.add(repo)
    await db_session.flush()

    fn = Function(
        repository_id=repo.id,
        name="audit_transaction",
        file_path="audit.py",
        signature_hash="h_audit",
        line_start=1,
        line_end=15,
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn)
    await db_session.commit()

    resp = await client.get(f"/api/v1/export/repositories/{repo.id}/report.pdf", headers=auth_headers_engineer)
    assert resp.status_code == 200
    assert "application/pdf" in resp.headers["content-type"]
    assert 'attachment; filename="pdf-report-repo-verification-report.pdf"' in resp.headers["content-disposition"]
    assert resp.content.startswith(b"%PDF-")


# ---------------------------------------------------------------------------
# 5. Permission & Access Control Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_export_unauthenticated_requests_rejected(client: AsyncClient):
    """Rejects unauthenticated requests with 401."""
    from app.main import app as fastapi_app
    from app.core.security import get_current_active_user, get_current_user

    orig_active = fastapi_app.dependency_overrides.pop(get_current_active_user, None)
    orig_user = fastapi_app.dependency_overrides.pop(get_current_user, None)
    try:
        random_id = str(uuid.uuid4())
        resp = await client.get(f"/api/v1/export/repositories/{random_id}/markdown")
        assert resp.status_code == 401

        resp_pdf = await client.get(f"/api/v1/export/repositories/{random_id}/report.pdf")
        assert resp_pdf.status_code == 401
    finally:
        if orig_active:
            fastapi_app.dependency_overrides[get_current_active_user] = orig_active
        if orig_user:
            fastapi_app.dependency_overrides[get_current_user] = orig_user


@pytest.mark.asyncio
async def test_export_other_user_repository_forbidden(
    client: AsyncClient,
    db_session: AsyncSession,
):
    """Non-admin user cannot export a repository owned by another tenant/user."""
    from app.main import app as fastapi_app
    from app.core.security import get_current_active_user

    repo = Repository(
        name="private-client-code",
        git_url="https://github.com/client/private.git",
        default_branch="main",
        status=RepositoryStatus.READY,
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),  # Owned by user 1
    )
    db_session.add(repo)
    await db_session.commit()

    other_user = User(
        id=uuid.UUID("00000000-0000-0000-0000-000000000002"),
        email="other@example.com",
        role=UserRole.ENGINEER,
        is_active=True,
    )

    orig_active = fastapi_app.dependency_overrides.get(get_current_active_user)
    fastapi_app.dependency_overrides[get_current_active_user] = lambda: other_user
    try:
        # User 2 attempts to export User 1's repository
        resp_md = await client.get(f"/api/v1/export/repositories/{repo.id}/markdown")
        assert resp_md.status_code == 403

        resp_openapi = await client.get(f"/api/v1/export/repositories/{repo.id}/openapi.json")
        assert resp_openapi.status_code == 403

        resp_pdf = await client.get(f"/api/v1/export/repositories/{repo.id}/report.pdf")
        assert resp_pdf.status_code == 403
    finally:
        if orig_active:
            fastapi_app.dependency_overrides[get_current_active_user] = orig_active


@pytest.mark.asyncio
async def test_admin_can_export_any_repository(
    client: AsyncClient,
    db_session: AsyncSession,
    auth_headers_admin,
):
    """Admin role bypasses workspace isolation and can export any repository."""
    repo = Repository(
        name="enterprise-repo",
        git_url="https://github.com/enterprise/code.git",
        default_branch="main",
        status=RepositoryStatus.READY,
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
    )
    db_session.add(repo)
    await db_session.commit()

    resp_md = await client.get(f"/api/v1/export/repositories/{repo.id}/markdown", headers=auth_headers_admin)
    assert resp_md.status_code == 200

    resp_pdf = await client.get(f"/api/v1/export/repositories/{repo.id}/report.pdf", headers=auth_headers_admin)
    assert resp_pdf.status_code == 200


@pytest.mark.asyncio
async def test_export_nonexistent_repository_returns_404(client: AsyncClient, auth_headers_engineer):
    """Non-existent repository returns 404."""
    random_id = str(uuid.uuid4())
    resp = await client.get(f"/api/v1/export/repositories/{random_id}/markdown", headers=auth_headers_engineer)
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_large_repository_export_performance(
    client: AsyncClient,
    db_session: AsyncSession,
    auth_headers_engineer,
):
    """Verifies that large repositories (50+ functions) export Markdown, OpenAPI, and PDF reliably."""
    repo = Repository(
        name="large-monorepo",
        git_url="https://github.com/enterprise/large-monorepo.git",
        default_branch="main",
        status=RepositoryStatus.READY,
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
    )
    db_session.add(repo)
    await db_session.flush()

    functions = []
    for i in range(50):
        fn = Function(
            repository_id=repo.id,
            name=f"endpoint_handler_{i}",
            file_path=f"services/service_{i % 5}.py",
            signature_hash=f"hash_{i}",
            line_start=i * 10 + 1,
            line_end=i * 10 + 9,
            decorators=[f'@router.get("/api/v1/resource_{i}/{{item_id}}")'],
            parameters=[{"name": "item_id", "type": "int", "default": None}],
            return_type="dict",
            status=FunctionStatus.APPROVED,
        )
        functions.append(fn)

    db_session.add_all(functions)
    await db_session.commit()

    # 1. Markdown export
    resp_md = await client.get(f"/api/v1/export/repositories/{repo.id}/markdown", headers=auth_headers_engineer)
    assert resp_md.status_code == 200
    assert "endpoint_handler_49" in resp_md.text

    # 2. OpenAPI export
    resp_api = await client.get(f"/api/v1/export/repositories/{repo.id}/openapi.json", headers=auth_headers_engineer)
    assert resp_api.status_code == 200
    spec = resp_api.json()
    assert len(spec["paths"]) == 50
    validate(spec)

    # 3. PDF report
    resp_pdf = await client.get(f"/api/v1/export/repositories/{repo.id}/report.pdf", headers=auth_headers_engineer)
    assert resp_pdf.status_code == 200
    assert resp_pdf.content.startswith(b"%PDF-")
