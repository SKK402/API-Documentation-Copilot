from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import get_db
from app.db.repositories.repository_repo import RepositoryRepository
from app.core.security import get_current_active_user
from app.models.orm.user import User, UserRole
from app.schemas.repository import ScanJobOut
from app.services.job_manager import job_manager

router = APIRouter()


@router.get("/{job_id}", response_model=ScanJobOut, summary="Poll background scan job status")
async def get_job_status(
    job_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Polls the real-time status, progress, and error information for a repository scan job.
    Enforces authentication and workspace repository ownership.
    """
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job with ID '{job_id}' not found.",
        )
    if current_user.role != UserRole.ADMIN and job.repository_id:
        repo_repo = RepositoryRepository(db)
        repo = await repo_repo.get_by_id(job.repository_id)
        if repo and str(repo.owner_id) != str(current_user.id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: You do not have permission to view this job.",
            )
    return job
