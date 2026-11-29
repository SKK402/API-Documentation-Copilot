"""
Export API Endpoints — Endpoints for downloading Markdown documentation,
OpenAPI 3.0 specifications, and PDF verification reports with workspace access validation.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_active_user
from app.db.repositories.repository_repo import RepositoryRepository
from app.db.session import get_db
from app.models.orm.critic_finding import CriticFinding
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import GeneratedDoc
from app.models.orm.repository import Repository
from app.models.orm.staleness_flag import StalenessFlag
from app.models.orm.user import User, UserRole
from app.schemas.export import ExportMarkdownRequest
from app.services.export_service import ExportService

logger = logging.getLogger(__name__)

router = APIRouter()


def check_repo_ownership(repository: Repository, current_user: User) -> None:
    """Enforces workspace-level isolation at database query boundary."""
    if current_user.role == UserRole.ADMIN:
        return
    if str(repository.owner_id) != str(current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You do not have permission to access this repository.",
        )


async def _get_repo_with_access(
    repo_id_str: str,
    current_user: User,
    db: AsyncSession,
) -> Repository:
    """Helper to fetch repository by ID and validate user access permissions."""
    try:
        repo_uuid = uuid.UUID(repo_id_str)
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")

    res = await db.execute(select(Repository).where(Repository.id == repo_uuid))
    repo = res.scalars().first()
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")

    check_repo_ownership(repo, current_user)
    return repo


async def _fetch_repo_export_data(
    repository: Repository,
    db: AsyncSession,
    function_ids: Optional[List[str]] = None,
    include_stale: bool = True,
) -> Tuple[List[Function], Dict[str, GeneratedDoc], Dict[str, CriticFinding], int]:
    """Helper to retrieve functions, generated docs, critic findings, and staleness count."""
    fn_query = select(Function).where(Function.repository_id == repository.id)
    if function_ids:
        parsed_ids = [uuid.UUID(fid) for fid in function_ids if fid]
        fn_query = fn_query.where(Function.id.in_(parsed_ids))
    if not include_stale:
        fn_query = fn_query.where(Function.status != FunctionStatus.STALE)

    fn_res = await db.execute(fn_query)
    functions = list(fn_res.scalars().all())

    if not functions:
        return [], {}, {}, 0

    fn_uuids = [f.id for f in functions]

    # Fetch generated docs
    doc_res = await db.execute(
        select(GeneratedDoc).where(GeneratedDoc.function_id.in_(fn_uuids))
    )
    docs = list(doc_res.scalars().all())
    docs_map: Dict[str, GeneratedDoc] = {str(d.function_id): d for d in docs}

    # Fetch critic findings
    critic_map: Dict[str, CriticFinding] = {}
    if docs:
        doc_uuids = [d.id for d in docs]
        critic_res = await db.execute(
            select(CriticFinding).where(CriticFinding.generated_doc_id.in_(doc_uuids))
        )
        for c in critic_res.scalars().all():
            critic_map[str(c.generated_doc_id)] = c

    # Count active unresolved staleness flags
    stale_count_res = await db.execute(
        select(func.count(StalenessFlag.id))
        .join(Function, StalenessFlag.function_id == Function.id)
        .where(
            Function.repository_id == repository.id,
            StalenessFlag.is_resolved == False,
        )
    )
    stale_count = stale_count_res.scalar() or 0

    return functions, docs_map, critic_map, stale_count


# ---------------------------------------------------------------------------
# 1. Individual Function Markdown Export
# ---------------------------------------------------------------------------

@router.get("/functions/{function_id}/markdown", summary="Export individual function documentation as Markdown")
async def export_function_markdown(
    function_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Exports Markdown documentation for an individual function.
    Validates user has access to the parent repository.
    """
    try:
        fn_uuid = uuid.UUID(function_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")

    res = await db.execute(select(Function).where(Function.id == fn_uuid))
    fn = res.scalars().first()
    if not fn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")

    # Check access to function's repository
    repo_res = await db.execute(select(Repository).where(Repository.id == fn.repository_id))
    repo = repo_res.scalars().first()
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    check_repo_ownership(repo, current_user)

    # Fetch latest generated doc and critic findings
    doc_res = await db.execute(
        select(GeneratedDoc)
        .where(GeneratedDoc.function_id == fn.id)
        .order_by(GeneratedDoc.created_at.desc())
    )
    doc = doc_res.scalars().first()

    critic = None
    if doc:
        c_res = await db.execute(select(CriticFinding).where(CriticFinding.generated_doc_id == doc.id))
        critic = c_res.scalars().first()

    md_content = ExportService.export_function_markdown(fn, doc, critic)
    safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", fn.name)

    return Response(
        content=md_content,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}.md"',
        },
    )


