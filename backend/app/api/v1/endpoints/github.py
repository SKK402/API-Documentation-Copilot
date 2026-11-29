"""
GitHub Integration API Endpoints — Webhook receiver, on-demand PR verification,
and integration status reporting.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy import select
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

        if action in ("opened", "synchronize", "reopened"):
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

        if action == "closed":
            is_merged = pr_data.get("merged", False)
            event_type = "PULL_REQUEST_MERGED" if is_merged else "PULL_REQUEST_CLOSED"
            logger.info(f"PR #{pull_number} on {owner}/{repo} closed (merged={is_merged})")

            try:
                from app.models.orm.repository import Repository
                from app.models.orm.user import User
                from app.services.change_tracker_service import ChangeTrackerService
                import datetime

                stmt = select(Repository).where(Repository.name == repo)
                r_res = await db.execute(stmt)
                db_repo = r_res.scalars().first()

                if not db_repo:
                    u_res = await db.execute(select(User).limit(1))
                    sys_u = u_res.scalars().first()
                    if sys_u:
                        db_repo = Repository(
                            name=repo,
                            git_url=f"https://github.com/{owner}/{repo}.git",
                            owner_id=sys_u.id,
                        )
                        db.add(db_repo)
                        await db.commit()
                        await db.refresh(db_repo)

                if db_repo:
                    tracker = ChangeTrackerService(db)
                    pr_user = pr_data.get("user") or {}
                    merged_at_str = pr_data.get("merged_at")
                    merge_ts = None
                    if merged_at_str:
                        try:
                            merge_ts = datetime.datetime.fromisoformat(merged_at_str.replace("Z", "+00:00"))
                        except Exception:
                            merge_ts = datetime.datetime.utcnow()

                    # Check if there is an existing ChangeEvent for this PR to update
                    stmt_pr = select(ChangeEvent).where(
                        ChangeEvent.repository_id == db_repo.id,
                        ChangeEvent.pull_request_number == pull_number,
                    ).order_by(ChangeEvent.created_at.desc())
                    c_res = await db.execute(stmt_pr)
                    existing_pr_ce = c_res.scalars().first()

                    if existing_pr_ce:
                        existing_pr_ce.event_type = event_type
                        existing_pr_ce.merge_timestamp = merge_ts
                        if is_merged:
                            existing_pr_ce.summary = f"PR #{pull_number} merged: {pr_data.get('title', '')}"
                        await db.commit()
                    else:
                        await tracker.get_or_create_change_event(
                            repository_id=db_repo.id,
                            event_type=event_type,
                            delivery_id=x_github_delivery,
                            repository_name=f"{owner}/{repo}",
                            commit_sha=head_sha,
                            base_sha=base_sha,
                            pull_request_number=pull_number,
                            pull_request_title=pr_data.get("title"),
                            pull_request_description=pr_data.get("body"),
                            github_username=pr_user.get("login"),
                            github_user_id=str(pr_user.get("id")) if pr_user.get("id") else None,
                            developer_name=pr_user.get("name") or pr_user.get("login"),
                            pr_author_username=pr_user.get("login"),
                            github_org=owner,
                            merge_timestamp=merge_ts,
                            summary=f"PR #{pull_number} {'merged' if is_merged else 'closed'}: {pr_data.get('title', '')}",
                        )
            except Exception as cl_err:
                logger.warning(f"Error handling PR closed event: {cl_err}")

            return {"status": "processed", "event": "pull_request", "action": action, "merged": is_merged}

        return {"status": "ignored", "event": "pull_request", "action": action}

    # 6. Handle PR Review Events
    if event_name in ("pull_request_review",):
        action = payload.get("action", "")
        repo_data = payload.get("repository", {})
        owner = repo_data.get("owner", {}).get("login", "")
        repo = repo_data.get("name", "")
        pr_data = payload.get("pull_request", {})
        pull_number = pr_data.get("number")
        review_data = payload.get("review", {})

        logger.info(f"Received PR review ({action}) on {owner}/{repo}#{pull_number}")

        if action == "submitted" and pull_number:
            try:
                from app.models.orm.change_event import ChangeEvent
                from app.services.change_tracker_service import ChangeTrackerService

                # Find change event(s) for this PR
                stmt = (
                    select(ChangeEvent)
                    .where(ChangeEvent.pull_request_number == pull_number)
                )
                res = await db.execute(stmt)
                ces = list(res.scalars().all())
                tracker = ChangeTrackerService(db)
                for ce in ces:
                    await tracker.record_pull_request_reviews(ce.id, [review_data])
            except Exception as rev_err:
                logger.warning(f"Error recording PR review: {rev_err}")

        return {"status": "processed", "event": "pull_request_review", "action": action}

    # 7. Handle Push Events
    if event_name == "push":
        ref = payload.get("ref", "")
        head_commit = payload.get("head_commit") or {}
        sha = head_commit.get("id") or payload.get("after", "")
        before_sha = payload.get("before", "")
        repo_data = payload.get("repository", {})
        owner = repo_data.get("owner", {}).get("login") or repo_data.get("owner", {}).get("name", "")
        repo = repo_data.get("name", "")

        logger.info(f"Received push event for {ref} ({sha}) on {owner}/{repo}")

        try:
            from app.models.orm.repository import Repository
            from app.models.orm.user import User
            from app.services.change_tracker_service import ChangeTrackerService
            from app.services.ast_change_detector import ASTChangeDetector
            import datetime

            # Find repository
            stmt = select(Repository).where(Repository.name == repo)
            r_res = await db.execute(stmt)
            db_repo = r_res.scalars().first()

            if not db_repo:
                u_res = await db.execute(select(User).limit(1))
                sys_u = u_res.scalars().first()
                if sys_u:
                    db_repo = Repository(
                        name=repo,
                        git_url=repo_data.get("clone_url") or f"https://github.com/{owner}/{repo}.git",
                        owner_id=sys_u.id,
                    )
                    db.add(db_repo)
                    await db.commit()
                    await db.refresh(db_repo)

            if db_repo:
                tracker = ChangeTrackerService(db)
                author = head_commit.get("author") or {}
                committer = head_commit.get("committer") or {}
                sender = payload.get("sender") or {}

                change_event = await tracker.get_or_create_change_event(
                    repository_id=db_repo.id,
                    event_type="PUSH",
                    delivery_id=x_github_delivery,
                    commit_sha=sha,
                    base_sha=before_sha,
                    github_username=sender.get("login") or author.get("username"),
                    github_user_id=str(sender.get("id")) if sender.get("id") else None,
                    developer_name=author.get("name") or sender.get("login"),
                    commit_author_name=author.get("name"),
                    commit_author_email=author.get("email"),
                    commit_committer_name=committer.get("name"),
                    commit_committer_email=committer.get("email"),
                    github_org=owner,
                    repository_name=f"{owner}/{repo}",
                    summary=head_commit.get("message", f"Push to {ref}"),
                )

                # Process changed files if available in commit data
                added_files = head_commit.get("added", [])
                modified_files = head_commit.get("modified", [])
                removed_files = head_commit.get("removed", [])

                file_details = []
                github_service = GitHubService()

                for af in added_files:
                    content = await github_service.get_file_content(owner, repo, af, ref=sha)
                    file_details.append(ASTChangeDetector.analyze_file_changes(af, None, content))

                for mf in modified_files:
                    old_c = await github_service.get_file_content(owner, repo, mf, ref=before_sha) if before_sha else None
                    new_c = await github_service.get_file_content(owner, repo, mf, ref=sha)
                    file_details.append(ASTChangeDetector.analyze_file_changes(mf, old_c, new_c))

                for rf in removed_files:
                    old_c = await github_service.get_file_content(owner, repo, rf, ref=before_sha) if before_sha else None
                    file_details.append(ASTChangeDetector.analyze_file_changes(rf, old_c, None))

                if file_details:
                    await tracker.record_file_and_function_changes(change_event, file_details)
        except Exception as push_err:
            logger.warning(f"Error processing push event change tracking: {push_err}", exc_info=True)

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
