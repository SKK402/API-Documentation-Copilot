import logging
import uuid
from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db, AsyncSessionLocal
from app.db.repositories.staleness_repo import StalenessRepository
from app.db.repositories.repository_repo import RepositoryRepository
from app.db.repositories.function_repo import FunctionRepository
from app.db.repositories.doc_repo import DocRepository
from app.core.security import get_current_active_user, require_role
from app.models.orm.user import User, UserRole
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.staleness_flag import StalenessFlag
from app.models.orm.generated_doc import DocStatus
from app.schemas.staleness import (
    StalenessFlagOut,
    StalenessOverrideRequest,
    StalenessResolveRequest,
    StaleFunctionItem,
    StalenessBulkRegenerateResponse,
)
from app.services.doc_generator import DocGenerator

logger = logging.getLogger(__name__)

router = APIRouter()


async def _enrich_flag_out(flag: StalenessFlag, db: AsyncSession) -> StalenessFlagOut:
    """Enriches StalenessFlagOut with function and repository metadata."""
    fn_repo = FunctionRepository(db)
    doc_repo = DocRepository(db)
    fn = await fn_repo.get_by_id(str(flag.function_id))
    out = StalenessFlagOut.model_validate(flag)
    if fn:
        out.function_name = fn.name
        out.file_path = fn.file_path
        out.repository_id = fn.repository_id
        out.function_status = fn.status.value if hasattr(fn.status, "value") else str(fn.status)
        latest_doc = await doc_repo.get_latest_by_function(str(fn.id))
        if latest_doc:
            out.latest_doc_status = (
                latest_doc.status.value if hasattr(latest_doc.status, "value") else str(latest_doc.status)
            )
            out.latest_doc_markdown = latest_doc.content_markdown
    return out


# ---------------------------------------------------------------------------
# Listing & Filtering Endpoints
# ---------------------------------------------------------------------------

