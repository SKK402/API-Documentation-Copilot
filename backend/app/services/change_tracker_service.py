"""
Change Tracker Service — Comprehensive tracking of code modifications,
developer attribution, team ownership, and documentation impact.
"""
from __future__ import annotations

import datetime
import logging
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.orm.change_event import (
    ChangeEvent,
    ChangedFile,
    FunctionChangeRecord,
    ChangeAttribution,
    PullRequestReview,
)
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import GeneratedDoc
from app.models.orm.critic_finding import CriticFinding
from app.models.orm.staleness_flag import StalenessFlag
from app.services.ast_change_detector import FileChangeDetail, FunctionChangeDetail
from app.services.team_service import TeamService

logger = logging.getLogger(__name__)


class ChangeTrackerService:
    """Orchestrates change ingestion, attribution assignment, and doc impact linking."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.team_service = TeamService(db)

    async def get_or_create_change_event(
        self,
        repository_id: uuid.UUID,
        event_type: str,
        repository_name: str,
        delivery_id: Optional[str] = None,
        commit_sha: Optional[str] = None,
        base_sha: Optional[str] = None,
        pull_request_number: Optional[int] = None,
        pull_request_title: Optional[str] = None,
        pull_request_description: Optional[str] = None,
        github_username: Optional[str] = None,
        github_user_id: Optional[str] = None,
        developer_name: Optional[str] = None,
        commit_author_name: Optional[str] = None,
        commit_author_email: Optional[str] = None,
        commit_committer_name: Optional[str] = None,
        commit_committer_email: Optional[str] = None,
        pr_author_username: Optional[str] = None,
        pr_assignees: Optional[List[str]] = None,
        pr_reviewers: Optional[List[str]] = None,
        github_org: Optional[str] = None,
        commit_timestamp: Optional[datetime.datetime] = None,
        merge_timestamp: Optional[datetime.datetime] = None,
        summary: Optional[str] = None,
    ) -> ChangeEvent:
        """
        Creates a ChangeEvent idempotently. If delivery_id is provided and already exists,
        returns the existing event.
        """
        if delivery_id:
            stmt = (
                select(ChangeEvent)
                .where(ChangeEvent.delivery_id == delivery_id)
                .options(
                    selectinload(ChangeEvent.changed_files).selectinload(ChangedFile.function_changes),
                    selectinload(ChangeEvent.attributions),
                    selectinload(ChangeEvent.reviews),
                )
            )
            res = await self.db.execute(stmt)
            existing = res.scalar_one_or_none()
            if existing:
                logger.info(f"ChangeEvent with delivery_id '{delivery_id}' already exists. Returning existing.")
                return existing

        event = ChangeEvent(
            repository_id=repository_id,
            event_type=event_type,
            delivery_id=delivery_id,
            commit_sha=commit_sha,
            base_sha=base_sha,
            pull_request_number=pull_request_number,
            pull_request_title=pull_request_title,
            pull_request_description=pull_request_description,
            github_username=github_username,
            github_user_id=str(github_user_id) if github_user_id else None,
            developer_name=developer_name or commit_author_name,
            commit_author_name=commit_author_name,
            commit_author_email=commit_author_email,
            commit_committer_name=commit_committer_name,
            commit_committer_email=commit_committer_email,
            pr_author_username=pr_author_username or github_username,
            pr_assignees=pr_assignees or [],
            pr_reviewers=pr_reviewers or [],
            github_org=github_org,
            repository_name=repository_name,
            commit_timestamp=commit_timestamp or datetime.datetime.utcnow(),
            merge_timestamp=merge_timestamp,
            summary=summary,
        )
        self.db.add(event)
        await self.db.commit()
        await self.db.refresh(event)
        return event

    async def record_file_and_function_changes(
        self,
        change_event: ChangeEvent,
        file_changes: List[FileChangeDetail],
        doc_impact_map: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> List[ChangedFile]:
        """
        Records all changed files and functions under the given ChangeEvent,
        computes team attributions using reliable rules, and maps documentation impacts.
        """
        created_files: List[ChangedFile] = []
        doc_map = doc_impact_map or {}

        for fc in file_changes:
            changed_file = ChangedFile(
                change_event_id=change_event.id,
                file_path=fc.file_path,
                previous_file_path=fc.previous_file_path,
                change_type=fc.change_type,
                is_formatting_only=fc.is_formatting_only,
                diff_content=fc.diff_content,
                lines_added=fc.lines_added,
                lines_deleted=fc.lines_deleted,
            )
            self.db.add(changed_file)
            await self.db.flush()

            # Attribute changed file to team
            file_attr_info = await self.team_service.resolve_attribution(
                repository_id=change_event.repository_id,
                file_path=fc.file_path,
                developer_username=change_event.github_username or change_event.pr_author_username,
                committer_username=change_event.commit_committer_name,
                reviewer_usernames=change_event.pr_reviewers or [],
            )

            file_attribution = ChangeAttribution(
                change_event_id=change_event.id,
                changed_file_id=changed_file.id,
                primary_team_id=file_attr_info["primary_team_id"],
                team_name=file_attr_info["team_name"],
                additional_team_ids=file_attr_info["additional_team_ids"],
                additional_team_names=file_attr_info["additional_team_names"],
                developer_username=file_attr_info["developer_username"],
                developer_name=change_event.developer_name,
                committer_username=file_attr_info["committer_username"],
                reviewer_usernames=file_attr_info["reviewer_usernames"],
                ownership_source=file_attr_info["ownership_source"],
                attribution_confidence=file_attr_info["attribution_confidence"],
                is_manual_override=False,
            )
            self.db.add(file_attribution)

            # Record function changes
            for fnc in fc.function_changes:
                # Find matching function in repository if exists
                stmt = select(Function).where(
                    Function.repository_id == change_event.repository_id,
                    Function.file_path == fnc.file_path,
                    Function.name == fnc.function_name,
                )
                fn_res = await self.db.execute(stmt)
                db_fn = fn_res.scalar_one_or_none()

                # Documentation impact
                doc_info = doc_map.get(f"{fnc.file_path}:{fnc.function_name}", {})
                became_stale = doc_info.get("became_stale", fnc.change_type not in ("FORMATTING_ONLY",))
                regenerated = doc_info.get("regenerated", False)
                prev_doc_id = doc_info.get("previous_doc_id")
                new_doc_id = doc_info.get("new_doc_id")
                prev_conf = doc_info.get("previous_confidence")
                new_conf = doc_info.get("new_confidence")
                critic_res = doc_info.get("critic_result")
                approval_st = doc_info.get("approval_status")

                if db_fn and not prev_doc_id:
                    # Find latest doc for this function
                    stmt_doc = (
                        select(GeneratedDoc)
                        .where(GeneratedDoc.function_id == db_fn.id)
                        .options(selectinload(GeneratedDoc.critic_findings))
                        .order_by(GeneratedDoc.created_at.desc())
                    )
                    doc_res = await self.db.execute(stmt_doc)
                    latest_doc = doc_res.scalars().first()
                    if latest_doc:
                        prev_doc_id = latest_doc.id
                        if latest_doc.critic_findings:
                            prev_conf = latest_doc.critic_findings[0].confidence.value
                        approval_st = db_fn.status.value

                fn_record = FunctionChangeRecord(
                    changed_file_id=changed_file.id,
                    function_id=db_fn.id if db_fn else None,
                    function_name=fnc.function_name,
                    file_path=fnc.file_path,
                    change_type=fnc.change_type,
                    previous_signature=fnc.previous_signature,
                    new_signature=fnc.new_signature,
                    previous_line_start=fnc.previous_line_start,
                    previous_line_end=fnc.previous_line_end,
                    new_line_start=fnc.new_line_start,
                    new_line_end=fnc.new_line_end,
                    changed_parameters=fnc.changed_parameters,
                    is_formatting_only=fnc.is_formatting_only,
                    diff_snippet=fnc.diff_snippet,
                    change_summary=fnc.change_summary,
                    commit_sha=change_event.commit_sha,
                    pull_request_number=change_event.pull_request_number,
                    documentation_became_stale=became_stale,
                    documentation_regenerated=regenerated,
                    previous_doc_id=prev_doc_id,
                    new_doc_id=new_doc_id,
                    previous_confidence=prev_conf,
                    new_confidence=new_conf,
                    critic_result=critic_res,
                    approval_status=approval_st,
                )
                self.db.add(fn_record)
                await self.db.flush()

                # Attribute changed function to team
                fn_attr_info = await self.team_service.resolve_attribution(
                    repository_id=change_event.repository_id,
                    file_path=fnc.file_path,
                    developer_username=change_event.github_username or change_event.pr_author_username,
                    committer_username=change_event.commit_committer_name,
                    reviewer_usernames=change_event.pr_reviewers or [],
                )

                fn_attribution = ChangeAttribution(
                    change_event_id=change_event.id,
                    changed_file_id=changed_file.id,
                    function_change_id=fn_record.id,
                    primary_team_id=fn_attr_info["primary_team_id"],
                    team_name=fn_attr_info["team_name"],
                    additional_team_ids=fn_attr_info["additional_team_ids"],
                    additional_team_names=fn_attr_info["additional_team_names"],
                    developer_username=fn_attr_info["developer_username"],
                    developer_name=change_event.developer_name,
                    committer_username=fn_attr_info["committer_username"],
                    reviewer_usernames=fn_attr_info["reviewer_usernames"],
                    ownership_source=fn_attr_info["ownership_source"],
                    attribution_confidence=fn_attr_info["attribution_confidence"],
                    is_manual_override=False,
                )
                self.db.add(fn_attribution)

            created_files.append(changed_file)

        await self.db.commit()
        return created_files

    async def record_pull_request_reviews(
        self,
        change_event_id: uuid.UUID,
        reviews_data: List[Dict[str, Any]],
    ) -> List[PullRequestReview]:
        """Records PR reviews submitted for a change event."""
        created_reviews: List[PullRequestReview] = []
        for r in reviews_data:
            user = r.get("user") or {}
            username = user.get("login") or r.get("reviewer_username", "unknown")
            rev = PullRequestReview(
                change_event_id=change_event_id,
                reviewer_username=username,
                reviewer_name=r.get("reviewer_name") or user.get("name"),
                review_state=(r.get("state") or "COMMENTED").upper(),
                review_body=r.get("body"),
                submitted_at=datetime.datetime.utcnow(),
            )
            self.db.add(rev)
            created_reviews.append(rev)
        await self.db.commit()
        return created_reviews
