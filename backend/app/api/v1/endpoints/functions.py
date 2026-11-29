"""
Functions API Endpoints — Global search across all repositories, workspace isolation,
advanced filtering, sorting, and pagination.
"""
from __future__ import annotations

import math
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status as http_status
from sqlalchemy import select, func, or_, and_, cast, Text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import get_current_active_user
from app.db.session import get_db
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import GeneratedDoc
from app.models.orm.critic_finding import CriticFinding
from app.models.orm.repository import Repository
from app.models.orm.user import User, UserRole
from app.schemas.function import FunctionSearchResponse, FunctionSearchResult
from app.services.prompt_builder import build_signature_string

router = APIRouter()


@router.get("/search", response_model=FunctionSearchResponse, summary="Global function search across repositories")
async def search_functions(
    q: Optional[str] = Query(None, description="Search keyword matching function name, signature, parameters, file, or repo"),
    repository_id: Optional[str] = Query(None, description="Optional repository UUID filter"),
    status: Optional[str] = Query(None, description="Optional status filter: APPROVED, READY, REVIEW, PENDING, STALE, FLAGGED, MISSING"),
    confidence: Optional[str] = Query(None, description="Optional critic confidence filter: HIGH, MEDIUM, LOW"),
    function_type: Optional[str] = Query(None, description="Optional function type: function, method, async function"),
    page: int = Query(1, ge=1, description="Page number (1-based)"),
    page_size: int = Query(10, ge=1, le=100, description="Page size (10, 25, 50, max 100)"),
    sort_by: Optional[str] = Query("name", description="Sort field: name, repository_name, updated_at, status"),
    sort_order: Optional[str] = Query("asc", description="Sort direction: asc, desc"),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> FunctionSearchResponse:
    """
    Searches functions globally across all repositories accessible to the current user.
    Enforces tenant/workspace-level isolation: Engineers can only see functions in their own repositories.
    Supports case-insensitive search across name, signature, parameter name, class name, repo, and file path.
    """
    # 1. Enforce repository authorization if repository_id filter is passed
    if repository_id:
        try:
            repo_uuid = uuid.UUID(repository_id)
        except ValueError:
            raise HTTPException(status_code=http_status.HTTP_400_BAD_REQUEST, detail="Invalid repository_id format")

        repo_res = await db.execute(select(Repository).where(Repository.id == repo_uuid))
        target_repo = repo_res.scalar_one_or_none()
        if not target_repo:
            raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Repository not found")

        if current_user.role != UserRole.ADMIN and str(target_repo.owner_id) != str(current_user.id):
            raise HTTPException(
                status_code=http_status.HTTP_403_FORBIDDEN,
                detail="Forbidden: You do not have permission to access this repository.",
            )

    # 2. Build base query with workspace isolation
    stmt = (
        select(Function)
        .join(Repository, Function.repository_id == Repository.id)
        .options(
            selectinload(Function.repository),
            selectinload(Function.generated_docs).selectinload(GeneratedDoc.critic_findings),
        )
    )

    count_stmt = select(func.count(Function.id)).join(Repository, Function.repository_id == Repository.id)

    filters = []

    # Workspace isolation: Non-admin users only access their own repositories
    if current_user.role != UserRole.ADMIN:
        filters.append(Repository.owner_id == current_user.id)

    # Repository filter
    if repository_id:
        filters.append(Function.repository_id == uuid.UUID(repository_id))

    # Status filter
    if status:
        st_upper = status.strip().upper()
        if st_upper in ("READY", "APPROVED"):
            filters.append(Function.status == FunctionStatus.APPROVED)
        elif st_upper in ("MISSING", "PENDING"):
            filters.append(Function.status == FunctionStatus.PENDING)
        else:
            try:
                fn_status = FunctionStatus(st_upper)
                filters.append(Function.status == fn_status)
            except ValueError:
                pass

    # Function type filter
    if function_type:
        ft_clean = function_type.strip().lower()
        if "async" in ft_clean:
            filters.append(Function.is_async == True)
        elif "method" in ft_clean:
            filters.append(and_(Function.is_method == True, Function.is_async == False))
        elif "function" in ft_clean:
            filters.append(and_(Function.is_method == False, Function.is_async == False))

    # Search keyword query across name, class_name, file_path, repository name, parameters
    # NOTE: source_snippet intentionally excluded — matching on function body causes false positives
    # (e.g. searching "get_or_create_task" would return any function whose body calls that function)
    if q and q.strip():
        search_pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                Function.name.ilike(search_pattern),
                Function.class_name.ilike(search_pattern),
                Function.file_path.ilike(search_pattern),
                Repository.name.ilike(search_pattern),
                cast(Function.parameters, Text).ilike(search_pattern),
            )
        )

    if filters:
        stmt = stmt.where(and_(*filters))
        count_stmt = count_stmt.where(and_(*filters))

    # Total matching count before pagination
    total_res = await db.execute(count_stmt)
    total = total_res.scalar() or 0

    # Sorting
    sort_by_clean = (sort_by or "name").strip().lower()
    is_desc = (sort_order or "asc").strip().lower() == "desc"

    if sort_by_clean == "repository_name":
        order_col = Repository.name
    elif sort_by_clean in ("updated_at", "last_updated"):
        order_col = Function.updated_at
    elif sort_by_clean == "status":
        order_col = Function.status
    else:
        order_col = Function.name

    if is_desc:
        stmt = stmt.order_by(order_col.desc())
    else:
        stmt = stmt.order_by(order_col.asc())

    # Pagination LIMIT / OFFSET
    offset = (page - 1) * page_size
    stmt = stmt.offset(offset).limit(page_size)

    res = await db.execute(stmt)
    functions = list(res.scalars().all())

    # Format search results
    items: List[FunctionSearchResult] = []
    for fn in functions:
        # Determine function type
        if fn.is_async:
            fn_type = "async function"
        elif fn.is_method:
            fn_type = "method"
        else:
            fn_type = "function"

        # Construct authoritative signature
        fact_dict = {
            "name": fn.name,
            "parameters": fn.parameters or [],
            "return_type": fn.return_type,
            "is_async": fn.is_async,
        }
        sig_str = build_signature_string(fact_dict)

        # Extract latest doc description and confidence if available
        doc_desc: Optional[str] = None
        finding_confidence: Optional[str] = None

        if fn.generated_docs:
            # Sort docs by created_at descending
            sorted_docs = sorted(
                fn.generated_docs,
                key=lambda d: d.created_at if d.created_at else d.updated_at,
                reverse=True,
            )
            latest_doc = sorted_docs[0]
            if latest_doc.raw_json and isinstance(latest_doc.raw_json, dict):
                doc_desc = latest_doc.raw_json.get("overview") or latest_doc.raw_json.get("description")
            elif latest_doc.content_markdown:
                lines = [l.strip() for l in latest_doc.content_markdown.splitlines() if l.strip() and not l.startswith("#")]
                if lines:
                    doc_desc = lines[0]

            if latest_doc.critic_findings:
                latest_finding = latest_doc.critic_findings[-1]
                conf_val = getattr(latest_finding.confidence, "value", str(latest_finding.confidence))
                finding_confidence = conf_val

        # Fallback to existing docstring
        if not doc_desc and fn.existing_docstring:
            doc_desc = fn.existing_docstring.strip()

        # Check confidence filter if requested
        if confidence:
            conf_filter = confidence.strip().upper()
            if finding_confidence != conf_filter:
                continue

        # Status presentation
        status_display = fn.status.value
        if fn.status == FunctionStatus.APPROVED:
            status_display = "READY"
        elif fn.status == FunctionStatus.PENDING:
            status_display = "MISSING"

        repo_name = fn.repository.name if fn.repository else "Unknown"
        repo_full = fn.repository.git_url if fn.repository else repo_name

        items.append(
            FunctionSearchResult(
                id=fn.id,
                name=fn.name,
                class_name=fn.class_name,
                signature=sig_str,
                repository_id=fn.repository_id,
                repository_name=repo_name,
                repository_full_name=repo_full,
                file_path=fn.file_path,
                line_start=fn.line_start,
                line_end=fn.line_end,
                function_type=fn_type,
                status=status_display,
                confidence=finding_confidence,
                last_updated=fn.updated_at or fn.created_at,
                description=doc_desc,
            )
        )

    total_pages = math.ceil(total / page_size) if total > 0 else 0
    has_next = page < total_pages
    has_previous = page > 1 and total > 0

    return FunctionSearchResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        has_next=has_next,
        has_previous=has_previous,
    )
