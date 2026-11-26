from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime
import uuid


class QARequest(BaseModel):
    question: str
    repository_id: uuid.UUID


class CitationOut(BaseModel):
    file_path: str
    line_start: Optional[int]
    line_end: Optional[int]
    relevance_score: Optional[float]


class QASessionOut(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    question: str
    answer: str
    retrieval_confidence: Optional[str]
    response_time_ms: Optional[float]
    model_used: Optional[str]
    created_at: datetime
    citations: List[CitationOut] = []

    model_config = {"from_attributes": True}


class QAHistoryResponse(BaseModel):
    items: List[QASessionOut]
    total: int
    page: int
    page_size: int


class DashboardOut(BaseModel):
    total_functions: int
    avg_confidence: Optional[str]
    stale_count: int
    qa_count: int
    doc_coverage_pct: float
    high_confidence_count: int
    medium_confidence_count: int
    low_confidence_count: int

