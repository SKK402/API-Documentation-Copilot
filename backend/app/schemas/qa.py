from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime
import uuid


class QARequest(BaseModel):
    question: str
    repository_id: uuid.UUID
    top_k: Optional[int] = 5
    file_filter: Optional[str] = None
    function_filter: Optional[str] = None


class CitationOut(BaseModel):
    file_path: str
    function_id: Optional[uuid.UUID] = None
    function_name: Optional[str] = None
    line_start: Optional[int] = None
    line_end: Optional[int] = None
    relevance_score: Optional[float] = None
    source_excerpt: Optional[str] = None

    model_config = {"from_attributes": True}


class QASessionOut(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    question: str
    answer: str
    retrieval_confidence: Optional[str] = None
    response_time_ms: Optional[float] = None
    model_used: Optional[str] = None
    created_at: datetime
    citations: List[CitationOut] = []

    model_config = {"from_attributes": True, "protected_namespaces": ()}


class QAHistoryResponse(BaseModel):
    items: List[QASessionOut]
    total: int
    page: int
    page_size: int


class IndexStatusOut(BaseModel):
    repository_id: uuid.UUID
    status: str
    indexed_functions_count: int
    total_functions_count: int
    last_indexed_at: Optional[str] = None
    error: Optional[str] = None


class IndexResponseOut(BaseModel):
    repository_id: uuid.UUID
    status: str
    indexed_count: int
    upserted_count: int
    deleted_count: int
    skipped_count: int


class DashboardOut(BaseModel):
    total_functions: int
    avg_confidence: Optional[str] = None
    stale_count: int
    qa_count: int
    doc_coverage_pct: float
    high_confidence_count: int
    medium_confidence_count: int
    low_confidence_count: int
