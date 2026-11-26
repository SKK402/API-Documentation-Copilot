"""
GitHub Integration API Endpoints — Webhook receiver, on-demand PR verification,
and integration status reporting.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.session import get_db
from app.schemas.github import GitHubIntegrationStatus, VerifyPRRequest, VerifyPRResponse
from app.services.github_service import (
    GitHubError,
    GitHubRateLimitError,
    GitHubService,
    webhook_deduplicator,
)
from app.services.pr_verifier import PRVerifier

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/webhook", summary="Receive GitHub webhook events")
async def github_webhook(
    request: Request,
    x_hub_signature_256: Optional[str] = Header(None, alias="X-Hub-Signature-256"),
    x_github_event: Optional[str] = Header(None, alias="X-GitHub-Event"),
    x_github_delivery: Optional[str] = Header(None, alias="X-GitHub-Delivery"),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Processes incoming GitHub webhooks:
    - Verifies HMAC-SHA256 signature when secret is configured.
    - Deduplicates events using X-GitHub-Delivery.
    - Handles pull_request opened, synchronize, reopened.
    - Sets commit status and posts idempotent PR comments.
    """
    body_bytes = await request.body()

    # 1. Signature Verification
    if settings.GITHUB_WEBHOOK_SECRET:
        if not x_hub_signature_256:
            logger.warning("Rejecting GitHub webhook: missing X-Hub-Signature-256 header")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing webhook signature",
            )
        if not GitHubService.verify_webhook_signature(body_bytes, x_hub_signature_256):
            logger.warning("Rejecting GitHub webhook: invalid signature")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid webhook signature",
            )

    # 2. Duplicate Event Prevention (Idempotency)
    if x_github_delivery:
        if webhook_deduplicator.is_duplicate(x_github_delivery):
            logger.info(f"Ignoring duplicate webhook event: {x_github_delivery}")
            return {
                "status": "ignored",
                "reason": "duplicate_delivery",
                "delivery_id": x_github_delivery,
            }
        webhook_deduplicator.record(x_github_delivery)

    # 3. Parse JSON payload
    try:
        payload = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Malformed JSON payload: {exc}",
        )

    event_name = (x_github_event or "").lower()

    # 4. Handle Ping
    if event_name == "ping":
        zen = payload.get("zen", "")
        return {"status": "ok", "event": "ping", "zen": zen, "message": "Pong! Webhook configured successfully."}

    # 5. Handle Pull Request Events
    if event_name == "pull_request":
        action = payload.get("action", "")
        if action in ("opened", "synchronize", "reopened"):
            repo_data = payload.get("repository", {})
            owner = repo_data.get("owner", {}).get("login", "")
            repo = repo_data.get("name", "")
            pr_data = payload.get("pull_request", {})
            pull_number = pr_data.get("number")
            head_sha = pr_data.get("head", {}).get("sha", "")
            base_sha = pr_data.get("base", {}).get("sha", "")

            if not owner or not repo or not pull_number:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Incomplete pull request webhook payload",
                )

            logger.info(f"Processing PR #{pull_number} ({action}) on {owner}/{repo}")

            github_service = GitHubService()
            verifier = PRVerifier()

            try:
                report = await verifier.verify_github_pr(
                    github_service=github_service,
                    owner=owner,
                    repo=repo,
                    pull_number=pull_number,
                    commit_sha=head_sha,
                    base_sha=base_sha,
                    post_comment=True,
                    set_status=True,
                    db_session=db,
                )
                return {
                    "status": "processed",
                    "event": "pull_request",
                    "action": action,
                    "report": report.to_dict(),
                }
            except GitHubRateLimitError as rle:
                logger.error(f"GitHub rate limit reached: {rle}")
                return {"status": "rate_limited", "detail": str(rle)}
            except Exception as exc:
                logger.error(f"Error executing PR verification: {exc}", exc_info=True)
                return {"status": "error", "detail": str(exc)}

        return {"status": "ignored", "event": "pull_request", "action": action}

    # 6. Handle Push Events
    if event_name == "push":
        ref = payload.get("ref", "")
        head_commit = payload.get("head_commit", {})
        sha = head_commit.get("id") or payload.get("after", "")
        logger.info(f"Received push event for {ref} ({sha})")
        return {"status": "processed", "event": "push", "ref": ref, "commit": sha}

    return {"status": "ignored", "event": event_name, "reason": "unhandled_event"}


@router.post("/verify-pr", response_model=VerifyPRResponse, summary="Manually or CI-triggered PR verification")
async def verify_pull_request(
    payload: VerifyPRRequest,
    db: AsyncSession = Depends(get_db),
) -> VerifyPRResponse:
    """
    On-demand verification of a pull request.
    Can be invoked from GitHub Actions, CI pipelines, or admin dashboard.
    """
    github_service = GitHubService()
    verifier = PRVerifier(blocking=payload.blocking)

    try:
        report = await verifier.verify_github_pr(
            github_service=github_service,
            owner=payload.owner,
            repo=payload.repo,
            pull_number=payload.pull_number,
            commit_sha=payload.commit_sha,
            post_comment=payload.post_comment,
            set_status=payload.set_status,
            db_session=db,
            generate_docs=payload.generate_docs,
        )

        return VerifyPRResponse(
            repo_owner=report.repo_owner,
            repo_name=report.repo_name,
            pull_number=report.pull_number,
            commit_sha=report.commit_sha,
            total_files_changed=report.total_files_changed,
            python_files_changed=report.python_files_changed,
            total_functions_analyzed=report.total_functions_analyzed,
            functions=[f.to_dict() for f in report.functions],
            missing_docs_count=report.missing_docs_count,
            stale_docs_count=report.stale_docs_count,
            generated_docs_count=report.generated_docs_count,
            low_confidence_count=report.low_confidence_count,
            unsupported_claims_count=report.unsupported_claims_count,
            overall_confidence=report.overall_confidence,
            is_blocked=report.is_blocked,
            blocking_reasons=report.blocking_reasons,
            commit_status_state=report.commit_status_state,
            commit_status_description=report.commit_status_description,
            markdown_comment=report.markdown_comment,
        )
    except GitHubError as ghe:
        raise HTTPException(
            status_code=ghe.status_code or status.HTTP_502_BAD_GATEWAY,
            detail=f"GitHub API Error: {ghe}",
        )
    except Exception as exc:
        logger.error(f"PR verification failed: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"PR verification failed: {exc}",
        )


@router.get("/status", response_model=GitHubIntegrationStatus, summary="Check GitHub integration configuration status")
async def get_github_status() -> GitHubIntegrationStatus:
    """
    Returns non-sensitive configuration status for the GitHub integration.
    Never leaks secret keys or tokens.
    """
    return GitHubIntegrationStatus(
        github_token_configured=bool(settings.GITHUB_TOKEN),
        webhook_secret_configured=bool(settings.GITHUB_WEBHOOK_SECRET),
        default_blocking=settings.GITHUB_DEFAULT_BLOCKING,
        fail_on_missing=settings.GITHUB_FAIL_ON_MISSING,
        fail_on_stale=settings.GITHUB_FAIL_ON_STALE,
        fail_on_low_confidence=settings.GITHUB_FAIL_ON_LOW_CONFIDENCE,
        fail_on_unsupported_claims=settings.GITHUB_FAIL_ON_UNSUPPORTED_CLAIMS,
        github_api_base_url=settings.GITHUB_API_BASE_URL,
    )
