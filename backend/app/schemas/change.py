from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, ConfigDict


class ChangeAttributionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    change_event_id: uuid.UUID
    changed_file_id: Optional[uuid.UUID] = None
    function_change_id: Optional[uuid.UUID] = None
    primary_team_id: Optional[uuid.UUID] = None
    team_name: str
    additional_team_ids: List[str] = Field(default_factory=list)
    additional_team_names: List[str] = Field(default_factory=list)
    developer_username: Optional[str] = None
    developer_name: Optional[str] = None
    committer_username: Optional[str] = None
    reviewer_usernames: List[str] = Field(default_factory=list)
    ownership_source: str
    attribution_confidence: str
    is_manual_override: bool = False
    created_at: Optional[datetime] = None


class PullRequestReviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    change_event_id: uuid.UUID
    reviewer_username: str
    reviewer_name: Optional[str] = None
    review_state: str
    review_body: Optional[str] = None
    submitted_at: Optional[datetime] = None


class FunctionChangeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    changed_file_id: uuid.UUID
    function_id: Optional[uuid.UUID] = None
    function_name: str
    file_path: str
    change_type: str
    previous_signature: Optional[str] = None
    new_signature: Optional[str] = None
    previous_line_start: Optional[int] = None
    previous_line_end: Optional[int] = None
    new_line_start: Optional[int] = None
    new_line_end: Optional[int] = None
    changed_parameters: List[Any] = Field(default_factory=list)
    is_formatting_only: bool = False
    diff_snippet: Optional[str] = None
    change_summary: Optional[str] = None
    commit_sha: Optional[str] = None
    pull_request_number: Optional[int] = None
    documentation_became_stale: bool = False
    documentation_regenerated: bool = False
    previous_doc_id: Optional[uuid.UUID] = None
    new_doc_id: Optional[uuid.UUID] = None
    previous_confidence: Optional[str] = None
    new_confidence: Optional[str] = None
    critic_result: Optional[Dict[str, Any]] = None
    approval_status: Optional[str] = None
    attributions: List[ChangeAttributionResponse] = Field(default_factory=list)


class ChangedFileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    change_event_id: uuid.UUID
    file_path: str
    previous_file_path: Optional[str] = None
    change_type: str
    is_formatting_only: bool = False
    diff_content: Optional[str] = None
    lines_added: int = 0
    lines_deleted: int = 0
    function_changes: List[FunctionChangeResponse] = Field(default_factory=list)
    attributions: List[ChangeAttributionResponse] = Field(default_factory=list)


class ChangeEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    event_type: str
    delivery_id: Optional[str] = None
    commit_sha: Optional[str] = None
    base_sha: Optional[str] = None
    pull_request_number: Optional[int] = None
    pull_request_title: Optional[str] = None
    pull_request_description: Optional[str] = None
    github_username: Optional[str] = None
    github_user_id: Optional[str] = None
    developer_name: Optional[str] = None
    commit_author_name: Optional[str] = None
    commit_author_email: Optional[str] = None
    commit_committer_name: Optional[str] = None
    pr_author_username: Optional[str] = None
    pr_assignees: List[str] = Field(default_factory=list)
    pr_reviewers: List[str] = Field(default_factory=list)
    github_org: Optional[str] = None
    repository_name: str
    commit_timestamp: Optional[datetime] = None
    merge_timestamp: Optional[datetime] = None
    summary: Optional[str] = None
    created_at: Optional[datetime] = None
    primary_team_name: Optional[str] = None
    changed_files_count: int = 0
    functions_affected_count: int = 0


class ChangeEventDetailResponse(ChangeEventResponse):
    changed_files: List[ChangedFileResponse] = Field(default_factory=list)
    attributions: List[ChangeAttributionResponse] = Field(default_factory=list)
    reviews: List[PullRequestReviewResponse] = Field(default_factory=list)


class TeamAttributionOverrideRequest(BaseModel):
    attribution_id: uuid.UUID
    new_team_id: Optional[uuid.UUID] = None
    new_team_name: str
    reason: str = Field(..., min_length=3)


class TeamAttributionAuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    attribution_id: uuid.UUID
    previous_team_id: Optional[uuid.UUID] = None
    previous_team_name: Optional[str] = None
    new_team_id: Optional[uuid.UUID] = None
    new_team_name: str
    changed_by_user_id: Optional[uuid.UUID] = None
    changed_by_email: Optional[str] = None
    reason: str
    timestamp: Optional[datetime] = None


class TeamActivityAnalyticsResponse(BaseModel):
    total_teams: int
    total_developers: int
    total_changes: int
    changes_per_team: Dict[str, int]
    changes_per_developer: Dict[str, int]
    functions_modified_per_team: Dict[str, int]
    stale_docs_per_team: Dict[str, int]
    low_confidence_per_team: Dict[str, int]
    doc_updates_count: int
    avg_regeneration_seconds: float


class ChangeListResponse(BaseModel):
    items: List[ChangeEventResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 10
    total_pages: int = 0
    has_next: bool = False
    has_previous: bool = False
    repo_contributors: Dict[str, List[str]]
    recently_modified_repos: List[Dict[str, Any]]
    recently_changed_functions: List[Dict[str, Any]]
    awaiting_review_prs: List[Dict[str, Any]]
    timeline: List[Dict[str, Any]]
