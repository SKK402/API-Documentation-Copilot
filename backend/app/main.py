from contextlib import asynccontextmanager
import time
from fastapi import FastAPI, Depends, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging_config import setup_logging, get_logger
from app.db.session import get_db, engine
from app.services.chroma_service import check_chroma_health
from app.api.v1.api import api_router

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    setup_logging()
    logger.info("Starting API Documentation Copilot backend", environment=settings.ENVIRONMENT)
    if settings.ENVIRONMENT != "testing":
        try:
            # Pre-warm ChromaDB client
            chroma_res = check_chroma_health()
            logger.info("ChromaDB initialization status", status=chroma_res.get("status"))
        except Exception as exc:
            logger.warning("ChromaDB pre-initialization warning", error=str(exc))

        try:
            # Ensure default system user exists
            import uuid
            from app.db.session import AsyncSessionLocal
            from app.db.repositories.user_repo import UserRepository
            from app.models.orm.user import UserRole
            from app.core.security import get_password_hash

            async with AsyncSessionLocal() as session:
                user_repo = UserRepository(session)
                system_user = await user_repo.get_by_id("00000000-0000-0000-0000-000000000001")
                if not system_user:
                    await user_repo.create(
                        email="system@api-copilot.internal",
                        hashed_password=get_password_hash("system-admin-default-pass"),
                        full_name="System Administrator",
                        role=UserRole.ADMIN,
                        user_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
                    )
                    await session.commit()
        except Exception as exc:
            logger.debug(f"System user bootstrap notice: {exc}")

    yield

    # Shutdown
    logger.info("Shutting down API Documentation Copilot backend")
    if settings.ENVIRONMENT != "testing":
        await engine.dispose()


app = FastAPI(
    title="API Documentation Copilot",
    description="AI-powered API documentation generator and semantic Q&A copilot.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# Configure CORS
origins = settings.CORS_ORIGINS or ["http://localhost:3000", "http://localhost:5173", "http://localhost:80"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)


@app.get("/", tags=["root"], summary="Root endpoint")
async def root():
    return {
        "app": "API Documentation Copilot",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/health",
        "environment": settings.ENVIRONMENT,
    }


@app.get("/health", tags=["health"], summary="Root health check endpoint")
async def health(db: AsyncSession = Depends(get_db)):
    """
    Health check endpoint used by Docker, Kubernetes, and Nginx.
    Verifies FastAPI operational status, database connectivity, and vector DB.
    """
    health_data = {
        "status": "healthy",
        "environment": settings.ENVIRONMENT,
        "version": "1.0.0",
        "database": "disconnected",
        "chromadb": "disconnected",
    }

    # Verify Database connectivity
    try:
        await db.execute(text("SELECT 1"))
        health_data["database"] = "connected"
    except Exception as exc:
        health_data["database"] = "disconnected"
        health_data["status"] = "degraded"
        health_data["db_error"] = str(exc)

    # Verify ChromaDB connectivity
    chroma_res = check_chroma_health()
    if chroma_res.get("status") == "connected":
        health_data["chromadb"] = "connected"
    else:
        health_data["chromadb"] = "disconnected"
        health_data["status"] = "degraded"
        health_data["chroma_error"] = chroma_res.get("error")

    status_code = status.HTTP_200_OK if health_data["status"] == "healthy" else status.HTTP_200_OK
    return JSONResponse(status_code=status_code, content=health_data)


# Include API v1 router
app.include_router(api_router, prefix="/api/v1")
