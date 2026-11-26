"""
Analytics API Endpoints — Real-time PostgreSQL metrics calculation
and operational observability reporting respecting workspace tenant permissions.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability import metrics_tracker
from app.core.security import get_current_active_user
from app.db.session import get_db
from app.models.orm.critic_finding import ConfidenceLevel, CriticFinding
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import DocStatus, GeneratedDoc
from app.models.orm.repository import Repository, RepositoryStatus
from app.models.orm.staleness_flag import StalenessFlag
from app.models.orm.user import User, UserRole
from app.schemas.analytics import (
    ActivityItem,
    DashboardAnalyticsOut,
    ObservabilityMetricsOut,
    RecentScanItem,
)
from app.services.chroma_service import check_chroma_health
from app.services.job_manager import job_manager

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/dashboard", response_model=DashboardAnalyticsOut, summary="Calculate real dashboard metrics from PostgreSQL")
async def get_dashboard_analytics(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardAnalyticsOut:
    """
    Computes real metrics directly from PostgreSQL/database models.
    Enforces tenant/workspace-level isolation:
    - Administrators see platform-wide metrics.
    - Engineers see strictly their own repositories, functions, and audit findings.
    """
    # 1. Accessible repositories query
    repo_query = select(Repository)
    if current_user.role != UserRole.ADMIN:
        repo_query = repo_query.where(Repository.owner_id == current_user.id)

    repo_res = await db.execute(repo_query.order_by(Repository.updated_at.desc()))
    repositories = list(repo_res.scalars().all())

    total_repos = len(repositories)
    if total_repos == 0:
        return DashboardAnalyticsOut(
            total_repositories=0,
            total_functions=0,
            total_generated_docs=0,
            doc_coverage_pct=0.0,
            verified_docs_count=0,
            confidence_distribution={"HIGH": 0, "MEDIUM": 0, "LOW": 0},
            unsupported_claims_count=0,
            stale_docs_count=0,
            recent_scans=[],
            failed_jobs_count=0,
            recent_activity=[],
            system_status="HEALTHY",
        )

    repo_ids = [r.id for r in repositories]
    repo_map = {r.id: r for r in repositories}

    # 2. Query functions
    fn_res = await db.execute(
        select(Function).where(Function.repository_id.in_(repo_ids))
    )
    functions = list(fn_res.scalars().all())
    total_functions = len(functions)
    fn_ids = [f.id for f in functions]

    # 3. Query generated documentation
    docs: List[GeneratedDoc] = []
    if fn_ids:
        doc_res = await db.execute(
            select(GeneratedDoc).where(GeneratedDoc.function_id.in_(fn_ids))
        )
        docs = list(doc_res.scalars().all())

    total_docs = len(docs)
    verified_docs = sum(
        1 for d in docs if d.status in (DocStatus.VERIFIED, DocStatus.READY)
    ) + sum(
        1 for f in functions if f.status == FunctionStatus.APPROVED
    )
    # Deduplicate count if function is approved and doc is verified
    verified_docs_count = min(verified_docs, total_functions)

    coverage_pct = round((total_docs / max(1, total_functions)) * 100, 1)

    # 4. Query critic findings
    confidence_dist = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
    unsupported_claims_total = 0

    if docs:
        doc_ids = [d.id for d in docs]
        critic_res = await db.execute(
            select(CriticFinding).where(CriticFinding.generated_doc_id.in_(doc_ids))
        )
        findings = list(critic_res.scalars().all())
        for c in findings:
            confidence_dist[c.confidence.value] = confidence_dist.get(c.confidence.value, 0) + 1
            unsupported_claims_total += len(c.unsupported_claims or [])

    # 5. Query active staleness flags
    stale_count = 0
    recent_flags: List[StalenessFlag] = []
    if fn_ids:
        stale_res = await db.execute(
            select(StalenessFlag)
            .where(
                StalenessFlag.function_id.in_(fn_ids),
                StalenessFlag.is_resolved == False,
            )
            .order_by(StalenessFlag.created_at.desc())
        )
        recent_flags = list(stale_res.scalars().all())
        stale_count = len(recent_flags)

    # 6. Recent Scans
    scans_list: List[RecentScanItem] = []
    sorted_scans = sorted(
        [r for r in repositories if r.last_scanned_at is not None],
        key=lambda x: x.last_scanned_at,
        reverse=True,
    )[:5]

    for r in sorted_scans:
        scans_list.append(
            RecentScanItem(
                repository_id=str(r.id),
                name=r.name,
                git_url=r.git_url,
                default_branch=r.default_branch,
                last_scanned_at=r.last_scanned_at.strftime("%Y-%m-%d %H:%M UTC") if r.last_scanned_at else None,
                function_count=r.function_count or 0,
                doc_coverage_pct=r.doc_coverage_pct or 0.0,
                status=r.status.value,
            )
        )

    # 7. Failed jobs count
    failed_jobs = 0
    for j in job_manager.get_all_jobs():
        if j.status == "FAILED":
            if current_user.role == UserRole.ADMIN or (j.repository_id and j.repository_id in [str(rid) for rid in repo_ids]):
                failed_jobs += 1

    # 8. Recent Activity Feed
    activity: List[ActivityItem] = []

    # Activity: Recent staleness flags
    fn_map = {f.id: f for f in functions}
    for flag in recent_flags[:5]:
        fn_obj = fn_map.get(flag.function_id)
        fn_name = fn_obj.name if fn_obj else "Function"
        r_name = repo_map.get(fn_obj.repository_id).name if fn_obj and fn_obj.repository_id in repo_map else "Repository"
        activity.append(
            ActivityItem(
                id=f"flag-{flag.id}",
                type="STALENESS_DETECTED",
                title=f"Signature change in `{fn_name}`",
                description=flag.change_summary or "Signature mutation detected during rescanning.",
                timestamp=flag.created_at.strftime("%Y-%m-%d %H:%M UTC"),
                repository_name=r_name,
                severity="warning",
            )
        )

    # Activity: Recent approved/reviewed functions
    approved_fns = sorted(
        [f for f in functions if f.status in (FunctionStatus.APPROVED, FunctionStatus.REVIEW)],
        key=lambda x: x.updated_at or x.created_at,
        reverse=True,
    )[:5]
    for af in approved_fns:
        r_name = repo_map.get(af.repository_id).name if af.repository_id in repo_map else "Repository"
        activity.append(
            ActivityItem(
                id=f"fn-{af.id}",
                type="DOC_APPROVED" if af.status == FunctionStatus.APPROVED else "DOC_GENERATED",
                title=f"Documentation {af.status.value.lower()} for `{af.name}`",
                description=f"Verified function in {af.file_path}",
                timestamp=(af.updated_at or af.created_at).strftime("%Y-%m-%d %H:%M UTC"),
                repository_name=r_name,
                severity="success",
            )
        )

    # Sort activity by timestamp desc
    activity = sorted(activity, key=lambda a: a.timestamp, reverse=True)[:10]

    # 9. System status check
    chroma_health = check_chroma_health()
    system_status = "HEALTHY" if chroma_health.get("status") == "connected" else "DEGRADED"

    return DashboardAnalyticsOut(
        total_repositories=total_repos,
        total_functions=total_functions,
        total_generated_docs=total_docs,
        doc_coverage_pct=coverage_pct,
        verified_docs_count=verified_docs_count,
        confidence_distribution=confidence_dist,
        unsupported_claims_count=unsupported_claims_total,
        stale_docs_count=stale_count,
        recent_scans=scans_list,
        failed_jobs_count=failed_jobs,
        recent_activity=activity,
        system_status=system_status,
    )


@router.get("/observability", response_model=ObservabilityMetricsOut, summary="Runtime operational latency and cost metrics")
async def get_observability_metrics(
    current_user: User = Depends(get_current_active_user),
) -> ObservabilityMetricsOut:
    """Returns structured runtime observability and performance metrics."""
    summary = metrics_tracker.get_summary()
    return ObservabilityMetricsOut(
        uptime_seconds=summary["uptime_seconds"],
        total_requests=summary["total_requests"],
        status_codes=summary["status_codes"],
        request_latency=summary["request_latency"],
        subsystems=summary["subsystems"],
    )
