import time
import uuid
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import get_current_user_optional, get_current_active_user
from app.db.session import get_db
from app.db.repositories.qa_repo import QARepository
from app.db.repositories.repository_repo import RepositoryRepository
from app.models.orm.user import User, UserRole
from app.schemas.qa import QARequest, QASessionOut, QAHistoryResponse, CitationOut
from app.services.qa_service import qa_service

router = APIRouter()


def _format_citation_out(c) -> CitationOut:
    fn_name = None
    source_snippet = None
    if hasattr(c, "function") and c.function:
        fn_name = c.function.name
        source_snippet = c.function.source_snippet

    return CitationOut(
        file_path=c.file_path,
        function_id=c.function_id,
        function_name=fn_name,
        line_start=c.line_start,
        line_end=c.line_end,
        relevance_score=c.relevance_score,
        source_excerpt=source_snippet,
    )


def _format_session_out(session) -> QASessionOut:
    citations = [_format_citation_out(c) for c in (session.citations or [])]
    return QASessionOut(
        id=session.id,
        repository_id=session.repository_id,
        question=session.question,
        answer=session.answer,
        retrieval_confidence=session.retrieval_confidence,
        response_time_ms=session.response_time_ms,
        model_used=session.model_used,
        created_at=session.created_at,
        citations=citations,
    )


@router.post("", response_model=QASessionOut, summary="Submit documentation Q&A question")
async def ask_question(
    payload: QARequest,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Submits a natural-language question against a repository.
    Enforces repository existence, tenant isolation, semantic retrieval,
    grounded synthesis, and citation persistence.
    """
    repo_repo = RepositoryRepository(db)
    repository = await repo_repo.get_by_id(str(payload.repository_id))
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")

    # Enforce tenant/workspace isolation if user is authenticated
    if current_user and current_user.role != UserRole.ADMIN:
        if str(repository.owner_id) != str(current_user.id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: You do not have permission to query this repository.",
            )

    user_id = str(current_user.id) if current_user else None
    session, citations = await qa_service.answer_question(
        repository_id=str(payload.repository_id),
        question=payload.question,
        db=db,
        user_id=user_id,
        top_k=payload.top_k or 5,
        file_filter=payload.file_filter,
        function_filter=payload.function_filter,
    )

    # Reload session with citations & function relationship
    qa_repo = QARepository(db)
    loaded_session = await qa_repo.get_session_with_citations(str(session.id))
    if not loaded_session:
        loaded_session = session

    return _format_session_out(loaded_session)


@router.get("/history", response_model=QAHistoryResponse, summary="Get Q&A history")
async def get_qa_history_query(
    repository_id: uuid.UUID = Query(..., description="Target repository ID"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """Retrieves conversation history and citations for a repository."""
    repo_repo = RepositoryRepository(db)
    repository = await repo_repo.get_by_id(str(repository_id))
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")

    if current_user and current_user.role != UserRole.ADMIN:
        if str(repository.owner_id) != str(current_user.id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: You do not have permission to access this repository history.",
            )

    qa_repo = QARepository(db)
    skip = (page - 1) * page_size
    sessions = await qa_repo.list_sessions(repository_id=str(repository_id), skip=skip, limit=page_size)
    total = await qa_repo.count_sessions(repository_id=str(repository_id))

    items = [_format_session_out(s) for s in sessions]
    return QAHistoryResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{session_id}", response_model=QASessionOut, summary="Get single Q&A session with citations")
async def get_qa_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """Retrieves details and citations for a specific Q&A session."""
    qa_repo = QARepository(db)
    try:
        session = await qa_repo.get_session_with_citations(session_id)
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid session ID format")

    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Q&A session not found")

    # Verify ownership of repository
    repo_repo = RepositoryRepository(db)
    repo = await repo_repo.get_by_id(str(session.repository_id))
    if repo and current_user and current_user.role != UserRole.ADMIN:
        if str(repo.owner_id) != str(current_user.id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: You do not have permission to access this session.",
            )

    return _format_session_out(session)


@router.get("/{repo_id}/history", response_model=QAHistoryResponse, summary="Get Q&A history for repository (path param)")
async def get_qa_history_path(
    repo_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """Legacy backward-compatible endpoint for repository Q&A history."""
    try:
        repo_uuid = uuid.UUID(str(repo_id))
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid repository ID format")

    return await get_qa_history_query(
        repository_id=repo_uuid,
        page=page,
        page_size=page_size,
        db=db,
        current_user=current_user,
    )
