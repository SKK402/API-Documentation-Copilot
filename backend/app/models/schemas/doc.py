from pydantic import BaseModel
from typing import Optional, List, Any
from datetime import datetime
import uuid


class DocOut(BaseModel):
    id: uuid.UUID
    function_id: uuid.UUID
    content_markdown: str
    raw_json: Optional[Any]
    model_used: str
    token_usage: Optional[Any]
    llm_cost_usd: Optional[float]
    status: str
    version: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True, "protected_namespaces": ()}


class CriticFindingOut(BaseModel):
    id: uuid.UUID
    generated_doc_id: uuid.UUID
    unsupported_claims: List[Any]
    confidence: str
    deterministic_checks_passed: bool
    total_claims: int
    supported_claims_count: int
    created_at: datetime

    model_config = {"from_attributes": True, "protected_namespaces": ()}

