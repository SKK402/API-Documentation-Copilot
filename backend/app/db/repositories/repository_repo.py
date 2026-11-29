from typing import Optional, List
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.orm.repository import Repository, RepositoryStatus
import uuid


class RepositoryRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, repo_id: str) -> Optional[Repository]:
        result = await self.db.execute(select(Repository).where(Repository.id == uuid.UUID(str(repo_id))))
        return result.scalar_one_or_none()

    async def get_by_git_url(self, git_url: str) -> Optional[Repository]:
        result = await self.db.execute(select(Repository).where(Repository.git_url == git_url))
        return result.scalar_one_or_none()

    async def list_by_owner(
        self, owner_id: str, skip: int = 0, limit: int = 50,
        sort_by: Optional[str] = "name", sort_order: Optional[str] = "asc"
    ) -> List[Repository]:
        query = select(Repository).where(Repository.owner_id == uuid.UUID(str(owner_id)))
        sort_col_map = {
            "name": Repository.name,
            "created_at": Repository.created_at,
            "updated_at": Repository.updated_at,
            "status": Repository.status,
            "function_count": Repository.function_count,
        }
        col = sort_col_map.get((sort_by or "name").lower(), Repository.name)
        if (sort_order or "asc").lower() == "desc":
            query = query.order_by(col.desc())
        else:
            query = query.order_by(col.asc())
        query = query.offset(skip).limit(limit)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def list_all(
        self, skip: int = 0, limit: int = 50,
        sort_by: Optional[str] = "name", sort_order: Optional[str] = "asc"
    ) -> List[Repository]:
        query = select(Repository)
        sort_col_map = {
            "name": Repository.name,
            "created_at": Repository.created_at,
            "updated_at": Repository.updated_at,
            "status": Repository.status,
            "function_count": Repository.function_count,
        }
        col = sort_col_map.get((sort_by or "name").lower(), Repository.name)
        if (sort_order or "asc").lower() == "desc":
            query = query.order_by(col.desc())
        else:
            query = query.order_by(col.asc())
        query = query.offset(skip).limit(limit)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def create(self, name: str, git_url: str, description: Optional[str],
                     default_branch: str, owner_id: str) -> Repository:
        repo = Repository(
            id=uuid.uuid4(),
            name=name,
            git_url=git_url,
            description=description,
            default_branch=default_branch,
            owner_id=uuid.UUID(str(owner_id)),
        )
        self.db.add(repo)
        await self.db.flush()
        await self.db.refresh(repo)
        return repo

    async def update(self, repo: Repository) -> Repository:
        self.db.add(repo)
        await self.db.flush()
        await self.db.refresh(repo)
        return repo

    async def delete(self, repo: Repository) -> None:
        await self.db.delete(repo)
        await self.db.flush()

    async def count_all(self) -> int:
        result = await self.db.execute(select(func.count()).select_from(Repository))
        return result.scalar_one()

    async def count_by_owner(self, owner_id: str) -> int:
        result = await self.db.execute(
            select(func.count()).select_from(Repository).where(Repository.owner_id == uuid.UUID(str(owner_id)))
        )
        return result.scalar_one()

