from __future__ import annotations

import tomllib
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

from app import __version__
from app.db.session import init_db


def test_version_matches_pyproject():
    pyproject = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    assert pyproject["project"]["version"] == __version__


def test_init_db_adds_columns_missing_from_older_local_databases(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE analysis_results (id VARCHAR(36) PRIMARY KEY, analysis_run_id VARCHAR(36))"))
    init_db(engine)
    columns = {c["name"] for c in inspect(engine).get_columns("analysis_results")}
    assert "details_json" in columns
    assert inspect(engine).has_table("projects")
