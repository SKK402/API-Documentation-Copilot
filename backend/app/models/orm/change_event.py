import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, Integer, Boolean, Text, ForeignKey, JSON, Uuid as UUID
from sqlalchemy.orm import relationship
from app.db.base import Base


class ChangeEvent(Base):
    __tablename__ = "change_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = Column(String, nullable=False, index=True)  # PUSH, PULL_REQUEST, PULL_REQUEST_SYNC, PULL_REQUEST_MERGED, PULL_REQUEST_CLOSED, MANUAL_SCAN
    delivery_id = Column(String, nullable=True, unique=True, index=True)
    commit_sha = Column(String, nullable=True, index=True)
    base_sha = Column(String, nullable=True)
    pull_request_number = Column(Integer, nullable=True, index=True)
    pull_request_title = Column(String, nullable=True)
    pull_request_description = Column(Text, nullable=True)
    github_username = Column(String, nullable=True, index=True)
    github_user_id = Column(String, nullable=True)
    developer_name = Column(String, nullable=True)
    commit_author_name = Column(String, nullable=True)
    commit_author_email = Column(String, nullable=True)
    commit_committer_name = Column(String, nullable=True)
    commit_committer_email = Column(String, nullable=True)
    pr_author_username = Column(String, nullable=True)
    pr_assignees = Column(JSON, default=list)
    pr_reviewers = Column(JSON, default=list)
    github_org = Column(String, nullable=True, index=True)
    repository_name = Column(String, nullable=False, index=True)
    commit_timestamp = Column(DateTime, nullable=True)
    merge_timestamp = Column(DateTime, nullable=True)
    summary = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    repository = relationship("Repository", back_populates="change_events")
    changed_files = relationship("ChangedFile", back_populates="change_event", cascade="all, delete-orphan")
    attributions = relationship("ChangeAttribution", back_populates="change_event", cascade="all, delete-orphan")
    reviews = relationship("PullRequestReview", back_populates="change_event", cascade="all, delete-orphan")


class ChangedFile(Base):
    __tablename__ = "changed_files"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    change_event_id = Column(UUID(as_uuid=True), ForeignKey("change_events.id", ondelete="CASCADE"), nullable=False, index=True)
    file_path = Column(String, nullable=False, index=True)
    previous_file_path = Column(String, nullable=True)
    change_type = Column(String, nullable=False)  # ADDED, MODIFIED, DELETED, RENAMED
    is_formatting_only = Column(Boolean, default=False)
    diff_content = Column(Text, nullable=True)
    lines_added = Column(Integer, default=0)
    lines_deleted = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    change_event = relationship("ChangeEvent", back_populates="changed_files")
    function_changes = relationship("FunctionChangeRecord", back_populates="changed_file", cascade="all, delete-orphan")
    attributions = relationship("ChangeAttribution", back_populates="changed_file", cascade="all, delete-orphan")


class FunctionChangeRecord(Base):
    __tablename__ = "function_change_records"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    changed_file_id = Column(UUID(as_uuid=True), ForeignKey("changed_files.id", ondelete="CASCADE"), nullable=False, index=True)
    function_id = Column(UUID(as_uuid=True), ForeignKey("functions.id", ondelete="SET NULL"), nullable=True, index=True)
    function_name = Column(String, nullable=False, index=True)
    file_path = Column(String, nullable=False, index=True)
    change_type = Column(String, nullable=False)  # ADDED, REMOVED, MODIFIED, PARAMETER_CHANGE, RETURN_TYPE_CHANGE, DECORATOR_CHANGE, ASYNC_CHANGE, FORMATTING_ONLY
    previous_signature = Column(Text, nullable=True)
    new_signature = Column(Text, nullable=True)
    previous_line_start = Column(Integer, nullable=True)
    previous_line_end = Column(Integer, nullable=True)
    new_line_start = Column(Integer, nullable=True)
    new_line_end = Column(Integer, nullable=True)
    changed_parameters = Column(JSON, default=list)
    is_formatting_only = Column(Boolean, default=False)
    diff_snippet = Column(Text, nullable=True)
    change_summary = Column(Text, nullable=True)
    commit_sha = Column(String, nullable=True, index=True)
    pull_request_number = Column(Integer, nullable=True, index=True)

    # Documentation impact tracking
    documentation_became_stale = Column(Boolean, default=False)
    documentation_regenerated = Column(Boolean, default=False)
    previous_doc_id = Column(UUID(as_uuid=True), ForeignKey("generated_docs.id", ondelete="SET NULL"), nullable=True)
    new_doc_id = Column(UUID(as_uuid=True), ForeignKey("generated_docs.id", ondelete="SET NULL"), nullable=True)
    previous_confidence = Column(String, nullable=True)
    new_confidence = Column(String, nullable=True)
    critic_result = Column(JSON, nullable=True)
    approval_status = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    changed_file = relationship("ChangedFile", back_populates="function_changes")
    function = relationship("Function", back_populates="change_records")
    previous_doc = relationship("GeneratedDoc", foreign_keys=[previous_doc_id])
    new_doc = relationship("GeneratedDoc", foreign_keys=[new_doc_id])
    attributions = relationship("ChangeAttribution", back_populates="function_change", cascade="all, delete-orphan")


