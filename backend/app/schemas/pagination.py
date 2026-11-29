from __future__ import annotations

import math
from typing import Generic, List, TypeVar, Any, Dict
from pydantic import BaseModel, Field

T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    """Standardized server-side pagination response envelope."""
    items: List[T] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 10
    total_pages: int = 0
    has_next: bool = False
    has_previous: bool = False


def build_pagination_metadata(
    items: List[Any],
    total: int,
    page: int,
    page_size: int,
) -> Dict[str, Any]:
    """Computes standard pagination metadata ensuring safe boundary behavior."""
    safe_page_size = max(1, min(page_size, 100))
    safe_page = max(1, page)
    total_pages = math.ceil(total / safe_page_size) if total > 0 else 0
    has_next = safe_page < total_pages
    has_previous = safe_page > 1 and (total > 0)

    return {
        "items": items,
        "total": total,
        "page": safe_page,
        "page_size": safe_page_size,
        "total_pages": total_pages,
        "has_next": has_next,
        "has_previous": has_previous,
    }
