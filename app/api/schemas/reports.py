from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator


class ReportCreateRequest(BaseModel):
    dataset_id: str
    title: str | None = Field(None, max_length=200)
    analysis_ids: list[str] = Field(default_factory=list, description="Analyses to include; default: all completed")

    @field_validator("title")
    @classmethod
    def _drop_nul(cls, v: str | None) -> str | None:
        # PostgreSQL text columns reject NUL characters.
        return v.replace("\x00", "") if isinstance(v, str) else v


class ReportSummary(BaseModel):
    id: str
    title: str
    project_id: str
    dataset_id: str
    dataset_name: str | None = None
    summary: str | None = None
    analysis_count: int = 0
    created_at: str


class Report(ReportSummary):
    markdown: str
    content: dict[str, Any] = Field(default_factory=dict)


class ReportList(BaseModel):
    reports: list[ReportSummary]
    total: int