@router.get("", response_model=List[StalenessFlagOut], summary="List stale flags with filters")
async def list_staleness_flags(
    repository_id: Optional[str] = Query(None, description="Filter by repository ID"),
    is_resolved: Optional[bool] = Query(None, description="Filter by resolution status"),
    status: Optional[str] = Query(None, description="Filter by function status (e.g. STALE, REVIEW, FLAGGED)"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Lists staleness flags filtered by repository, resolution status, and function status.
    Enforces repository workspace isolation.
    """
    repo_repo = RepositoryRepository(db)
    staleness_repo = StalenessRepository(db)

    query = select(StalenessFlag).join(Function, StalenessFlag.function_id == Function.id)

    if repository_id:
        repo = await repo_repo.get_by_id(repository_id)
        if not repo:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
        if str(repo.owner_id) != str(current_user.id) and current_user.role not in (
            UserRole.ADMIN,
            UserRole.TECH_LEAD,
        ):
            raise HTTPException(status_code=403, detail="Access denied to this repository.")
        query = query.where(Function.repository_id == uuid.UUID(str(repository_id)))
    else:
        # If no repo specified, admin/tech lead see all, others see only owned
        if current_user.role not in (UserRole.ADMIN, UserRole.TECH_LEAD):
            user_repos = await repo_repo.list_by_owner(str(current_user.id))
            repo_ids = [r.id for r in user_repos]
            if not repo_ids:
                return []
            query = query.where(Function.repository_id.in_(repo_ids))

    if is_resolved is not None:
        query = query.where(StalenessFlag.is_resolved == is_resolved)
    if status:
        query = query.where(Function.status == status.upper())

    query = query.order_by(StalenessFlag.detected_at.desc()).offset(skip).limit(limit)
    res = await db.execute(query)
    flags = list(res.scalars().all())

    return [await _enrich_flag_out(f, db) for f in flags]


@router.get("/functions", response_model=List[StaleFunctionItem], summary="List stale functions")
async def list_stale_functions(
    repository_id: Optional[str] = Query(None, description="Filter by repository ID"),
    status: Optional[str] = Query(None, description="Filter by function status (defaults to STALE)"),
    is_resolved: Optional[bool] = Query(None, description="Filter by flag resolution status"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Lists functions that currently have STALE status or staleness flags."""
    fn_repo = FunctionRepository(db)
    staleness_repo = StalenessRepository(db)
    doc_repo = DocRepository(db)
    repo_repo = RepositoryRepository(db)

    target_status = status.upper() if status else FunctionStatus.STALE

    query = select(Function)
    if repository_id:
        repo = await repo_repo.get_by_id(repository_id)
        if not repo:
            raise HTTPException(status_code=404, detail="Repository not found")
        if str(repo.owner_id) != str(current_user.id) and current_user.role not in (
            UserRole.ADMIN,
            UserRole.TECH_LEAD,
        ):
            raise HTTPException(status_code=403, detail="Access denied to this repository.")
        query = query.where(Function.repository_id == uuid.UUID(str(repository_id)))
    else:
        if current_user.role not in (UserRole.ADMIN, UserRole.TECH_LEAD):
            user_repos = await repo_repo.list_by_owner(str(current_user.id))
            repo_ids = [r.id for r in user_repos]
            if not repo_ids:
                return []
            query = query.where(Function.repository_id.in_(repo_ids))

    if target_status:
        query = query.where(Function.status == target_status)

    query = query.order_by(Function.name.asc()).offset(skip).limit(limit)
    res = await db.execute(query)
    functions = list(res.scalars().all())

    items: List[StaleFunctionItem] = []
    for fn in functions:
        flag = await staleness_repo.get_active_by_function(str(fn.id))
        if is_resolved is not None:
            if is_resolved and (not flag or not flag.is_resolved):
                continue
            if not is_resolved and (flag and flag.is_resolved):
                continue

        latest_doc = await doc_repo.get_latest_by_function(str(fn.id))
        item = StaleFunctionItem(
            id=fn.id,
            repository_id=fn.repository_id,
            name=fn.name,
            file_path=fn.file_path,
            class_name=fn.class_name,
            status=fn.status.value if hasattr(fn.status, "value") else str(fn.status),
            old_signature=flag.old_signature if flag else None,
            new_signature=flag.new_signature if flag else None,
            old_signature_hash=flag.old_signature_hash if flag else None,
            new_signature_hash=flag.new_signature_hash if flag else fn.signature_hash,
            change_description=flag.change_description if flag else None,
            active_flag_id=flag.id if flag else None,
            is_resolved=flag.is_resolved if flag else False,
            detected_at=flag.detected_at if flag else None,
            latest_doc_markdown=latest_doc.content_markdown if latest_doc else None,
            latest_doc_status=latest_doc.status.value if (latest_doc and hasattr(latest_doc.status, "value")) else (latest_doc.status if latest_doc else None),
        )
        items.append(item)
    return items


@router.get("/repository/{repository_id}", response_model=List[StalenessFlagOut], summary="List staleness flags for repository")
async def list_staleness_for_repository(
    repository_id: str,
    is_resolved: Optional[bool] = Query(None, description="Optional resolution filter"),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Lists all detected staleness flags for a repository."""
    repo_repo = RepositoryRepository(db)
    repo = await repo_repo.get_by_id(repository_id)
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")

    if str(repo.owner_id) != str(current_user.id) and current_user.role not in (UserRole.ADMIN, UserRole.TECH_LEAD):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this repository.")

    staleness_repo = StalenessRepository(db)
    flags = await staleness_repo.list_by_repository(repository_id, is_resolved=is_resolved)
    return [await _enrich_flag_out(f, db) for f in flags]


@router.get("/{flag_id}", response_model=StalenessFlagOut, summary="Get individual staleness flag")
async def get_staleness_flag(
    flag_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieves an individual staleness flag with old vs new signatures."""
    staleness_repo = StalenessRepository(db)
    flag = await staleness_repo.get_by_id(flag_id)
    if not flag:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staleness flag not found")

    fn_repo = FunctionRepository(db)
    repo_repo = RepositoryRepository(db)
    fn = await fn_repo.get_by_id(str(flag.function_id))
    if fn:
        repo = await repo_repo.get_by_id(str(fn.repository_id))
        if repo and str(repo.owner_id) != str(current_user.id) and current_user.role not in (
            UserRole.ADMIN,
            UserRole.TECH_LEAD,
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    return await _enrich_flag_out(flag, db)


@router.get("/function/{function_id}/history", response_model=List[StalenessFlagOut], summary="View staleness history for function")
async def get_function_staleness_history(
    function_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Returns the historical record of staleness flags and resolutions for a function."""
    fn_repo = FunctionRepository(db)
    repo_repo = RepositoryRepository(db)
    fn = await fn_repo.get_by_id(function_id)
    if not fn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")

    repo = await repo_repo.get_by_id(str(fn.repository_id))
    if repo and str(repo.owner_id) != str(current_user.id) and current_user.role not in (
        UserRole.ADMIN,
        UserRole.TECH_LEAD,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    staleness_repo = StalenessRepository(db)
    flags = await staleness_repo.list_by_function(function_id)
    return [await _enrich_flag_out(f, db) for f in flags]


# ---------------------------------------------------------------------------
# Regeneration Endpoints
# ---------------------------------------------------------------------------

async def _regenerate_function_core(
    fn: Function,
    flag: Optional[StalenessFlag],
    db: AsyncSession,
    user_id: Optional[str] = None,
) -> None:
    """Core logic to regenerate doc for a function, preserving audit history on failure."""
    fn_repo = FunctionRepository(db)
    staleness_repo = StalenessRepository(db)

    fn_id = str(fn.id)
    fn_name = fn.name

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
        "source_snippet": fn.source_snippet or f"def {fn.name}(...): ...",
        "calls": [],
    }

    generator = DocGenerator()
    try:
        saved_doc = await generator.generate_and_save(
            fact=fact_dict,
            function_id=fn_id,
            db=db,
            run_critic=True,
        )
        if saved_doc.status == DocStatus.VERIFIED and flag and not flag.is_resolved:
            await staleness_repo.resolve_flag(flag, resolved_by=user_id)
        await db.commit()
    except Exception as exc:
        logger.error(f"Regeneration failed for {fn_name}: {exc}")
        await db.rollback()
        try:
            fn_refresh = await fn_repo.get_by_id(fn_id)
            if fn_refresh:
                fn_refresh.status = FunctionStatus.STALE
                await fn_repo.update(fn_refresh)
                await db.commit()
        except Exception:
            pass
        raise exc


@router.post("/{flag_id}/regenerate", response_model=StalenessFlagOut, summary="Regenerate individual stale documentation")
async def regenerate_stale_flag(
    flag_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Regenerates documentation for a function flagged as stale:
    1. Triggers doc generation with updated AST signature facts.
    2. Runs independent critic verification.
    3. Updates review status and resolves staleness flag on success.
    4. On failure, preserves previous documentation and keeps staleness flag unresolved.
    """
    staleness_repo = StalenessRepository(db)
    fn_repo = FunctionRepository(db)
    repo_repo = RepositoryRepository(db)

    flag = await staleness_repo.get_by_id(flag_id)
    if not flag:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staleness flag not found")

    fn = await fn_repo.get_by_id(str(flag.function_id))
    if not fn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Associated function not found")

    repo = await repo_repo.get_by_id(str(fn.repository_id))
    if repo and str(repo.owner_id) != str(current_user.id) and current_user.role not in (
        UserRole.ADMIN,
        UserRole.TECH_LEAD,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    try:
        await _regenerate_function_core(fn, flag, db, user_id=str(current_user.id))
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Documentation regeneration failed: {str(e)}",
        )

    await db.refresh(flag)
    return await _enrich_flag_out(flag, db)


@router.post("/function/{function_id}/regenerate", response_model=StalenessFlagOut, summary="Regenerate doc by function ID")
async def regenerate_stale_function_by_id(
    function_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Regenerates documentation for a function and resolves any active staleness flag."""
    fn_repo = FunctionRepository(db)
    staleness_repo = StalenessRepository(db)
    repo_repo = RepositoryRepository(db)

    fn = await fn_repo.get_by_id(function_id)
    if not fn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")

    repo = await repo_repo.get_by_id(str(fn.repository_id))
    if repo and str(repo.owner_id) != str(current_user.id) and current_user.role not in (
        UserRole.ADMIN,
        UserRole.TECH_LEAD,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    flag = await staleness_repo.get_active_by_function(function_id)
    try:
        await _regenerate_function_core(fn, flag, db, user_id=str(current_user.id))
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Documentation regeneration failed: {str(e)}",
        )

    if flag:
        await db.refresh(flag)
        return await _enrich_flag_out(flag, db)

    # If no flag existed, build dummy response
    return StalenessFlagOut(
        id=uuid.uuid4(),
        function_id=fn.id,
        new_signature_hash=fn.signature_hash,
        is_resolved=True,
        detected_at=datetime.utcnow(),
        function_name=fn.name,
        file_path=fn.file_path,
        repository_id=fn.repository_id,
        function_status=fn.status.value if hasattr(fn.status, "value") else str(fn.status),
    )


@router.post("/repository/{repository_id}/regenerate-all", response_model=StalenessBulkRegenerateResponse, summary="Bulk regenerate stale docs in repository")
async def bulk_regenerate_repository(
    repository_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Executes bulk regeneration for all unresolved stale documentation in a repository.
    Isolates per-function failures so succeeding functions are preserved.
    """
    repo_repo = RepositoryRepository(db)
    repo = await repo_repo.get_by_id(repository_id)
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")

    if str(repo.owner_id) != str(current_user.id) and current_user.role not in (
        UserRole.ADMIN,
        UserRole.TECH_LEAD,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    staleness_repo = StalenessRepository(db)
    fn_repo = FunctionRepository(db)
    unresolved_flags = await staleness_repo.list_by_repository(repository_id, is_resolved=False)

    regenerated = 0
    failed = 0
    skipped = 0
    details = []

    for flag in unresolved_flags:
        fn_id_str = str(flag.function_id)
        fn_name = "unknown"
        try:
            async with AsyncSessionLocal() as fn_db:
                inner_fn_repo = FunctionRepository(fn_db)
                inner_staleness_repo = StalenessRepository(fn_db)
                fn = await inner_fn_repo.get_by_id(fn_id_str)
                if not fn:
                    skipped += 1
                    continue
                fn_name = fn.name
                # Retrieve the flag in this fresh session
                inner_flag = await inner_staleness_repo.get_by_id(str(flag.id))
                if inner_flag is None:
                    skipped += 1
                    continue
                await _regenerate_function_core(fn, inner_flag, fn_db, user_id=str(current_user.id))
                regenerated += 1
                details.append({"function_id": fn_id_str, "name": fn_name, "status": "SUCCESS"})
        except Exception as exc:
            failed += 1
            details.append({"function_id": fn_id_str, "name": fn_name, "status": "FAILED", "error": str(exc)[:200]})

    return StalenessBulkRegenerateResponse(
        repository_id=repo.id,
        total_stale=len(unresolved_flags),
        regenerated=regenerated,
        failed=failed,
        details=details,
    )


# ---------------------------------------------------------------------------
# Override & Resolution Endpoints
# ---------------------------------------------------------------------------

@router.post("/{flag_id}/resolve", response_model=StalenessFlagOut, summary="Resolve staleness flag manually")
async def resolve_staleness_flag(
    flag_id: str,
    payload: Optional[StalenessResolveRequest] = None,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Marks a staleness flag as resolved with optional resolution justification.
    """
    staleness_repo = StalenessRepository(db)
    fn_repo = FunctionRepository(db)
    repo_repo = RepositoryRepository(db)

    flag = await staleness_repo.get_by_id(flag_id)
    if not flag:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staleness flag not found")

    fn = await fn_repo.get_by_id(str(flag.function_id))
    if fn:
        repo = await repo_repo.get_by_id(str(fn.repository_id))
        if repo and str(repo.owner_id) != str(current_user.id) and current_user.role not in (
            UserRole.ADMIN,
            UserRole.TECH_LEAD,
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    if flag.is_resolved:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Staleness flag is already resolved")

    updated = await staleness_repo.resolve_flag(
        flag=flag,
        resolved_by=str(current_user.id),
        justification=payload.justification if payload else None,
    )
    if fn and fn.status == FunctionStatus.STALE:
        fn.status = FunctionStatus.REVIEW
        await fn_repo.update(fn)
    await db.commit()

    return await _enrich_flag_out(updated, db)


@router.post("/{flag_id}/override", response_model=StalenessFlagOut, summary="Override staleness flag (Tech Lead only)")
async def override_staleness_flag(
    flag_id: str,
    payload: StalenessOverrideRequest,
    current_user: User = Depends(require_role(UserRole.TECH_LEAD, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """
    Overrides a flagged function staleness gate with logged justification.
    Restricted to TECH_LEAD and ADMIN roles.
    """
    staleness_repo = StalenessRepository(db)
    flag = await staleness_repo.get_by_id(flag_id)
    if not flag:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staleness flag not found")

    if flag.is_resolved:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Staleness flag is already resolved")

    updated_flag = await staleness_repo.override_flag(
        flag=flag,
        justification=payload.justification,
        resolved_by=str(current_user.id),
    )
    await db.commit()
    return await _enrich_flag_out(updated_flag, db)
