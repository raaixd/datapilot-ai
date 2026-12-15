"""
Repository for Project entities.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select

from app.db.models import AnalysisRun, Dataset, Project, ReportModel
from app.db.repositories.base import BaseRepository


class ProjectRepository(BaseRepository):
    """Data access operations for projects."""

    def create_project(self, name: str, description: str | None = None) -> Project:
        project = Project(name=name.strip(), description=description.strip() if description else None)
        self.session.add(project)
        self.session.flush()
        return project

    def get_project(self, project_id: str) -> Project | None:
        stmt = select(Project).where(Project.id == project_id)
        return self.session.scalars(stmt).first()

    def get_by_name(self, name: str) -> Project | None:
        stmt = select(Project).where(Project.name == name.strip())
        return self.session.scalars(stmt).first()

    def list_projects(self, limit: int = 100, offset: int = 0) -> list[Project]:
        stmt = select(Project).order_by(Project.updated_at.desc()).limit(limit).offset(offset)
        return list(self.session.scalars(stmt).all())

    def count_projects(self) -> int:
        return int(self.session.scalar(select(func.count()).select_from(Project)) or 0)

    def counts(self, project_ids: list[str]) -> dict[str, dict[str, int]]:
        """{project_id: {"dataset_count", "analysis_count", "report_count"}} in three grouped queries."""
        result = {pid: {"dataset_count": 0, "analysis_count": 0, "report_count": 0} for pid in project_ids}
        if not project_ids:
            return result
        queries = {
            "dataset_count": select(Dataset.project_id, func.count(Dataset.id))
            .where(Dataset.project_id.in_(project_ids))
            .group_by(Dataset.project_id),
            "analysis_count": select(Dataset.project_id, func.count(AnalysisRun.id))
            .join(AnalysisRun, AnalysisRun.dataset_id == Dataset.id)
            .where(Dataset.project_id.in_(project_ids))
            .group_by(Dataset.project_id),
            "report_count": select(ReportModel.project_id, func.count(ReportModel.id))
            .where(ReportModel.project_id.in_(project_ids))
            .group_by(ReportModel.project_id),
        }
        for key, stmt in queries.items():
            for pid, count in self.session.execute(stmt).all():
                result[pid][key] = int(count)
        return result

    def touch(self, project_id: str) -> None:
        """Mark a project as recently active (projects are listed most-recent first)."""
        project = self.get_project(project_id)
        if project is not None:
            project.updated_at = datetime.now(UTC)
            self.session.flush()

    def update_project(
        self, project_id: str, name: str | None = None, description: str | None = None
    ) -> Project | None:
        project = self.get_project(project_id)
        if not project:
            return None
        if name is not None:
            project.name = name.strip()
        if description is not None:
            project.description = description.strip() or None
        self.session.flush()
        return project

    def delete_project(self, project_id: str) -> bool:
        project = self.get_project(project_id)
        if not project:
            return False
        self.session.delete(project)
        self.session.flush()
        return True
