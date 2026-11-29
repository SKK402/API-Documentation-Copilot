"""
Repository Ingestion Service — Safe repository retrieval, workspace isolation,
file filtering, and AST parsing orchestration.
"""
from __future__ import annotations

import io
import logging
import os
import re
import shutil
import tarfile
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

import httpx

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.db.repositories.repository_repo import RepositoryRepository
from app.db.repositories.function_repo import FunctionRepository
from app.db.repositories.staleness_repo import StalenessRepository
from app.db.repositories.doc_repo import DocRepository
from app.models.orm.repository import RepositoryStatus
from app.models.orm.function import Function, FunctionStatus
from app.models.orm.generated_doc import DocStatus
from app.services.ast_parser import (
    parse_file,
    FunctionFact,
    format_canonical_signature,
    describe_signature_diff,
)
from app.services.job_manager import job_manager

logger = logging.getLogger(__name__)

# Valid HTTPS git URL regex: ensures protocol is HTTPS and domain/path format is strict
# Prevents command injection, file://, ssh://, git@, etc.
GIT_URL_REGEX = re.compile(
    r"^https://([a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}(/|:)[a-zA-Z0-9_.\-]+/[a-zA-Z0-9_.\-]+(\.git)?/?$"
)

# Skip non-source directories
SKIP_DIRS = {
    "venv", ".venv", "env", ".env", "node_modules", "__pycache__", ".git",
    "build", "dist", ".tox", "site-packages", ".eggs", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".idea", ".vscode",
}

# Max individual file size to parse (10 MB)
MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024


def validate_git_url(url: str) -> bool:
    """Validates that URL is a well-formed HTTPS git URL."""
    if not url or not isinstance(url, str):
        return False
    stripped = url.strip()
    # Reject shell metacharacters and suspicious control sequences
    if any(ch in stripped for ch in [";", "&", "|", "`", "$", " ", "\n", "\r", "\\"]):
        return False
    return bool(GIT_URL_REGEX.match(stripped))


def parse_github_owner_repo(git_url: str) -> Optional[Tuple[str, str]]:
    """Extract (owner, repo_name) from a GitHub/GitLab HTTPS URL."""
    cleaned = git_url.strip().rstrip("/")
    if cleaned.endswith(".git"):
        cleaned = cleaned[:-4]
    parts = cleaned.split("/")
    if len(parts) >= 2:
        return parts[-2], parts[-1]
    return None


def get_directory_size_mb(directory: str) -> float:
    """Calculate total directory size in megabytes."""
    total_bytes = 0
    for root, _, files in os.walk(directory):
        for f in files:
            fp = os.path.join(root, f)
            if not os.path.islink(fp) and os.path.exists(fp):
                total_bytes += os.path.getsize(fp)
    return total_bytes / (1024 * 1024)


def create_workspace(job_id: str) -> str:
    """Creates an isolated temporary workspace directory."""
    base_dir = settings.TEMP_WORKSPACE_DIR
    if base_dir and not os.path.exists(base_dir):
        try:
            os.makedirs(base_dir, exist_ok=True)
        except Exception:
            base_dir = None
    return tempfile.mkdtemp(prefix=f"copilot_scan_{job_id}_", dir=base_dir)


def cleanup_workspace(workspace_dir: str) -> None:
    """Safely removes a temporary workspace directory."""
    if workspace_dir and os.path.exists(workspace_dir):
        try:
            shutil.rmtree(workspace_dir, ignore_errors=True)
            logger.info(f"Cleaned up workspace {workspace_dir}")
        except Exception as exc:
            logger.warning(f"Could not clean workspace {workspace_dir}: {exc}")


def walk_python_files(repo_dir: str) -> Iterator[Path]:
    """
    Recursively discovers Python files (.py) while strictly skipping
    dependency dirs, caches, hidden folders, and oversized files.
    """
    root = Path(repo_dir)
    for path in root.rglob("*.py"):
        parts = set(path.parts)
        if parts.intersection(SKIP_DIRS):
            continue
        if any(part.startswith(".") and part != "." for part in path.parts):
            continue
        try:
            if path.stat().st_size > MAX_FILE_SIZE_BYTES:
                logger.warning(f"Skipping oversized file {path} ({path.stat().st_size} bytes)")
                continue
        except OSError:
            continue
        yield path


