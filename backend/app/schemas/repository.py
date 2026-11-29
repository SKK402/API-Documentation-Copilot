from pydantic import BaseModel, HttpUrl
from typing import Optional
from datetime import datetime
import uuid
from app.models.orm.repository import RepositoryStatus


class RepositoryCreate(BaseModel):
    name: str
    git_url: str
    description: Optional[str] = None
    default_branch: str = "main"


class RepositoryUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    default_branch: Optional[str] = None


class RepositoryOut(BaseModel):
    id: uuid.UUID
    name: str
    git_url: str
    description: Optional[str]
    default_branch: str
    owner_id: uuid.UUID
    status: RepositoryStatus
    function_count: int
    doc_coverage_pct: float
    last_scanned_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class RepositoryListResponse(BaseModel):
    items: list[RepositoryOut]
    total: int
    page: int
    page_size: int
    total_pages: int = 0
    has_next: bool = False
    has_previous: bool = False


class ScanJobOut(BaseModel):
    job_id: str
    repository_id: str
    status: str
    progress: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    error: Optional[str] = None
