import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, Boolean, Text, ForeignKey, Uuid as UUID
from sqlalchemy.orm import relationship
from app.db.base import Base


class StalenessFlag(Base):
    __tablename__ = "staleness_flags"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    function_id = Column(UUID(as_uuid=True), ForeignKey("functions.id"), nullable=False, index=True)
    old_signature_hash = Column(String, nullable=True)
    new_signature_hash = Column(String, nullable=False)
    old_signature = Column(Text, nullable=True)
    new_signature = Column(Text, nullable=True)
    change_description = Column(Text, nullable=True)
    is_resolved = Column(Boolean, default=False, index=True)
    override_justification = Column(Text, nullable=True)
    resolved_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    detected_at = Column(DateTime, default=datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)

    function = relationship("Function", back_populates="staleness_flags")
    resolver = relationship("User", foreign_keys=[resolved_by])

