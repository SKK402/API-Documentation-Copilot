import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, Integer, Float, ForeignKey, Uuid as UUID
from sqlalchemy.orm import relationship
from app.db.base import Base


class Citation(Base):
    __tablename__ = "citations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    qa_session_id = Column(UUID(as_uuid=True), ForeignKey("qa_sessions.id"), nullable=False, index=True)
    function_id = Column(UUID(as_uuid=True), ForeignKey("functions.id"), nullable=True)
    file_path = Column(String, nullable=False)
    line_start = Column(Integer, nullable=True)
    line_end = Column(Integer, nullable=True)
    relevance_score = Column(Float, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    qa_session = relationship("QASession", back_populates="citations")
    function = relationship("Function")
