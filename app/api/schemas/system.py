from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    llm_provider: str
    llm_model: str | None = None
    database_backend: str
    storage_backend: Literal["local", "s3"]
    local_mode: bool
    ephemeral_storage: bool = False
    max_upload_mb: int = 50
    timestamp: str


class Ready(BaseModel):
    status: str
    database: dict[str, Any]
    storage: dict[str, Any]
    timestamp: str


class Metrics(BaseModel):
    metrics: dict[str, Any]
