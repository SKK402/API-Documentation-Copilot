from fastapi import APIRouter, HTTPException, status
from app.schemas.repository import ScanJobOut
from app.services.job_manager import job_manager

router = APIRouter()


@router.get("/{job_id}", response_model=ScanJobOut, summary="Poll background scan job status")
async def get_job_status(job_id: str):
    """
    Polls the real-time status, progress, and error information for a repository scan job.
    """
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job with ID '{job_id}' not found.",
        )
    return job
