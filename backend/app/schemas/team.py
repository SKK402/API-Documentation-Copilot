from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, ConfigDict


class TeamBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    slug: Optional[str] = None
    description: Optional[str] = None
    github_org: Optional[str] = None
    github_team_slug: Optional[str] = None


class TeamCreate(TeamBase):
    pass


class TeamUpdate(BaseModel):
    name: Optional[str] = None
    slug: Optional[str] = None
    description: Optional[str] = None
    github_org: Optional[str] = None
    github_team_slug: Optional[str] = None


class TeamMemberResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    team_id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    github_username: str
    github_user_id: Optional[str] = None
    display_name: Optional[str] = None
    role: str = "MEMBER"
    source: str = "MANUAL"
    created_at: Optional[datetime] = None


class TeamMemberCreate(BaseModel):
    github_username: str
    user_id: Optional[uuid.UUID] = None
    github_user_id: Optional[str] = None
    display_name: Optional[str] = None
    role: str = "MEMBER"
    source: str = "MANUAL"


class TeamOwnershipRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    team_id: uuid.UUID
    team_name: Optional[str] = None
    repository_id: uuid.UUID
    path_pattern: str
    ownership_source: str = "MANUAL_MAPPING"
    priority: int = 0
    created_at: Optional[datetime] = None


class TeamOwnershipRuleCreate(BaseModel):
    team_id: uuid.UUID
    repository_id: uuid.UUID
    path_pattern: str
    ownership_source: str = "MANUAL_MAPPING"
    priority: int = 0


class TeamResponse(TeamBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    members_count: int = 0
    ownership_rules_count: int = 0
