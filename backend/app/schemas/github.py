from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class VerifyPRRequest(BaseModel):
    owner: str = Field(..., description="GitHub repository owner (user or organization)")
    repo: str = Field(..., description="GitHub repository name")
    pull_number: int = Field(..., ge=1, description="Pull request number")
    commit_sha: Optional[str] = Field(None, description="Commit SHA to report status against")
    blocking: Optional[bool] = Field(None, description="Override blocking mode behavior")
    post_comment: bool = Field(True, description="Whether to post or update the PR comment")
    set_status: bool = Field(True, description="Whether to update GitHub commit status")
    generate_docs: bool = Field(True, description="Whether to automatically generate draft docs for ungrounded functions")


class FunctionVerificationOut(BaseModel):
    name: str
    file_path: str
    class_name: Optional[str] = None
    line_start: int
    line_end: int
    signature_hash: str
    is_missing_doc: bool
    is_stale: bool
    status: str
    generated_doc_status: str
    generated_doc_markdown: Optional[str] = None
    critic_confidence: str
    unsupported_claims: List[Dict[str, Any]] = Field(default_factory=list)
    deterministic_checks_passed: bool
    suggested_actions: List[str] = Field(default_factory=list)


class VerifyPRResponse(BaseModel):
    repo_owner: str
    repo_name: str
    pull_number: Optional[int] = None
    commit_sha: Optional[str] = None
    total_files_changed: int
    python_files_changed: List[str]
    total_functions_analyzed: int
    functions: List[FunctionVerificationOut]
    missing_docs_count: int
    stale_docs_count: int
    generated_docs_count: int
    low_confidence_count: int
    unsupported_claims_count: int
    overall_confidence: str
    is_blocked: bool
    blocking_reasons: List[str]
    commit_status_state: str
    commit_status_description: str
    markdown_comment: Optional[str] = None


class GitHubIntegrationStatus(BaseModel):
    github_token_configured: bool
    webhook_secret_configured: bool
    default_blocking: bool
    fail_on_missing: bool
    fail_on_stale: bool
    fail_on_low_confidence: bool
    fail_on_unsupported_claims: bool
    github_api_base_url: str