# ---------------------------------------------------------------------------
# 2. Repository Markdown Export (GET & POST)
# ---------------------------------------------------------------------------

@router.get("/repositories/{repository_id}/markdown", summary="Export entire repository documentation as Markdown")
@router.get("/markdown/{repository_id}", include_in_schema=False)
async def export_repository_markdown_get(
    repository_id: str,
    include_stale: bool = True,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Exports full repository documentation as a downloadable Markdown document."""
    repo = await _get_repo_with_access(repository_id, current_user, db)
    functions, docs_map, critic_map, _ = await _fetch_repo_export_data(
        repo, db, include_stale=include_stale
    )

    md_content = ExportService.export_repository_markdown(repo, functions, docs_map, critic_map)
    safe_repo_name = re.sub(r"[^a-zA-Z0-9_-]", "_", repo.name)

    return Response(
        content=md_content,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_repo_name}-docs.md"',
        },
    )


@router.post("/markdown", summary="Export selective or full repository documentation as Markdown")
async def export_repository_markdown_post(
    payload: ExportMarkdownRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Exports selected functions or full repository as a downloadable Markdown document."""
    repo = await _get_repo_with_access(payload.repository_id, current_user, db)
    functions, docs_map, critic_map, _ = await _fetch_repo_export_data(
        repo,
        db,
        function_ids=payload.function_ids,
        include_stale=payload.include_stale,
    )

    md_content = ExportService.export_repository_markdown(repo, functions, docs_map, critic_map)
    safe_repo_name = re.sub(r"[^a-zA-Z0-9_-]", "_", repo.name)

    return Response(
        content=md_content,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_repo_name}-docs.md"',
        },
    )


# ---------------------------------------------------------------------------
# 3. OpenAPI 3.0 Specification Export
# ---------------------------------------------------------------------------

@router.get("/repositories/{repository_id}/openapi.json", summary="Export grounded OpenAPI 3.0 JSON specification")
@router.get("/openapi/{repository_id}", include_in_schema=False)
async def export_repository_openapi(
    repository_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Exports OpenAPI 3.0 specification generated from grounded source code route evidence.
    Does NOT invent HTTP methods, routes, or schemas without decorator evidence.
    """
    repo = await _get_repo_with_access(repository_id, current_user, db)
    functions, docs_map, _, _ = await _fetch_repo_export_data(repo, db)

    spec = ExportService.export_repository_openapi(repo, functions, docs_map)
    safe_repo_name = re.sub(r"[^a-zA-Z0-9_-]", "_", repo.name)

    json_str = json.dumps(spec, indent=2)
    return Response(
        content=json_str,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_repo_name}-openapi.json"',
        },
    )


# ---------------------------------------------------------------------------
# 4. PDF Verification & Quality Report Export
# ---------------------------------------------------------------------------

@router.get("/repositories/{repository_id}/report.pdf", summary="Export professional PDF documentation verification report")
@router.get("/pdf/{repository_id}", include_in_schema=False)
async def export_repository_pdf_report(
    repository_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Generates and downloads a publication-grade PDF documentation quality audit report.
    Includes verification statistics, confidence breakdown, unsupported claims, and inventory.
    """
    repo = await _get_repo_with_access(repository_id, current_user, db)
    functions, docs_map, critic_map, stale_count = await _fetch_repo_export_data(repo, db)

    pdf_bytes = ExportService.generate_pdf_verification_report(
        repository=repo,
        functions=functions,
        docs_map=docs_map,
        critic_map=critic_map,
        stale_count=stale_count,
    )

    safe_repo_name = re.sub(r"[^a-zA-Z0-9_-]", "_", repo.name)

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_repo_name}-verification-report.pdf"',
        },
    )
