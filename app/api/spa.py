"""Serve the built web app (web/dist) from the API process.

One process then serves both the UI and the API: `/assets/*` are
content-hashed build outputs served with a one-year immutable cache, and any
other GET that no API route matched falls back to `index.html` so client-side
routes like `/projects/abc` work on reload. The fallback runs only for 404s
outside `/api`, so it never masks an API error.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response
from starlette.types import Scope

logger = logging.getLogger(__name__)

# Paths that must 404 normally rather than fall back to the app shell.
_NO_FALLBACK_PREFIXES = ("/api", "/assets", "/health", "/docs", "/redoc", "/openapi.json")


class ImmutableStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def _skip_fallback(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in _NO_FALLBACK_PREFIXES)


def mount_spa(app: FastAPI, dist_dir: str | Path) -> bool:
    """Serve the SPA if it has been built. Returns True when mounted."""
    dist = Path(dist_dir).resolve()
    index = dist / "index.html"
    if not index.is_file():
        logger.info("No web build at %s; serving the API only", dist)
        return False

    if (dist / "assets").is_dir():
        app.mount("/assets", ImmutableStaticFiles(directory=dist / "assets"), name="assets")

    @app.exception_handler(StarletteHTTPException)
    async def spa_fallback(request: Request, exc: StarletteHTTPException):
        path = request.url.path
        if exc.status_code != 404 or request.method not in ("GET", "HEAD") or _skip_fallback(path):
            return await http_exception_handler(request, exc)
        candidate = (dist / path.lstrip("/")).resolve()
        if candidate.is_file() and candidate.is_relative_to(dist):
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    logger.info("Serving web app from %s", dist)
    return True
