"""
Veridex HTTP API.

Every product endpoint lives under `/api/v1`; `/health` is also exposed at the
root for container health checks. When the web app has been built, the same
process serves it (see app/api/spa.py).
"""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.routers import analyses, datasets, projects, reports, samples, system
from app.api.spa import mount_spa
from app.core.config import get_settings
from app.core.logging_config import configure_logging
from app.core.observability import get_metrics_collector, setup_observability
from app.db.session import init_db
from app.services.runtime import runtime_cache

configure_logging()
logger = logging.getLogger(__name__)

API_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield
    runtime_cache.clear()


def _route_template(request: Request) -> str:
    """`/api/v1/datasets/{dataset_id}` rather than the concrete path, so metrics stay low-cardinality."""
    route = request.scope.get("route")
    template = getattr(route, "path_format", None) or getattr(route, "path", None)
    path = request.url.path
    if template:
        # Routes from included routers can report their path without the mount prefix.
        if path.startswith(API_PREFIX) and not template.startswith(API_PREFIX):
            template = API_PREFIX + template
        return template
    return path if path.startswith("/api") else "(web app)"


def create_app() -> FastAPI:
    settings = get_settings()
    setup_observability(settings)

    app = FastAPI(
        title="Veridex",
        version=__version__,
        summary="Ask questions of tabular data in plain English and get answers you can verify.",
        description="Every answer is backed by a validated, read-only SQL query that you can inspect.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "Content-Disposition"],
    )

    @app.middleware("http")
    async def observability_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        start = time.perf_counter()
        collector = get_metrics_collector()
        log_extra = {"request_id": request_id, "method": request.method, "path": request.url.path}
        try:
            response = await call_next(request)
        except Exception as exc:
            duration_ms = (time.perf_counter() - start) * 1000.0
            collector.record_request(
                path=_route_template(request), method=request.method, status_code=500, latency_ms=duration_ms
            )
            logger.exception(
                "Unhandled error during %s %s",
                request.method,
                request.url.path,
                extra={**log_extra, "duration_ms": round(duration_ms, 2), "error": str(exc)},
            )
            raise
        duration_ms = (time.perf_counter() - start) * 1000.0
        response.headers["X-Request-ID"] = request_id
        collector.record_request(
            path=_route_template(request),
            method=request.method,
            status_code=response.status_code,
            latency_ms=duration_ms,
        )
        logger.info(
            "%s %s %d (%.1f ms)",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
            extra={**log_extra, "status_code": response.status_code, "duration_ms": round(duration_ms, 2)},
        )
        return response

    for router in (system.router, projects.router, datasets.router, samples.router, analyses.router, reports.router):
        app.include_router(router, prefix=API_PREFIX)
    # Container health checks probe the root path.
    app.add_api_route("/health", system.health_check, methods=["GET"], include_in_schema=False)

    mount_spa(app, settings.web_dist_dir)
    return app


app = create_app()
