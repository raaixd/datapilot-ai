"""Best-effort removal of stored objects and cached runtimes for deleted records.

Database rows are the source of truth; storage cleanup failing (e.g. a
transient S3 error) must never block a delete, so failures are logged only.
"""

from __future__ import annotations

import logging

from app.db.models import Dataset, Project, ReportModel
from app.services.runtime import runtime_cache
from app.storage.base import profile_key, semantic_schema_key
from app.storage.factory import build_storage_backend_from_settings

logger = logging.getLogger(__name__)


def _delete_keys(keys: list[str]) -> None:
    try:
        storage = build_storage_backend_from_settings()
    except Exception:
        logger.warning("Storage unavailable; skipped deleting %d object(s)", len(keys), exc_info=True)
        return
    for key in keys:
        try:
            storage.delete_object(key)
        except Exception:
            logger.warning("Failed to delete stored object %s", key, exc_info=True)


def delete_dataset_objects(dataset: Dataset) -> None:
    runtime_cache.invalidate(dataset.id)
    keys = [
        dataset.s3_key,
        profile_key(dataset.project_id, dataset.id),
        semantic_schema_key(dataset.project_id, dataset.id),
    ]
    keys += [r.s3_key for r in dataset.reports if r.s3_key]
    _delete_keys([k for k in keys if k])


def delete_report_objects(report: ReportModel) -> None:
    if report.s3_key:
        _delete_keys([report.s3_key])


def delete_project_objects(project: Project) -> None:
    for dataset in project.datasets:
        delete_dataset_objects(dataset)
    _delete_keys([r.s3_key for r in project.reports if r.s3_key])
