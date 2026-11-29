from fastapi import APIRouter
from app.api.v1.endpoints import (
    health,
    auth,
    repositories,
    functions,
    qa,
    jobs,
    staleness,
    users,
    github,
    export,
    analytics,
    teams,
    changes,
)

api_router = APIRouter()

api_router.include_router(health.router, prefix="/health", tags=["health"])
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(repositories.router, prefix="/repositories", tags=["repositories"])
api_router.include_router(functions.router, prefix="/functions", tags=["functions"])
api_router.include_router(qa.router, prefix="/qa", tags=["qa"])
api_router.include_router(jobs.router, prefix="/jobs", tags=["jobs"])
api_router.include_router(staleness.router, prefix="/staleness", tags=["staleness"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(github.router, prefix="/github", tags=["github"])
api_router.include_router(export.router, prefix="/export", tags=["export"])
api_router.include_router(analytics.router, prefix="/analytics", tags=["analytics"])
api_router.include_router(teams.router, prefix="/teams", tags=["teams"])
api_router.include_router(changes.router, prefix="/changes", tags=["changes"])
