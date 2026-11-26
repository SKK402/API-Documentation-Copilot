from app.core.config import Settings


def test_settings_defaults():
    settings = Settings()
    assert settings.ALGORITHM == "HS256"
    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES > 0
    assert "http://localhost:3000" in settings.CORS_ORIGINS
    assert settings.CHROMADB_PORT > 0
