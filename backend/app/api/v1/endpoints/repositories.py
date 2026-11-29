import uuid
from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.db.repositories.repository_repo import RepositoryRepository
from app.db.repositories.function_repo import FunctionRepository
from app.schemas.repository import RepositoryCreate, RepositoryOut, ScanJobOut
from app.schemas.change import ChangeEventResponse
from app.schemas.function import FunctionOut, FunctionListResponse
from app.schemas.doc import DocOut, CriticFindingOut
from app.schemas.qa import IndexStatusOut, IndexResponseOut
from app.models.orm.repository import RepositoryStatus, Repository
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.user import User, UserRole
from app.core.security import get_current_active_user, get_current_user_optional, require_role
from app.services.ingestion_service import validate_git_url, execute_scan_task
from app.services.job_manager import job_manager
from app.db.repositories.doc_repo import DocRepository
from app.services.chroma_service import FunctionChunk, index_function_chunks, get_indexing_status
import logging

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


import math
from app.schemas.pagination import build_pagination_metadata

@router.get("", summary="List all repositories")
async def list_repositories(
    page: Optional[int] = Query(None, ge=1, description="Page number (1-based)"),
    page_size: Optional[int] = Query(None, ge=1, le=100, description="Page size (10, 25, 50, max 100)"),
    sort_by: Optional[str] = Query("name", description="Field to sort by (name, created_at, updated_at, status)"),
    sort_order: Optional[str] = Query("asc", description="Sort direction (asc, desc)"),
    skip: Optional[int] = Query(None, ge=0),
    limit: Optional[int] = Query(None, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns repositories accessible to the current user.
    Enforces tenant/workspace-level isolation: Engineers see only their own repositories.
    Supports standard pagination when page or page_size query parameters are provided.
    """
    repo = RepositoryRepository(db)

    # 1. Check if server-side pagination requested
    if page is not None or page_size is not None:
        p = page or 1
        ps = page_size or 10
        offset = (p - 1) * ps

        if current_user.role == UserRole.ADMIN:
            items = await repo.list_all(skip=offset, limit=ps, sort_by=sort_by, sort_order=sort_order)
            total = await repo.count_all()
        else:
            items = await repo.list_by_owner(owner_id=str(current_user.id), skip=offset, limit=ps, sort_by=sort_by, sort_order=sort_order)
            total = await repo.count_by_owner(owner_id=str(current_user.id))

        return build_pagination_metadata(items, total, p, ps)

    # 2. Legacy / unpaginated mode for backward compatibility
    effective_skip = skip or 0
    effective_limit = limit or 50
    if current_user.role == UserRole.ADMIN:
        items = await repo.list_all(skip=effective_skip, limit=effective_limit)
    else:
        items = await repo.list_by_owner(owner_id=str(current_user.id), skip=effective_skip, limit=effective_limit)
    return items


@router.post("", response_model=RepositoryOut, status_code=status.HTTP_201_CREATED, summary="Register a repository")
async def create_repository(
    payload: RepositoryCreate,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Registers a new GitHub or Git repository for AST documentation generation.
    Binds repository ownership to the authenticated user.
    """
    # 1. Validate Git URL format and safety
    if not validate_git_url(payload.git_url):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Git URL. Must be a valid HTTPS Git repository URL (e.g. https://github.com/owner/repo.git).",
        )

    # 2. Check duplicate registration
    repo_repo = RepositoryRepository(db)
    existing = await repo_repo.get_by_git_url(payload.git_url.strip())
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Repository with this Git URL is already registered.",
        )

    # 3. Create repository record bound to current_user
    new_repo = await repo_repo.create(
        name=payload.name.strip(),
        git_url=payload.git_url.strip(),
        description=payload.description.strip() if payload.description else None,
        default_branch=payload.default_branch.strip() or "main",
        owner_id=str(current_user.id),
    )
    return new_repo


@router.get("/{repository_id}", response_model=RepositoryOut, summary="Get repository by ID")
async def get_repository(
    repository_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieves a single repository by UUID with access validation."""
    repo = RepositoryRepository(db)
    item = await repo.get_by_id(repository_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    check_repo_ownership(item, current_user)
    return item


@router.post("/{repository_id}/scan", response_model=ScanJobOut, summary="Trigger repository AST scan")
async def trigger_scan(
    repository_id: str,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Triggers an asynchronous scan of the repository.
    Enforces ownership validation before queueing scan.
    """
    repo_repo = RepositoryRepository(db)
    repository = await repo_repo.get_by_id(repository_id)
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")

    check_repo_ownership(repository, current_user)

    # Create job in JobManager
    job = job_manager.create_job(repository_id=str(repository.id))
    job_manager.update_job(job.job_id, status="IN_PROGRESS", progress="Scan job queued for processing...")

    # Update repo status in DB
    repository.status = RepositoryStatus.CLONING
    await repo_repo.update(repository)

    # Queue background ingestion task
    background_tasks.add_task(execute_scan_task, job.job_id, str(repository.id))

    return job_manager.get_job(job.job_id) or job


# ---------------------------------------------------------------------------
# Nested function endpoints
# ---------------------------------------------------------------------------

@router.get("/{repository_id}/functions", response_model=FunctionListResponse, summary="List functions in repository")
async def list_repo_functions(
    repository_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    sort_by: Optional[str] = Query("name", description="Sort by field: name, file_path, line_start, status, created_at"),
    sort_order: Optional[str] = Query("asc", description="Sort order: asc, desc"),
    search: Optional[str] = Query(None),
    status: Optional[FunctionStatus] = Query(None),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Lists extracted functions for a given repository with search, status filtering, sorting and server-side pagination."""
    repo_repo = RepositoryRepository(db)
    repo = await repo_repo.get_by_id(repository_id)
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    check_repo_ownership(repo, current_user)

    fn_repo = FunctionRepository(db)
    skip = (page - 1) * page_size
    items = await fn_repo.list_by_repo(
        repository_id=repository_id,
        skip=skip,
        limit=page_size,
        status=status,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    total = await fn_repo.count_by_repo(
        repository_id=repository_id,
        status=status,
        search=search,
    )
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    has_next = page < total_pages
    has_previous = page > 1 and total > 0

    return FunctionListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        has_next=has_next,
        has_previous=has_previous,
    )


async def _enrich_function_out(fn: Function, db: AsyncSession) -> FunctionOut:
    """Enriches FunctionOut with staleness flags, latest doc markdown, and critic confidence."""
    out = FunctionOut.model_validate(fn)
    out.is_stale = (fn.status == FunctionStatus.STALE)

    from app.db.repositories.staleness_repo import StalenessRepository
    staleness_repo = StalenessRepository(db)
    active_flag = await staleness_repo.get_active_by_function(str(fn.id))
    if active_flag:
        out.is_stale = True
        out.old_signature = active_flag.old_signature
        out.new_signature = active_flag.new_signature
        out.change_description = active_flag.change_description
        out.active_flag = {
            "id": str(active_flag.id),
            "old_signature_hash": active_flag.old_signature_hash,
            "new_signature_hash": active_flag.new_signature_hash,
            "old_signature": active_flag.old_signature,
            "new_signature": active_flag.new_signature,
            "change_description": active_flag.change_description,
            "detected_at": active_flag.detected_at.isoformat() if active_flag.detected_at else None,
            "is_resolved": active_flag.is_resolved,
        }

    doc_repo = DocRepository(db)
    doc = await doc_repo.get_latest_by_function(str(fn.id))
    if doc:
        out.latest_doc_markdown = doc.content_markdown
        finding = await doc_repo.get_latest_critic_finding(str(doc.id))
        if finding:
            out.confidence = finding.confidence.value if hasattr(finding.confidence, "value") else str(finding.confidence)
            out.unsupported_claims = finding.unsupported_claims
    return out


@router.get("/{repository_id}/functions/{function_id}", response_model=FunctionOut, summary="Get function details")
async def get_repo_function(
    repository_id: str,
    function_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieves detailed AST facts for a single extracted function."""
    repo_repo = RepositoryRepository(db)
    repo = await repo_repo.get_by_id(repository_id)
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    check_repo_ownership(repo, current_user)

    fn_repo = FunctionRepository(db)
    fn = await fn_repo.get_by_id(function_id)
    if not fn or str(fn.repository_id) != str(repository_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")

    return await _enrich_function_out(fn, db)


@router.post("/{repository_id}/functions/{function_id}/approve", response_model=FunctionOut, summary="Approve function docs")
async def approve_function_doc(
    repository_id: str,
    function_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Approves verified documentation for a function.
    Role allowed: ENGINEER, TECH_LEAD, ADMIN. Records approved_by.
    """
    repo_repo = RepositoryRepository(db)
    repo = await repo_repo.get_by_id(repository_id)
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    check_repo_ownership(repo, current_user)

    fn_repo = FunctionRepository(db)
    fn = await fn_repo.get_by_id(function_id)
    if not fn or str(fn.repository_id) != str(repository_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")

    if fn.status == FunctionStatus.STALE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot approve documentation for a stale function. Documentation must be regenerated or staleness resolved first.",
        )

    fn.status = FunctionStatus.APPROVED
    fn.approved_at = datetime.utcnow()
    fn.approved_by = current_user.id
    updated = await fn_repo.update(fn)
    return await _enrich_function_out(updated, db)


async def _background_generate_doc(function_id: str):
    from app.db.session import AsyncSessionLocal
    from app.services.doc_generator import DocGenerator
    from app.db.repositories.function_repo import FunctionRepository

    async with AsyncSessionLocal() as session:
        fn_repo = FunctionRepository(session)
        fn = await fn_repo.get_by_id(function_id)
        if not fn:
            return
        fact_dict = {
            "name": fn.name,
            "class_name": fn.class_name,
            "file_path": fn.file_path,
            "signature_hash": fn.signature_hash,
            "parameters": fn.parameters or [],
            "return_type": fn.return_type,
            "existing_docstring": fn.existing_docstring,
            "decorators": fn.decorators or [],
            "line_start": fn.line_start,
            "line_end": fn.line_end,
            "is_async": fn.is_async,
            "is_method": fn.is_method,
            "source_snippet": fn.source_snippet or "",
            "calls": [],
        }
        generator = DocGenerator()
        try:
            await generator.generate_and_save(fact_dict, str(fn.id), session)
            await session.commit()
        except Exception as e:
            logger.error(f"Regeneration failed for {fn.name}: {e}")
            fn.status = FunctionStatus.STALE
            await fn_repo.update(fn)
            await session.commit()


@router.post("/{repository_id}/functions/{function_id}/regenerate", response_model=FunctionOut, summary="Regenerate docs")
async def regenerate_function_doc(
    repository_id: str,
    function_id: str,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Marks function status as GENERATING to trigger regeneration."""
    repo_repo = RepositoryRepository(db)
    repo = await repo_repo.get_by_id(repository_id)
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    check_repo_ownership(repo, current_user)

    fn_repo = FunctionRepository(db)
    fn = await fn_repo.get_by_id(function_id)
    if not fn or str(fn.repository_id) != str(repository_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")

    fn.status = FunctionStatus.GENERATING
    updated = await fn_repo.update(fn)
    background_tasks.add_task(_background_generate_doc, str(fn.id))
    return updated


@router.get("/{repository_id}/functions/{function_id}/doc", response_model=DocOut, summary="Get latest generated doc")
async def get_function_doc(
    repository_id: str,
    function_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieves the latest generated documentation for a function."""
    repo_repo = RepositoryRepository(db)
    repo = await repo_repo.get_by_id(repository_id)
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    check_repo_ownership(repo, current_user)

    doc_repo = DocRepository(db)
    doc = await doc_repo.get_latest_by_function(function_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Generated documentation not found for this function")
    return doc


@router.get("/{repository_id}/functions/{function_id}/critic", response_model=CriticFindingOut, summary="Get latest critic finding")
async def get_function_critic(
    repository_id: str,
    function_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieves the latest critic finding and unsupported claims for a function."""
    repo_repo = RepositoryRepository(db)
    repo = await repo_repo.get_by_id(repository_id)
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    check_repo_ownership(repo, current_user)

    doc_repo = DocRepository(db)
    doc = await doc_repo.get_latest_by_function(function_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No documentation generated for this function yet")

    finding = await doc_repo.get_latest_critic_finding(str(doc.id))
    if not finding:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No critic finding recorded for this document")
    return finding


# ---------------------------------------------------------------------------
# Vector Indexing endpoints
# ---------------------------------------------------------------------------

@router.post("/{repository_id}/index", response_model=IndexResponseOut, summary="Index repository functions into vector DB")
async def index_repository(
    repository_id: str,
    incremental: bool = Query(True, description="Whether to perform incremental indexing"),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Chunks and indexes extracted repository functions into ChromaDB vector storage.
    Enforces repository isolation, incremental indexing, and vector removal for deleted functions.
    """
    repo_repo = RepositoryRepository(db)
    repo = await repo_repo.get_by_id(repository_id)
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    check_repo_ownership(repo, current_user)

    fn_repo = FunctionRepository(db)
    doc_repo = DocRepository(db)

    # 1. Fetch all functions for this repository
    functions = await fn_repo.list_by_repo(repository_id=repository_id, skip=0, limit=10000)

    # 2. Build function-level code chunks
    chunks: List[FunctionChunk] = []
    for fn in functions:
        latest_doc = await doc_repo.get_latest_by_function(str(fn.id))
        doc_markdown = latest_doc.content_markdown if latest_doc else None

        chunk = FunctionChunk(
            repository_id=str(repo.id),
            function_id=str(fn.id),
            function_name=fn.name,
            class_name=fn.class_name,
            file_path=fn.file_path,
            source_code=fn.source_snippet or "",
            start_line=fn.line_start,
            end_line=fn.line_end,
            signature_hash=fn.signature_hash,
            parameters=fn.parameters or [],
            return_type=fn.return_type,
            decorators=fn.decorators or [],
            is_async=fn.is_async,
            is_method=fn.is_method,
            calls=[],
            documentation=doc_markdown,
            existing_docstring=fn.existing_docstring,
        )
        chunks.append(chunk)

    # 3. Index chunks into ChromaDB
    res = index_function_chunks(
        repository_id=str(repo.id),
        chunks=chunks,
        incremental=incremental,
    )

    return IndexResponseOut(
        repository_id=repo.id,
        status=res.get("status", "INDEXED"),
        indexed_count=res.get("indexed_count", len(chunks)),
        upserted_count=res.get("upserted_count", 0),
        deleted_count=res.get("deleted_count", 0),
        skipped_count=res.get("skipped_count", 0),
    )


@router.get("/{repository_id}/index/status", response_model=IndexStatusOut, summary="Get repository vector index status")
async def get_repo_index_status(
    repository_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieves current ChromaDB indexing status and count for a repository."""
    repo_repo = RepositoryRepository(db)
    repo = await repo_repo.get_by_id(repository_id)
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    check_repo_ownership(repo, current_user)

    status_data = get_indexing_status(repository_id)
    return IndexStatusOut(
        repository_id=repo.id,
        status=status_data.get("status", "NOT_INDEXED"),
        indexed_functions_count=status_data.get("indexed_functions_count", 0),
        total_functions_count=status_data.get("total_functions_count", repo.function_count or 0),
        last_indexed_at=status_data.get("last_indexed_at"),
        error=status_data.get("error"),
    )


@router.get("/{repository_id}/changes", response_model=List[ChangeEventResponse], summary="Get change events for a repository")
async def get_repository_changes(
    repository_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> List[ChangeEventResponse]:
    """Retrieves change history for a specific repository with tenant/workspace isolation."""
    repo_repo = RepositoryRepository(db)
    repo = await repo_repo.get_by_id(repository_id)
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    check_repo_ownership(repo, current_user)

    from app.models.orm.change_event import ChangeEvent, ChangedFile
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    offset = (page - 1) * page_size
    stmt = (
        select(ChangeEvent)
        .where(ChangeEvent.repository_id == repo.id)
        .options(
            selectinload(ChangeEvent.changed_files).selectinload(ChangedFile.function_changes),
            selectinload(ChangeEvent.attributions),
        )
        .order_by(ChangeEvent.created_at.desc())
        .offset(offset)
        .limit(page_size)
    )
    res = await db.execute(stmt)
    events = list(res.scalars().all())

    results = []
    for ev in events:
        p_team = "Team not identified"
        for attr in ev.attributions:
            if attr.team_name:
                p_team = attr.team_name
                break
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
    return results

