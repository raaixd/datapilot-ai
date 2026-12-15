"""Datasets: upload, inspect, preview and delete."""

from __future__ import annotations

import io
import json
import logging
from pathlib import PurePath
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.agents.question_templates import starter_questions
from app.api.schemas.datasets import Dataset, DatasetList, DatasetProfile, DatasetRows, Suggestions
from app.api.serializers import dataset_payload
from app.core.config import get_settings
from app.core.serialization import dataframe_records, to_json_safe
from app.data.loader import MissingOptionalDependencyError, UnsupportedFileTypeError, load_tabular_file
from app.db.models import Dataset as DatasetModel
from app.db.repositories.dataset_repo import DatasetRepository
from app.db.repositories.project_repo import ProjectRepository
from app.db.session import get_db, get_session_factory
from app.services.cleanup import delete_dataset_objects
from app.services.ingestion import IngestionService
from app.services.runtime import DatasetRuntime, DatasetUnavailableError, runtime_cache
from app.storage.base import profile_key, semantic_schema_key
from app.storage.factory import build_storage_backend_from_settings

logger = logging.getLogger(__name__)

router = APIRouter(tags=["datasets"])

SUPPORTED_EXTENSIONS = (".csv", ".xlsx", ".xls")


def get_dataset_or_404(db: Session, dataset_id: str) -> DatasetModel:
    dataset = DatasetRepository(db).get_dataset(dataset_id)
    if not dataset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found.")
    return dataset


def get_ready_runtime(dataset: DatasetModel) -> DatasetRuntime:
    """The query-ready runtime for a dataset, or a 409 explaining why it isn't available."""
    if dataset.processing_status == "FAILED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"'{dataset.filename}' failed to process: {dataset.processing_error or 'unknown error'}",
        )
    if dataset.processing_status != "READY":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"'{dataset.filename}' is still processing. Try again in a moment.",
        )
    try:
        return runtime_cache.get(dataset)
    except DatasetUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


def ingest_bytes(db: Session, project_id: str, filename: str, content: bytes) -> DatasetModel:
    """Validate a tabular file and run it through the ingestion pipeline."""
    settings = get_settings()
    filename = PurePath(filename.replace("\x00", "")).name or "data.csv"
    if not filename.lower().endswith(SUPPORTED_EXTENSIONS):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"'{filename}' isn't a supported file. Upload a .csv, .xlsx or .xls file.",
        )
    size_mb = len(content) / (1024 * 1024)
    if size_mb > settings.max_upload_mb:
        raise HTTPException(
            status_code=413,
            detail=f"'{filename}' is {size_mb:.1f} MB; the limit is {settings.max_upload_mb} MB.",
        )
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"'{filename}' is empty.")

    # Parse up front so an unreadable file is rejected with a clear message
    # instead of being stored and left behind as a FAILED dataset.
    try:
        frame = load_tabular_file(io.BytesIO(content), filename)
    except (UnsupportedFileTypeError, MissingOptionalDependencyError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ValueError as exc:  # the loader's own, user-facing explanations
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("Unreadable upload %r: %s", filename, exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This file couldn't be read as a table. Check that it's a valid CSV or Excel file.",
        ) from exc
    if frame.empty or len(frame.columns) == 0 or frame.isna().all().all():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"'{filename}' has no data rows to analyze.",
        )

    service = IngestionService(session_factory=get_session_factory(db.bind))
    ingested = service.ingest_file(project_id=project_id, filename=filename, file_bytes=content)
    ProjectRepository(db).touch(project_id)
    db.commit()
    dataset = DatasetRepository(db).get_dataset(ingested.id)
    db.refresh(dataset)
    return dataset


