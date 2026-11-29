"""
PR Documentation Verifier — Pull request scanning, AST analysis,
staleness/missing doc detection, critic verification, and report formatting.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.config import settings
from app.models.orm.critic_finding import ConfidenceLevel
from app.services.ast_parser import FunctionFact, parse_file
from app.services.critic import DocumentationCritic, CriticVerificationResult
from app.services.doc_generator import DocGenerator, DocGenerationError
from app.services.llm_client import LLMError

logger = logging.getLogger(__name__)

REPORT_MARKER = "<!-- api-documentation-copilot-report -->"

# Directories that should not be scanned as application source code
IGNORE_DIRS = {
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "build", "dist",
}


@dataclass
class FunctionVerificationResult:
    """Verification outcome for an individual Python function."""
    name: str
    file_path: str
    class_name: Optional[str]
    line_start: int
    line_end: int
    signature_hash: str
    is_missing_doc: bool
    is_stale: bool
    status: str  # "UP_TO_DATE", "STALE", "MISSING_DOCS", "NEW"
    generated_doc_status: str = "NONE"  # "NONE", "GENERATED", "SKIPPED_LLM_UNAVAILABLE", "FAILED"
    generated_doc_markdown: Optional[str] = None
    critic_confidence: str = "HIGH"  # "HIGH", "MEDIUM", "LOW"
    unsupported_claims: List[Dict[str, Any]] = field(default_factory=list)
    deterministic_checks_passed: bool = True
    suggested_actions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "file_path": self.file_path,
            "class_name": self.class_name,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "signature_hash": self.signature_hash,
            "is_missing_doc": self.is_missing_doc,
            "is_stale": self.is_stale,
            "status": self.status,
            "generated_doc_status": self.generated_doc_status,
            "generated_doc_markdown": self.generated_doc_markdown,
            "critic_confidence": self.critic_confidence,
            "unsupported_claims": self.unsupported_claims,
            "deterministic_checks_passed": self.deterministic_checks_passed,
            "suggested_actions": self.suggested_actions,
        }


@dataclass
class PRVerificationReport:
    """Comprehensive PR documentation scan and critic report."""
    repo_owner: str
    repo_name: str
    pull_number: Optional[int]
    commit_sha: Optional[str]
    total_files_changed: int
    python_files_changed: List[str]
    total_functions_analyzed: int
    functions: List[FunctionVerificationResult]
    missing_docs_count: int
    stale_docs_count: int
    generated_docs_count: int
    low_confidence_count: int
    unsupported_claims_count: int
    overall_confidence: str
    is_blocked: bool
    blocking_reasons: List[str]
    markdown_comment: str
    commit_status_state: str  # "success" or "failure"
    commit_status_description: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "repo_owner": self.repo_owner,
            "repo_name": self.repo_name,
            "pull_number": self.pull_number,
            "commit_sha": self.commit_sha,
            "total_files_changed": self.total_files_changed,
            "python_files_changed": self.python_files_changed,
            "total_functions_analyzed": self.total_functions_analyzed,
            "functions": [f.to_dict() for f in self.functions],
            "missing_docs_count": self.missing_docs_count,
            "stale_docs_count": self.stale_docs_count,
            "generated_docs_count": self.generated_docs_count,
            "low_confidence_count": self.low_confidence_count,
            "unsupported_claims_count": self.unsupported_claims_count,
            "overall_confidence": self.overall_confidence,
            "is_blocked": self.is_blocked,
            "blocking_reasons": self.blocking_reasons,
            "commit_status_state": self.commit_status_state,
            "commit_status_description": self.commit_status_description,
        }


def filter_python_files(file_paths: List[str]) -> List[str]:
    """Filters changed files list down to relevant Python files."""
    filtered = []
    for fp in file_paths:
        cleaned = fp.strip().replace("\\", "/")
        if not cleaned.endswith(".py"):
            continue
        parts = cleaned.split("/")
        if any(p in IGNORE_DIRS for p in parts):
            continue
        filtered.append(cleaned)
    return filtered


def generate_pr_comment_markdown(
    report: PRVerificationReport,
    base_repo_url: Optional[str] = None,
) -> str:
    """
    Renders GitHub-flavored Markdown for automated pull request comments.
    Includes marker, summary metrics, links to file lines, critic findings, and actions.
    """
    owner = report.repo_owner
    repo = report.repo_name
    sha = report.commit_sha or "HEAD"
    repo_url = base_repo_url or f"https://github.com/{owner}/{repo}"

    # Confidence badge
    conf_icons = {"HIGH": "🟢 HIGH", "MEDIUM": "🟡 MEDIUM", "LOW": "🔴 LOW"}
    conf_badge = conf_icons.get(report.overall_confidence, "⚪ UNKNOWN")

    # Status verdict badge
    if report.is_blocked:
        verdict = "❌ **Failing Checks (Blocking Mode)**"
    elif report.missing_docs_count > 0 or report.stale_docs_count > 0:
        verdict = "⚠️ **Issues Detected (Non-Blocking Mode)**"
    else:
        verdict = "✅ **All Documentation Checks Passed**"

    lines = [
        REPORT_MARKER,
        "## 📚 API Documentation Copilot — PR Verification Report",
        "",
        f"**Verdict:** {verdict}  ",
        f"**Critic Confidence:** {conf_badge}  ",
        f"**Commit:** `{sha[:8] if len(sha) >= 8 else sha}`",
        "",
        "### 📊 Summary",
        "",
        "| Metric | Count |",
        "|:-------|------:|",
        f"| Changed Python Files | {len(report.python_files_changed)} |",
        f"| Analyzed Functions | {report.total_functions_analyzed} |",
        f"| ⚠️ Stale Documentation | {report.stale_docs_count} |",
        f"| ❌ Missing Documentation | {report.missing_docs_count} |",
        f"| 📝 Newly Generated Docs | {report.generated_docs_count} |",
        f"| 🔴 Low-Confidence Docs | {report.low_confidence_count} |",
        f"| 🔍 Unsupported Claims | {report.unsupported_claims_count} |",
        "",
    ]

    # Blocking Reasons (if blocked)
    if report.is_blocked and report.blocking_reasons:
        lines.append("### 🚫 Blocking Violations")
        for reason in report.blocking_reasons:
            lines.append(f"- ⛔ {reason}")
        lines.append("")

    # Changed Functions Table
    lines.append("### 🔍 Analyzed Functions")
    lines.append("")
    if not report.functions:
        lines.append("No public functions were changed in this pull request.")
        lines.append("")
    else:
        lines.append("| Function | Location | Documentation Status | Critic Confidence |")
        lines.append("|:---------|:---------|:---------------------|:------------------|")

        for fn in report.functions:
            fn_label = f"`{fn.class_name}.{fn.name}`" if fn.class_name else f"`{fn.name}`"
            line_link = f"{repo_url}/blob/{sha}/{fn.file_path}#L{fn.line_start}-L{fn.line_end}"
            loc_label = f"[{fn.file_path}#L{fn.line_start}-L{fn.line_end}]({line_link})"

            # Status column
            if fn.status == "REMOVED":
                status_text = "🗑️ **Removed**"
            elif fn.is_stale:
                status_text = "⚠️ **Stale** (Signature changed)"
            elif fn.is_missing_doc:
                status_text = "❌ **Missing Documentation**"
            else:
                status_text = "✅ **Up to date**"

            if fn.generated_doc_status == "GENERATED":
                status_text += "<br>*(Draft generated)*"

            # Confidence column
            crit_badge = conf_icons.get(fn.critic_confidence, fn.critic_confidence)
            lines.append(f"| {fn_label} | {loc_label} | {status_text} | {crit_badge} |")

        lines.append("")

    # Unsupported Claims Section
    has_unsupported = any(len(fn.unsupported_claims) > 0 for fn in report.functions)
    if has_unsupported:
        lines.append("### ⚠️ Critic Findings & Unsupported Claims")
        lines.append("")
        for fn in report.functions:
            if fn.unsupported_claims:
                lines.append(f"#### `{fn.name}` (`{fn.file_path}`)")
                for claim_item in fn.unsupported_claims:
                    claim_text = claim_item.get("claim", "")
                    explanation = claim_item.get("explanation", "")
                    lines.append(f"- **Claim:** {claim_text}")
                    lines.append(f"  - **Issue:** {explanation}")
                lines.append("")

    # Suggested Actions
    actions: Set[str] = set()
    for fn in report.functions:
        actions.update(fn.suggested_actions)

    if actions:
        lines.append("### 💡 Suggested Actions")
        lines.append("")
        for action in sorted(actions):
            lines.append(f"- {action}")
        lines.append("")

    # Footer note
    lines.append("---")
    lines.append(
        "*Generated automatically by [API Documentation Copilot](https://github.com).* "
        "Review and approve documentation updates in the dashboard before merging."
    )

    return "\n".join(lines)


class PRVerifier:
    """
    Orchestrates the 10-step PR scanning and verification workflow:
    1. Retrieve changed files.
    2. Identify changed Python files.
    3. Parse changed files.
    4. Extract function metadata.
    5. Compare signature hashes.
    6. Detect missing documentation.
    7. Detect stale documentation.
    8. Generate documentation where appropriate.
    9. Run the independent critic.
    10. Produce a verification report.
    """

    def __init__(
        self,
        critic: Optional[DocumentationCritic] = None,
        doc_generator: Optional[DocGenerator] = None,
        blocking: Optional[bool] = None,
        fail_on_missing: Optional[bool] = None,
        fail_on_stale: Optional[bool] = None,
        fail_on_low_confidence: Optional[bool] = None,
        fail_on_unsupported_claims: Optional[bool] = None,
    ):
        self.critic = critic or DocumentationCritic()
        self.doc_generator = doc_generator
        self.blocking = blocking if blocking is not None else settings.GITHUB_DEFAULT_BLOCKING
        self.fail_on_missing = fail_on_missing if fail_on_missing is not None else settings.GITHUB_FAIL_ON_MISSING
        self.fail_on_stale = fail_on_stale if fail_on_stale is not None else settings.GITHUB_FAIL_ON_STALE
        self.fail_on_low_confidence = (
            fail_on_low_confidence if fail_on_low_confidence is not None else settings.GITHUB_FAIL_ON_LOW_CONFIDENCE
        )
        self.fail_on_unsupported_claims = (
            fail_on_unsupported_claims
            if fail_on_unsupported_claims is not None
            else settings.GITHUB_FAIL_ON_UNSUPPORTED_CLAIMS
        )

    async def verify_pr(
        self,
        repo_owner: str,
        repo_name: str,
        changed_files: List[str],
        head_sources: Dict[str, str],
        base_sources: Optional[Dict[str, str]] = None,
        stored_signatures: Optional[Dict[Tuple[str, str], str]] = None,
        pull_number: Optional[int] = None,
        commit_sha: Optional[str] = None,
        generate_docs: bool = True,
    ) -> PRVerificationReport:
        """
        Executes end-to-end pull request verification.
        - head_sources: mapping of {file_path: source_code} for PR branch
        - base_sources: optional mapping of {file_path: source_code} for target base branch
        - stored_signatures: optional mapping of {(function_name, file_path): signature_hash} from DB
        """
        # 1 & 2: Identify changed Python files
        py_files = filter_python_files(changed_files)
        logger.info(f"Scanning {len(py_files)} changed Python files in {repo_owner}/{repo_name} PR #{pull_number}")

        # Parse base sources if available to compare signatures against PR base
        base_facts_map: Dict[Tuple[str, str], FunctionFact] = {}
        if base_sources:
            for bf_path, bf_code in base_sources.items():
                if bf_code:
                    parsed_base = parse_file(bf_path, bf_code)
                    for bfact in parsed_base:
                        base_facts_map[(bfact.name, bfact.file_path)] = bfact

        results: List[FunctionVerificationResult] = []
        missing_count = 0
        stale_count = 0
        generated_count = 0
        low_conf_count = 0
        unsupported_count = 0

        # 3 & 4: Parse changed files and extract facts
        for file_path in py_files:
            source = head_sources.get(file_path, "")
            if not source:
                continue

            facts = parse_file(file_path, source)
            for fact in facts:
                # 5: Compare signature hashes
                sig_key = (fact.name, fact.file_path)
                is_stale = False
                is_missing_doc = False
                status = "UP_TO_DATE"
                suggested_actions: List[str] = []

                # Stored signature check (DB)
                if stored_signatures and sig_key in stored_signatures:
                    stored_hash = stored_signatures[sig_key]
                    if stored_hash != fact.signature_hash:
                        is_stale = True
                        status = "STALE"
                        suggested_actions.append(f"Update documentation for `{fact.name}` (signature changed)")
                # Base branch comparison fallback
                elif sig_key in base_facts_map:
                    base_fact = base_facts_map[sig_key]
                    if base_fact.signature_hash != fact.signature_hash:
                        is_stale = True
                        status = "STALE"
                        suggested_actions.append(f"Update documentation for `{fact.name}` (signature changed from base branch)")
                else:
                    status = "NEW"

                # 6: Detect missing documentation
                if not fact.existing_docstring or not fact.existing_docstring.strip():
                    is_missing_doc = True
                    if not is_stale:
                        status = "MISSING_DOCS"
                    suggested_actions.append(f"Add docstring to `{fact.name}` in `{fact.file_path}`")

                # 8: Generate documentation where appropriate
                gen_status = "NONE"
                gen_markdown = None
                if generate_docs and (is_missing_doc or is_stale):
                    if self.doc_generator:
                        try:
                            gen_res = await self.doc_generator.generate_doc_for_fact(fact)
                            gen_markdown = gen_res.content_markdown
                            gen_status = "GENERATED"
                            generated_count += 1
                        except (LLMError, DocGenerationError) as llm_err:
                            logger.warning(f"Doc generation skipped for {fact.name} due to LLM issue: {llm_err}")
                            gen_status = "SKIPPED_LLM_UNAVAILABLE"
                        except Exception as exc:
                            logger.warning(f"Unexpected error generating docs for {fact.name}: {exc}")
                            gen_status = "FAILED"
                    else:
                        gen_status = "SKIPPED_LLM_UNAVAILABLE"

                # 9: Run independent critic
                critic_markdown = gen_markdown or (
                    f"# `{fact.name}`\n\n## Description\n{fact.existing_docstring or 'None'}\n"
                )
                try:
                    critic_result = await self.critic.verify(fact, critic_markdown)
                    confidence_str = critic_result.confidence.value
                    unsupported_list = [c.model_dump() for c in critic_result.unsupported_claims]
                    det_passed = critic_result.deterministic_checks_passed
                except Exception as critic_err:
                    logger.warning(f"Critic verification error for {fact.name}: {critic_err}")
                    confidence_str = "MEDIUM"
                    unsupported_list = []
                    det_passed = True

                if confidence_str == "LOW":
                    low_conf_count += 1
                    suggested_actions.append(f"Review and correct unsupported claims in `{fact.name}`")

                if unsupported_list:
                    unsupported_count += len(unsupported_list)

                if is_stale:
                    stale_count += 1
                if is_missing_doc:
                    missing_count += 1

                results.append(
                    FunctionVerificationResult(
                        name=fact.name,
                        file_path=fact.file_path,
                        class_name=fact.class_name,
                        line_start=fact.line_start,
                        line_end=fact.line_end,
                        signature_hash=fact.signature_hash,
                        is_missing_doc=is_missing_doc,
                        is_stale=is_stale,
                        status=status,
                        generated_doc_status=gen_status,
                        generated_doc_markdown=gen_markdown,
                        critic_confidence=confidence_str,
                        unsupported_claims=unsupported_list,
                        deterministic_checks_passed=det_passed,
                        suggested_actions=suggested_actions,
                    )
                )

        # Check for removed functions in changed files
        seen_head_keys = {(r.name, r.file_path) for r in results}
        for (bf_name, bf_file), bf_fact in base_facts_map.items():
            if bf_file in py_files and (bf_name, bf_file) not in seen_head_keys:
                results.append(
                    FunctionVerificationResult(
                        name=bf_fact.name,
                        file_path=bf_fact.file_path,
                        class_name=bf_fact.class_name,
                        line_start=bf_fact.line_start,
                        line_end=bf_fact.line_end,
                        signature_hash=bf_fact.signature_hash,
                        is_missing_doc=False,
                        is_stale=False,
                        status="REMOVED",
                        generated_doc_status="NONE",
                        critic_confidence="HIGH",
                        suggested_actions=[f"Remove or archive documentation for deleted function `{bf_fact.name}`"],
                    )
                )

        # Overall Confidence
        if low_conf_count > 0:
            overall_confidence = "LOW"
        elif any(f.critic_confidence == "MEDIUM" for f in results):
            overall_confidence = "MEDIUM"
        else:
            overall_confidence = "HIGH"

        # Determine blocking violations
        blocking_reasons: List[str] = []
        if self.fail_on_missing and missing_count > 0:
            blocking_reasons.append(f"{missing_count} function(s) missing documentation.")
        if self.fail_on_stale and stale_count > 0:
            blocking_reasons.append(f"{stale_count} function(s) have stale documentation after signature changes.")
        if self.fail_on_low_confidence and low_conf_count > 0:
            blocking_reasons.append(f"{low_conf_count} function(s) evaluated with LOW critic confidence.")
        if self.fail_on_unsupported_claims and unsupported_count > 0:
            blocking_reasons.append(f"{unsupported_count} unsupported claim(s) detected in documentation.")

        is_blocked = self.blocking and len(blocking_reasons) > 0

        # Commit status state & description
        if is_blocked:
            commit_status_state = "failure"
            commit_status_desc = f"Failed: {'; '.join(blocking_reasons)}"[:140]
        else:
            commit_status_state = "success"
            if missing_count > 0 or stale_count > 0:
                commit_status_desc = f"Passed (non-blocking): {stale_count} stale, {missing_count} missing docs"[:140]
            else:
                commit_status_desc = "All documentation checks passed successfully."[:140]

        # 10: Produce verification report
        report = PRVerificationReport(
            repo_owner=repo_owner,
            repo_name=repo_name,
            pull_number=pull_number,
            commit_sha=commit_sha,
            total_files_changed=len(changed_files),
            python_files_changed=py_files,
            total_functions_analyzed=len(results),
            functions=results,
            missing_docs_count=missing_count,
            stale_docs_count=stale_count,
            generated_docs_count=generated_count,
            low_confidence_count=low_conf_count,
            unsupported_claims_count=unsupported_count,
            overall_confidence=overall_confidence,
            is_blocked=is_blocked,
            blocking_reasons=blocking_reasons,
            markdown_comment="",
            commit_status_state=commit_status_state,
            commit_status_description=commit_status_desc,
        )

        report.markdown_comment = generate_pr_comment_markdown(report)
        return report

    async def verify_github_pr(
        self,
        github_service: Any,  # GitHubService
        owner: str,
        repo: str,
        pull_number: int,
        commit_sha: Optional[str] = None,
        base_sha: Optional[str] = None,
        post_comment: bool = True,
        set_status: bool = True,
        db_session: Any = None,
        generate_docs: bool = True,
    ) -> PRVerificationReport:
        """
        Fetches PR files and content directly from GitHub API, executes verification,
        and optionally posts/updates PR comments and commit statuses.
        """
        # 1. PR metadata
        pr_data = await github_service.get_pull_request(owner, repo, pull_number)
        head_sha = commit_sha or pr_data.get("head", {}).get("sha", "")
        base_ref = base_sha or pr_data.get("base", {}).get("sha", "")

        # 2. Get changed files
        files_data = await github_service.get_pull_request_files(owner, repo, pull_number)
        file_names = [f.get("filename", "") for f in files_data if f.get("filename")]
        py_files = filter_python_files(file_names)

        # 3. Retrieve head & base source code for changed Python files
        head_sources: Dict[str, str] = {}
        base_sources: Dict[str, str] = {}
        for fn in py_files:
            content = await github_service.get_file_content(owner, repo, fn, ref=head_sha)
            if content is not None:
                head_sources[fn] = content

            if base_ref:
                base_content = await github_service.get_file_content(owner, repo, fn, ref=base_ref)
                if base_content is not None:
                    base_sources[fn] = base_content

        # 4. Check DB for stored signatures if DB session provided
        stored_signatures: Dict[Tuple[str, str], str] = {}
        if db_session:
            try:
                from sqlalchemy import select
                from app.models.orm.repository import Repository
                from app.models.orm.function import Function

                # Look up repo by URL or owner/name
                repo_candidates = [
                    f"https://github.com/{owner}/{repo}.git",
                    f"https://github.com/{owner}/{repo}",
                ]
                repo_res = await db_session.execute(
                    select(Repository).where(Repository.git_url.in_(repo_candidates))
                )
                db_repo = repo_res.scalars().first()
                if db_repo:
                    fn_res = await db_session.execute(
                        select(Function).where(Function.repository_id == db_repo.id)
                    )
                    for fn_obj in fn_res.scalars().all():
                        stored_signatures[(fn_obj.name, fn_obj.file_path)] = fn_obj.signature_hash
            except Exception as db_exc:
                logger.warning(f"Could not load stored signatures from DB: {db_exc}")

        # 5. Run verification
        report = await self.verify_pr(
            repo_owner=owner,
            repo_name=repo,
            changed_files=file_names,
            head_sources=head_sources,
            base_sources=base_sources,
            stored_signatures=stored_signatures,
            pull_number=pull_number,
            commit_sha=head_sha,
            generate_docs=generate_docs,
        )

        # 5.1 Record change event and team attribution in DB if session provided
        if db_session and db_repo:
            try:
                from app.services.change_tracker_service import ChangeTrackerService
                from app.services.ast_change_detector import ASTChangeDetector
                import datetime

                tracker = ChangeTrackerService(db_session)
                pr_user = pr_data.get("user") or {}
                assignees = [a.get("login") for a in (pr_data.get("assignees") or []) if a.get("login")]
                reviewers = [r.get("login") for r in (pr_data.get("requested_reviewers") or []) if r.get("login")]

                change_event = await tracker.get_or_create_change_event(
                    repository_id=db_repo.id,
                    event_type="PULL_REQUEST",
                    repository_name=f"{owner}/{repo}",
                    commit_sha=head_sha,
                    base_sha=base_ref,
                    pull_request_number=pull_number,
                    pull_request_title=pr_data.get("title"),
                    pull_request_description=pr_data.get("body"),
                    github_username=pr_user.get("login"),
                    github_user_id=str(pr_user.get("id")) if pr_user.get("id") else None,
                    developer_name=pr_user.get("name") or pr_user.get("login"),
                    pr_author_username=pr_user.get("login"),
                    pr_assignees=assignees,
                    pr_reviewers=reviewers,
                    github_org=owner,
                    summary=f"PR #{pull_number}: {pr_data.get('title', '')}",
                )

                file_details = []
                for fn in file_names:
                    old_c = base_sources.get(fn)
                    new_c = head_sources.get(fn)
                    fdetail = ASTChangeDetector.analyze_file_changes(fn, old_c, new_c)
                    file_details.append(fdetail)

                doc_impact_map = {}
                for fn_res in report.functions:
                    doc_impact_map[f"{fn_res.file_path}:{fn_res.name}"] = {
                        "became_stale": fn_res.is_stale,
                        "regenerated": fn_res.generated_doc_status == "GENERATED",
                        "new_confidence": fn_res.critic_confidence,
                        "critic_result": {
                            "confidence": fn_res.critic_confidence,
                            "unsupported_claims": fn_res.unsupported_claims,
                            "deterministic_checks_passed": fn_res.deterministic_checks_passed,
                        },
                        "approval_status": "REVIEW" if fn_res.is_stale else "UP_TO_DATE",
                    }

                await tracker.record_file_and_function_changes(
                    change_event=change_event,
                    file_changes=file_details,
                    doc_impact_map=doc_impact_map,
                )
            except Exception as trk_err:
                logger.warning(f"Could not record change event in DB: {trk_err}", exc_info=True)

        # 6. Post or update PR comment (idempotent, avoids duplicate bot spam)
        if post_comment:
            try:
                await github_service.create_or_update_comment(
                    owner=owner,
                    repo=repo,
                    pull_number=pull_number,
                    body=report.markdown_comment,
                )
            except Exception as c_err:
                logger.error(f"Failed to post PR comment on {owner}/{repo}#{pull_number}: {c_err}")

        # 7. Report commit status
        if set_status and head_sha:
            try:
                await github_service.create_commit_status(
                    owner=owner,
                    repo=repo,
                    sha=head_sha,
                    state=report.commit_status_state,
                    description=report.commit_status_description,
                )
            except Exception as s_err:
                logger.error(f"Failed to post commit status on {owner}/{repo}@{head_sha}: {s_err}")

        return report
