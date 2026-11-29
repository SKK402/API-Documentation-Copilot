from typing import Optional, List
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.orm.function import Function, FunctionStatus
import uuid


class FunctionRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, fn_id: str) -> Optional[Function]:
        result = await self.db.execute(select(Function).where(Function.id == uuid.UUID(str(fn_id))))
        return result.scalar_one_or_none()

    async def get_by_signature(self, repository_id: str, name: str, file_path: str) -> Optional[Function]:
        result = await self.db.execute(
            select(Function).where(
                Function.repository_id == uuid.UUID(str(repository_id)),
                Function.name == name,
                Function.file_path == file_path,
            )
        )
        return result.scalar_one_or_none()

    async def list_by_repo(
        self, repository_id: str, skip: int = 0, limit: int = 50,
        status: Optional[FunctionStatus] = None, search: Optional[str] = None,
        sort_by: Optional[str] = "name", sort_order: Optional[str] = "asc"
    ) -> List[Function]:
        query = select(Function).where(Function.repository_id == uuid.UUID(str(repository_id)))
        if status:
            query = query.where(Function.status == status)
        if search:
            query = query.where(
                or_(Function.name.ilike(f"%{search}%"), Function.file_path.ilike(f"%{search}%"))
            )
        
        # Apply sorting
        sort_col_map = {
            "name": Function.name,
            "file_path": Function.file_path,
            "line_start": Function.line_start,
            "status": Function.status,
            "created_at": Function.created_at,
            "updated_at": Function.updated_at,
        }
        col = sort_col_map.get((sort_by or "name").lower(), Function.name)
        if (sort_order or "asc").lower() == "desc":
            query = query.order_by(col.desc())
        else:
            query = query.order_by(col.asc())

        query = query.offset(skip).limit(limit)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def count_by_repo(
        self, repository_id: str,
        status: Optional[FunctionStatus] = None, search: Optional[str] = None
    ) -> int:
        query = select(func.count()).select_from(Function).where(
            Function.repository_id == uuid.UUID(str(repository_id))
        )
        if status:
            query = query.where(Function.status == status)
        if search:
            query = query.where(
                or_(Function.name.ilike(f"%{search}%"), Function.file_path.ilike(f"%{search}%"))
            )
        result = await self.db.execute(query)
        return result.scalar_one()

    async def upsert(self, repository_id: str, name: str, file_path: str, **kwargs) -> Function:
        existing = await self.get_by_signature(repository_id, name, file_path)
        if existing:
            for k, v in kwargs.items():
                setattr(existing, k, v)
            self.db.add(existing)
            await self.db.flush()
            await self.db.refresh(existing)
            return existing
        else:
            fn = Function(
                id=uuid.uuid4(),
                repository_id=uuid.UUID(str(repository_id)),
                name=name,
                file_path=file_path,
                **kwargs,
            )
            self.db.add(fn)
            await self.db.flush()
            await self.db.refresh(fn)
            return fn

    async def update(self, fn: Function) -> Function:
        self.db.add(fn)
        await self.db.flush()
        await self.db.refresh(fn)
        return fn

    async def count_ready_docs(self, repository_id: str) -> int:
        result = await self.db.execute(
            select(func.count()).select_from(Function).where(
                Function.repository_id == uuid.UUID(str(repository_id)),
                Function.status == FunctionStatus.APPROVED,
            )
        )
        return result.scalar_one()

    async def count_stale(self, repository_id: str) -> int:
        result = await self.db.execute(
            select(func.count()).select_from(Function).where(
                Function.repository_id == uuid.UUID(str(repository_id)),
                Function.status == FunctionStatus.STALE,
            )
        )
        return result.scalar_one()

    async def delete(self, fn: Function) -> None:
        await self.db.delete(fn)
        await self.db.flush()


