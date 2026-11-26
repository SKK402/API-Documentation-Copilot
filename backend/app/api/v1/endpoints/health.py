import time
from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import get_db
from app.core.config import settings
from app.services.chroma_service import check_chroma_health

router = APIRouter()


@router.get("", summary="System health check")
async def health_check(db: AsyncSession = Depends(get_db)):
    """
    Comprehensive health check for:
    - FastAPI application status
    - PostgreSQL database connection
    - ChromaDB vector store connection
    """
    health_data = {
        "status": "healthy",
        "environment": settings.ENVIRONMENT,
        "version": "1.0.0",
        "database": "disconnected",
        "chromadb": "disconnected",
        "components": {},
    }

    # 1. Database check
    db_start = time.perf_counter()
    try:
        await db.execute(text("SELECT 1"))
        db_latency = (time.perf_counter() - db_start) * 1000
        health_data["database"] = "connected"
        health_data["components"]["database"] = {
            "status": "up",
            "latency_ms": round(db_latency, 2),
        }
    except Exception as exc:
        health_data["database"] = "disconnected"
        health_data["status"] = "degraded"
        health_data["components"]["database"] = {
            "status": "down",
            "error": str(exc),
        }

    # 2. ChromaDB check
    chroma_res = check_chroma_health()
    if chroma_res.get("status") == "connected":
        health_data["chromadb"] = "connected"
        health_data["components"]["chromadb"] = {
            "status": "up",
            "mode": chroma_res.get("mode"),
        }
    else:
        health_data["chromadb"] = "disconnected"
        health_data["status"] = "degraded"
        health_data["components"]["chromadb"] = {
            "status": "down",
            "error": chroma_res.get("error"),
        }

    status_code = status.HTTP_200_OK if health_data["status"] == "healthy" else status.HTTP_200_OK
    return JSONResponse(status_code=status_code, content=health_data)
