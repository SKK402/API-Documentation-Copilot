"""
API Rate Limiting — Configures SlowAPI limiter and error handling.
"""
from slowapi import Limiter
from slowapi.util import get_remote_address
from app.core.config import settings

# In testing environment, disable or set extremely high rate limits to prevent test flakiness
is_testing = settings.ENVIRONMENT == "testing"

limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["120/minute"] if not is_testing else ["100000/minute"],
    enabled=not is_testing,
)
