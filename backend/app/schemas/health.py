from pydantic import BaseModel
from typing import Optional, Dict, Any


class ComponentHealth(BaseModel):
    status: str
    message: Optional[str] = None
    latency_ms: Optional[float] = None


class HealthResponse(BaseModel):
    status: str
    environment: str
    version: str
    database: str
    chromadb: str
    components: Optional[Dict[str, ComponentHealth]] = None
