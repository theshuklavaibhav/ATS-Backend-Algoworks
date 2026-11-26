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
    llm_model: str = "claude-haiku-5-5"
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