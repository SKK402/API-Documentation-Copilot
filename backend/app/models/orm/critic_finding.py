import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, Enum as SAEnum, Boolean, Text, ForeignKey, JSON, Integer, Uuid as UUID
from sqlalchemy.orm import relationship
from app.db.base import Base
import enum


class ConfidenceLevel(str, enum.Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class CriticFinding(Base):
    __tablename__ = "critic_findings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    generated_doc_id = Column(UUID(as_uuid=True), ForeignKey("generated_docs.id"), nullable=False, index=True)
    unsupported_claims = Column(JSON, default=list)
    confidence = Column(SAEnum(ConfidenceLevel), nullable=False, default=ConfidenceLevel.MEDIUM)
    deterministic_checks_passed = Column(Boolean, default=True)
    total_claims = Column(Integer, default=0)
    supported_claims_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    generated_doc = relationship("GeneratedDoc", back_populates="critic_findings")

