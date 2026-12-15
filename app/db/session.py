"""
Database session and connection management.

Supports both SQLite (local development / testing) and PostgreSQL (AWS RDS).
Configured from Settings.database_url (defaults to sqlite:///data/veridex_meta.db).
"""

from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.base import Base

logger = logging.getLogger(__name__)

_engine: Engine | None = None
_SessionFactory: sessionmaker[Session] | None = None


def get_engine(database_url: str | None = None) -> Engine:
    """Get or create the SQLAlchemy engine.

    Configures SQLite with check_same_thread=False and foreign key PRAGMA.
    Configures PostgreSQL with pool_pre_ping=True for resilient connections.
    """
    global _engine
    if _engine is not None and database_url is None:
        return _engine

    url = database_url or get_settings().database_url

    engine_kwargs: dict[str, Any] = {}
    if url.startswith("sqlite"):
        engine_kwargs["connect_args"] = {"check_same_thread": False}

        # Auto-create directory if file-backed SQLite
        if not url.startswith("sqlite:///:memory:"):
            # Format: sqlite:///path/to/db
            path_part = url.replace("sqlite:///", "")
            # If relative path, resolve parent
            parent_dir = Path(path_part).parent
            if parent_dir and not parent_dir.exists():
                parent_dir.mkdir(parents=True, exist_ok=True)

        engine = create_engine(url, **engine_kwargs)

        # Enable foreign key support in SQLite
        @event.listens_for(engine, "connect")
        def set_sqlite_pragma(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    else:
        # PostgreSQL / RDS configuration
        settings = get_settings()
        engine_kwargs["pool_pre_ping"] = True
        engine_kwargs["pool_size"] = settings.db_pool_size
        engine_kwargs["max_overflow"] = settings.db_max_overflow
        engine_kwargs["pool_recycle"] = settings.db_pool_recycle
        engine_kwargs["pool_timeout"] = settings.db_pool_timeout
        engine = create_engine(url, **engine_kwargs)
        logger.info(
            "Created PostgreSQL engine (pool_size=%d, max_overflow=%d, pool_recycle=%ds)",
            settings.db_pool_size,
            settings.db_max_overflow,
            settings.db_pool_recycle,
        )

    if database_url is None:
        _engine = engine

    return engine


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    """Get or create the session factory bound to the engine."""
    global _SessionFactory
    eng = engine or get_engine()
    if _SessionFactory is None or engine is not None:
        factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
        if engine is None:
            _SessionFactory = factory
        return factory
    return _SessionFactory


# Columns added after the initial schema. `create_all` only creates missing
# tables, so a local SQLite file created by an older version would otherwise
# lack these. Production databases are upgraded with Alembic instead.
_ADDITIVE_COLUMNS: dict[str, dict[str, str]] = {
    "analysis_results": {"details_json": "JSON"},
}


def init_db(engine: Engine | None = None) -> None:
    """Create any missing tables (and additive columns) in the metadata database."""
    eng = engine or get_engine()
    import app.db.models  # noqa: F401  (registers models on Base.metadata)

    Base.metadata.create_all(bind=eng)
    _add_missing_columns(eng)
    logger.info("Initialized database tables with bind=%s", eng.url)


def _add_missing_columns(eng: Engine) -> None:
    inspector = inspect(eng)
    for table, columns in _ADDITIVE_COLUMNS.items():
        if not inspector.has_table(table):
            continue
        existing = {c["name"] for c in inspector.get_columns(table)}
        for name, ddl_type in columns.items():
            if name not in existing:
                with eng.begin() as conn:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl_type}"))
                logger.info("Added missing column %s.%s", table, name)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency for obtaining a database session per request."""
    factory = get_session_factory()
    session = factory()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def session_scope(factory: sessionmaker[Session] | None = None) -> Generator[Session, None, None]:
    """Context manager for transactional database operations.

    Automatically commits on normal exit and rolls back on exception.
    """
    fac = factory or get_session_factory()
    session = fac()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