@router.get("/projects/{project_id}/datasets", response_model=DatasetList)
def list_datasets(project_id: str, db: Session = Depends(get_db)) -> DatasetList:
    if not ProjectRepository(db).get_project(project_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    repo = DatasetRepository(db)
    datasets = repo.list_datasets(project_id=project_id, limit=500)
    counts = repo.analysis_counts([d.id for d in datasets])
    return DatasetList(
        datasets=[dataset_payload(d, counts.get(d.id, 0)) for d in datasets],
        total=repo.count_datasets(project_id),
    )


@router.post("/projects/{project_id}/datasets", response_model=Dataset, status_code=status.HTTP_201_CREATED)
def upload_dataset(
    project_id: str,
    file: UploadFile = File(...),  # noqa: B008
    db: Session = Depends(get_db),
) -> Dataset:
    if not ProjectRepository(db).get_project(project_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    content = file.file.read()
    dataset = ingest_bytes(db, project_id, file.filename or "data.csv", content)
    counts = DatasetRepository(db).analysis_counts([dataset.id])
    return Dataset(**dataset_payload(dataset, counts.get(dataset.id, 0)))


@router.get("/datasets/{dataset_id}", response_model=Dataset)
def get_dataset(dataset_id: str, db: Session = Depends(get_db)) -> Dataset:
    dataset = get_dataset_or_404(db, dataset_id)
    counts = DatasetRepository(db).analysis_counts([dataset.id])
    return Dataset(**dataset_payload(dataset, counts.get(dataset.id, 0)))


@router.delete("/datasets/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dataset(dataset_id: str, db: Session = Depends(get_db)) -> Response:
    dataset = get_dataset_or_404(db, dataset_id)
    project_id = dataset.project_id
    delete_dataset_objects(dataset)
    DatasetRepository(db).delete_dataset(dataset_id)
    ProjectRepository(db).touch(project_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/datasets/{dataset_id}/profile", response_model=DatasetProfile)
def get_dataset_profile(dataset_id: str, db: Session = Depends(get_db)) -> DatasetProfile:
    dataset = get_dataset_or_404(db, dataset_id)
    storage = build_storage_backend_from_settings()

    def read_json(key: str) -> dict[str, Any]:
        if not storage.object_exists(key):
            return {}
        try:
            return json.loads(storage.get_object(key).decode("utf-8"))
        except Exception as exc:
            logger.warning("Failed to decode %s for dataset %s: %s", key, dataset_id, exc)
            return {}

    profile = read_json(profile_key(dataset.project_id, dataset.id))
    schema = read_json(semantic_schema_key(dataset.project_id, dataset.id))

    if (not profile or not schema) and dataset.processing_status == "READY":
        # Metadata artifacts missing (e.g. storage was wiped): rebuild from the file.
        try:
            runtime = runtime_cache.get(dataset)
            profile = profile or runtime.profile.to_dict()
            schema = schema or runtime.semantic_schema.to_dict()
        except DatasetUnavailableError:
            pass

    if not profile and not schema:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"No profile is available for '{dataset.filename}' yet.",
        )
    return DatasetProfile(id=dataset.id, profile=to_json_safe(profile), semantic_schema=to_json_safe(schema))


@router.get("/datasets/{dataset_id}/rows", response_model=DatasetRows)
def get_dataset_rows(
    dataset_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> DatasetRows:
    runtime = get_ready_runtime(get_dataset_or_404(db, dataset_id))
    frame = runtime.frame
    types = {c.name: c.inferred_type for c in runtime.profile.columns}
    return DatasetRows(
        columns=[{"name": str(c), "type": types.get(str(c), "text")} for c in frame.columns],
        rows=dataframe_records(frame.iloc[offset : offset + limit]),
        total=len(frame),
        offset=offset,
        limit=limit,
    )


@router.get("/datasets/{dataset_id}/suggestions", response_model=Suggestions)
def get_dataset_suggestions(dataset_id: str, db: Session = Depends(get_db)) -> Suggestions:
    runtime = get_ready_runtime(get_dataset_or_404(db, dataset_id))
    table = runtime.db.describe_schema().get(runtime.table_name)
    return Suggestions(questions=starter_questions(table) if table else [])
