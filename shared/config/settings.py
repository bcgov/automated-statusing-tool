from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class RedisSettings(BaseSettings):
    redis_host: str = "valkey"
    redis_port: int = 6379
    redis_database: int = 0
    redis_password: SecretStr | None = None

    job_queue: str = "ast_job_queue"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )