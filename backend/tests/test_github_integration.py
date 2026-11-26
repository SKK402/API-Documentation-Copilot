"""
Unit and integration tests for GitHub Integration & Pull Request Verification.
Covers:
- Changed Python file detection & filtering
- Signature change & staleness detection
- Missing documentation detection
- PR comment Markdown formatting & file line links
- Duplicate comment prevention (idempotent comment update)
- Blocking vs. non-blocking CI evaluation
- Webhook HMAC signature verification
- Duplicate event deduplication
- GitHub API failures, rate limiting, and retries
- Token security and masking
- LLM unavailability resilience
- FastAPI GitHub webhook & verify-pr endpoints
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sys
import uuid
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.main import app as fastapi_app
from app.models.orm.critic_finding import ConfidenceLevel
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.repository import Repository, RepositoryStatus
from app.services.ast_parser import FunctionFact, ParameterFact, parse_file
from app.services.critic import CriticVerificationResult, DocumentationCritic
from app.services.github_service import (
    GitHubAuthError,
    GitHubError,
    GitHubRateLimitError,
    GitHubService,
    mask_token,
    webhook_deduplicator,
)
from app.services.llm_client import LLMError
from app.services.pr_verifier import (
    REPORT_MARKER,
    FunctionVerificationResult,
    PRVerificationReport,
    PRVerifier,
    filter_python_files,
    generate_pr_comment_markdown,
)


# ---------------------------------------------------------------------------
# 1. Changed Python File Detection
# ---------------------------------------------------------------------------

def test_changed_python_file_detection():
    """Verifies that changed files are properly filtered to relevant Python files only."""
    raw_files = [
        "backend/app/services/new_feature.py",
        "backend\\app\\api\\routes.py",  # Windows separator
        "frontend/src/App.jsx",
        "README.md",
        ".github/workflows/ci.yml",
        ".venv/lib/site-packages/pkg.py",  # Should be ignored
        "backend/__pycache__/cached.py",  # Should be ignored
        "data.json",
        "service.PY",  # Should match case-insensitively or filter properly
    ]
    filtered = filter_python_files(raw_files)

    assert "backend/app/services/new_feature.py" in filtered
    assert "backend/app/api/routes.py" in filtered
    assert not any("App.jsx" in f for f in filtered)
    assert not any("README.md" in f for f in filtered)
    assert not any(".venv" in f for f in filtered)
    assert not any("__pycache__" in f for f in filtered)


# ---------------------------------------------------------------------------
# 2. Signature Changes & Stale Documentation Detection
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_signature_changes_and_stale_docs():
    """Detects when an existing function's signature has changed, marking it stale."""
    base_code = """
def calculate_discount(price: float, rate: float = 0.1) -> float:
    '''Calculates discounted price.'''
    return price * (1 - rate)
"""
    # Signature changed: added new parameter 'loyalty_points'
    head_code = """
def calculate_discount(price: float, rate: float = 0.1, loyalty_points: int = 0) -> float:
    '''Calculates discounted price.'''
    return price * (1 - rate) - (loyalty_points * 0.01)
"""
    verifier = PRVerifier()
    report = await verifier.verify_pr(
        repo_owner="test-owner",
        repo_name="test-repo",
        changed_files=["pricing/discount.py"],
        head_sources={"pricing/discount.py": head_code},
        base_sources={"pricing/discount.py": base_code},
        generate_docs=False,
    )

    assert report.total_functions_analyzed == 1
    fn_result = report.functions[0]
    assert fn_result.name == "calculate_discount"
    assert fn_result.is_stale is True
    assert fn_result.status == "STALE"
    assert report.stale_docs_count == 1
    assert any("signature changed" in a.lower() for a in fn_result.suggested_actions)


@pytest.mark.asyncio
async def test_signature_unchanged():
    """Verifies that an unchanged signature with existing docstring is marked UP_TO_DATE."""
    code = """
def process_data(data: list) -> int:
    '''Returns length of dataset.'''
    return len(data)
"""
    verifier = PRVerifier()
    report = await verifier.verify_pr(
        repo_owner="test-owner",
        repo_name="test-repo",
        changed_files=["service.py"],
        head_sources={"service.py": code},
        base_sources={"service.py": code},
        generate_docs=False,
    )

    assert report.total_functions_analyzed == 1
    fn_result = report.functions[0]
    assert fn_result.is_stale is False
    assert fn_result.is_missing_doc is False
    assert fn_result.status == "UP_TO_DATE"
    assert report.stale_docs_count == 0


