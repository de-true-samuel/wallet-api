"""Single place where environment variables become typed settings (12-factor config)."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    database_url: str = "postgresql+psycopg://wallet:wallet@localhost:5432/wallet"
    jwt_secret: str = Field(min_length=32)  # required: no default on purpose

    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 7
    idempotency_ttl_hours: int = 24

    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_connect_timeout_seconds: int = 3
    transaction_max_attempts: int = 3  # bounded retry on deadlock / serialization failure

    auth_rate_limit_per_minute: int = 20  # login + refresh, per client IP (in-memory)

    argon2_time_cost: int = 3
    argon2_memory_kib: int = 65536
    argon2_parallelism: int = 4

    log_level: str = "INFO"
    log_json: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
