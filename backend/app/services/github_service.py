"""
GitHub Service — Secure GitHub API integration, webhook verification,
PR metadata/diff retrieval, comment deduplication, and commit status reporting.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple, Set

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# Pattern to validate owner and repo names safely
OWNER_REPO_REGEX = re.compile(r"^[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+$")
SHA_REGEX = re.compile(r"^[0-9a-fA-F]{4,64}$")


def mask_token(token: Optional[str]) -> str:
    """Masks a token so it can be safely referenced in logs without leaking."""
    if not token:
        return "<none>"
    cleaned = token.strip()
    if len(cleaned) <= 8:
        return "***"
    return f"{cleaned[:4]}...{cleaned[-4:]}"


class GitHubError(Exception):
    """Base exception for GitHub API interactions."""

    def __init__(self, message: str, status_code: Optional[int] = None, response_body: Optional[str] = None):
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body


class GitHubRateLimitError(GitHubError):
    """Raised when GitHub API rate limit is exceeded."""

    def __init__(self, message: str, reset_timestamp: Optional[int] = None):
        super().__init__(message, status_code=403)
        self.reset_timestamp = reset_timestamp


class GitHubAuthError(GitHubError):
    """Raised when authentication to GitHub API fails."""
    pass


class EventDeduplicator:
    """In-memory deduplicator with TTL for webhook delivery IDs and scan requests."""

    def __init__(self, ttl_seconds: int = 3600, max_size: int = 10000):
        self._seen: Dict[str, float] = {}
        self.ttl = ttl_seconds
        self.max_size = max_size

    def is_duplicate(self, event_id: str) -> bool:
        self._prune()
        return event_id in self._seen

    def record(self, event_id: str) -> None:
        self._prune()
        if len(self._seen) >= self.max_size:
            # Purge oldest 10%
            sorted_keys = sorted(self._seen.keys(), key=lambda k: self._seen[k])
            for k in sorted_keys[: max(1, self.max_size // 10)]:
                self._seen.pop(k, None)
        self._seen[event_id] = time.time()

    def _prune(self) -> None:
        now = time.time()
        expired = [k for k, v in self._seen.items() if now - v > self.ttl]
        for k in expired:
            self._seen.pop(k, None)


# Global webhook event deduplicator instance
webhook_deduplicator = EventDeduplicator()


class GitHubService:
    """
    Secure client for GitHub REST API v3 operations:
    - PR metadata and changed files retrieval
    - Commit status / check reporting
    - Pull request comment creation and update (idempotent)
    - Webhook payload signature verification
    """

    def __init__(
        self,
        token: Optional[str] = None,
        base_url: Optional[str] = None,
        max_retries: int = 3,
        timeout: float = 15.0,
    ):
        self.token = token or settings.GITHUB_TOKEN
        self.base_url = (base_url or settings.GITHUB_API_BASE_URL).rstrip("/")
        self.max_retries = max_retries
        self.timeout = timeout

    @staticmethod
    def parse_owner_and_repo(repo_identifier: str) -> Tuple[str, str]:
        """
        Parses owner and repository name from:
        - Full git URL: "https://github.com/octocat/Hello-World.git"
        - Shorthand: "octocat/Hello-World"
        """
        if not repo_identifier:
            raise ValueError("Repository identifier cannot be empty")

        cleaned = repo_identifier.strip().rstrip("/")
        if cleaned.endswith(".git"):
            cleaned = cleaned[:-4]

        # If it's a URL
        if "://" in cleaned:
            parts = cleaned.split("/")
            if len(parts) >= 2:
                owner = parts[-2]
                repo = parts[-1]
                return owner, repo
            raise ValueError(f"Invalid repository URL format: {repo_identifier}")

        # If it's "owner/repo"
        if "/" in cleaned:
            parts = cleaned.split("/")
            if len(parts) == 2 and parts[0] and parts[1]:
                return parts[0], parts[1]

        raise ValueError(f"Could not parse repository owner and name from '{repo_identifier}'")

    @staticmethod
    def verify_webhook_signature(
        payload_bytes: bytes,
        signature_header: Optional[str],
        secret: Optional[str] = None,
    ) -> bool:
        """
        Verifies GitHub HMAC-SHA256 signature using constant-time comparison.
        Matches GitHub's 'X-Hub-Signature-256' header.
        """
        secret = secret or settings.GITHUB_WEBHOOK_SECRET
        if not secret:
            logger.warning("No webhook secret configured for signature verification")
            return False

        if not signature_header:
            logger.warning("Missing signature header in webhook payload")
            return False

        if not signature_header.startswith("sha256="):
            logger.warning("Signature header does not begin with 'sha256='")
            return False

        expected_sig = "sha256=" + hmac.new(
            secret.encode("utf-8"),
            payload_bytes,
            hashlib.sha256,
        ).hexdigest()

        return hmac.compare_digest(expected_sig, signature_header)

    def _get_headers(self) -> Dict[str, str]:
        headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "API-Documentation-Copilot",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token.strip()}"
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json_data: Optional[Dict[str, Any]] = None,
    ) -> httpx.Response:
        """Executes an HTTP request to GitHub API with retry and rate limit handling."""
        url = f"{self.base_url}{path}" if path.startswith("/") else f"{self.base_url}/{path}"
        headers = self._get_headers()

        attempt = 0
        while attempt <= self.max_retries:
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.request(
                        method=method,
                        url=url,
                        headers=headers,
                        params=params,
                        json=json_data,
                    )

                # Check rate limits
                remaining = response.headers.get("x-ratelimit-remaining")
                if remaining is not None and remaining == "0":
                    reset_time = int(response.headers.get("x-ratelimit-reset", "0"))
                    raise GitHubRateLimitError(
                        f"GitHub API rate limit exceeded. Resets at {reset_time}",
                        reset_timestamp=reset_time,
                    )

                # Authentication error
                if response.status_code == 401:
                    raise GitHubAuthError(
                        "GitHub API authentication failed. Verify token permissions.",
                        status_code=401,
                    )

                # Retry on 5xx or 429
                if response.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    backoff = (2 ** attempt) * 0.5
                    logger.warning(
                        f"GitHub API returned {response.status_code} for {method} {path}. Retrying in {backoff:.1f}s..."
                    )
                    await asyncio.sleep(backoff)
                    attempt += 1
                    continue

                if response.is_error:
                    msg = f"GitHub API error {response.status_code} on {method} {path}"
                    try:
                        error_detail = response.json().get("message", "")
                        if error_detail:
                            msg += f": {error_detail}"
                    except Exception:
                        pass
                    raise GitHubError(msg, status_code=response.status_code, response_body=response.text)

                return response

            except (httpx.TimeoutException, httpx.NetworkError) as net_err:
                if attempt < self.max_retries:
                    backoff = (2 ** attempt) * 0.5
                    logger.warning(f"Network error calling GitHub API ({net_err}). Retrying in {backoff:.1f}s...")
                    await asyncio.sleep(backoff)
                    attempt += 1
                    continue
                raise GitHubError(f"GitHub API network failure after {self.max_retries} retries: {net_err}")

        raise GitHubError(f"Max retries exceeded for {method} {path}")

    async def get_pull_request(self, owner: str, repo: str, pull_number: int) -> Dict[str, Any]:
        """Retrieves pull request metadata from GitHub API."""
        resp = await self._request("GET", f"/repos/{owner}/{repo}/pulls/{pull_number}")
        return resp.json()

    async def get_pull_request_files(self, owner: str, repo: str, pull_number: int) -> List[Dict[str, Any]]:
        """
        Retrieves the list of changed files for a pull request.
        Handles pagination automatically.
        """
        all_files: List[Dict[str, Any]] = []
        page = 1
        per_page = 100

        while True:
            resp = await self._request(
                "GET",
                f"/repos/{owner}/{repo}/pulls/{pull_number}/files",
                params={"page": page, "per_page": per_page},
            )
            files = resp.json()
            if not files:
                break
            all_files.extend(files)
            if len(files) < per_page:
                break
            page += 1

        return all_files

    async def get_commit_sha(self, owner: str, repo: str, pull_number: int) -> str:
        """Retrieves HEAD commit SHA of the given pull request."""
        pr = await self.get_pull_request(owner, repo, pull_number)
        return pr.get("head", {}).get("sha", "")

    async def get_file_content(self, owner: str, repo: str, path: str, ref: str) -> Optional[str]:
        """
        Retrieves the decoded text content of a file at a specific commit SHA or branch ref.
        Returns None if file is not found (404).
        """
        try:
            resp = await self._request("GET", f"/repos/{owner}/{repo}/contents/{path}", params={"ref": ref})
            data = resp.json()
            if data.get("encoding") == "base64" and "content" in data:
                return base64.b64decode(data["content"]).decode("utf-8", errors="replace")
            elif "content" in data:
                return data["content"]
            return None
        except GitHubError as err:
            if err.status_code == 404:
                return None
            raise

    async def list_issue_comments(self, owner: str, repo: str, issue_number: int) -> List[Dict[str, Any]]:
        """Lists comments on a pull request/issue."""
        comments: List[Dict[str, Any]] = []
        page = 1
        per_page = 100

        while True:
            resp = await self._request(
                "GET",
                f"/repos/{owner}/{repo}/issues/{issue_number}/comments",
                params={"page": page, "per_page": per_page},
            )
            batch = resp.json()
            if not batch:
                break
            comments.extend(batch)
            if len(batch) < per_page:
                break
            page += 1

        return comments

    async def create_or_update_comment(
        self,
        owner: str,
        repo: str,
        pull_number: int,
        body: str,
        marker: str = "<!-- api-documentation-copilot-report -->",
    ) -> Dict[str, Any]:
        """
        Posts a comment on a pull request, or updates an existing comment if a matching
        marker is found, preventing duplicate spam comments on repeated CI runs.
        """
        # Ensure marker is included in body
        final_body = body if marker in body else f"{marker}\n\n{body}"

        # 1. Search existing comments for marker
        try:
            existing_comments = await self.list_issue_comments(owner, repo, pull_number)
            for comment in existing_comments:
                if marker in (comment.get("body") or ""):
                    comment_id = comment["id"]
                    logger.info(f"Updating existing PR comment {comment_id} on {owner}/{repo}#{pull_number}")
                    resp = await self._request(
                        "PATCH",
                        f"/repos/{owner}/{repo}/issues/comments/{comment_id}",
                        json_data={"body": final_body},
                    )
                    return resp.json()
        except Exception as exc:
            logger.warning(f"Error checking existing PR comments: {exc}. Will create new comment.")

        # 2. Create new comment
        logger.info(f"Creating new PR comment on {owner}/{repo}#{pull_number}")
        resp = await self._request(
            "POST",
            f"/repos/{owner}/{repo}/issues/{pull_number}/comments",
            json_data={"body": final_body},
        )
        return resp.json()

    async def create_commit_status(
        self,
        owner: str,
        repo: str,
        sha: str,
        state: str,
        description: str,
        context: str = "api-documentation-copilot",
        target_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Reports commit status (pending, success, failure, error) to GitHub commit.
        Description is safely truncated to 140 characters per GitHub API specification.
        """
        if state not in ("pending", "success", "failure", "error"):
            raise ValueError(f"Invalid commit status state: {state}")

        safe_desc = (description or "")[:140]
        payload: Dict[str, Any] = {
            "state": state,
            "description": safe_desc,
            "context": context,
        }
        if target_url:
            payload["target_url"] = target_url

        resp = await self._request("POST", f"/repos/{owner}/{repo}/statuses/{sha}", json_data=payload)
        return resp.json()

    async def get_commit(self, owner: str, repo: str, commit_sha: str) -> Dict[str, Any]:
        """Retrieves commit metadata and file changes from GitHub API."""
        resp = await self._request("GET", f"/repos/{owner}/{repo}/commits/{commit_sha}")
        return resp.json()

    async def get_pull_request_reviews(self, owner: str, repo: str, pull_number: int) -> List[Dict[str, Any]]:
        """Retrieves the list of reviews submitted for a pull request."""
        resp = await self._request("GET", f"/repos/{owner}/{repo}/pulls/{pull_number}/reviews")
        return resp.json()

    async def get_org_teams(self, org: str) -> List[Dict[str, Any]]:
        """Lists teams in an organization that the authenticated user has access to."""
        all_teams: List[Dict[str, Any]] = []
        page = 1
        per_page = 100
        while True:
            resp = await self._request("GET", f"/orgs/{org}/teams", params={"page": page, "per_page": per_page})
            batch = resp.json()
            if not batch:
                break
            all_teams.extend(batch)
            if len(batch) < per_page:
                break
            page += 1
        return all_teams

    async def get_team_members(self, org: str, team_slug: str) -> List[Dict[str, Any]]:
        """Lists members of an organization team."""
        all_members: List[Dict[str, Any]] = []
        page = 1
        per_page = 100
        while True:
            resp = await self._request(
                "GET",
                f"/orgs/{org}/teams/{team_slug}/members",
                params={"page": page, "per_page": per_page},
            )
            batch = resp.json()
            if not batch:
                break
            all_members.extend(batch)
            if len(batch) < per_page:
                break
            page += 1
        return all_members

    async def get_codeowners(self, owner: str, repo: str, ref: str = "main") -> Optional[str]:
        """
        Attempts to retrieve CODEOWNERS content from common GitHub locations:
        .github/CODEOWNERS, CODEOWNERS, docs/CODEOWNERS.
        """
        candidate_paths = [".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"]
        for p in candidate_paths:
            content = await self.get_file_content(owner, repo, p, ref=ref)
            if content is not None:
                return content
        return None