class ChangeAttribution(Base):
    __tablename__ = "change_attributions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    change_event_id = Column(UUID(as_uuid=True), ForeignKey("change_events.id", ondelete="CASCADE"), nullable=False, index=True)
    changed_file_id = Column(UUID(as_uuid=True), ForeignKey("changed_files.id", ondelete="CASCADE"), nullable=True, index=True)
    function_change_id = Column(UUID(as_uuid=True), ForeignKey("function_change_records.id", ondelete="CASCADE"), nullable=True, index=True)
    primary_team_id = Column(UUID(as_uuid=True), ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)
    team_name = Column(String, nullable=False, default="Team not identified")
    additional_team_ids = Column(JSON, default=list)
    additional_team_names = Column(JSON, default=list)
    developer_username = Column(String, nullable=True, index=True)
    developer_name = Column(String, nullable=True)
    committer_username = Column(String, nullable=True)
    reviewer_usernames = Column(JSON, default=list)
    ownership_source = Column(String, nullable=False, default="UNIDENTIFIED")  # GITHUB_TEAM, CODEOWNERS, REPO_PATH_RULE, USER_TEAM_MAPPING, MANUAL_OVERRIDE, UNIDENTIFIED
    attribution_confidence = Column(String, default="HIGH")  # HIGH, MEDIUM, LOW, UNIDENTIFIED
    is_manual_override = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    change_event = relationship("ChangeEvent", back_populates="attributions")
    changed_file = relationship("ChangedFile", back_populates="attributions")
    function_change = relationship("FunctionChangeRecord", back_populates="attributions")
    primary_team = relationship("Team", back_populates="attributions")
    audit_logs = relationship("TeamAttributionAudit", back_populates="attribution", cascade="all, delete-orphan")


class PullRequestReview(Base):
    __tablename__ = "pull_request_reviews"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    change_event_id = Column(UUID(as_uuid=True), ForeignKey("change_events.id", ondelete="CASCADE"), nullable=False, index=True)
    reviewer_username = Column(String, nullable=False, index=True)
    reviewer_name = Column(String, nullable=True)
    review_state = Column(String, nullable=False)  # APPROVED, CHANGES_REQUESTED, COMMENTED, DISMISSED, PENDING
    review_body = Column(Text, nullable=True)
    submitted_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    change_event = relationship("ChangeEvent", back_populates="reviews")


class TeamAttributionAudit(Base):
    __tablename__ = "team_attribution_audit"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    attribution_id = Column(UUID(as_uuid=True), ForeignKey("change_attributions.id", ondelete="CASCADE"), nullable=False, index=True)
    previous_team_id = Column(UUID(as_uuid=True), nullable=True)
    previous_team_name = Column(String, nullable=True)
    new_team_id = Column(UUID(as_uuid=True), nullable=True)
    new_team_name = Column(String, nullable=False)
    changed_by_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason = Column(Text, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow)

    attribution = relationship("ChangeAttribution", back_populates="audit_logs")
    changed_by = relationship("User")
