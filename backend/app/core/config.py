from typing import Optional, List
from pydantic_settings import BaseSettings
from pydantic import field_validator


class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@db:5432/api_copilot"
    SYNC_DATABASE_URL: str = "postgresql://postgres:postgres@db:5432/api_copilot"
    SECRET_KEY: str = "change-me-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    ANTHROPIC_API_KEY: Optional[str] = None
    OPENAI_API_KEY: Optional[str] = None
    LLM_PROVIDER: str = "anthropic"
    LLM_MODEL: str = "claude-3-5-sonnet-20241022"
    LLM_TIMEOUT_SECONDS: float = 10.0
    LLM_MAX_RETRIES: int = 3
    LLM_TEMPERATURE: float = 0.0
    LLM_MAX_TOKENS: int = 2048
    GENERATE_DOCS_ON_SCAN: bool = True
    EMBEDDING_MODEL: str = "all-MiniLM-L6-v2"
    CHROMADB_HOST: str = "chromadb"
    CHROMADB_PORT: int = 8000
    GITHUB_TOKEN: Optional[str] = None
    GITHUB_WEBHOOK_SECRET: Optional[str] = None
    GITHUB_DEFAULT_BLOCKING: bool = False
    GITHUB_FAIL_ON_MISSING: bool = True
    GITHUB_FAIL_ON_STALE: bool = True
    GITHUB_FAIL_ON_LOW_CONFIDENCE: bool = True
    GITHUB_FAIL_ON_UNSUPPORTED_CLAIMS: bool = True
    GITHUB_FAIL_ON_LLM_ERROR: bool = False
    GITHUB_API_BASE_URL: str = "https://api.github.com"
    MAX_REPO_SIZE_MB: int = 500
    TEMP_WORKSPACE_DIR: str = "/tmp/api_copilot_workspaces"
    RATE_LIMIT_PER_MINUTE: int = 60
    CORS_ORIGINS: List[str] = ["http://localhost:3000", "http://localhost:5173", "http://localhost:80"]
    LOG_LEVEL: str = "INFO"
    ENVIRONMENT: str = "development"
    FERNET_KEY: Optional[str] = None

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}


settings = Settings()