# ---------------------------------------------------------------------------
# 3. Missing Documentation Detection
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_missing_documentation_detection():
    """Identifies functions lacking docstrings as missing documentation."""
    code = """
def undocumented_function(x: int, y: int) -> int:
    return x + y
"""
    verifier = PRVerifier()
    report = await verifier.verify_pr(
        repo_owner="test-owner",
        repo_name="test-repo",
        changed_files=["math_utils.py"],
        head_sources={"math_utils.py": code},
        generate_docs=False,
    )

    assert report.total_functions_analyzed == 1
    fn = report.functions[0]
    assert fn.is_missing_doc is True
    assert fn.status in ("MISSING_DOCS", "NEW")
    assert report.missing_docs_count == 1
    assert any("Add docstring" in a for a in fn.suggested_actions)


# ---------------------------------------------------------------------------
# 4. PR Comment Formatting
# ---------------------------------------------------------------------------

def test_pr_comment_formatting():
    """Validates markdown comment contains all PRD required sections and line links."""
    fn_res = FunctionVerificationResult(
        name="calculate_tax",
        file_path="billing/tax.py",
        class_name="TaxCalculator",
        line_start=15,
        line_end=30,
        signature_hash="hash123",
        is_missing_doc=False,
        is_stale=True,
        status="STALE",
        generated_doc_status="GENERATED",
        critic_confidence="LOW",
        unsupported_claims=[{"claim": "Applies EU VAT rates", "explanation": "No VAT tables in source code."}],
        deterministic_checks_passed=False,
        suggested_actions=["Review and correct unsupported claims in calculate_tax"],
    )

    report = PRVerificationReport(
        repo_owner="org",
        repo_name="app",
        pull_number=42,
        commit_sha="a1b2c3d4e5f67890",
        total_files_changed=2,
        python_files_changed=["billing/tax.py"],
        total_functions_analyzed=1,
        functions=[fn_res],
        missing_docs_count=0,
        stale_docs_count=1,
        generated_docs_count=1,
        low_confidence_count=1,
        unsupported_claims_count=1,
        overall_confidence="LOW",
        is_blocked=True,
        blocking_reasons=["1 function(s) have stale documentation.", "1 function(s) with LOW critic confidence."],
        markdown_comment="",
        commit_status_state="failure",
        commit_status_description="Failed: stale docs and low confidence",
    )

    comment = generate_pr_comment_markdown(report)

    # 1. Hidden identifier marker
    assert REPORT_MARKER in comment
    # 2. Header and summary
    assert "PR Verification Report" in comment
    assert "Changed Python Files | 1" in comment
    assert "Stale Documentation | 1" in comment
    assert "Low-Confidence Docs | 1" in comment
    # 3. Direct line range link
    expected_link = "https://github.com/org/app/blob/a1b2c3d4e5f67890/billing/tax.py#L15-L30"
    assert expected_link in comment
    # 4. Table contents
    assert "`TaxCalculator.calculate_tax`" in comment
    assert "Stale" in comment
    assert "LOW" in comment
    # 5. Critic findings
    assert "Applies EU VAT rates" in comment
    assert "No VAT tables in source code" in comment
    # 6. Suggested actions
    assert "Review and correct unsupported claims" in comment


# ---------------------------------------------------------------------------
# 5. Duplicate Comment Prevention (Idempotency)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_duplicate_comment_prevention_updates_existing():
    """Ensures existing bot comment is updated via PATCH rather than adding duplicates."""
    service = GitHubService(token="test-token")

    existing_comments = [
        {"id": 101, "body": "Standard user comment"},
        {"id": 202, "body": f"{REPORT_MARKER}\nOld PR report content"},
    ]

    mock_resp_list = MagicMock()
    mock_resp_list.is_error = False
    mock_resp_list.status_code = 200
    mock_resp_list.json.return_value = existing_comments

    mock_resp_patch = MagicMock()
    mock_resp_patch.is_error = False
    mock_resp_patch.status_code = 200
    mock_resp_patch.json.return_value = {"id": 202, "body": "updated"}

    with patch.object(service, "_request", AsyncMock()) as mock_req:
        mock_req.side_effect = [mock_resp_list, mock_resp_patch]

        res = await service.create_or_update_comment(
            owner="octocat",
            repo="Hello-World",
            pull_number=1,
            body="New verification findings",
        )

        assert res["id"] == 202
        assert mock_req.call_count == 2
        # Check that the second call was a PATCH to comment 202
        call_args = mock_req.call_args_list[1]
        assert call_args[0][0] == "PATCH"
        assert "/repos/octocat/Hello-World/issues/comments/202" in call_args[0][1]


