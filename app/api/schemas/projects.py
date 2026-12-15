from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


def _drop_nul(v: str | None) -> str | None:
    # PostgreSQL text columns reject NUL characters.
    return v.replace("\x00", "") if isinstance(v, str) else v


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    description: str | None = Field(None, max_length=512)

    @field_validator("description")
    @classmethod
    def _clean_description(cls, v: str | None) -> str | None:
        return _drop_nul(v)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = _drop_nul(v).strip()
        if not v:
            raise ValueError("Project name can't be blank.")
        return v


class ProjectUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=128)
    description: str | None = Field(None, max_length=512)

    @field_validator("description")
    @classmethod
    def _clean_description(cls, v: str | None) -> str | None:
        return _drop_nul(v)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = _drop_nul(v).strip()
        if not v:
            raise ValueError("Project name can't be blank.")
        return v


class Project(BaseModel):
    id: str
    name: str
    description: str | None = None
    created_at: str
    updated_at: str
    dataset_count: int = 0
    analysis_count: int = 0
    report_count: int = 0


class ProjectList(BaseModel):
    projects: list[Project]
    total: int
