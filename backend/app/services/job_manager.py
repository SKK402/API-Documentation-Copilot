from __future__ import annotations

import uuid
from datetime import datetime
from typing import Dict, Optional
from app.schemas.repository import ScanJobOut


class JobManager:
    """Thread-safe in-memory job registry for repository scans."""

    def __init__(self) -> None:
        self._jobs: Dict[str, ScanJobOut] = {}

    def create_job(self, repository_id: str) -> ScanJobOut:
        job_id = f"job-{uuid.uuid4().hex[:12]}"
        now = datetime.utcnow().isoformat()
        job = ScanJobOut(
            job_id=job_id,
            repository_id=str(repository_id),
            status="PENDING",
            progress="Job queued",
            started_at=now,
            completed_at=None,
            error=None,
        )
        self._jobs[job_id] = job
        return job

    def get_job(self, job_id: str) -> Optional[ScanJobOut]:
        return self._jobs.get(job_id)

    def update_job(
        self,
        job_id: str,
        status: str,
        progress: Optional[str] = None,
        error: Optional[str] = None,
    ) -> Optional[ScanJobOut]:
        job = self._jobs.get(job_id)
        if not job:
            return None
        job.status = status
        if progress is not None:
            job.progress = progress
        if error is not None:
            job.error = error
        if status in ("COMPLETED", "FAILED"):
            job.completed_at = datetime.utcnow().isoformat()
        try:
            from app.core.observability import metrics_tracker
            metrics_tracker.record_job_status(job_id, status)
        except Exception:
            pass
        return job

    def list_jobs_for_repo(self, repository_id: str) -> list[ScanJobOut]:
        return [j for j in self._jobs.values() if j.repository_id == str(repository_id)]

    def get_all_jobs(self) -> list[ScanJobOut]:
        return list(self._jobs.values())


# Global singleton instance
job_manager = JobManager()