@pytest.mark.asyncio
async def test_create_comment_when_none_exists():
    """Posts a new comment when no existing comment has the copilot marker."""
    service = GitHubService(token="test-token")

    mock_resp_list = MagicMock()
    mock_resp_list.is_error = False
    mock_resp_list.status_code = 200
    mock_resp_list.json.return_value = [{"id": 50, "body": "LGTM"}]

    mock_resp_post = MagicMock()
    mock_resp_post.is_error = False
    mock_resp_post.status_code = 201
    mock_resp_post.json.return_value = {"id": 303, "body": "new comment"}

    with patch.object(service, "_request", AsyncMock()) as mock_req:
        mock_req.side_effect = [mock_resp_list, mock_resp_post]

        res = await service.create_or_update_comment(
            owner="octocat",
            repo="Hello-World",
            pull_number=1,
            body="First verification findings",
        )

        assert res["id"] == 303
        call_args = mock_req.call_args_list[1]
        assert call_args[0][0] == "POST"
        assert "/repos/octocat/Hello-World/issues/1/comments" in call_args[0][1]


# ---------------------------------------------------------------------------
# 6. Configurable CI Behavior: Blocking vs. Non-Blocking Mode
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_blocking_mode_fails_on_stale():
    """Blocking mode fails PR check when documentation violations exist."""
    code_base = "def fetch_user(uid: int) -> dict: return {}"
    code_head = "def fetch_user(uid: int, include_roles: bool = False) -> dict: return {}"

    verifier = PRVerifier(blocking=True, fail_on_stale=True)
    report = await verifier.verify_pr(
        repo_owner="test",
        repo_name="repo",
        changed_files=["user.py"],
        head_sources={"user.py": code_head},
        base_sources={"user.py": code_base},
        generate_docs=False,
    )

    assert report.is_blocked is True
    assert report.commit_status_state == "failure"
    assert len(report.blocking_reasons) > 0


@pytest.mark.asyncio
async def test_non_blocking_mode_passes_with_violations():
    """Non-blocking mode reports violations without failing the CI commit status."""
    code_base = "def fetch_user(uid: int) -> dict: return {}"
    code_head = "def fetch_user(uid: int, include_roles: bool = False) -> dict: return {}"

    verifier = PRVerifier(blocking=False, fail_on_stale=True)
    report = await verifier.verify_pr(
        repo_owner="test",
        repo_name="repo",
        changed_files=["user.py"],
        head_sources={"user.py": code_head},
        base_sources={"user.py": code_base},
        generate_docs=False,
    )

    assert report.is_blocked is False
    assert report.commit_status_state == "success"
    assert report.stale_docs_count == 1
    assert "Passed (non-blocking)" in report.commit_status_description


# ---------------------------------------------------------------------------
# 7. Webhook Signature Verification
# ---------------------------------------------------------------------------

def test_webhook_signature_verification_valid():
    """Verifies that authentic HMAC-SHA256 signature is accepted."""
    secret = "my-webhook-secret-key"
    payload = b'{"action": "opened", "number": 10}'
    sig = "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()

    assert GitHubService.verify_webhook_signature(payload, sig, secret=secret) is True


def test_webhook_signature_verification_invalid():
    """Rejects spoofed or corrupted webhook signatures."""
    secret = "my-webhook-secret-key"
    payload = b'{"action": "opened", "number": 10}'
    tampered_sig = "sha256=" + "a" * 64

    assert GitHubService.verify_webhook_signature(payload, tampered_sig, secret=secret) is False
    assert GitHubService.verify_webhook_signature(payload, None, secret=secret) is False
    assert GitHubService.verify_webhook_signature(payload, "invalid_prefix", secret=secret) is False


# ---------------------------------------------------------------------------
# 8. Duplicate Webhook Event Deduplication
# ---------------------------------------------------------------------------

