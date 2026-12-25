"""Application configuration loaded from environment variables via Pydantic Settings."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized runtime settings for Tomato Live API and dispatch worker."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database & Redis
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@db:5432/tomato"
    REDIS_URL: str = "redis://redis:6379/0"

    # Security & Webhooks
    JWT_SECRET: str = "dev-insecure-jwt-secret-change-me"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRY_MINUTES: int = 1440
    WEBHOOK_SECRET: str = "whsec_aiopen_r2_test"
    WEBHOOK_TOLERANCE_SECONDS: int = 300

    # Evaluation hooks
    ENABLE_EVAL_HOOKS: bool = False

    # AI Support (M7)
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"

    # Dispatch & Tracking tuning
    RIDER_OFFLINE_TTL_SECONDS: int = 60
    DISPATCH_OFFER_TTL_SECONDS: int = 30
    DISPATCH_SEARCH_RADIUS_KM: float = 10.0

    # Rate Limiting (Bonus)
    RATE_LIMIT_PER_MIN: int = 10000


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