def clone_with_git(git_url: str, dest_dir: str, branch: str = "main", timeout: int = 60) -> Tuple[bool, Optional[str]]:
    """Attempt shallow clone using GitPython with fallback to default remote branch."""
    try:
        import git
        logger.info(f"Cloning {git_url} (branch {branch}) to {dest_dir} via GitPython...")
        try:
            git.Repo.clone_from(
                git_url,
                dest_dir,
                branch=branch,
                depth=1,
                single_branch=True,
                kill_after_timeout=timeout,
            )
            return True, None
        except Exception as branch_err:
            logger.warning(f"Branch '{branch}' clone failed ({branch_err}). Retrying without explicit branch...")
            if os.path.exists(dest_dir):
                shutil.rmtree(dest_dir, ignore_errors=True)
                os.makedirs(dest_dir, exist_ok=True)
            git.Repo.clone_from(
                git_url,
                dest_dir,
                depth=1,
                kill_after_timeout=timeout,
            )
            return True, None
    except Exception as exc:
        logger.warning(f"GitPython clone failed ({exc}). Will attempt archive download fallback.")
        return False, str(exc)


def download_github_archive(
    git_url: str, dest_dir: str, branch: str = "main", timeout: int = 30
) -> Tuple[bool, Optional[str]]:
    """
    Safe source retrieval fallback: downloads repository archive from GitHub API/tarball.
    Does not require local git binary installation.
    """
    owner_repo = parse_github_owner_repo(git_url)
    if not owner_repo:
        return False, "Could not extract owner/repo from URL"

    owner, repo = owner_repo
    candidate_branches = [branch]
    if branch == "main" and "master" not in candidate_branches:
        candidate_branches.append("master")
    elif branch == "master" and "main" not in candidate_branches:
        candidate_branches.append("main")

    headers = {"User-Agent": "api-documentation-copilot/1.0"}
    if settings.GITHUB_TOKEN:
        headers["Authorization"] = f"token {settings.GITHUB_TOKEN}"

    for cand_branch in candidate_branches:
        archive_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/{cand_branch}.tar.gz"
        zip_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/{cand_branch}.zip"

        # Try tar.gz or zip
        for download_url, is_zip in [(archive_url, False), (zip_url, True)]:
            try:
                logger.info(f"Downloading repository archive from {download_url}...")
                with httpx.Client(timeout=timeout, follow_redirects=True) as client:
                    resp = client.get(download_url, headers=headers)
                    if resp.status_code == 200:
                        content_bytes = resp.content
                        if is_zip:
                            with zipfile.ZipFile(io.BytesIO(content_bytes)) as z:
                                for member in z.namelist():
                                    if member.startswith("/") or member.startswith("\\") or ".." in member or ":" in member or os.path.isabs(member):
                                        return False, "Malicious archive entry detected"
                                z.extractall(dest_dir)
                        else:
                            with tarfile.open(fileobj=io.BytesIO(content_bytes), mode="r:gz") as tar:
                                for member in tar.getmembers():
                                    if member.name.startswith("/") or member.name.startswith("\\") or ".." in member.name or ":" in member.name or os.path.isabs(member.name):
                                        return False, "Malicious archive entry detected"
                                tar.extractall(dest_dir)

                        # Repositories extracted with a root subfolder; move items up if needed
                        subdirs = [os.path.join(dest_dir, d) for d in os.listdir(dest_dir) if os.path.isdir(os.path.join(dest_dir, d))]
                        if len(subdirs) == 1 and not any(f.endswith(".py") for f in os.listdir(dest_dir)):
                            root_sub = subdirs[0]
                            for item in os.listdir(root_sub):
                                shutil.move(os.path.join(root_sub, item), os.path.join(dest_dir, item))
                            os.rmdir(root_sub)

                        logger.info(f"Successfully retrieved and extracted source to {dest_dir}")
                        return True, None
            except Exception as exc:
                logger.warning(f"Archive download failed from {download_url}: {exc}")

    return False, "Could not retrieve repository source via git clone or archive download"


