"""Test-wide isolation: every run gets its own metadata database and storage root.

Set before any `app` module is imported, so the cached SQLAlchemy engine and
the storage backend never touch the developer's real `data/` directory.
"""

from __future__ import annotations

import os
import shutil
import tempfile

_TMP = tempfile.mkdtemp(prefix="veridex-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'meta.db')}"
os.environ["LOCAL_STORAGE_ROOT"] = os.path.join(_TMP, "storage")
os.environ["LOCAL_MODE"] = "true"
os.environ["LLM_PROVIDER"] = "mock"
os.environ.pop("PRIMARY_LLM_PROVIDER", None)
os.environ.pop("FALLBACK_LLM_PROVIDER", None)
os.environ["WEB_DIST_DIR"] = os.path.join(_TMP, "no-web-build")


def pytest_sessionfinish(session, exitstatus):  # noqa: ARG001
    shutil.rmtree(_TMP, ignore_errors=True)
