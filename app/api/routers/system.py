"""Health, readiness and metrics."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import __version__
from app.api.schemas.system import Health, Metrics, Ready
from app.core.config import get_settings
from app.core.observability import get_metrics_collector
from app.db.session import get_db
from app.storage.factory import build_storage_backend_from_settings

logger = logging.getLogger(__name__)

router = APIRouter(tags=["system"])


def _database_backend(url: str) -> str:
    scheme = url.split(":", 1)[0].split("+", 1)[0]
    return "postgresql" if scheme.startswith("postgres") else scheme


@router.get("/health", response_model=Health)
def health_check() -> Health:
    """Liveness: the process is up and configured."""
    settings = get_settings()
    return Health(
        status="ok",
        version=__version__,
        llm_provider=settings.primary_llm_provider,
        llm_model=settings.active_llm_model,
        database_backend=_database_backend(settings.database_url),
        storage_backend="local" if settings.local_mode else "s3",
        local_mode=settings.local_mode,
        ephemeral_storage=settings.ephemeral_storage,
        max_upload_mb=settings.max_upload_mb,
        timestamp=datetime.now(UTC).isoformat(),
    )


@router.get("/ready", response_model=Ready)
def readiness_check(response: Response, db: Session = Depends(get_db)) -> Ready:
    """Readiness: the metadata database and object storage are reachable."""
    settings = get_settings()
    is_ready = True
    db_status: dict[str, Any] = {"status": "connected", "backend": _database_backend(settings.database_url)}
    storage_status: dict[str, Any] = {"status": "connected", "backend": "local" if settings.local_mode else "s3"}

    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        is_ready = False
        db_status = {"status": "unhealthy", "error": str(exc)}
        logger.error("Readiness check DB failure: %s", exc)

    try:
        build_storage_backend_from_settings().object_exists("__health_check__")
    except Exception as exc:
        is_ready = False
        storage_status = {"status": "unhealthy", "error": str(exc)}
        logger.error("Readiness check storage failure: %s", exc)

    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return Ready(
        status="ready" if is_ready else "not_ready",
        database=db_status,
        storage=storage_status,
        timestamp=datetime.now(UTC).isoformat(),
    )


@router.get("/metrics", response_model=Metrics)
def get_metrics() -> Metrics:
    """Request counts, error rate, latency percentiles and SQL repair counts since process start."""
    return Metrics(metrics=get_metrics_collector().get_metrics_summary())
