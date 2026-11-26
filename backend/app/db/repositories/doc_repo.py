from typing import Optional, List
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.orm.generated_doc import GeneratedDoc
from app.models.orm.critic_finding import CriticFinding
import uuid


class DocRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_latest_by_function(self, function_id: str) -> Optional[GeneratedDoc]:
        result = await self.db.execute(
            select(GeneratedDoc)
            .where(GeneratedDoc.function_id == uuid.UUID(str(function_id)))
            .order_by(GeneratedDoc.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def list_by_function(self, function_id: str) -> List[GeneratedDoc]:
        result = await self.db.execute(
            select(GeneratedDoc)
            .where(GeneratedDoc.function_id == uuid.UUID(str(function_id)))
            .order_by(GeneratedDoc.created_at.desc())
        )
        return list(result.scalars().all())

    async def create(self, function_id: str, content_markdown: str, raw_json,
                     model_used: str, token_usage, llm_cost_usd: Optional[float],
                     status: str = "DRAFT", version: str = "1") -> GeneratedDoc:
        doc = GeneratedDoc(
            function_id=uuid.UUID(str(function_id)),
            content_markdown=content_markdown,
            raw_json=raw_json,
            model_used=model_used,
            token_usage=token_usage,
            llm_cost_usd=llm_cost_usd,
            status=status,
            version=version,
        )
        self.db.add(doc)
        await self.db.flush()
        await self.db.refresh(doc)
        return doc

    async def update(self, doc: GeneratedDoc) -> GeneratedDoc:
        self.db.add(doc)
        await self.db.flush()
        await self.db.refresh(doc)
        return doc

    async def create_critic_finding(self, generated_doc_id: str, unsupported_claims: list,
                                     confidence: str, deterministic_checks_passed: bool,
                                     total_claims: int, supported_claims_count: int) -> CriticFinding:
        finding = CriticFinding(
            generated_doc_id=uuid.UUID(str(generated_doc_id)),
            unsupported_claims=unsupported_claims,
            confidence=confidence,
            deterministic_checks_passed=deterministic_checks_passed,
            total_claims=total_claims,
            supported_claims_count=supported_claims_count,
        )
        self.db.add(finding)
        await self.db.flush()
        await self.db.refresh(finding)
        return finding

    async def get_latest_critic_finding(self, generated_doc_id: str) -> Optional[CriticFinding]:
        result = await self.db.execute(
            select(CriticFinding)
            .where(CriticFinding.generated_doc_id == uuid.UUID(str(generated_doc_id)))
            .order_by(CriticFinding.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

