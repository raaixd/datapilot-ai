"""Projects: the workspace that groups datasets, analyses and reports."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.schemas.projects import Project, ProjectCreate, ProjectList, ProjectUpdate
from app.api.serializers import project_payload
from app.db.repositories.project_repo import ProjectRepository
from app.db.session import get_db
from app.services.cleanup import delete_project_objects

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["projects"])


def _get_or_404(repo: ProjectRepository, project_id: str):
    project = repo.get_project(project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    return project


@router.get("", response_model=ProjectList)
def list_projects(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> ProjectList:
    repo = ProjectRepository(db)
    projects = repo.list_projects(limit=limit, offset=offset)
    counts = repo.counts([p.id for p in projects])
    return ProjectList(
        projects=[project_payload(p, counts[p.id]) for p in projects],
        total=repo.count_projects(),
    )


@router.post("", response_model=Project, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)) -> Project:
    repo = ProjectRepository(db)
    if repo.get_by_name(payload.name):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A project named '{payload.name}' already exists.",
        )
    project = repo.create_project(name=payload.name, description=payload.description)
    db.commit()
    return Project(**project_payload(project))


@router.get("/{project_id}", response_model=Project)
def get_project(project_id: str, db: Session = Depends(get_db)) -> Project:
    repo = ProjectRepository(db)
    project = _get_or_404(repo, project_id)
    return Project(**project_payload(project, repo.counts([project.id])[project.id]))


@router.patch("/{project_id}", response_model=Project)
def update_project(project_id: str, payload: ProjectUpdate, db: Session = Depends(get_db)) -> Project:
    repo = ProjectRepository(db)
    project = _get_or_404(repo, project_id)
    if payload.name is not None and payload.name != project.name:
        clash = repo.get_by_name(payload.name)
        if clash and clash.id != project.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A project named '{payload.name}' already exists.",
            )
    fields = payload.model_fields_set
    repo.update_project(
        project_id,
        name=payload.name if "name" in fields else None,
        description=(payload.description or "") if "description" in fields else None,
    )
    db.commit()
    db.refresh(project)
    return Project(**project_payload(project, repo.counts([project.id])[project.id]))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str, db: Session = Depends(get_db)) -> Response:
    repo = ProjectRepository(db)
    project = _get_or_404(repo, project_id)
    delete_project_objects(project)
    repo.delete_project(project_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
