"""
Application configuration.

Implemented with stdlib dataclasses rather than pydantic-settings so the
analysis core (profiler, validator, orchestrator) stays importable without
the web stack. Every field reads from an environment variable and has a safe
default: with no configuration at all the app runs fully offline using the
deterministic `mock` engine, local SQLite and local file storage.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env_bool(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in ("true", "1", "yes")


def _env_list(name: str, default: str) -> list[str]:
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


def _state_dir() -> str:
    """Where local state (metadata DB, stored files) lives by default.

    Serverless platforms such as Vercel only allow writes under /tmp, so the
    default moves there when running on one; everywhere else it is `data/`.
    """
    return "/tmp/veridex" if os.getenv("VERCEL") else "data"


@dataclass(frozen=True)
class Settings:
    """Runtime configuration, populated from environment variables."""

    # ------------------------------------------------------------------ LLM
    # "mock" needs no key and is deterministic; the test suite and the
    # evaluation harness run against it so neither needs network access.
    llm_provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "mock"))
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL") or "claude-sonnet-5-5")
    anthropic_api_key: str | None = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY"))
    groq_api_key: str | None = field(default_factory=lambda: os.getenv("GROQ_API_KEY"))
    gemini_api_key: str | None = field(default_factory=lambda: os.getenv("GEMINI_API_KEY"))
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-2.0-flash"))
    ollama_base_url: str = field(default_factory=lambda: os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"))

    # Optional primary/fallback chain. PRIMARY_LLM_PROVIDER defaults to
    # LLM_PROVIDER, so single-provider setups only ever set LLM_PROVIDER.
    primary_llm_provider: str = field(
        default_factory=lambda: os.getenv("PRIMARY_LLM_PROVIDER") or os.getenv("LLM_PROVIDER", "mock")
    )
    fallback_llm_provider: str = field(default_factory=lambda: os.getenv("FALLBACK_LLM_PROVIDER", ""))

    # ----------------------------------------------------------- data layer
    # Engine used for the per-dataset analytical database ("sqlite" | "duckdb").
    database_backend: str = field(default_factory=lambda: os.getenv("DATABASE_BACKEND", "sqlite"))

    # Metadata database (projects, datasets, analyses, reports).
    # Local: sqlite:///data/veridex_meta.db. Production: postgresql+psycopg2://...
    database_url: str = field(
        default_factory=lambda: os.getenv("DATABASE_URL", f"sqlite:///{_state_dir()}/veridex_meta.db")
    )
    db_pool_size: int = field(default_factory=lambda: int(os.getenv("DB_POOL_SIZE", "10")))
    db_max_overflow: int = field(default_factory=lambda: int(os.getenv("DB_MAX_OVERFLOW", "20")))
    db_pool_recycle: int = field(default_factory=lambda: int(os.getenv("DB_POOL_RECYCLE", "1800")))
    db_pool_timeout: int = field(default_factory=lambda: int(os.getenv("DB_POOL_TIMEOUT", "30")))

    # ------------------------------------------------------------------ AWS
    aws_region: str = field(default_factory=lambda: os.getenv("AWS_REGION", "us-east-1"))
    aws_s3_bucket: str = field(default_factory=lambda: os.getenv("AWS_S3_BUCKET", ""))
    aws_profile: str | None = field(default_factory=lambda: os.getenv("AWS_PROFILE"))
    aws_s3_endpoint_url: str | None = field(default_factory=lambda: os.getenv("AWS_S3_ENDPOINT_URL"))
    # Only used outside AWS. Inside AWS, prefer IAM roles and leave these unset.
    aws_access_key_id: str | None = field(default_factory=lambda: os.getenv("AWS_ACCESS_KEY_ID"))
    aws_secret_access_key: str | None = field(default_factory=lambda: os.getenv("AWS_SECRET_ACCESS_KEY"))

    # LOCAL_MODE=true: local filesystem instead of S3, in-process ingestion
    # instead of the S3 -> Lambda pipeline.
    local_mode: bool = field(default_factory=lambda: _env_bool("LOCAL_MODE", "true"))
    local_storage_root: str = field(default_factory=lambda: os.getenv("LOCAL_STORAGE_ROOT", f"{_state_dir()}/local_s3"))

    # --------------------------------------------------------- safety limits
    max_result_rows: int = field(default_factory=lambda: int(os.getenv("MAX_RESULT_ROWS", "1000")))
    # Vercel rejects function request bodies over 4.5 MB before the app sees
    # them, so the default there stays under that ceiling.
    max_upload_mb: int = field(
        default_factory=lambda: int(os.getenv("MAX_UPLOAD_MB") or ("4" if os.getenv("VERCEL") else "50"))
    )
    max_sql_repair_attempts: int = field(default_factory=lambda: int(os.getenv("MAX_SQL_REPAIR_ATTEMPTS", "2")))

    # ------------------------------------------------------------------- web
    cors_origins: list[str] = field(default_factory=lambda: _env_list("CORS_ORIGINS", "http://localhost:5173"))
    # Built frontend served by the API when present (see app/api/spa.py).
    web_dist_dir: str = field(default_factory=lambda: os.getenv("WEB_DIST_DIR", "web/dist"))

    # --------------------------------------------------------- observability
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    cloudwatch_enabled: bool = field(default_factory=lambda: _env_bool("CLOUDWATCH_ENABLED", "false"))
    cloudwatch_log_group: str = field(default_factory=lambda: os.getenv("CLOUDWATCH_LOG_GROUP", "/veridex/api"))

    @property
    def ephemeral_storage(self) -> bool:
        """True when metadata and files live in a serverless host's scratch space and may vanish."""
        return bool(os.getenv("VERCEL")) and self.database_url.startswith("sqlite")

    @property
    def active_llm_model(self) -> str | None:
        """The model name actually sent to the primary provider, or None for the offline engine."""
        provider = self.primary_llm_provider
        if provider == "mock":
            return None
        if provider == "gemini":
            return self.gemini_model
        if provider == "groq" and (not self.llm_model or "claude" in self.llm_model):
            return "llama-3.3-70b-versatile"
        return self.llm_model


def get_settings() -> Settings:
    return Settings()
