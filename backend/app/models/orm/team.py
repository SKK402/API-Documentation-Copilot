import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, Text, ForeignKey, Integer, Uuid as UUID
from sqlalchemy.orm import relationship
from app.db.base import Base


class Team(Base):
    __tablename__ = "teams"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, nullable=False, unique=True, index=True)
    slug = Column(String, nullable=False, unique=True, index=True)
    description = Column(Text, nullable=True)
    github_org = Column(String, nullable=True, index=True)
    github_team_slug = Column(String, nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    members = relationship("TeamMembership", back_populates="team", cascade="all, delete-orphan")
    repository_ownerships = relationship("TeamRepositoryOwnership", back_populates="team", cascade="all, delete-orphan")
    attributions = relationship("ChangeAttribution", back_populates="primary_team")


class TeamMembership(Base):
    __tablename__ = "team_memberships"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    team_id = Column(UUID(as_uuid=True), ForeignKey("teams.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    github_username = Column(String, nullable=False, index=True)
    github_user_id = Column(String, nullable=True)
    display_name = Column(String, nullable=True)
    role = Column(String, default="MEMBER")  # LEAD, MEMBER
    source = Column(String, default="MANUAL")  # GITHUB_SYNC, MANUAL
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    team = relationship("Team", back_populates="members")
    user = relationship("User", back_populates="team_memberships")


class TeamRepositoryOwnership(Base):
    __tablename__ = "team_repository_ownership"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    team_id = Column(UUID(as_uuid=True), ForeignKey("teams.id", ondelete="CASCADE"), nullable=False, index=True)
    repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True)
    path_pattern = Column(String, nullable=False, default="*")
    ownership_source = Column(String, default="MANUAL_MAPPING")  # CODEOWNERS, MANUAL_MAPPING, GITHUB_TEAM
    priority = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    team = relationship("Team", back_populates="repository_ownerships")
    repository = relationship("Repository", back_populates="team_ownerships")
