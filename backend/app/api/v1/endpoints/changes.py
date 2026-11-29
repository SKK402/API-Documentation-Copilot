"""
Changes API Endpoints — Code change history, detailed diffs, function impact,
team attribution overrides, and audit trails.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import get_current_active_user
from app.db.session import get_db
from app.models.orm.user import User, UserRole
from app.models.orm.change_event import (
    ChangeEvent,
    ChangedFile,
    FunctionChangeRecord,
    ChangeAttribution,
    PullRequestReview,
    TeamAttributionAudit,
)
from app.models.orm.team import Team
from app.schemas.change import (
    ChangeEventResponse,
    ChangeEventDetailResponse,
    ChangedFileResponse,
    FunctionChangeResponse,
    ChangeAttributionResponse,
    PullRequestReviewResponse,
    TeamAttributionOverrideRequest,
    TeamAttributionAuditResponse,
)
from app.services.team_service import TeamService

router = APIRouter()


import math
from sqlalchemy import select, and_, func, distinct
from app.schemas.pagination import build_pagination_metadata

@router.get("", summary="List code change events")
async def list_changes(
    team_name: Optional[str] = Query(None, description="Filter by responsible team name"),
    developer: Optional[str] = Query(None, description="Filter by developer username or name"),
    repository: Optional[str] = Query(None, description="Filter by repository name or substring"),
    file_path: Optional[str] = Query(None, description="Filter by affected file path"),
    change_type: Optional[str] = Query(None, description="Filter by change type (e.g. ADDED, MODIFIED)"),
    pull_request: Optional[int] = Query(None, description="Filter by PR number"),
    date_from: Optional[datetime] = Query(None, description="Filter changes after this date"),
    date_to: Optional[datetime] = Query(None, description="Filter changes before this date"),
    sort_by: Optional[str] = Query("created_at", description="Sort by field: created_at, repository_name, developer"),
    sort_order: Optional[str] = Query("desc", description="Sort order: asc, desc"),
    page: Optional[int] = Query(None, ge=1, description="Page number (1-based)"),
    page_size: Optional[int] = Query(None, ge=1, le=100, description="Page size (10, 25, 50, max 100)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Retrieves list of change events matching optional filters with optional server-side pagination."""
    is_paginated = (page is not None or page_size is not None)
    effective_page = page or 1
    effective_page_size = page_size or 10

    stmt = select(ChangeEvent).options(
        selectinload(ChangeEvent.changed_files).selectinload(ChangedFile.function_changes),
        selectinload(ChangeEvent.attributions),
    )

    filters = []
    if repository:
        filters.append(ChangeEvent.repository_name.ilike(f"%{repository}%"))
    if pull_request is not None:
        filters.append(ChangeEvent.pull_request_number == pull_request)
    if developer:
        filters.append(
            (ChangeEvent.github_username.ilike(f"%{developer}%"))
            | (ChangeEvent.developer_name.ilike(f"%{developer}%"))
            | (ChangeEvent.commit_author_name.ilike(f"%{developer}%"))
        )
    if date_from:
        filters.append(ChangeEvent.created_at >= date_from)
    if date_to:
        filters.append(ChangeEvent.created_at <= date_to)

    if filters:
        stmt = stmt.where(and_(*filters))

    # Total count query
    count_stmt = select(func.count(distinct(ChangeEvent.id)))
    if filters:
        count_stmt = count_stmt.where(and_(*filters))
    total_res = await db.execute(count_stmt)
    total = total_res.scalar() or 0

    # Sorting
    sort_col = ChangeEvent.created_at
    if sort_by == "repository_name":
        sort_col = ChangeEvent.repository_name
    elif sort_by == "developer":
        sort_col = ChangeEvent.developer_name

    if (sort_order or "desc").lower() == "asc":
        stmt = stmt.order_by(sort_col.asc())
    else:
        stmt = stmt.order_by(sort_col.desc())

    if is_paginated:
        offset = (effective_page - 1) * effective_page_size
        stmt = stmt.offset(offset).limit(effective_page_size)
    else:
        stmt = stmt.limit(50)

    res = await db.execute(stmt)
    events = list(res.scalars().all())

    results: List[ChangeEventResponse] = []
    for ev in events:
        p_team = "Team not identified"
        for attr in ev.attributions:
            if attr.team_name:
                p_team = attr.team_name
                break

        if team_name and team_name.lower() not in p_team.lower():
            matching_attr = any(team_name.lower() in (a.team_name or "").lower() for a in ev.attributions)
            if not matching_attr:
                continue

        func_count = sum(len(cf.function_changes) for cf in ev.changed_files)

        results.append(
            ChangeEventResponse(
                id=ev.id,
                repository_id=ev.repository_id,
                event_type=ev.event_type,
                delivery_id=ev.delivery_id,
                commit_sha=ev.commit_sha,
                base_sha=ev.base_sha,
                pull_request_number=ev.pull_request_number,
                pull_request_title=ev.pull_request_title,
                pull_request_description=ev.pull_request_description,
                github_username=ev.github_username,
                github_user_id=ev.github_user_id,
                developer_name=ev.developer_name,
                commit_author_name=ev.commit_author_name,
                commit_author_email=ev.commit_author_email,
                commit_committer_name=ev.commit_committer_name,
                pr_author_username=ev.pr_author_username,
                pr_assignees=ev.pr_assignees or [],
                pr_reviewers=ev.pr_reviewers or [],
                github_org=ev.github_org,
                repository_name=ev.repository_name,
                commit_timestamp=ev.commit_timestamp,
                merge_timestamp=ev.merge_timestamp,
                summary=ev.summary,
                created_at=ev.created_at,
                primary_team_name=p_team,
                changed_files_count=len(ev.changed_files),
                functions_affected_count=func_count,
            )
        )

    if is_paginated:
        total_pages = math.ceil(total / effective_page_size) if total > 0 else 0
        has_next = effective_page < total_pages
        has_previous = effective_page > 1 and total > 0
        return {
            "items": results,
            "total": total,
            "page": effective_page,
            "page_size": effective_page_size,
            "total_pages": total_pages,
            "has_next": has_next,
            "has_previous": has_previous,
        }

    return results


