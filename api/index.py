"""Vercel entrypoint: exposes the FastAPI application as a single Python function.

The web app is built to static files and served by Vercel's CDN; this function
handles `/api/*` and `/health` (see `vercel.json`).
"""

from app.api.main import app

__all__ = ["app"]
