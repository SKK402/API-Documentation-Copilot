import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, Text, ForeignKey, Float, Uuid as UUID
from sqlalchemy.orm import relationship
from app.db.base import Base


class QASession(Base):
    __tablename__ = "qa_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id"), nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=False)
    retrieval_confidence = Column(String, nullable=True)
    response_time_ms = Column(Float, nullable=True)
    model_used = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    repository = relationship("Repository", back_populates="qa_sessions")
    citations = relationship("Citation", back_populates="qa_session", cascade="all, delete-orphan")

