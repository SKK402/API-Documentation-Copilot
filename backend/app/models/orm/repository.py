import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, Enum as SAEnum, Integer, Float, ForeignKey, Text, Uuid as UUID
from sqlalchemy.orm import relationship
from app.db.base import Base
import enum


class RepositoryStatus(str, enum.Enum):
    PENDING = "PENDING"
    CLONING = "CLONING"
    PARSING = "PARSING"
    GENERATING = "GENERATING"
    READY = "READY"
    FLAGGED = "FLAGGED"
    ERROR = "ERROR"


class Repository(Base):
    __tablename__ = "repositories"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, nullable=False)
    git_url = Column(String, nullable=False, unique=True)
    description = Column(Text, nullable=True)
    default_branch = Column(String, default="main")
    owner_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    status = Column(SAEnum(RepositoryStatus), nullable=False, default=RepositoryStatus.PENDING)
    function_count = Column(Integer, default=0)
    doc_coverage_pct = Column(Float, default=0.0)
    last_scanned_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    owner = relationship("User", back_populates="repositories")
    functions = relationship("Function", back_populates="repository", cascade="all, delete-orphan")
    qa_sessions = relationship("QASession", back_populates="repository", cascade="all, delete-orphan")
    team_ownerships = relationship("TeamRepositoryOwnership", back_populates="repository", cascade="all, delete-orphan")
    change_events = relationship("ChangeEvent", back_populates="repository", cascade="all, delete-orphan")

