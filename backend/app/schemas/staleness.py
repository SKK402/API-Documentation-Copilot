import uuid
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field


class StalenessOverrideRequest(BaseModel):
    justification: str = Field(..., min_length=5, description="Logged justification for overriding staleness gate")


class StalenessResolveRequest(BaseModel):
    justification: Optional[str] = Field(None, description="Optional resolution note or justification")


class StalenessFlagOut(BaseModel):
    id: uuid.UUID
    function_id: uuid.UUID
    old_signature_hash: Optional[str] = None
    new_signature_hash: str
    old_signature: Optional[str] = None
    new_signature: Optional[str] = None
    change_description: Optional[str] = None
    is_resolved: bool
    override_justification: Optional[str] = None
    resolved_by: Optional[uuid.UUID] = None
    detected_at: datetime
    resolved_at: Optional[datetime] = None
    function_name: Optional[str] = None
    file_path: Optional[str] = None
    repository_id: Optional[uuid.UUID] = None
    function_status: Optional[str] = None
    latest_doc_status: Optional[str] = None
    latest_doc_markdown: Optional[str] = None

    model_config = {"from_attributes": True}


class StaleFunctionItem(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    name: str
    file_path: str
    class_name: Optional[str] = None
    status: str
    old_signature: Optional[str] = None
    new_signature: Optional[str] = None
    old_signature_hash: Optional[str] = None
    new_signature_hash: Optional[str] = None
    change_description: Optional[str] = None
    active_flag_id: Optional[uuid.UUID] = None
    is_resolved: bool = False
    detected_at: Optional[datetime] = None
    latest_doc_markdown: Optional[str] = None
    latest_doc_status: Optional[str] = None

    model_config = {"from_attributes": True}


class StalenessBulkRegenerateResponse(BaseModel):
    repository_id: uuid.UUID
    total_stale: int
    regenerated: int
    failed: int
    details: List[dict] = Field(default_factory=list)
