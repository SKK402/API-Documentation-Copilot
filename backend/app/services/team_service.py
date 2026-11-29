"""
Team Service — Team ownership management, CODEOWNERS parsing and synchronization,
GitHub team sync, and reliable multi-source developer and change attribution.
"""
from __future__ import annotations

import fnmatch
import logging
import uuid
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.orm.team import Team, TeamMembership, TeamRepositoryOwnership
from app.models.orm.change_event import ChangeAttribution, TeamAttributionAudit
from app.services.codeowners_parser import CodeownersParser
from app.services.github_service import GitHubService, GitHubError

logger = logging.getLogger(__name__)

UNIDENTIFIED_TEAM_NAME = "Team not identified"


class TeamService:
    """Handles team management, ownership resolution, and developer attribution."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_all_teams(self) -> List[Team]:
        """Retrieves all registered teams."""
        stmt = (
            select(Team)
            .options(selectinload(Team.members), selectinload(Team.repository_ownerships))
            .order_by(Team.name)
        )
        res = await self.db.execute(stmt)
        return list(res.scalars().all())

    async def get_team_by_id(self, team_id: uuid.UUID) -> Optional[Team]:
        """Retrieves team by ID."""
        stmt = (
            select(Team)
            .where(Team.id == team_id)
            .options(selectinload(Team.members), selectinload(Team.repository_ownerships))
        )
        res = await self.db.execute(stmt)
        return res.scalar_one_or_none()

    async def get_team_by_slug(self, slug: str) -> Optional[Team]:
        """Retrieves team by unique slug."""
        stmt = (
            select(Team)
            .where(Team.slug == slug)
            .options(selectinload(Team.members), selectinload(Team.repository_ownerships))
        )
        res = await self.db.execute(stmt)
        return res.scalar_one_or_none()

    async def create_team(
        self,
        name: str,
        slug: Optional[str] = None,
        description: Optional[str] = None,
        github_org: Optional[str] = None,
        github_team_slug: Optional[str] = None,
    ) -> Team:
        """Creates a new team."""
        team_slug = slug or name.lower().replace(" ", "-").replace("_", "-")
        team = Team(
            name=name,
            slug=team_slug,
            description=description,
            github_org=github_org,
            github_team_slug=github_team_slug,
        )
        self.db.add(team)
        await self.db.commit()
        await self.db.refresh(team)
        return team

    async def add_team_member(
        self,
        team_id: uuid.UUID,
        github_username: str,
        user_id: Optional[uuid.UUID] = None,
        github_user_id: Optional[str] = None,
        display_name: Optional[str] = None,
        role: str = "MEMBER",
        source: str = "MANUAL",
    ) -> TeamMembership:
        """Adds or updates a team membership for a GitHub user."""
        stmt = select(TeamMembership).where(
            TeamMembership.team_id == team_id,
            TeamMembership.github_username == github_username.lower().lstrip("@"),
        )
        res = await self.db.execute(stmt)
        existing = res.scalar_one_or_none()
        if existing:
            if user_id:
                existing.user_id = user_id
            if github_user_id:
                existing.github_user_id = str(github_user_id)
            if display_name:
                existing.display_name = display_name
            existing.role = role
            existing.source = source
            await self.db.commit()
            await self.db.refresh(existing)
            return existing

        membership = TeamMembership(
            team_id=team_id,
            user_id=user_id,
            github_username=github_username.lower().lstrip("@"),
            github_user_id=str(github_user_id) if github_user_id else None,
            display_name=display_name,
            role=role,
            source=source,
        )
        self.db.add(membership)
        await self.db.commit()
        await self.db.refresh(membership)
        return membership

    async def remove_team_member(self, team_id: uuid.UUID, github_username: str) -> bool:
        """Removes a user from a team."""
        stmt = delete(TeamMembership).where(
            TeamMembership.team_id == team_id,
            TeamMembership.github_username == github_username.lower().lstrip("@"),
        )
        res = await self.db.execute(stmt)
        await self.db.commit()
        return res.rowcount > 0

    async def add_repository_ownership(
        self,
        team_id: uuid.UUID,
        repository_id: uuid.UUID,
        path_pattern: str,
        ownership_source: str = "MANUAL_MAPPING",
        priority: int = 0,
    ) -> TeamRepositoryOwnership:
        """Configures path-to-team ownership mapping."""
        # Normalize pattern
        pattern = path_pattern.strip()
        stmt = select(TeamRepositoryOwnership).where(
            TeamRepositoryOwnership.team_id == team_id,
            TeamRepositoryOwnership.repository_id == repository_id,
            TeamRepositoryOwnership.path_pattern == pattern,
        )
        res = await self.db.execute(stmt)
        existing = res.scalar_one_or_none()
        if existing:
            existing.ownership_source = ownership_source
            existing.priority = priority
            await self.db.commit()
            await self.db.refresh(existing)
            return existing

        ownership = TeamRepositoryOwnership(
            team_id=team_id,
            repository_id=repository_id,
            path_pattern=pattern,
            ownership_source=ownership_source,
            priority=priority,
        )
        self.db.add(ownership)
        await self.db.commit()
        await self.db.refresh(ownership)
        return ownership

    async def get_ownership_rules_for_repo(self, repository_id: uuid.UUID) -> List[TeamRepositoryOwnership]:
        """Retrieves all ownership path rules configured for a repository."""
        stmt = (
            select(TeamRepositoryOwnership)
            .where(TeamRepositoryOwnership.repository_id == repository_id)
            .options(selectinload(TeamRepositoryOwnership.team))
            .order_by(TeamRepositoryOwnership.priority.desc())
        )
        res = await self.db.execute(stmt)
        return list(res.scalars().all())

    async def sync_codeowners(
        self,
        repository_id: uuid.UUID,
        codeowners_content: str,
        default_org: Optional[str] = None,
    ) -> List[TeamRepositoryOwnership]:
        """
        Parses a CODEOWNERS file and synchronizes repository path rules with registered teams.
        """
        parser = CodeownersParser(codeowners_content)
        created_rules: List[TeamRepositoryOwnership] = []

        all_teams = await self.get_all_teams()
        team_by_slug = {t.slug.lower(): t for t in all_teams}
        team_by_name = {t.name.lower(): t for t in all_teams}
        team_by_gh_slug = {t.github_team_slug.lower(): t for t in all_teams if t.github_team_slug}

        for rule in parser.rules:
            for owner in rule.owners:
                owner_clean = owner.lstrip("@").lower()
                target_team: Optional[Team] = None

                # Check if format is org/team-slug
                if "/" in owner_clean:
                    _, tslug = owner_clean.split("/", 1)
                    target_team = team_by_gh_slug.get(tslug) or team_by_slug.get(tslug)
                else:
                    target_team = (
                        team_by_gh_slug.get(owner_clean)
                        or team_by_slug.get(owner_clean)
                        or team_by_name.get(owner_clean)
                    )

                if target_team:
                    ownership = await self.add_repository_ownership(
                        team_id=target_team.id,
                        repository_id=repository_id,
                        path_pattern=rule.pattern,
                        ownership_source="CODEOWNERS",
                        priority=10 + rule.line_number,  # later rules in CODEOWNERS take higher priority
                    )
                    created_rules.append(ownership)

        return created_rules

    async def sync_github_org_teams(
        self,
        github_service: GitHubService,
        org: str,
    ) -> List[Team]:
        """
        Synchronizes teams and members from a GitHub organization via the GitHub API.
        """
        teams_data = await github_service.get_org_teams(org)
        synced_teams: List[Team] = []

        for gh_team in teams_data:
            name = gh_team.get("name")
            slug = gh_team.get("slug")
            description = gh_team.get("description")
            if not name or not slug:
                continue

            existing = await self.get_team_by_slug(slug)
            if not existing:
                existing = await self.create_team(
                    name=name,
                    slug=slug,
                    description=description,
                    github_org=org,
                    github_team_slug=slug,
                )
            else:
                existing.github_org = org
                existing.github_team_slug = slug
                if description:
                    existing.description = description
                await self.db.commit()

            # Retrieve team members
            try:
                members_data = await github_service.get_team_members(org, slug)
                for mem in members_data:
                    gh_username = mem.get("login")
                    gh_user_id = mem.get("id")
                    if gh_username:
                        await self.add_team_member(
                            team_id=existing.id,
                            github_username=gh_username,
                            github_user_id=str(gh_user_id) if gh_user_id else None,
                            source="GITHUB_SYNC",
                        )
            except Exception as exc:
                logger.warning(f"Could not sync members for team {slug}: {exc}")

            synced_teams.append(existing)

        return synced_teams

    async def resolve_attribution(
        self,
        repository_id: uuid.UUID,
        file_path: str,
        developer_username: Optional[str] = None,
        committer_username: Optional[str] = None,
        reviewer_usernames: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Resolves team attribution for a file path and developer according to reliable sources:
        1. GitHub organization team membership (if username is in a team with repo ownership).
        2. GitHub CODEOWNERS / Path ownership rules for the file.
        3. Configured GitHub username-to-team mapping.
        
        Strict rules:
        - Never guess from email, person's name or code changes.
        - If team ownership cannot be established, returns 'Team not identified'.
        - Identifies primary team and any additional affected teams.
        """
        norm_path = file_path.replace("\\", "/").strip("/")
        dev_user = developer_username.lower().lstrip("@") if developer_username else None

        # 1. Check path-based ownership rules (CODEOWNERS & Manual Repo Path Rules)
        path_rules = await self.get_ownership_rules_for_repo(repository_id)
        matching_teams: List[Tuple[Team, str, int]] = []  # (team, source, priority)

        for rule in path_rules:
            pat = rule.path_pattern.strip()
            # Match pattern against norm_path
            matched = False
            pat_clean = pat.lstrip("/")
            if pat_clean.endswith("/"):
                dir_pat = pat_clean.rstrip("/")
                if norm_path == dir_pat or norm_path.startswith(dir_pat + "/"):
                    matched = True
            elif "/" in pat_clean:
                matched = fnmatch.fnmatch(norm_path, pat_clean) or fnmatch.fnmatch(norm_path, f"*/{pat_clean}")
            else:
                matched = fnmatch.fnmatch(norm_path, pat_clean) or fnmatch.fnmatch(norm_path.split("/")[-1], pat_clean)

            if matched and rule.team:
                source = rule.ownership_source or "REPO_PATH_RULE"
                matching_teams.append((rule.team, source, rule.priority))

        # Sort matching teams by priority descending
        matching_teams.sort(key=lambda x: x[2], reverse=True)

        primary_team: Optional[Team] = None
        source_used: str = "UNIDENTIFIED"
        confidence: str = "UNIDENTIFIED"
        additional_teams: List[Team] = []

        if matching_teams:
            primary_team = matching_teams[0][0]
            source_used = matching_teams[0][1]
            confidence = "HIGH" if source_used == "CODEOWNERS" else "MEDIUM"
            # Any distinct additional teams
            seen_ids = {primary_team.id}
            for t, _, _ in matching_teams[1:]:
                if t.id not in seen_ids:
                    seen_ids.add(t.id)
                    additional_teams.append(t)

        # 2. Check Developer's Configured Team Membership
        dev_teams: List[Team] = []
        if dev_user:
            stmt = (
                select(Team)
                .join(TeamMembership, TeamMembership.team_id == Team.id)
                .where(TeamMembership.github_username == dev_user)
            )
            res = await self.db.execute(stmt)
            dev_teams = list(res.scalars().all())

        if primary_team is None:
            # If no path rule matched, see if the developer has a known configured team
            if dev_teams:
                primary_team = dev_teams[0]
                source_used = "USER_TEAM_MAPPING"
                confidence = "MEDIUM"
                for dt in dev_teams[1:]:
                    if dt.id != primary_team.id:
                        additional_teams.append(dt)
        else:
            # If path rule matched, add developer's own team to additional_teams if different
            for dt in dev_teams:
                if dt.id != primary_team.id and dt not in additional_teams:
                    additional_teams.append(dt)

        team_name = primary_team.name if primary_team else UNIDENTIFIED_TEAM_NAME
        additional_names = [t.name for t in additional_teams]
        additional_ids = [str(t.id) for t in additional_teams]

        return {
            "primary_team_id": primary_team.id if primary_team else None,
            "team_name": team_name,
            "additional_team_ids": additional_ids,
            "additional_team_names": additional_names,
            "developer_username": dev_user,
            "committer_username": committer_username,
            "reviewer_usernames": reviewer_usernames or [],
            "ownership_source": source_used,
            "attribution_confidence": confidence,
            "is_manual_override": False,
        }

    async def override_attribution(
        self,
        attribution_id: uuid.UUID,
        new_team_id: Optional[uuid.UUID],
        new_team_name: str,
        changed_by_user_id: Optional[uuid.UUID],
        reason: str,
    ) -> ChangeAttribution:
        """
        Manually overrides a change attribution with an immutable audit trail entry.
        """
        stmt = select(ChangeAttribution).where(ChangeAttribution.id == attribution_id)
        res = await self.db.execute(stmt)
        attr = res.scalar_one_or_none()
        if not attr:
            raise ValueError(f"Change attribution {attribution_id} not found")

        # Record audit log
        audit = TeamAttributionAudit(
            attribution_id=attr.id,
            previous_team_id=attr.primary_team_id,
            previous_team_name=attr.team_name,
            new_team_id=new_team_id,
            new_team_name=new_team_name,
            changed_by_user_id=changed_by_user_id,
            reason=reason,
        )
        self.db.add(audit)

        attr.primary_team_id = new_team_id
        attr.team_name = new_team_name
        attr.ownership_source = "MANUAL_OVERRIDE"
        attr.attribution_confidence = "HIGH"
        attr.is_manual_override = True

        await self.db.commit()
        await self.db.refresh(attr)
        return attr

    async def get_attribution_audit_trail(self, attribution_id: uuid.UUID) -> List[TeamAttributionAudit]:
        """Retrieves audit trail entries for an attribution override."""
        stmt = (
            select(TeamAttributionAudit)
            .where(TeamAttributionAudit.attribution_id == attribution_id)
            .options(selectinload(TeamAttributionAudit.changed_by))
            .order_by(TeamAttributionAudit.timestamp.desc())
        )
        res = await self.db.execute(stmt)
        return list(res.scalars().all())