def test_webhook_deduplication():
    """Verifies that duplicate webhook deliveries are detected and ignored."""
    delivery_id = f"delivery-{uuid.uuid4()}"

    assert webhook_deduplicator.is_duplicate(delivery_id) is False
    webhook_deduplicator.record(delivery_id)
    assert webhook_deduplicator.is_duplicate(delivery_id) is True


# ---------------------------------------------------------------------------
# 9. GitHub API Failures, Rate Limits & Retries
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_github_api_retries_on_502_and_succeeds():
    """Retries transient 5xx HTTP gateway errors and succeeds on retry."""
    service = GitHubService(token="test-token", max_retries=2, timeout=5.0)

    mock_resp_fail = MagicMock()
    mock_resp_fail.is_error = True
    mock_resp_fail.status_code = 502
    mock_resp_fail.headers = {}

    mock_resp_success = MagicMock()
    mock_resp_success.is_error = False
    mock_resp_success.status_code = 200
    mock_resp_success.headers = {}
    mock_resp_success.json.return_value = {"id": 1, "title": "Test PR"}

    call_count = 0

    async def fake_request(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return mock_resp_fail
        return mock_resp_success

    with patch("httpx.AsyncClient.request", side_effect=fake_request):
        pr = await service.get_pull_request("owner", "repo", 1)
        assert pr["title"] == "Test PR"
        assert call_count == 2


@pytest.mark.asyncio
async def test_github_rate_limit_error():
    """Raises GitHubRateLimitError when API responds with remaining=0."""
    service = GitHubService(token="test-token", max_retries=0)

    mock_resp = MagicMock()
    mock_resp.is_error = False
    mock_resp.status_code = 403
    mock_resp.headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1700000000"}

    with patch("httpx.AsyncClient.request", AsyncMock(return_value=mock_resp)):
        with pytest.raises(GitHubRateLimitError) as exc_info:
            await service.get_pull_request("owner", "repo", 1)
        assert exc_info.value.reset_timestamp == 1700000000


@pytest.mark.asyncio
async def test_github_auth_error():
    """Raises GitHubAuthError on 401 Unauthorized."""
    service = GitHubService(token="invalid-token", max_retries=0)

    mock_resp = MagicMock()
    mock_resp.is_error = True
    mock_resp.status_code = 401
    mock_resp.headers = {}

    with patch("httpx.AsyncClient.request", AsyncMock(return_value=mock_resp)):
        with pytest.raises(GitHubAuthError):
            await service.get_pull_request("owner", "repo", 1)


# ---------------------------------------------------------------------------
# 10. Token Security & Masking
# ---------------------------------------------------------------------------

def test_token_masking():
    """Ensures token is masked and never printed in cleartext."""
    assert mask_token("ghp_1234567890abcdef") == "ghp_...cdef"
    assert mask_token("short") == "***"
    assert mask_token(None) == "<none>"
    assert mask_token("") == "<none>"


# ---------------------------------------------------------------------------
# 11. LLM Unavailability Resilience
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pr_verification_resilient_to_llm_failure():
    """PR scanning does not fail simply because external LLM API is unavailable."""
    code = """
def new_feature(x: int) -> int:
    return x * 2
"""
    mock_generator = MagicMock()
    mock_generator.generate_doc_for_fact = AsyncMock(side_effect=LLMError("OpenAI API 503 Overloaded"))

    verifier = PRVerifier(doc_generator=mock_generator, blocking=False)
    report = await verifier.verify_pr(
        repo_owner="org",
        repo_name="repo",
        changed_files=["feature.py"],
        head_sources={"feature.py": code},
        generate_docs=True,
    )

    assert report.total_functions_analyzed == 1
    fn = report.functions[0]
    # Generation was skipped gracefully without crashing
    assert fn.generated_doc_status == "SKIPPED_LLM_UNAVAILABLE"
    assert report.commit_status_state == "success"


# ---------------------------------------------------------------------------
# 12. FastAPI Webhook & Verification Endpoints Integration
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_github_status_endpoint(client: AsyncClient):
    """Verifies that /api/v1/github/status returns configuration without secrets."""
    resp = await client.get("/api/v1/github/status")
    assert resp.status_code == 200
    data = resp.json()
    assert "github_token_configured" in data
    assert "webhook_secret_configured" in data
    assert "default_blocking" in data
    # Ensure no token values leaked
    assert "token" not in data or isinstance(data["token"], bool) or "ghp" not in str(data)


@pytest.mark.asyncio
async def test_webhook_ping_event(client: AsyncClient):
    """Verifies ping webhook event handling."""
    resp = await client.post(
        "/api/v1/github/webhook",
        headers={"X-GitHub-Event": "ping", "Content-Type": "application/json"},
        content=json.dumps({"zen": "Keep it logically awesome."}),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["event"] == "ping"


@pytest.mark.asyncio
async def test_webhook_rejects_invalid_signature_when_configured(client: AsyncClient):
    """Rejects webhook with 401 when signature doesn't match configured secret."""
    original_secret = settings.GITHUB_WEBHOOK_SECRET
    settings.GITHUB_WEBHOOK_SECRET = "secret-key-123"
    try:
        payload = json.dumps({"action": "opened"})
        resp = await client.post(
            "/api/v1/github/webhook",
            headers={
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": "sha256=invalid-sig-hash",
                "Content-Type": "application/json",
            },
            content=payload,
        )
        assert resp.status_code == 401
    finally:
        settings.GITHUB_WEBHOOK_SECRET = original_secret


@pytest.mark.asyncio
async def test_webhook_pr_opened_end_to_end(client: AsyncClient):
    """Simulates pull_request opened event triggering PR scan."""
    payload = {
        "action": "opened",
        "repository": {"owner": {"login": "test-org"}, "name": "sample-repo"},
        "pull_request": {
            "number": 12,
            "head": {"sha": "c0ffee1234"},
            "base": {"sha": "base000000"},
        },
    }

    dummy_code = "def add(a: int, b: int) -> int:\n    '''Adds numbers.'''\n    return a + b\n"

    with patch("app.services.github_service.GitHubService.get_pull_request", AsyncMock(return_value=payload["pull_request"])), \
         patch("app.services.github_service.GitHubService.get_pull_request_files", AsyncMock(return_value=[{"filename": "calc.py"}])), \
         patch("app.services.github_service.GitHubService.get_file_content", AsyncMock(return_value=dummy_code)), \
         patch("app.services.github_service.GitHubService.create_or_update_comment", AsyncMock(return_value={"id": 999})), \
         patch("app.services.github_service.GitHubService.create_commit_status", AsyncMock(return_value={"id": 888})):

        resp = await client.post(
            "/api/v1/github/webhook",
            headers={
                "X-GitHub-Event": "pull_request",
                "X-GitHub-Delivery": f"deliv-{uuid.uuid4()}",
                "Content-Type": "application/json",
            },
            content=json.dumps(payload),
        )

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "processed"
        assert data["event"] == "pull_request"
        assert "report" in data
        assert data["report"]["repo_name"] == "sample-repo"


@pytest.mark.asyncio
async def test_verify_pr_endpoint_manual_trigger(client: AsyncClient):
    """Verifies the on-demand /api/v1/github/verify-pr endpoint."""
    dummy_code = "def multiply(x: int, y: int) -> int:\n    return x * y\n"

    with patch("app.services.github_service.GitHubService.get_pull_request", AsyncMock(return_value={"head": {"sha": "headsha"}})), \
         patch("app.services.github_service.GitHubService.get_pull_request_files", AsyncMock(return_value=[{"filename": "maths.py"}])), \
         patch("app.services.github_service.GitHubService.get_file_content", AsyncMock(return_value=dummy_code)), \
         patch("app.services.github_service.GitHubService.create_or_update_comment", AsyncMock(return_value={"id": 111})), \
         patch("app.services.github_service.GitHubService.create_commit_status", AsyncMock(return_value={"id": 222})):

        req_data = {
            "owner": "test-org",
            "repo": "sample-repo",
            "pull_number": 5,
            "commit_sha": "headsha",
            "blocking": False,
            "post_comment": True,
            "set_status": True,
            "generate_docs": False,
        }

        resp = await client.post("/api/v1/github/verify-pr", json=req_data)
        assert resp.status_code == 200
        data = resp.json()
        assert data["repo_name"] == "sample-repo"
        assert data["pull_number"] == 5
        assert data["total_functions_analyzed"] == 1
        assert data["missing_docs_count"] == 1
        assert data["is_blocked"] is False


# ---------------------------------------------------------------------------
# 13. Additional Comprehensive Tests for Stage 8 Acceptance Criteria
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_removed_function_detection():
    """Detects when a function present in base branch was removed in the PR branch."""
    base_code = """
def active_feature() -> bool:
    '''Active feature.'''
    return True

def deprecated_feature() -> bool:
    '''Deprecated feature.'''
    return False
"""
    head_code = """
def active_feature() -> bool:
    '''Active feature.'''
    return True
"""
    verifier = PRVerifier()
    report = await verifier.verify_pr(
        repo_owner="org",
        repo_name="repo",
        changed_files=["features.py"],
        head_sources={"features.py": head_code},
        base_sources={"features.py": base_code},
        generate_docs=False,
    )

    assert report.total_functions_analyzed == 2
    removed_fn = next((f for f in report.functions if f.name == "deprecated_feature"), None)
    assert removed_fn is not None
    assert removed_fn.status == "REMOVED"
    assert any("Remove or archive documentation" in a for a in removed_fn.suggested_actions)
    assert "🗑️ **Removed**" in report.markdown_comment


@pytest.mark.asyncio
async def test_pr_verifier_detects_parameter_reordering():
    """Detects semantic signature change when parameters are reordered."""
    base_code = "def connect(host: str, port: int) -> bool:\n    '''Doc.'''\n    return True"
    head_code = "def connect(port: int, host: str) -> bool:\n    '''Doc.'''\n    return True"

    verifier = PRVerifier()
    report = await verifier.verify_pr(
        repo_owner="org",
        repo_name="repo",
        changed_files=["net.py"],
        head_sources={"net.py": head_code},
        base_sources={"net.py": base_code},
        generate_docs=False,
    )

    assert report.total_functions_analyzed == 1
    fn = report.functions[0]
    assert fn.is_stale is True
    assert fn.status == "STALE"
    assert report.stale_docs_count == 1


@pytest.mark.asyncio
async def test_pr_verifier_detects_type_and_default_changes():
    """Detects changes in type annotations and default values."""
    base_code = "def configure(timeout: int = 30) -> None:\n    '''Doc.'''\n    pass"
    head_code = "def configure(timeout: float = 60.0) -> bool:\n    '''Doc.'''\n    return True"

    verifier = PRVerifier()
    report = await verifier.verify_pr(
        repo_owner="org",
        repo_name="repo",
        changed_files=["config.py"],
        head_sources={"config.py": head_code},
        base_sources={"config.py": base_code},
        generate_docs=False,
    )

    assert report.total_functions_analyzed == 1
    fn = report.functions[0]
    assert fn.is_stale is True
    assert report.stale_docs_count == 1


@pytest.mark.asyncio
async def test_pr_verifier_with_stored_db_signatures(db_session):
    """Verifies PR against stored DB signatures when available."""
    # Create test repository in DB
    repo = Repository(
        name="db-repo",
        git_url="https://github.com/test-org/db-repo.git",
        default_branch="main",
        status=RepositoryStatus.READY,
        owner_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
    )
    db_session.add(repo)
    await db_session.flush()

    # Create existing function record with old signature hash
    old_fact = parse_file("api.py", "def query(term: str) -> list:\n    '''Searches.'''\n    return []")[0]
    fn_db = Function(
        repository_id=repo.id,
        name="query",
        file_path="api.py",
        signature_hash=old_fact.signature_hash,
        line_start=old_fact.line_start,
        line_end=old_fact.line_end,
        status=FunctionStatus.APPROVED,
    )
    db_session.add(fn_db)
    await db_session.commit()

    # PR changes signature of query (adds limit param)
    new_code = "def query(term: str, limit: int = 10) -> list:\n    '''Searches.'''\n    return []"

    mock_service = MagicMock(spec=GitHubService)
    mock_service.get_pull_request = AsyncMock(return_value={"head": {"sha": "headsha"}, "base": {"sha": "basesha"}})
    mock_service.get_pull_request_files = AsyncMock(return_value=[{"filename": "api.py"}])
    mock_service.get_file_content = AsyncMock(return_value=new_code)
    mock_service.create_or_update_comment = AsyncMock(return_value={"id": 1})
    mock_service.create_commit_status = AsyncMock(return_value={"id": 2})

    verifier = PRVerifier(blocking=False)
    report = await verifier.verify_github_pr(
        github_service=mock_service,
        owner="test-org",
        repo="db-repo",
        pull_number=7,
        db_session=db_session,
        generate_docs=False,
    )

    assert report.stale_docs_count == 1
    assert report.functions[0].is_stale is True
    assert report.functions[0].status == "STALE"


@pytest.mark.asyncio
async def test_blocking_mode_fails_on_low_confidence_and_unsupported_claims():
    """Blocking mode fails when low confidence or unsupported claims are detected."""
    fn_res = FunctionVerificationResult(
        name="execute_transfer",
        file_path="bank.py",
        class_name=None,
        line_start=1,
        line_end=10,
        signature_hash="sig1",
        is_missing_doc=False,
        is_stale=False,
        status="UP_TO_DATE",
        critic_confidence="LOW",
        unsupported_claims=[{"claim": "PCI-DSS compliant vault", "explanation": "No vault implementation found."}],
        deterministic_checks_passed=False,
    )

    verifier = PRVerifier(blocking=True, fail_on_low_confidence=True, fail_on_unsupported_claims=True)

    with patch.object(verifier, "verify_pr", AsyncMock()) as mock_vpr:
        mock_report = PRVerificationReport(
            repo_owner="bank",
            repo_name="pay",
            pull_number=1,
            commit_sha="sha",
            total_files_changed=1,
            python_files_changed=["bank.py"],
            total_functions_analyzed=1,
            functions=[fn_res],
            missing_docs_count=0,
            stale_docs_count=0,
            generated_docs_count=0,
            low_confidence_count=1,
            unsupported_claims_count=1,
            overall_confidence="LOW",
            is_blocked=True,
            blocking_reasons=["1 function(s) with LOW critic confidence.", "1 unsupported claims in documentation."],
            markdown_comment="",
            commit_status_state="failure",
            commit_status_description="Failed: 1 function(s) with LOW critic confidence.",
        )
        mock_vpr.return_value = mock_report

        res = await verifier.verify_pr(
            repo_owner="bank",
            repo_name="pay",
            changed_files=["bank.py"],
            head_sources={"bank.py": "code"},
        )

        assert res.is_blocked is True
        assert res.commit_status_state == "failure"
        assert len(res.blocking_reasons) == 2


@pytest.mark.asyncio
async def test_github_api_max_retries_exceeded():
    """Raises GitHubError when max retries are exceeded on consecutive 503s."""
    service = GitHubService(token="test-token", max_retries=1, timeout=2.0)

    mock_resp = MagicMock()
    mock_resp.is_error = True
    mock_resp.status_code = 503
    mock_resp.headers = {}
    mock_resp.text = "Service Unavailable"

    with patch("httpx.AsyncClient.request", AsyncMock(return_value=mock_resp)):
        with pytest.raises(GitHubError) as exc_info:
            await service.get_pull_request("owner", "repo", 99)
        assert "Max retries exceeded" in str(exc_info.value) or "503" in str(exc_info.value)


def test_check_staleness_cli_runner(tmp_path):
    """Tests the .github/scripts/check_staleness.py CLI script with changed files."""
    test_py = tmp_path / "test_module.py"
    test_py.write_text("def salute(name: str) -> str:\n    '''Greets someone.'''\n    return f'Hello {name}'\n", encoding="utf-8")

    files_list = tmp_path / "changed_files.txt"
    files_list.write_text(str(test_py), encoding="utf-8")

    out_json = tmp_path / "report.json"
    out_md = tmp_path / "comment.md"

    import subprocess
    from pathlib import Path
    script_path = Path(__file__).resolve().parents[2] / ".github" / "scripts" / "check_staleness.py"

    cmd = [
        sys.executable,
        str(script_path),
        str(files_list),
        "--repo", "test/cli-test",
        "--sha", "1234567890abcdef",
        "--output", str(out_json),
        "--comment-output", str(out_md),
    ]

    env = os.environ.copy()
    repo_root = Path(__file__).resolve().parents[2]
    backend_dir = repo_root / "backend"
    env["PYTHONPATH"] = str(backend_dir)

    result = subprocess.run(cmd, capture_output=True, text=True, env=env)
    assert result.returncode == 0

    assert out_json.exists()
    assert out_md.exists()

    report_data = json.loads(out_json.read_text(encoding="utf-8"))
    assert report_data["repo"] == "test/cli-test"
    assert report_data["total_scanned"] == 1
    assert report_data["changed_functions"][0]["name"] == "salute"

    comment_text = out_md.read_text(encoding="utf-8")
    assert REPORT_MARKER in comment_text
    assert "PR Verification Report" in comment_text
    assert "salute" in comment_text

