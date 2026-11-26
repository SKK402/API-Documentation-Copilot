"""
Analytics & Dashboard Schemas — Data models for workspace metrics and observability.
"""
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class RecentScanItem(BaseModel):
    repository_id: str
    name: str
    git_url: str
    default_branch: str
    last_scanned_at: Optional[str]
    function_count: int
    doc_coverage_pct: float
    status: str


class ActivityItem(BaseModel):
    id: str
    type: str  # e.g. "DOC_GENERATED", "STALENESS_DETECTED", "FLAG_RESOLVED", "SCAN_COMPLETED"
    title: str
    description: str
    timestamp: str
    repository_name: Optional[str] = None
    severity: str = "info"  # "info", "warning", "success", "error"


class DashboardAnalyticsOut(BaseModel):
    """Real computed PostgreSQL / database dashboard metrics respecting user permissions."""
    total_repositories: int
    total_functions: int
    total_generated_docs: int
    doc_coverage_pct: float
    verified_docs_count: int
    confidence_distribution: Dict[str, int]
    unsupported_claims_count: int
    stale_docs_count: int
    recent_scans: List[RecentScanItem]
    failed_jobs_count: int
    recent_activity: List[ActivityItem]
    system_status: str


class ObservabilityMetricsOut(BaseModel):
    """Structured runtime operational metrics summary."""
    uptime_seconds: float
    total_requests: int
    status_codes: Dict[str, int]
    request_latency: Dict[str, float]
    subsystems: Dict[str, Any]
