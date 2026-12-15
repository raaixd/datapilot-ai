"""Model -> response-payload conversion shared by the routers."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.db.models import Dataset, Project, ReportModel


def iso(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


def project_payload(project: Project, counts: dict[str, int] | None = None) -> dict[str, Any]:
    counts = counts or {}
    return {
        "id": project.id,
        "name": project.name,
        "description": project.description,
        "created_at": iso(project.created_at),
        "updated_at": iso(project.updated_at),
        "dataset_count": counts.get("dataset_count", 0),
        "analysis_count": counts.get("analysis_count", 0),
        "report_count": counts.get("report_count", 0),
    }


def dataset_payload(dataset: Dataset, analysis_count: int = 0) -> dict[str, Any]:
    ready = dataset.processing_status == "READY"
    return {
        "id": dataset.id,
        "project_id": dataset.project_id,
        "filename": dataset.filename,
        "file_type": dataset.file_type,
        "file_size": dataset.file_size,
        "row_count": dataset.row_count if ready else None,
        "column_count": dataset.column_count if ready else None,
        "processing_status": dataset.processing_status,
        "processing_error": dataset.processing_error,
        "analysis_count": analysis_count,
        "created_at": iso(dataset.created_at),
        "updated_at": iso(dataset.updated_at),
    }


def report_summary_payload(report: ReportModel) -> dict[str, Any]:
    content = report.content_json or {}
    sections = content.get("sections") or {}
    return {
        "id": report.id,
        "title": report.title,
        "project_id": report.project_id,
        "dataset_id": report.dataset_id,
        "dataset_name": report.dataset.filename if report.dataset else content.get("dataset_name"),
        "summary": report.summary,
        "analysis_count": len(sections.get("questions_answered") or []),
        "created_at": iso(report.created_at),
    }
