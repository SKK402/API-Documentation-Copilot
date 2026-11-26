import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, Enum as SAEnum, Float, Text, ForeignKey, JSON, Uuid as UUID
from sqlalchemy.orm import relationship
from app.db.base import Base
import enum


class DocStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    VERIFIED = "VERIFIED"
    READY = "READY"
    REJECTED = "REJECTED"
    STALE = "STALE"


class GeneratedDoc(Base):
    __tablename__ = "generated_docs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    function_id = Column(UUID(as_uuid=True), ForeignKey("functions.id"), nullable=False, index=True)
    content_markdown = Column(Text, nullable=False)
    raw_json = Column(JSON, nullable=True)
    model_used = Column(String, nullable=False)
    token_usage = Column(JSON, nullable=True)
    llm_cost_usd = Column(Float, nullable=True)
    status = Column(SAEnum(DocStatus), nullable=False, default=DocStatus.DRAFT)
    version = Column(String, default="1")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    function = relationship("Function", back_populates="generated_docs")
    critic_findings = relationship("CriticFinding", back_populates="generated_doc", cascade="all, delete-orphan")

