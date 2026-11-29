from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime
import uuid
from app.models.orm.function import FunctionStatus


class ParameterSchema(BaseModel):
    name: str
    type_annotation: Optional[str] = None
    default_value: Optional[str] = None
    is_positional_only: bool = False
    is_keyword_only: bool = False


class FunctionOut(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    name: str
    file_path: str
    class_name: Optional[str]
    signature_hash: str
    parameters: List[dict]
    return_type: Optional[str]
    existing_docstring: Optional[str]
    decorators: List[str]
    line_start: int
    line_end: int
    is_async: bool
    is_method: bool
    source_snippet: Optional[str]
    status: FunctionStatus
    approved_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    latest_doc_markdown: Optional[str] = None
    confidence: Optional[str] = None
    unsupported_claims: Optional[List[dict]] = None
    is_stale: bool = False
    active_flag: Optional[dict] = None
    old_signature: Optional[str] = None
    new_signature: Optional[str] = None
    change_description: Optional[str] = None

    model_config = {"from_attributes": True}


class FunctionStatusPatch(BaseModel):
    status: FunctionStatus


class FunctionListResponse(BaseModel):
    items: List[FunctionOut]
    total: int
    page: int
    page_size: int
    total_pages: int = 0
    has_next: bool = False
    has_previous: bool = False


class FunctionSearchResult(BaseModel):
    id: uuid.UUID
    name: str
    class_name: Optional[str] = None
    signature: str
    repository_id: uuid.UUID
    repository_name: str
    repository_full_name: str
    file_path: str
    line_start: int
    line_end: int
    function_type: str  # "function" | "method" | "async function"
    status: str
    confidence: Optional[str] = None
    last_updated: datetime
    description: Optional[str] = None

    model_config = {"from_attributes": True}


class FunctionSearchResponse(BaseModel):
    items: List[FunctionSearchResult]
    total: int
    page: int
    page_size: int
    total_pages: int = 0
    has_next: bool = False
    has_previous: bool = False
