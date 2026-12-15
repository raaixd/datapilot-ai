"""Reports: compile a dataset's answered questions into a shareable document."""

from __future__ import annotations

import json
import logging
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.routers.datasets import get_dataset_or_404
from app.api.schemas.reports import Report, ReportCreateRequest, ReportList
from app.api.serializers import report_summary_payload
from app.db.models import ReportModel
from app.db.repositories.analysis_repo import AnalysisRepository
from app.db.repositories.project_repo import ProjectRepository
from app.db.repositories.report_repo import ReportRepository
from app.db.session import get_db
from app.reports.analytical_report import AnalyticalReport, generate_analytical_report
from app.reports.pdf_export import render_report_pdf
from app.services.analysis import to_analysis_result, to_payload
from app.services.cleanup import delete_report_objects
from app.services.runtime import DatasetUnavailableError, runtime_cache
from app.storage.factory import build_storage_backend_from_settings

logger = logging.getLogger(__name__)

router = APIRouter(tags=["reports"])

_MAX_REPORT_ANALYSES = 50


def _get_report_or_404(db: Session, report_id: str) -> ReportModel:
    report = ReportRepository(db).get_report(report_id)
    if not report:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    return report


def _analytical_report(report: ReportModel) -> AnalyticalReport:
    return AnalyticalReport.from_dict(report.content_json or {}, fallback_title=report.title)


def _report_payload(report: ReportModel) -> Report:
    return Report(
        **report_summary_payload(report),
        markdown=_analytical_report(report).to_markdown(),
        content=report.content_json or {},
    )


@router.post("/reports", response_model=Report, status_code=status.HTTP_201_CREATED)
def create_report(payload: ReportCreateRequest, db: Session = Depends(get_db)) -> Report:
    dataset = get_dataset_or_404(db, payload.dataset_id)
    project = ProjectRepository(db).get_project(dataset.project_id)

    analysis_repo = AnalysisRepository(db)
    if payload.analysis_ids:
        runs = [analysis_repo.get_analysis_run(aid) for aid in payload.analysis_ids]
        missing = [aid for aid, run in zip(payload.analysis_ids, runs, strict=True) if run is None]
        if missing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or more analyses were not found.")
        if any(run.dataset_id != dataset.id for run in runs):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Every analysis in a report must belong to the report's dataset.",
            )
    else:
        recent = analysis_repo.list_analysis_runs(dataset_id=dataset.id, limit=_MAX_REPORT_ANALYSES)
        runs = [r for r in reversed(recent) if to_payload(r)["status"] == "completed"]

    profile = semantic_schema = None
    if dataset.processing_status == "READY":
        try:
            runtime = runtime_cache.get(dataset)
            profile, semantic_schema = runtime.profile, runtime.semantic_schema
        except DatasetUnavailableError:
            logger.warning("Report for dataset %s compiled without a profile", dataset.id)

    title = (payload.title or "").strip() or f"{dataset.filename} analysis"
    report = generate_analytical_report(
        dataset_name=dataset.filename,
        profile=profile,
        semantic_schema=semantic_schema,
        analysis_results=[to_analysis_result(r) for r in runs],
        project_name=project.name if project else "Untitled project",
        title=title,
    )

    s3_key = f"reports/{report.report_id}.json"
    try:
        build_storage_backend_from_settings().put_object(
            key=s3_key, data=json.dumps(report.to_dict()).encode("utf-8"), content_type="application/json"
        )
    except Exception:
        logger.warning("Failed to persist report %s to storage", report.report_id, exc_info=True)
        s3_key = None

    db_report = ReportRepository(db).create_report(
        report_id=report.report_id,
        project_id=dataset.project_id,
        dataset_id=dataset.id,
        title=title,
        summary=report.sections["overview"]["summary"],
        content=report.to_dict(),
        s3_key=s3_key,
    )
    ProjectRepository(db).touch(dataset.project_id)
    db.commit()
    db.refresh(db_report)
    return _report_payload(db_report)


@router.get("/reports", response_model=ReportList)
def list_reports(
    project_id: str | None = Query(None),
    dataset_id: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> ReportList:
    repo = ReportRepository(db)
    reports = repo.list_reports(project_id=project_id, dataset_id=dataset_id, limit=limit, offset=offset)
    return ReportList(
        reports=[report_summary_payload(r) for r in reports],
        total=repo.count_reports(project_id=project_id, dataset_id=dataset_id),
    )


@router.get("/reports/{report_id}", response_model=Report)
def get_report(report_id: str, db: Session = Depends(get_db)) -> Report:
    return _report_payload(_get_report_or_404(db, report_id))


@router.get("/reports/{report_id}/export")
def export_report(
    report_id: str,
    format: Literal["md", "pdf", "json"] = Query("md"),  # noqa: A002
    db: Session = Depends(get_db),
) -> Response:
    report = _get_report_or_404(db, report_id)
    analytical = _analytical_report(report)
    slug = re.sub(r"[^a-z0-9]+", "-", report.title.lower()).strip("-") or "report"
    if format == "pdf":
        body, media_type = render_report_pdf(analytical), "application/pdf"
    elif format == "json":
        body, media_type = json.dumps(analytical.to_dict(), indent=2).encode("utf-8"), "application/json"
    else:
        body, media_type = analytical.to_markdown().encode("utf-8"), "text/markdown; charset=utf-8"
    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{slug}.{format}"'},
    )


@router.delete("/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_report(report_id: str, db: Session = Depends(get_db)) -> Response:
    report = _get_report_or_404(db, report_id)
    delete_report_objects(report)
    ReportRepository(db).delete_report(report_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