def retrieve_source(git_url: str, dest_dir: str, branch: str = "main") -> Tuple[bool, Optional[str]]:
    """Retrieves repository source files using git clone or archive fallback."""
    # 1. Try shallow git clone
    success, err = clone_with_git(git_url, dest_dir, branch=branch)
    if success:
        return True, None

    # 2. Try archive download fallback
    return download_github_archive(git_url, dest_dir, branch=branch)


# ---------------------------------------------------------------------------
# Rescan Synchronization & Staleness Detection
# ---------------------------------------------------------------------------

async def synchronize_repository_functions(
    repository_id: str,
    all_facts: List[FunctionFact],
    db: AsyncSession,
) -> Tuple[
    List[Tuple[Function, FunctionFact]],
    List[Tuple[Function, FunctionFact]],
    List[Tuple[Function, FunctionFact]],
    List[Function],
]:
    """
    Synchronizes extracted AST facts against existing database functions:
    1. Unchanged functions (signature_hash matches): line numbers/snippets updated; NO staleness.
    2. Changed functions (signature_hash mismatch): marked STALE, latest doc marked STALE, StalenessFlag created.
    3. Renamed functions (detected via same file and matching parameters/structure): updated, marked STALE, StalenessFlag created.
    4. Newly added functions: created as PENDING.
    5. Removed functions: deleted from ChromaDB and database.
    """
    fn_repo = FunctionRepository(db)
    staleness_repo = StalenessRepository(db)
    doc_repo = DocRepository(db)

    # 1. Retrieve all existing functions for this repository
    existing_functions: List[Function] = await fn_repo.list_by_repo(repository_id, skip=0, limit=100000)

    # Maps for lookup
    existing_by_key = {(fn.file_path, fn.class_name, fn.name): fn for fn in existing_functions}
    facts_by_key = {(fact.file_path, fact.class_name, fact.name): fact for fact in all_facts}

    stale_items: List[Tuple[Function, FunctionFact]] = []
    new_items: List[Tuple[Function, FunctionFact]] = []
    unchanged_items: List[Tuple[Function, FunctionFact]] = []
    removed_functions: List[Function] = []

    unmatched_existing = [fn for k, fn in existing_by_key.items() if k not in facts_by_key]
    unmatched_facts = [fact for k, fact in facts_by_key.items() if k not in existing_by_key]

    # Detect Renamed Functions
    renamed_pairs: List[Tuple[Function, FunctionFact]] = []
    claimed_facts = set()
    claimed_existing = set()

    for old_fn in unmatched_existing:
        for new_fact in unmatched_facts:
            if id(new_fact) in claimed_facts:
                continue
            if old_fn.file_path == new_fact.file_path and old_fn.class_name == new_fact.class_name:
                old_p_names = [
                    p.get("name") if isinstance(p, dict) else getattr(p, "name", "")
                    for p in (old_fn.parameters or [])
                ]
                new_p_names = [p.name for p in new_fact.parameters]
                lines_overlap = not (old_fn.line_end < new_fact.line_start or new_fact.line_end < old_fn.line_start)
                params_match = (old_p_names == new_p_names and len(old_p_names) > 0)
                docstring_match = bool(old_fn.existing_docstring and old_fn.existing_docstring == new_fact.existing_docstring)
                line_proximity = abs(old_fn.line_start - new_fact.line_start) <= 15

                if params_match or lines_overlap or (docstring_match and line_proximity):
                    renamed_pairs.append((old_fn, new_fact))
                    claimed_facts.add(id(new_fact))
                    claimed_existing.add(old_fn.id)
                    break

    # Process renamed functions
    for old_fn, new_fact in renamed_pairs:
        old_sig = format_canonical_signature(old_fn.name, old_fn.parameters or [], old_fn.return_type)
        new_sig = format_canonical_signature(new_fact.name, new_fact.parameters, new_fact.return_type)
        diff_desc = describe_signature_diff(
            old_name=old_fn.name,
            old_parameters=old_fn.parameters or [],
            old_return=old_fn.return_type,
            new_name=new_fact.name,
            new_parameters=new_fact.parameters,
            new_return=new_fact.return_type,
        )
        old_hash = old_fn.signature_hash

        old_fn.name = new_fact.name
        old_fn.signature_hash = new_fact.signature_hash
        old_fn.parameters = [p.to_dict() for p in new_fact.parameters]
        old_fn.return_type = new_fact.return_type
        old_fn.existing_docstring = new_fact.existing_docstring
        old_fn.decorators = new_fact.decorators
        old_fn.line_start = new_fact.line_start
        old_fn.line_end = new_fact.line_end
        old_fn.source_snippet = new_fact.source_snippet
        old_fn.status = FunctionStatus.STALE
        await fn_repo.update(old_fn)

        latest_doc = await doc_repo.get_latest_by_function(str(old_fn.id))
        if latest_doc:
            latest_doc.status = DocStatus.STALE
            await doc_repo.update(latest_doc)

        # Create or update StalenessFlag
        existing_flag = await staleness_repo.get_active_by_function(str(old_fn.id))
        if existing_flag:
            existing_flag.old_signature_hash = old_hash
            existing_flag.new_signature_hash = new_fact.signature_hash
            existing_flag.old_signature = old_sig
            existing_flag.new_signature = new_sig
            existing_flag.change_description = diff_desc
            existing_flag.detected_at = datetime.utcnow()
            await db.flush()
        else:
            await staleness_repo.create(
                function_id=str(old_fn.id),
                old_signature_hash=old_hash,
                new_signature_hash=new_fact.signature_hash,
                old_signature=old_sig,
                new_signature=new_sig,
                change_description=diff_desc,
            )
        stale_items.append((old_fn, new_fact))

    # Process truly removed functions
    for fn in unmatched_existing:
        if fn.id not in claimed_existing:
            removed_functions.append(fn)

    # Process exact matches
    for key, fact in facts_by_key.items():
        if key in existing_by_key:
            existing_fn = existing_by_key[key]
            if existing_fn.signature_hash == fact.signature_hash:
                # UNCHANGED: preserve existing documentation & verification status
                existing_fn.line_start = fact.line_start
                existing_fn.line_end = fact.line_end
                existing_fn.source_snippet = fact.source_snippet
                existing_fn.decorators = fact.decorators
                await fn_repo.update(existing_fn)
                unchanged_items.append((existing_fn, fact))
            else:
                # CHANGED (STALE)
                old_sig = format_canonical_signature(existing_fn.name, existing_fn.parameters or [], existing_fn.return_type)
                new_sig = format_canonical_signature(fact.name, fact.parameters, fact.return_type)
                diff_desc = describe_signature_diff(
                    old_name=existing_fn.name,
                    old_parameters=existing_fn.parameters or [],
                    old_return=existing_fn.return_type,
                    new_name=fact.name,
                    new_parameters=fact.parameters,
                    new_return=fact.return_type,
                )
                old_hash = existing_fn.signature_hash

                existing_fn.signature_hash = fact.signature_hash
                existing_fn.parameters = [p.to_dict() for p in fact.parameters]
                existing_fn.return_type = fact.return_type
                existing_fn.existing_docstring = fact.existing_docstring
                existing_fn.decorators = fact.decorators
                existing_fn.line_start = fact.line_start
                existing_fn.line_end = fact.line_end
                existing_fn.source_snippet = fact.source_snippet
                existing_fn.status = FunctionStatus.STALE
                await fn_repo.update(existing_fn)

                latest_doc = await doc_repo.get_latest_by_function(str(existing_fn.id))
                if latest_doc:
                    latest_doc.status = DocStatus.STALE
                    await doc_repo.update(latest_doc)

                # Create or update StalenessFlag
                existing_flag = await staleness_repo.get_active_by_function(str(existing_fn.id))
                if existing_flag:
                    existing_flag.old_signature_hash = old_hash
                    existing_flag.new_signature_hash = fact.signature_hash
                    existing_flag.old_signature = old_sig
                    existing_flag.new_signature = new_sig
                    existing_flag.change_description = diff_desc
                    existing_flag.detected_at = datetime.utcnow()
                    await db.flush()
                else:
                    await staleness_repo.create(
                        function_id=str(existing_fn.id),
                        old_signature_hash=old_hash,
                        new_signature_hash=fact.signature_hash,
                        old_signature=old_sig,
                        new_signature=new_sig,
                        change_description=diff_desc,
                    )
                stale_items.append((existing_fn, fact))
        else:
            if id(fact) not in claimed_facts:
                # NEW FUNCTION
                new_fn = await fn_repo.upsert(
                    repository_id=repository_id,
                    name=fact.name,
                    file_path=fact.file_path,
                    class_name=fact.class_name,
                    signature_hash=fact.signature_hash,
                    parameters=[p.to_dict() for p in fact.parameters],
                    return_type=fact.return_type,
                    existing_docstring=fact.existing_docstring,
                    decorators=fact.decorators,
                    line_start=fact.line_start,
                    line_end=fact.line_end,
                    is_async=fact.is_async,
                    is_method=fact.is_method,
                    source_snippet=fact.source_snippet,
                    status=FunctionStatus.PENDING,
                )
                new_items.append((new_fn, fact))

    # Clean up removed functions: delete ChromaDB vector and DB record
    if removed_functions:
        try:
            from app.services.chroma_service import delete_functions
            delete_functions([str(fn.id) for fn in removed_functions])
        except Exception as exc:
            logger.warning(f"Chroma delete failed for removed functions: {exc}")

        for fn in removed_functions:
            await fn_repo.delete(fn)

    return stale_items, new_items, unchanged_items, removed_functions


