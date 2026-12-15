"""Analyses: ask a question of a dataset, and revisit past answers."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.routers.datasets import get_dataset_or_404, get_ready_runtime
from app.api.schemas.analyses import Analysis, AnalysisList, AnalyzeRequest
from app.db.repositories.analysis_repo import AnalysisRepository
from app.db.repositories.dataset_repo import DatasetRepository
from app.db.repositories.project_repo import ProjectRepository
from app.db.session import get_db
from app.services.analysis import run_analysis, to_payload

router = APIRouter(tags=["analyses"])


@router.post("/datasets/{dataset_id}/analyze", response_model=Analysis, status_code=status.HTTP_201_CREATED)
def analyze_dataset(dataset_id: str, payload: AnalyzeRequest, db: Session = Depends(get_db)) -> Analysis:
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="Ask a question first.")
    dataset = get_dataset_or_404(db, dataset_id)
    runtime = get_ready_runtime(dataset)
    try:
        run = run_analysis(db, dataset, runtime, question)
        ProjectRepository(db).touch(dataset.project_id)
        db.commit()
    except IntegrityError:
        # The dataset was deleted while the question was being answered, so
        # there is nothing left to attach the analysis to.
        db.rollback()
        if DatasetRepository(db).get_dataset(dataset_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="This dataset was deleted while the question was being answered.",
            ) from None
        raise
    db.refresh(run)
    return Analysis(**to_payload(run))


@router.get("/datasets/{dataset_id}/analyses", response_model=AnalysisList)
def list_analyses(
    dataset_id: str,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> AnalysisList:
    get_dataset_or_404(db, dataset_id)
    repo = AnalysisRepository(db)
    runs = repo.list_analysis_runs(dataset_id=dataset_id, limit=limit)
    return AnalysisList(analyses=[to_payload(r) for r in runs], total=repo.count_analysis_runs(dataset_id))


@router.get("/analyses/{analysis_id}", response_model=Analysis)
def get_analysis(analysis_id: str, db: Session = Depends(get_db)) -> Analysis:
    run = AnalysisRepository(db).get_analysis_run(analysis_id)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Analysis not found.")
    return Analysis(**to_payload(run))


@router.delete("/analyses/{analysis_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_analysis(analysis_id: str, db: Session = Depends(get_db)) -> Response:
    if not AnalysisRepository(db).delete_analysis_run(analysis_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Analysis not found.")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
