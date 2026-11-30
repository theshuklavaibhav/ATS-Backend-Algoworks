from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str
    migration_database_url: str | None = None
    db_ssl: bool = False

    jwt_secret: str
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60
    refresh_token_days: int = 7

    llm_provider: str = "claude"
    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    cors_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:3000",
        "http://localhost:5173",
    ]

    max_resumes: int = 20
    max_file_mb: int = 5
    llm_concurrency: int = 4

    render_external_url: str = ""
    keep_alive_enabled: bool | None = None
    keep_alive_url: str = ""
    keep_alive_idle_seconds: int = 720
    keep_alive_check_interval_seconds: int = 60

    @property
    def effective_keep_alive_url(self) -> str:
        return (self.keep_alive_url or self.render_external_url).strip().rstrip("/")

    @property
    def is_keep_alive_enabled(self) -> bool:
        if not self.effective_keep_alive_url:
            return False
        if self.keep_alive_enabled is None:
            return True
        return self.keep_alive_enabled

    @field_validator("keep_alive_enabled", mode="before")
    @classmethod
    def parse_keep_alive_enabled(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: object) -> list[str]:
        if isinstance(v, str):
            origins = v.split(",")
        elif isinstance(v, list):
            origins = [str(origin) for origin in v]
        else:
            return []
        return [cleaned for origin in origins if (cleaned := origin.strip().rstrip("/"))]


settings = Settings()