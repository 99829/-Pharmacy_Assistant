"""App configuration, read from environment variables / backend/.env.

Every setting has a safe default for local development, so the app starts
even before you fill in API keys. Import `get_settings()` wherever you need config.
"""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent  # .../backend


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",  # ignore unknown keys in .env instead of crashing
    )

    # --- App ---
    app_name: str = "PharmaOrder AI"
    app_version: str = "0.1.0"
    app_env: Literal["development", "test", "production"] = "development"
    secret_key: SecretStr = SecretStr("dev-only-insecure-key-change-me")
    # NoDecode: read "a,b" as a plain string so our validator can split it
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]

    # --- Database ---
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'pharma.sqlite').as_posix()}"

    # --- LLM (swappable provider) ---
    llm_provider: str = "groq"
    llm_model: str = "openai/gpt-oss-120b"
    groq_api_key: SecretStr | None = None

    # --- Chat simulator ---
    simulator_webhook_secret: SecretStr = SecretStr("dev-simulator-secret")

    # --- RAG (Phase 5) ---
    chroma_dir: Path = BACKEND_DIR / "chroma_data"
    openfda_api_key: SecretStr | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        """Allow CORS_ORIGINS=http://a.com,http://b.com in .env."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("database_url")
    @classmethod
    def use_psycopg(cls, value: str) -> str:
        """Hosts (Neon, Render) give postgres:// URLs; SQLAlchemy needs the psycopg driver named."""
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix):]
        return value

    @field_validator("groq_api_key", "openfda_api_key", mode="before")
    @classmethod
    def empty_to_none(cls, value: object) -> object:
        """Treat `GROQ_API_KEY=` (empty) as 'not set'."""
        return None if value == "" else value

    @model_validator(mode="after")
    def production_needs_real_secrets(self) -> "Settings":
        """A public deploy with the default key would let anyone forge admin tokens."""
        key = self.secret_key.get_secret_value()
        if self.app_env == "production" and (len(key) < 32 or "change-me" in key or key.startswith("dev-only")):
            raise ValueError("Set SECRET_KEY to a long random value in production")
        return self


@lru_cache
def get_settings() -> Settings:
    """Load settings once and reuse them (cached)."""
    return Settings()
