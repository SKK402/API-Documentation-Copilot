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
    GEMINI_API_KEY: Optional[str] = None
    LLM_PROVIDER: str = "gemini"
    LLM_MODEL: str = "gemini-3.8-flash"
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
    CORS_ORIGINS: List[str] = [
        "http://localhost",
        "http://localhost:80",
        "http://localhost:3000",
        "http://localhost:5173",
        "http://localhost:8000",
        "http://127.0.0.1",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:8000",
    ]
    LOG_LEVEL: str = "INFO"
    ENVIRONMENT: str = "development"
    FERNET_KEY: Optional[str] = None

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}

    def validate_credentials(self) -> dict:
        """
        Validates the configuration of essential and optional credentials
        without exposing secret values.
        """
        issues: List[str] = []
        status_map: dict = {}

        # LLM Credential check
        if self.LLM_PROVIDER == "anthropic":
            if not self.ANTHROPIC_API_KEY:
                issues.append("ANTHROPIC_API_KEY is not configured. Live Claude generation is unavailable.")
                status_map["llm_provider"] = "anthropic (KEY MISSING)"
            else:
                status_map["llm_provider"] = "anthropic (CONFIGURED)"
        elif self.LLM_PROVIDER == "openai":
            if not self.OPENAI_API_KEY:
                issues.append("OPENAI_API_KEY is not configured. Live OpenAI generation is unavailable.")
                status_map["llm_provider"] = "openai (KEY MISSING)"
            else:
                status_map["llm_provider"] = "openai (CONFIGURED)"
        elif self.LLM_PROVIDER in ("gemini", "google", "google-gemini"):
            if not self.GEMINI_API_KEY:
                issues.append("GEMINI_API_KEY is not configured. Live Gemini generation is unavailable.")
                status_map["llm_provider"] = f"gemini/{self.LLM_MODEL} (KEY MISSING)"
            else:
                status_map["llm_provider"] = f"gemini/{self.LLM_MODEL} (CONFIGURED)"
        else:
            status_map["llm_provider"] = f"{self.LLM_PROVIDER} (CUSTOM)"

        # GitHub Credential check
        if not self.GITHUB_TOKEN:
            issues.append("GITHUB_TOKEN is not configured. Live PR commenting is disabled; API rate limit is 60 req/hr unauthenticated.")
            status_map["github_token"] = "NOT CONFIGURED (Unauthenticated)"
        else:
            status_map["github_token"] = "CONFIGURED"

        # Secret Key check
        if self.ENVIRONMENT == "production":
            if not self.SECRET_KEY or "change-me" in self.SECRET_KEY.lower():
                issues.append("SECRET_KEY is using a default development placeholder. Must set a secure 32-byte key in production.")
                status_map["secret_key"] = "INSECURE_DEFAULT"
            else:
                status_map["secret_key"] = "CONFIGURED"
        else:
            status_map["secret_key"] = "DEVELOPMENT"

        return {"status": status_map, "issues": issues}


settings = Settings()

