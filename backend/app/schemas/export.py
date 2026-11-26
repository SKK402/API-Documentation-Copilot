"""
Export schemas — Request models for documentation and verification report exports.
"""
from typing import List, Optional
from pydantic import BaseModel, Field


class ExportMarkdownRequest(BaseModel):
    """Payload for selective or repository-wide Markdown export."""
    repository_id: str = Field(..., description="Target repository ID")
    function_ids: Optional[List[str]] = Field(None, description="Optional subset of function IDs to export")
    include_stale: bool = Field(True, description="Whether to include stale functions in the export")
