import uuid
from datetime import datetime
from typing import List, Optional
from sqlalchemy import select, and_, desc
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.orm.staleness_flag import StalenessFlag
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import GeneratedDoc, DocStatus


class StalenessRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, flag_id: str) -> Optional[StalenessFlag]:
        result = await self.db.execute(
            select(StalenessFlag).where(StalenessFlag.id == uuid.UUID(str(flag_id)))
        )
        return result.scalar_one_or_none()

    async def get_active_by_function(self, function_id: str) -> Optional[StalenessFlag]:
        """Returns the most recent unresolved staleness flag for a function."""
        result = await self.db.execute(
            select(StalenessFlag)
            .where(
                StalenessFlag.function_id == uuid.UUID(str(function_id)),
                StalenessFlag.is_resolved.is_(False),
            )
            .order_by(StalenessFlag.detected_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def list_by_function(self, function_id: str) -> List[StalenessFlag]:
        result = await self.db.execute(
            select(StalenessFlag)
            .where(StalenessFlag.function_id == uuid.UUID(str(function_id)))
            .order_by(StalenessFlag.detected_at.desc())
        )
        return list(result.scalars().all())

    async def list_by_repository(
        self, repository_id: str, is_resolved: Optional[bool] = None
    ) -> List[StalenessFlag]:
        query = (
            select(StalenessFlag)
            .join(Function, StalenessFlag.function_id == Function.id)
            .where(Function.repository_id == uuid.UUID(str(repository_id)))
        )
        if is_resolved is not None:
            query = query.where(StalenessFlag.is_resolved == is_resolved)
        query = query.order_by(StalenessFlag.detected_at.desc())
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def list_flags(
        self,
        repository_id: Optional[str] = None,
        is_resolved: Optional[bool] = None,
        skip: int = 0,
        limit: int = 50,
    ) -> List[StalenessFlag]:
        query = select(StalenessFlag).join(Function, StalenessFlag.function_id == Function.id)
        if repository_id:
            query = query.where(Function.repository_id == uuid.UUID(str(repository_id)))
        if is_resolved is not None:
            query = query.where(StalenessFlag.is_resolved == is_resolved)
        query = query.order_by(StalenessFlag.detected_at.desc()).offset(skip).limit(limit)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def create(
        self,
        function_id: str,
        old_signature_hash: Optional[str],
        new_signature_hash: str,
        old_signature: Optional[str] = None,
        new_signature: Optional[str] = None,
        change_description: Optional[str] = None,
    ) -> StalenessFlag:
        flag = StalenessFlag(
            id=uuid.uuid4(),
            function_id=uuid.UUID(str(function_id)),
            old_signature_hash=old_signature_hash,
            new_signature_hash=new_signature_hash,
            old_signature=old_signature,
            new_signature=new_signature,
            change_description=change_description,
            is_resolved=False,
            detected_at=datetime.utcnow(),
        )
        self.db.add(flag)
        await self.db.flush()
        await self.db.refresh(flag)
        return flag

    async def resolve_flag(
        self,
        flag: StalenessFlag,
        resolved_by: Optional[str] = None,
        justification: Optional[str] = None,
    ) -> StalenessFlag:
        """Resolves a staleness flag upon successful documentation regeneration or manual review."""
        flag.is_resolved = True
        flag.resolved_at = datetime.utcnow()
        if resolved_by:
            flag.resolved_by = uuid.UUID(str(resolved_by))
        if justification:
            flag.override_justification = justification
        self.db.add(flag)
        await self.db.flush()
        await self.db.refresh(flag)
        return flag

    async def override_flag(
        self,
        flag: StalenessFlag,
        justification: str,
        resolved_by: str,
    ) -> StalenessFlag:
        flag.is_resolved = True
        flag.override_justification = justification
        flag.resolved_by = uuid.UUID(str(resolved_by))
        flag.resolved_at = datetime.utcnow()
        self.db.add(flag)

        # Reset associated function status if currently STALE
        fn_res = await self.db.execute(
            select(Function).where(Function.id == flag.function_id)
        )
        fn = fn_res.scalar_one_or_none()
        if fn and fn.status == FunctionStatus.STALE:
            fn.status = FunctionStatus.APPROVED
            self.db.add(fn)

        await self.db.flush()
        await self.db.refresh(flag)
        return flag
