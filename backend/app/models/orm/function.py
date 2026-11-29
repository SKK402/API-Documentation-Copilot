import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, Enum as SAEnum, Integer, Boolean, Text, ForeignKey, JSON, Uuid as UUID
from sqlalchemy.orm import relationship
from app.db.base import Base
import enum


class FunctionStatus(str, enum.Enum):
    PENDING = "PENDING"
    GENERATING = "GENERATING"
    REVIEW = "REVIEW"
    APPROVED = "APPROVED"
    FLAGGED = "FLAGGED"
    STALE = "STALE"
    ERROR = "ERROR"


class Function(Base):
    __tablename__ = "functions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id"), nullable=False, index=True)
    name = Column(String, nullable=False, index=True)
    file_path = Column(String, nullable=False)
    class_name = Column(String, nullable=True)
    signature_hash = Column(String, nullable=False)
    parameters = Column(JSON, default=list)
    return_type = Column(String, nullable=True)
    existing_docstring = Column(Text, nullable=True)
    decorators = Column(JSON, default=list)
    line_start = Column(Integer, nullable=False)
    line_end = Column(Integer, nullable=False)
    is_async = Column(Boolean, default=False)
    is_method = Column(Boolean, default=False)
    source_snippet = Column(Text, nullable=True)
    status = Column(SAEnum(FunctionStatus), nullable=False, default=FunctionStatus.PENDING)
    approved_at = Column(DateTime, nullable=True)
    approved_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    approver = relationship("User", foreign_keys=[approved_by])
    repository = relationship("Repository", back_populates="functions")
    generated_docs = relationship("GeneratedDoc", back_populates="function", cascade="all, delete-orphan")
    staleness_flags = relationship("StalenessFlag", back_populates="function", cascade="all, delete-orphan")
    change_records = relationship("FunctionChangeRecord", back_populates="function")

    @property
    def is_stale(self) -> bool:
        return self.status == FunctionStatus.STALE

