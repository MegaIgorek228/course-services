"""Application configuration module."""

import functools
from typing import final

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Settings for the FastAPI application."""

    title: str = "Course service title"
    description: str = "Course service description"
    summary: str = "Course service summary"
    version: str = "0.1.0"


@final
class Settings(BaseSettings):
    """Main settings class."""

    app: AppSettings = Field(default_factory=AppSettings)
    database_url: str = "sqlite+aiosqlite:///./course.db"
    redis_url: str = ""
    broker_url: str = "redis://localhost:6379/1"
    cache_enabled: bool = True
    cache_ttl: int = Field(default=60, ge=1)
    rate_limit: int = Field(default=60, ge=0)
    rate_window: int = Field(default=60, ge=1)
    jwt_secret: str = ""
    webhook_secret: str = ""
    webhook_skew: int = Field(default=300, ge=1)
    artifacts_origin: str = ""
    http_timeout: float = Field(default=2, gt=0)
    http_retries: int = Field(default=2, ge=0, le=5)
    http_backoff: float = Field(default=0.05, ge=0)
    http_parallel: int = Field(default=4, ge=1)
    http_threshold: int = Field(default=3, ge=1)
    http_cooldown: float = Field(default=5, gt=0)

    model_config = SettingsConfigDict(
        extra="allow",
        env_file=".env",
        env_nested_delimiter="__",
        env_file_encoding="utf-8",
    )


@functools.lru_cache
def get_settings() -> Settings:
    """Returns the application settings."""
    return Settings()
