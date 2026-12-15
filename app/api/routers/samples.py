"""Bundled sample datasets."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.routers.datasets import ingest_bytes
from app.api.schemas.datasets import Dataset, SampleList
from app.api.serializers import dataset_payload
from app.db.repositories.dataset_repo import DatasetRepository
from app.db.repositories.project_repo import ProjectRepository
from app.db.session import get_db
from app.services.samples import SAMPLES, available_samples, sample_shape

router = APIRouter(tags=["samples"])


@router.get("/samples", response_model=SampleList)
def list_samples() -> SampleList:
    samples = []
    for s in available_samples():
        rows, cols = sample_shape(s.id)
        samples.append(
            {
                "id": s.id,
                "name": s.name,
                "filename": s.filename,
                "description": s.description,
                "row_count": rows,
                "column_count": cols,
            }
        )
    return SampleList(samples=samples)


@router.post("/projects/{project_id}/samples/{sample_id}", response_model=Dataset, status_code=status.HTTP_201_CREATED)
def add_sample(project_id: str, sample_id: str, db: Session = Depends(get_db)) -> Dataset:
    if not ProjectRepository(db).get_project(project_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    sample = SAMPLES.get(sample_id)
    if sample is None or not sample.path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sample dataset not found.")
    dataset = ingest_bytes(db, project_id, sample.filename, sample.path.read_bytes())
    counts = DatasetRepository(db).analysis_counts([dataset.id])
    return Dataset(**dataset_payload(dataset, counts.get(dataset.id, 0)))
