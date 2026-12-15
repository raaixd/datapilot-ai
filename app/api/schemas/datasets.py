from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

DatasetStatus = Literal["UPLOADED", "VALIDATING", "PROCESSING", "READY", "FAILED"]


class QualityWarning(BaseModel):
    column: str
    issue: str
    severity: Literal["info", "warning", "critical"]
    message: str
    affected_rows: int = 0


class Dataset(BaseModel):
    id: str
    project_id: str
    filename: str
    file_type: str
    file_size: int
    row_count: int | None = None
    column_count: int | None = None
    processing_status: DatasetStatus
    processing_error: str | None = None
    analysis_count: int = 0
    created_at: str
    updated_at: str


class DatasetList(BaseModel):
    datasets: list[Dataset]
    total: int


class DatasetProfile(BaseModel):
    id: str
    profile: dict[str, Any]
    semantic_schema: dict[str, Any]


class RowColumn(BaseModel):
    name: str
    type: str


class DatasetRows(BaseModel):
    columns: list[RowColumn]
    rows: list[dict[str, Any]]
    total: int
    offset: int
    limit: int


class Suggestions(BaseModel):
    questions: list[str]


class Sample(BaseModel):
    id: str
    name: str
    filename: str
    description: str
    row_count: int
    column_count: int


class SampleList(BaseModel):
    samples: list[Sample]