@router.get("/{change_id}", response_model=ChangeEventDetailResponse, summary="Get detailed change history")
async def get_change_detail(
    change_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> ChangeEventDetailResponse:
    """Retrieves full details of a change event including files, functions, AST diffs, and doc impacts."""
    stmt = (
        select(ChangeEvent)
        .where(ChangeEvent.id == change_id)
        .options(
            selectinload(ChangeEvent.changed_files)
            .selectinload(ChangedFile.function_changes)
            .selectinload(FunctionChangeRecord.attributions),
            selectinload(ChangeEvent.changed_files).selectinload(ChangedFile.attributions),
            selectinload(ChangeEvent.attributions),
            selectinload(ChangeEvent.reviews),
        )
    )
    res = await db.execute(stmt)
    ev = res.scalar_one_or_none()
    if not ev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Change event not found")

    p_team = "Team not identified"
    for attr in ev.attributions:
        if attr.team_name:
            p_team = attr.team_name
            break

    func_count = sum(len(cf.function_changes) for cf in ev.changed_files)

    changed_files_resp = []
    for cf in ev.changed_files:
        fn_changes_resp = []
        for fn in cf.function_changes:
            fn_attrs = [ChangeAttributionResponse.model_validate(a) for a in fn.attributions]
            fn_changes_resp.append(
                FunctionChangeResponse(
                    id=fn.id,
                    changed_file_id=fn.changed_file_id,
                    function_id=fn.function_id,
                    function_name=fn.function_name,
                    file_path=fn.file_path,
                    change_type=fn.change_type,
                    previous_signature=fn.previous_signature,
                    new_signature=fn.new_signature,
                    previous_line_start=fn.previous_line_start,
                    previous_line_end=fn.previous_line_end,
                    new_line_start=fn.new_line_start,
                    new_line_end=fn.new_line_end,
                    changed_parameters=fn.changed_parameters or [],
                    is_formatting_only=fn.is_formatting_only or False,
                    diff_snippet=fn.diff_snippet,
                    change_summary=fn.change_summary,
                    commit_sha=fn.commit_sha,
                    pull_request_number=fn.pull_request_number,
                    documentation_became_stale=fn.documentation_became_stale or False,
                    documentation_regenerated=fn.documentation_regenerated or False,
                    previous_doc_id=fn.previous_doc_id,
                    new_doc_id=fn.new_doc_id,
                    previous_confidence=fn.previous_confidence,
                    new_confidence=fn.new_confidence,
                    critic_result=fn.critic_result,
                    approval_status=fn.approval_status,
                    attributions=fn_attrs,
                )
            )

        cf_attrs = [ChangeAttributionResponse.model_validate(a) for a in cf.attributions]
        changed_files_resp.append(
            ChangedFileResponse(
                id=cf.id,
                change_event_id=cf.change_event_id,
                file_path=cf.file_path,
                previous_file_path=cf.previous_file_path,
                change_type=cf.change_type,
                is_formatting_only=cf.is_formatting_only or False,
                diff_content=cf.diff_content,
                lines_added=cf.lines_added or 0,
                lines_deleted=cf.lines_deleted or 0,
                function_changes=fn_changes_resp,
                attributions=cf_attrs,
            )
        )

    reviews_resp = [PullRequestReviewResponse.model_validate(r) for r in ev.reviews]
    attrs_resp = [ChangeAttributionResponse.model_validate(a) for a in ev.attributions]

    return ChangeEventDetailResponse(
        id=ev.id,
        repository_id=ev.repository_id,
        event_type=ev.event_type,
        delivery_id=ev.delivery_id,
        commit_sha=ev.commit_sha,
        base_sha=ev.base_sha,
        pull_request_number=ev.pull_request_number,
        pull_request_title=ev.pull_request_title,
        pull_request_description=ev.pull_request_description,
        github_username=ev.github_username,
        github_user_id=ev.github_user_id,
        developer_name=ev.developer_name,
        commit_author_name=ev.commit_author_name,
        commit_author_email=ev.commit_author_email,
        commit_committer_name=ev.commit_committer_name,
        pr_author_username=ev.pr_author_username,
        pr_assignees=ev.pr_assignees or [],
        pr_reviewers=ev.pr_reviewers or [],
        github_org=ev.github_org,
        repository_name=ev.repository_name,
        commit_timestamp=ev.commit_timestamp,
        merge_timestamp=ev.merge_timestamp,
        summary=ev.summary,
        created_at=ev.created_at,
        primary_team_name=p_team,
        changed_files_count=len(ev.changed_files),
        functions_affected_count=func_count,
        changed_files=changed_files_resp,
        attributions=attrs_resp,
        reviews=reviews_resp,
    )


@router.post("/override-attribution", response_model=ChangeAttributionResponse, summary="Override team attribution with audit trail")
async def override_attribution(
    payload: TeamAttributionOverrideRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> ChangeAttributionResponse:
    """Overrides team attribution for a change with an immutable audit record."""
    if current_user.role not in (UserRole.ADMIN, UserRole.TECH_LEAD):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators or tech leads can override team attribution",
        )

    service = TeamService(db)
    try:
        updated = await service.override_attribution(
            attribution_id=payload.attribution_id,
            new_team_id=payload.new_team_id,
            new_team_name=payload.new_team_name,
            changed_by_user_id=current_user.id,
            reason=payload.reason,
        )
        return ChangeAttributionResponse.model_validate(updated)
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(ve))


@router.get("/attribution/{attribution_id}/audit-trail", response_model=List[TeamAttributionAuditResponse], summary="View attribution audit trail")
async def get_attribution_audit_trail(
    attribution_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> List[TeamAttributionAuditResponse]:
    """Retrieves full audit log of all manual overrides performed on an attribution."""
    service = TeamService(db)
    logs = await service.get_attribution_audit_trail(attribution_id)
    return [
        TeamAttributionAuditResponse(
            id=log.id,
            attribution_id=log.attribution_id,
            previous_team_id=log.previous_team_id,
            previous_team_name=log.previous_team_name,
            new_team_id=log.new_team_id,
            new_team_name=log.new_team_name,
            changed_by_user_id=log.changed_by_user_id,
            changed_by_email=log.changed_by.email if log.changed_by else None,
            reason=log.reason,
            timestamp=log.timestamp,
        )
        for log in logs
    ]
