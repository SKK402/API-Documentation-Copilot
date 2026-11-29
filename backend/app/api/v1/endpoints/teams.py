"""
Teams API Endpoints — Team management, GitHub user mapping, repository directory ownership,
CODEOWNERS synchronization, and GitHub organization team sync.

IMPORTANT: Specific routes (e.g. /ownership/rules, /github/orgs/...) MUST be declared
BEFORE wildcard routes (/{team_id}) so FastAPI matches them in the correct order.
"""
from __future__ import annotations

import math
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, delete, func, distinct
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import get_current_active_user
from app.db.session import get_db
from app.models.orm.user import User, UserRole
from app.models.orm.team import Team, TeamMembership, TeamRepositoryOwnership
from app.models.orm.change_event import ChangeEvent, ChangeAttribution
from app.schemas.team import (
    TeamCreate,
    TeamUpdate,
    TeamResponse,
    TeamMemberCreate,
    TeamMemberResponse,
    TeamOwnershipRuleCreate,
    TeamOwnershipRuleResponse,
)
from app.services.team_service import TeamService
from app.services.github_service import GitHubService

router = APIRouter()


# ---------------------------------------------------------------------------
# Collection endpoints (no path params) — MUST come before /{team_id}
# ---------------------------------------------------------------------------

@router.get("", response_model=List[TeamResponse], summary="List all teams")
async def list_teams(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> List[TeamResponse]:
    """Retrieves all registered teams along with member and rule counts."""
    service = TeamService(db)
    teams = await service.get_all_teams()
    results = []
    for t in teams:
        results.append(
            TeamResponse(
                id=t.id,
                name=t.name,
                slug=t.slug,
                description=t.description,
                github_org=t.github_org,
                github_team_slug=t.github_team_slug,
                created_at=t.created_at,
                updated_at=t.updated_at,
                members_count=len(t.members),
                ownership_rules_count=len(t.repository_ownerships),
            )
        )
    return results


@router.post("", response_model=TeamResponse, status_code=status.HTTP_201_CREATED, summary="Create a new team")
async def create_team(
    payload: TeamCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> TeamResponse:
    """Creates a new team."""
    if current_user.role not in (UserRole.ADMIN, UserRole.TECH_LEAD, UserRole.ENGINEER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to create teams",
        )

    service = TeamService(db)
    slug = payload.slug or payload.name.lower().replace(" ", "-").replace("_", "-")
    existing = await service.get_team_by_slug(slug)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Team with slug '{slug}' already exists",
        )

    team = await service.create_team(
        name=payload.name,
        slug=slug,
        description=payload.description,
        github_org=payload.github_org,
        github_team_slug=payload.github_team_slug,
    )
    return TeamResponse(
        id=team.id,
        name=team.name,
        slug=team.slug,
        description=team.description,
        github_org=team.github_org,
        github_team_slug=team.github_team_slug,
        created_at=team.created_at,
        updated_at=team.updated_at,
        members_count=0,
        ownership_rules_count=0,
    )


# ---------------------------------------------------------------------------
# Ownership rules endpoints — BEFORE /{team_id} wildcard
# ---------------------------------------------------------------------------

@router.get("/ownership/rules", response_model=List[TeamOwnershipRuleResponse], summary="List repository ownership rules")
async def list_ownership_rules(
    repository_id: Optional[uuid.UUID] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> List[TeamOwnershipRuleResponse]:
    """Lists path pattern ownership rules."""
    stmt = select(TeamRepositoryOwnership).options(selectinload(TeamRepositoryOwnership.team))
    if repository_id:
        stmt = stmt.where(TeamRepositoryOwnership.repository_id == repository_id)
    stmt = stmt.order_by(TeamRepositoryOwnership.priority.desc())
    res = await db.execute(stmt)
    rules = list(res.scalars().all())

    return [
        TeamOwnershipRuleResponse(
            id=r.id,
            team_id=r.team_id,
            team_name=r.team.name if r.team else None,
            repository_id=r.repository_id,
            path_pattern=r.path_pattern,
            ownership_source=r.ownership_source or "MANUAL_MAPPING",
            priority=r.priority or 0,
            created_at=r.created_at,
        )
        for r in rules
    ]


@router.post("/ownership/rules", response_model=TeamOwnershipRuleResponse, status_code=status.HTTP_201_CREATED, summary="Create ownership rule")
async def create_ownership_rule(
    payload: TeamOwnershipRuleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> TeamOwnershipRuleResponse:
    """Configures a path-to-team ownership mapping (e.g. backend/ -> Backend Team)."""
    if current_user.role not in (UserRole.ADMIN, UserRole.TECH_LEAD, UserRole.ENGINEER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")

    service = TeamService(db)
    team = await service.get_team_by_id(payload.team_id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")

    rule = await service.add_repository_ownership(
        team_id=payload.team_id,
        repository_id=payload.repository_id,
        path_pattern=payload.path_pattern,
        ownership_source=payload.ownership_source,
        priority=payload.priority,
    )
    return TeamOwnershipRuleResponse(
        id=rule.id,
        team_id=rule.team_id,
        team_name=team.name,
        repository_id=rule.repository_id,
        path_pattern=rule.path_pattern,
        ownership_source=rule.ownership_source,
        priority=rule.priority,
        created_at=rule.created_at,
    )


@router.delete("/ownership/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete ownership rule")
async def delete_ownership_rule(
    rule_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Deletes an ownership rule."""
    if current_user.role not in (UserRole.ADMIN, UserRole.TECH_LEAD, UserRole.ENGINEER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")

    stmt = delete(TeamRepositoryOwnership).where(TeamRepositoryOwnership.id == rule_id)
    res = await db.execute(stmt)
    await db.commit()
    if res.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")


@router.post("/ownership/sync-codeowners/{repository_id}", summary="Sync CODEOWNERS file for repository")
async def sync_codeowners(
    repository_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> Dict[str, Any]:
    """Reads CODEOWNERS file from GitHub and configures team repository ownership rules."""
    from app.models.orm.repository import Repository

    stmt = select(Repository).where(Repository.id == repository_id)
    res = await db.execute(stmt)
    repo = res.scalar_one_or_none()
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")

    github_service = GitHubService()
    try:
        owner, repo_name = GitHubService.parse_owner_and_repo(repo.git_url)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    codeowners_content = await github_service.get_codeowners(owner, repo_name, ref=repo.default_branch or "main")
    if not codeowners_content:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No CODEOWNERS file found in repository {owner}/{repo_name}",
        )

    service = TeamService(db)
    rules = await service.sync_codeowners(repository_id, codeowners_content, default_org=owner)
    return {
        "status": "success",
        "repository_id": str(repository_id),
        "rules_created": len(rules),
        "message": f"Successfully synchronized {len(rules)} rules from CODEOWNERS",
    }


# ---------------------------------------------------------------------------
# GitHub org sync endpoint — BEFORE /{team_id} wildcard
# ---------------------------------------------------------------------------

@router.post("/github/orgs/{org}/sync-teams", summary="Sync teams from GitHub organization")
async def sync_github_org_teams(
    org: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> Dict[str, Any]:
    """Retrieves organization teams and members from GitHub API and synchronizes with local database."""
    if current_user.role not in (UserRole.ADMIN, UserRole.TECH_LEAD, UserRole.ENGINEER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")

    github_service = GitHubService()
    service = TeamService(db)
    try:
        synced_teams = await service.sync_github_org_teams(github_service, org)
        return {
            "status": "success",
            "organization": org,
            "teams_synced_count": len(synced_teams),
            "teams": [{"id": str(t.id), "name": t.name, "slug": t.slug} for t in synced_teams],
        }
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to synchronize GitHub organization teams: {exc}",
        )


# ---------------------------------------------------------------------------
# Individual team endpoints — /{team_id} wildcard MUST come AFTER all static paths
# ---------------------------------------------------------------------------

@router.get("/{team_id}", response_model=TeamResponse, summary="Get team details")
async def get_team(
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> TeamResponse:
    """Retrieves details of a specific team."""
    service = TeamService(db)
    team = await service.get_team_by_id(team_id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")

    return TeamResponse(
        id=team.id,
        name=team.name,
        slug=team.slug,
        description=team.description,
        github_org=team.github_org,
        github_team_slug=team.github_team_slug,
        created_at=team.created_at,
        updated_at=team.updated_at,
        members_count=len(team.members),
        ownership_rules_count=len(team.repository_ownerships),
    )


@router.put("/{team_id}", response_model=TeamResponse, summary="Update team")
async def update_team(
    team_id: uuid.UUID,
    payload: TeamUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> TeamResponse:
    """Updates team metadata."""
    if current_user.role not in (UserRole.ADMIN, UserRole.TECH_LEAD):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")

    service = TeamService(db)
    team = await service.get_team_by_id(team_id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")

    if payload.name:
        team.name = payload.name
    if payload.slug:
        team.slug = payload.slug
    if payload.description is not None:
        team.description = payload.description
    if payload.github_org is not None:
        team.github_org = payload.github_org
    if payload.github_team_slug is not None:
        team.github_team_slug = payload.github_team_slug

    await db.commit()
    await db.refresh(team)

    return TeamResponse(
        id=team.id,
        name=team.name,
        slug=team.slug,
        description=team.description,
        github_org=team.github_org,
        github_team_slug=team.github_team_slug,
        created_at=team.created_at,
        updated_at=team.updated_at,
        members_count=len(team.members),
        ownership_rules_count=len(team.repository_ownerships),
    )


@router.delete("/{team_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete team")
async def delete_team(
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Deletes a team. Requires ADMIN role."""
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")

    stmt = delete(Team).where(Team.id == team_id)
    res = await db.execute(stmt)
    await db.commit()
    if res.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")


@router.get("/{team_id}/members", response_model=List[TeamMemberResponse], summary="List team members")
async def list_team_members(
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> List[TeamMemberResponse]:
    """Lists members belonging to a team."""
    service = TeamService(db)
    team = await service.get_team_by_id(team_id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")
    return [TeamMemberResponse.model_validate(m) for m in team.members]


@router.post("/{team_id}/members", response_model=TeamMemberResponse, status_code=status.HTTP_201_CREATED, summary="Add member to team")
async def add_team_member(
    team_id: uuid.UUID,
    payload: TeamMemberCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> TeamMemberResponse:
    """Maps a GitHub username to a team."""
    if current_user.role not in (UserRole.ADMIN, UserRole.TECH_LEAD):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")

    service = TeamService(db)
    team = await service.get_team_by_id(team_id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")

    mem = await service.add_team_member(
        team_id=team_id,
        github_username=payload.github_username,
        user_id=payload.user_id,
        github_user_id=payload.github_user_id,
        display_name=payload.display_name,
        role=payload.role,
        source=payload.source,
    )
    return TeamMemberResponse.model_validate(mem)


@router.delete("/{team_id}/members/{github_username}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove team member")
async def remove_team_member(
    team_id: uuid.UUID,
    github_username: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Removes a user from a team."""
    if current_user.role not in (UserRole.ADMIN, UserRole.TECH_LEAD):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")

    service = TeamService(db)
    success = await service.remove_team_member(team_id, github_username)
    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found in team")


@router.get("/{team_id}/activity", summary="Get activity feed for a team")
async def get_team_activity(
    team_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    sort_by: Optional[str] = Query("created_at"),
    sort_order: Optional[str] = Query("desc"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> Dict[str, Any]:
    """Retrieves change events and affected functions attributed to this team with server-side pagination."""
    service = TeamService(db)
    team = await service.get_team_by_id(team_id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")

    # Count total
    count_stmt = (
        select(func.count(distinct(ChangeEvent.id)))
        .join(ChangeAttribution, ChangeAttribution.change_event_id == ChangeEvent.id)
        .where(ChangeAttribution.primary_team_id == team_id)
    )
    total_res = await db.execute(count_stmt)
    total = total_res.scalar() or 0

    offset = (page - 1) * page_size
    stmt = (
        select(ChangeEvent)
        .join(ChangeAttribution, ChangeAttribution.change_event_id == ChangeEvent.id)
        .where(ChangeAttribution.primary_team_id == team_id)
        .distinct()
        .options(
            selectinload(ChangeEvent.changed_files),
            selectinload(ChangeEvent.attributions),
        )
    )

    # Sorting
    if (sort_order or "desc").lower() == "asc":
        stmt = stmt.order_by(ChangeEvent.created_at.asc())
    else:
        stmt = stmt.order_by(ChangeEvent.created_at.desc())

    stmt = stmt.offset(offset).limit(page_size)
    res = await db.execute(stmt)
    events = list(res.scalars().all())

    items = []
    for ev in events:
        items.append({
            "id": str(ev.id),
            "event_type": ev.event_type,
            "commit_sha": ev.commit_sha,
            "pull_request_number": ev.pull_request_number,
            "pull_request_title": ev.pull_request_title,
            "developer_name": ev.developer_name,
            "github_username": ev.github_username,
            "repository_name": ev.repository_name,
            "commit_timestamp": ev.commit_timestamp.isoformat() if ev.commit_timestamp else None,
            "created_at": ev.created_at.isoformat() if ev.created_at else None,
            "summary": ev.summary,
            "changed_files_count": len(ev.changed_files),
        })

    total_pages = math.ceil(total / page_size) if total > 0 else 0
    has_next = page < total_pages
    has_previous = page > 1 and total > 0

    return {
        "team_id": str(team.id),
        "team_name": team.name,
        "items": items,
        "total": total,
        "total_items": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "has_next": has_next,
        "has_previous": has_previous,
    }
