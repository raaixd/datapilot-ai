from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.agents.planner import VALID_AGGREGATIONS, VALID_CHART_TYPES, VALID_INTENTS, VALID_SORT_DIRECTIONS
from app.api.schemas.datasets import QualityWarning

AnalysisStatus = Literal["completed", "needs_clarification", "out_of_scope", "refused", "failed"]
Scope = Literal["in_scope", "ambiguous", "out_of_scope", "unsafe"]


class AnalyzeRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000, description="Question in plain English")

    @field_validator("question")
    @classmethod
    def _drop_nul(cls, v: str) -> str:
        # PostgreSQL text columns reject NUL; it never belongs in a question.
        return v.replace("\x00", "")


class AnalysisFilter(BaseModel):
    column: str
    op: str = "="
    value: str

    @field_validator("value", mode="before")
    @classmethod
    def _stringify(cls, v: Any) -> str:
        return "" if v is None else str(v)


class AnalysisPlan(BaseModel):
    """HTTP mirror of app.agents.planner.AnalysisPlan, with the same validation rules."""

    intent: str
    table: str | None = None
    metric_column: str | None = None
    aggregation: str | None = None
    dimension_column: str | None = None
    date_column: str | None = None
    filters: list[AnalysisFilter] = Field(default_factory=list)
    chart_type: str = "table"
    sort_direction: Literal["asc", "desc"] | None = None
    limit: int | None = None
    time_granularity: str = "month"
    metric_alias: str | None = None
    ambiguous_options: list[str] = Field(default_factory=list)
    clarification_needed: str | None = None
    question: str = ""

    @field_validator("intent")
    @classmethod
    def _intent_must_be_known(cls, v: str) -> str:
        if v not in VALID_INTENTS:
            raise ValueError(f"intent '{v}' is not one of {sorted(VALID_INTENTS)}")
        return v

    @field_validator("aggregation")
    @classmethod
    def _aggregation_must_be_known(cls, v: str | None) -> str | None:
        if v not in VALID_AGGREGATIONS:
            raise ValueError(f"aggregation '{v}' is not one of {sorted(a for a in VALID_AGGREGATIONS if a)}")
        return v

    @field_validator("sort_direction", mode="before")
    @classmethod
    def _sort_direction_must_be_known(cls, v: str | None) -> str | None:
        if v not in VALID_SORT_DIRECTIONS:
            raise ValueError("sort_direction must be 'asc', 'desc', or null")
        return v

    @field_validator("chart_type")
    @classmethod
    def _chart_type_must_be_known(cls, v: str) -> str:
        if v not in VALID_CHART_TYPES:
            raise ValueError(f"chart_type '{v}' is not one of {sorted(VALID_CHART_TYPES)}")
        return v

    @field_validator("limit")
    @classmethod
    def _limit_must_be_positive(cls, v: int | None) -> int | None:
        if v is not None and v <= 0:
            raise ValueError("limit must be a positive integer")
        return v


class ChartSpec(BaseModel):
    type: Literal["bar", "line"]
    x: str
    y: str
    series: str | None = None


class Clarification(BaseModel):
    """One way to resolve an ambiguous question, with the exact follow-up to ask."""

    label: str
    column: str
    question: str


class CorrectionAttempt(BaseModel):
    attempt: int
    sql: str
    error: str
    error_type: str | None = None


class Timings(BaseModel):
    llm_ms: int = 0
    sql_ms: int = 0
    total_ms: int = 0


class Analysis(BaseModel):
    id: str
    dataset_id: str
    question: str
    status: AnalysisStatus
    scope: Scope
    success: bool
    insight: str | None = None
    message: str | None = None
    sql: str | None = None
    plan: AnalysisPlan | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    metrics: dict[str, Any] = Field(default_factory=dict)
    chart: ChartSpec | None = None
    follow_up_questions: list[str] = Field(default_factory=list)
    clarification_options: list[str] = Field(default_factory=list)
    clarifications: list[Clarification] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    data_quality_warnings: list[QualityWarning] = Field(default_factory=list)
    llm_provider: str | None = None
    retry_count: int = 0
    correction_history: list[CorrectionAttempt] = Field(default_factory=list)
    timings: Timings = Field(default_factory=Timings)
    created_at: str


class AnalysisList(BaseModel):
    analyses: list[Analysis]
    total: int
