from typing import Optional, List
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.orm.qa_session import QASession
from app.models.orm.citation import Citation
import uuid


class QARepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_session(
        self,
        repository_id: str,
        user_id: Optional[str],
        question: str,
        answer: str,
        retrieval_confidence: Optional[str],
        response_time_ms: Optional[float],
        model_used: Optional[str],
    ) -> QASession:
        session = QASession(
            repository_id=uuid.UUID(str(repository_id)),
            user_id=uuid.UUID(str(user_id)) if user_id else None,
            question=question,
            answer=answer,
            retrieval_confidence=retrieval_confidence,
            response_time_ms=response_time_ms,
            model_used=model_used,
        )
        self.db.add(session)
        await self.db.flush()
        await self.db.refresh(session)
        return session

    async def add_citation(
        self,
        qa_session_id: str,
        function_id: Optional[str],
        file_path: str,
        line_start: Optional[int],
        line_end: Optional[int],
        relevance_score: Optional[float],
    ) -> Citation:
        parsed_fn_id = None
        if function_id:
            try:
                parsed_fn_id = uuid.UUID(str(function_id))
            except (ValueError, TypeError):
                parsed_fn_id = None

        citation = Citation(
            qa_session_id=uuid.UUID(str(qa_session_id)),
            function_id=parsed_fn_id,
            file_path=file_path,
            line_start=line_start,
            line_end=line_end,
            relevance_score=relevance_score,
        )
        self.db.add(citation)
        await self.db.flush()
        return citation

    async def get_session_with_citations(self, session_id: str) -> Optional[QASession]:
        result = await self.db.execute(
            select(QASession)
            .options(selectinload(QASession.citations).selectinload(Citation.function))
            .where(QASession.id == uuid.UUID(str(session_id)))
        )
        return result.scalar_one_or_none()

    async def list_sessions(
        self, repository_id: str, skip: int = 0, limit: int = 20
    ) -> List[QASession]:
        result = await self.db.execute(
            select(QASession)
            .options(selectinload(QASession.citations).selectinload(Citation.function))
            .where(QASession.repository_id == uuid.UUID(str(repository_id)))
            .order_by(QASession.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def count_sessions(self, repository_id: str) -> int:
        result = await self.db.execute(
            select(func.count()).select_from(QASession).where(
                QASession.repository_id == uuid.UUID(str(repository_id))
            )
        )
        return result.scalar_one()

    async def count_all_sessions(self) -> int:
        result = await self.db.execute(select(func.count()).select_from(QASession))
        return result.scalar_one()
