"""In-process cache of query-ready datasets.

Answering a question needs the dataset loaded into an analytical database,
its data profile and its semantic schema. Rebuilding those from storage on
every request is wasteful (it re-downloads, re-parses and re-profiles the
file), so the API keeps a small LRU of ready-to-query runtimes, keyed by
dataset id and invalidated when the file's checksum changes.

Each runtime uses `AnalyticalDatabase.create_session_database()`: a
file-backed SQLite database where every operation opens its own short-lived
connection, so concurrent requests on FastAPI's thread pool can share it
safely. Evicted runtimes delete their temp file.
"""

from __future__ import annotations

import io
import logging
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass

import pandas as pd

from app.agents.orchestrator import Orchestrator
from app.core.config import get_settings
from app.data.database import AnalyticalDatabase
from app.data.loader import load_tabular_file
from app.data.profiler import DataProfile, DataProfiler
from app.data.semantic_schema import SemanticSchema, extract_semantic_schema
from app.db.models import Dataset
from app.services.llm import get_llm_client
from app.storage.factory import build_storage_backend_from_settings

logger = logging.getLogger(__name__)

_MAX_CACHED_DATASETS = 8


class DatasetUnavailableError(RuntimeError):
    """The dataset's file can't be loaded (missing from storage, or unreadable)."""


@dataclass
class DatasetRuntime:
    dataset_id: str
    checksum: str
    table_name: str
    frame: pd.DataFrame
    db: AnalyticalDatabase
    profile: DataProfile
    semantic_schema: SemanticSchema
    orchestrator: Orchestrator

    def close(self) -> None:
        self.db.close()


def table_name_for(filename: str) -> str:
    """SQL table name for an uploaded file: its stem with non-alphanumerics collapsed to `_`."""
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    cleaned = re.sub(r"[^0-9a-zA-Z]+", "_", stem).strip("_").lower()
    if not cleaned:
        return "dataset"
    return f"t_{cleaned}" if cleaned[0].isdigit() else cleaned


class DatasetRuntimeCache:
    def __init__(self, max_size: int = _MAX_CACHED_DATASETS):
        self._max_size = max_size
        self._entries: OrderedDict[str, DatasetRuntime] = OrderedDict()
        self._lock = threading.RLock()

    def get(self, dataset: Dataset) -> DatasetRuntime:
        with self._lock:
            entry = self._entries.get(dataset.id)
            if entry is not None and entry.checksum == dataset.checksum:
                self._entries.move_to_end(dataset.id)
                return entry
            if entry is not None:
                self._evict(dataset.id)

            # Built under the lock: concurrent first requests for the same
            # dataset would otherwise each load and profile the file.
            entry = self._build(dataset)
            self._entries[dataset.id] = entry
            while len(self._entries) > self._max_size:
                oldest = next(iter(self._entries))
                self._evict(oldest)
            return entry

    def invalidate(self, dataset_id: str) -> None:
        with self._lock:
            self._evict(dataset_id)

    def clear(self) -> None:
        with self._lock:
            for dataset_id in list(self._entries):
                self._evict(dataset_id)

    def __len__(self) -> int:
        return len(self._entries)

    def _evict(self, dataset_id: str) -> None:
        entry = self._entries.pop(dataset_id, None)
        if entry is not None:
            try:
                entry.close()
            except Exception:
                logger.warning("Failed to close runtime for dataset %s", dataset_id, exc_info=True)

    @staticmethod
    def _build(dataset: Dataset) -> DatasetRuntime:
        settings = get_settings()
        storage = build_storage_backend_from_settings(settings)
        try:
            raw = storage.get_object(dataset.s3_key)
        except FileNotFoundError as exc:
            raise DatasetUnavailableError(
                f"The file for '{dataset.filename}' is missing from storage. Upload it again to keep analyzing it."
            ) from exc
        try:
            frame = load_tabular_file(io.BytesIO(raw), dataset.filename)
        except Exception as exc:
            raise DatasetUnavailableError(f"'{dataset.filename}' could not be read: {exc}") from exc

        table_name = table_name_for(dataset.filename)
        db = AnalyticalDatabase.create_session_database(backend=settings.database_backend)
        try:
            db.load_dataframe(frame, table_name)
            profile = DataProfiler().profile(frame, dataset_name=table_name)
            semantic_schema = extract_semantic_schema(frame, profile, dataset_id=table_name)
        except Exception as exc:
            db.close()
            logger.exception("Failed to prepare dataset %s for analysis", dataset.id)
            raise DatasetUnavailableError(
                f"'{dataset.filename}' could not be prepared for analysis. Try re-uploading it."
            ) from exc

        orchestrator = Orchestrator(db, get_llm_client(), settings.max_result_rows, settings)
        logger.info("Loaded dataset %s into runtime cache (%d rows)", dataset.id, len(frame))
        return DatasetRuntime(
            dataset_id=dataset.id,
            checksum=dataset.checksum,
            table_name=table_name,
            frame=frame,
            db=db,
            profile=profile,
            semantic_schema=semantic_schema,
            orchestrator=orchestrator,
        )


runtime_cache = DatasetRuntimeCache()