# ---------------------------------------------------------------------------
# Background Ingestion & Scan Orchestrator
# ---------------------------------------------------------------------------

async def execute_scan_task(job_id: str, repository_id: str) -> None:
    """
    Executes complete repository ingestion & AST extraction lifecycle:
    1. Clone/retrieve code safely into isolated workspace.
    2. Enforce repository size limit.
    3. Discover Python files.
    4. Parse Python functions deterministically via Tree-Sitter AST.
    5. Persist extracted Function facts in PostgreSQL.
    6. Update repository metrics and clean workspace.
    """
    async with AsyncSessionLocal() as db:
        repo_repo = RepositoryRepository(db)
        fn_repo = FunctionRepository(db)

        repository = await repo_repo.get_by_id(repository_id)
        if not repository:
            job_manager.update_job(job_id, status="FAILED", error="Repository not found in database")
            return

        workspace = create_workspace(job_id)
        try:
            job_manager.update_job(job_id, status="IN_PROGRESS", progress="Retrieving repository source...")
            repository.status = RepositoryStatus.CLONING
            await repo_repo.update(repository)
            await db.commit()

            # Retrieve source code
            success, err_msg = retrieve_source(repository.git_url, workspace, repository.default_branch)
            if not success:
                raise ValueError(err_msg or "Failed to clone or retrieve repository source code")

            # Check size limits
            job_manager.update_job(job_id, status="IN_PROGRESS", progress="Validating repository size limits...")
            size_mb = get_directory_size_mb(workspace)
            if size_mb > settings.MAX_REPO_SIZE_MB:
                raise ValueError(
                    f"Repository size ({size_mb:.1f} MB) exceeds maximum allowed limit of {settings.MAX_REPO_SIZE_MB} MB"
                )

            # Discover Python files
            job_manager.update_job(job_id, status="IN_PROGRESS", progress="Discovering Python source files...")
            py_files = list(walk_python_files(workspace))
            total_files = len(py_files)
            logger.info(f"Discovered {total_files} Python source files in {repository.name}")

            repository.status = RepositoryStatus.PARSING
            await repo_repo.update(repository)
            await db.commit()

            # Parse AST facts for each file
            all_facts: List[FunctionFact] = []
            for idx, py_file in enumerate(py_files):
                rel_path = str(py_file.relative_to(workspace)).replace("\\", "/")
                job_manager.update_job(
                    job_id,
                    status="IN_PROGRESS",
                    progress=f"Parsing AST ({idx + 1}/{total_files} files): {rel_path}",
                )
                try:
                    with open(py_file, "r", encoding="utf-8", errors="replace") as f:
                        source = f.read()
                    facts = parse_file(rel_path, source)
                    all_facts.extend(facts)
                except Exception as ex:
                    logger.warning(f"Error parsing file {rel_path}: {ex}")

            # Synchronize functions & detect staleness
            job_manager.update_job(
                job_id,
                status="IN_PROGRESS",
                progress=f"Synchronizing {len(all_facts)} function facts and analyzing staleness...",
            )
            stale_items, new_items, unchanged_items, removed_fns = await synchronize_repository_functions(
                repository_id=str(repository.id),
                all_facts=all_facts,
                db=db,
            )
            await db.commit()

            # Selective documentation regeneration:
            # Only regenerate documentation for changed (stale) functions and new functions.
            # Unchanged functions are NOT regenerated!
            if settings.GENERATE_DOCS_ON_SCAN and (stale_items or new_items):
                regen_targets = stale_items + new_items
                total_regen = len(regen_targets)
                job_manager.update_job(
                    job_id,
                    status="IN_PROGRESS",
                    progress=f"Selectively generating docs for {total_regen} affected function(s)...",
                )
                try:
                    from app.services.doc_generator import DocGenerator
                    generator = DocGenerator()
                    for idx, (fn_record, fact) in enumerate(regen_targets):
                        try:
                            job_manager.update_job(
                                job_id,
                                status="IN_PROGRESS",
                                progress=f"Generating documentation ({idx + 1}/{total_regen}): {fn_record.name}",
                            )
                            await generator.generate_and_save(
                                fact=fact,
                                function_id=str(fn_record.id),
                                db=db,
                                run_critic=True,
                            )
                            await db.commit()
                        except Exception as exc:
                            logger.error(f"Doc generation failed for {fn_record.name}: {exc}")
                            await db.rollback()
                            # Preserve previous documentation and keep function in STALE/ERROR
                            fn_check = await fn_repo.get_by_id(str(fn_record.id))
                            if fn_check and fn_check.status != FunctionStatus.STALE:
                                fn_check.status = FunctionStatus.ERROR
                                await fn_repo.update(fn_check)
                                await db.commit()
                except Exception as gen_exc:
                    logger.warning(f"Documentation generation encountered issues: {gen_exc}")

            # Mark repository READY
            repository.status = RepositoryStatus.READY
            repository.function_count = len(all_facts)
            repository.last_scanned_at = datetime.utcnow()
            await repo_repo.update(repository)
            await db.commit()

            # Index function facts into ChromaDB vector storage
            try:
                from app.services.chroma_service import FunctionChunk, index_function_chunks
                chunks = []
                for fact in all_facts:
                    chunks.append(
                        FunctionChunk(
                            repository_id=str(repository.id),
                            function_id=str(fact.signature_hash),
                            function_name=fact.name,
                            class_name=fact.class_name,
                            file_path=fact.file_path,
                            source_code=fact.source_snippet or "",
                            start_line=fact.line_start,
                            end_line=fact.line_end,
                            signature_hash=fact.signature_hash,
                            parameters=[p.to_dict() for p in fact.parameters],
                            return_type=fact.return_type,
                            decorators=fact.decorators,
                            is_async=fact.is_async,
                            is_method=fact.is_method,
                            calls=fact.calls,
                            existing_docstring=fact.existing_docstring,
                        )
                    )
                index_function_chunks(str(repository.id), chunks, incremental=True)
                logger.info(f"Automatically vector-indexed {len(chunks)} functions for {repository.name}")
            except Exception as index_exc:
                logger.warning(f"Vector indexing during scan encountered warning: {index_exc}")

            job_manager.update_job(
                job_id,
                status="COMPLETED",
                progress=f"Scan complete. Parsed {len(all_facts)} functions from {total_files} Python files.",
            )
            logger.info(f"Scan job {job_id} successfully completed for repository {repository.name}")

        except Exception as exc:
            logger.error(f"Scan job {job_id} failed for repository {repository.id}: {exc}", exc_info=True)
            repository.status = RepositoryStatus.ERROR
            await repo_repo.update(repository)
            await db.commit()
            job_manager.update_job(
                job_id,
                status="FAILED",
                progress="Scan failed",
                error=str(exc),
            )
        finally:
            cleanup_workspace(workspace)
