from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from app.analytics.metrics import compute_metric_alias
from app.data.database import TableSchema
from app.llm.base import LLMClient
from app.llm.prompts import PLANNER_SYSTEM_PROMPT, build_planner_user_prompt
from app.rag.retriever import retrieve

VALID_INTENTS = {
    "aggregation",
    "ranking",
    "grouped_comparison",
    "trend",
    "trend_by_dimension",
    "percentage_change",
    "descriptive_stats",
    "missing_data",
    "duplicate_analysis",
    "anomaly_detection",
    "unsupported",
}
VALID_AGGREGATIONS = {"sum", "avg", "min", "max", "count", "count_distinct", "median", None}
VALID_SORT_DIRECTIONS = {"asc", "desc", None}
VALID_CHART_TYPES = {"bar", "line", "pie", "scatter", "table"}


# Names a model may use for an intent or aggregation, mapped to the ones the
# pipeline implements.
_INTENT_ALIASES = {"comparison": "grouped_comparison", "distribution": "grouped_comparison"}
_AGGREGATION_ALIASES = {"average": "avg", "mean": "avg", "total": "sum", "distinct_count": "count_distinct"}


class PlanValidationError(ValueError):
    """Raised when a plan (from the LLM or the mock client) doesn't satisfy
    the structural contract the rest of the pipeline depends on.

    Validation is hand-written (run from `AnalysisPlan.validate()`) so the
    analysis core has no dependency on the web stack; the API mirrors the
    same rules as a pydantic model in app/api/schemas/analyses.py."""


@dataclass
class AnalysisPlan:
    intent: str
    table: str | None
    metric_column: str | None
    aggregation: str | None
    dimension_column: str | None
    date_column: str | None
    filters: list[dict]
    chart_type: str
    clarification_needed: str | None
    sort_desc: bool = True  # retained for backward compatibility; prefer sort_direction
    sort_direction: str | None = None  # "asc" | "desc"
    limit: int | None = None
    time_granularity: str = "month"
    metric_alias: str | None = None
    ambiguous_options: list[str] = field(default_factory=list)
    # The word in the question that names a grouping the data doesn't have
    # ("country"); clarification follow-ups substitute a real column for it.
    missing_reference: str | None = None
    question: str = ""  # the original question this plan was built for (provenance, and used by
    # SQLGenerator to re-run retrieval for the SQL-generation prompt)

    @property
    def is_answerable(self) -> bool:
        return self.intent != "unsupported" and self.table is not None

    @property
    def is_profile_only(self) -> bool:
        """True for intents answerable directly from the DataProfile,
        without generating or executing any SQL at all."""
        return self.intent in ("missing_data", "duplicate_analysis", "descriptive_stats")

    def validate(self) -> None:
        """Structural validation mirroring what a pydantic model would
        enforce in __init__. Raises PlanValidationError; never silently
        coerces a bad value into a guess."""
        errors = []
        if self.intent not in VALID_INTENTS:
            errors.append(f"intent '{self.intent}' is not one of {sorted(VALID_INTENTS)}")
        if self.aggregation not in VALID_AGGREGATIONS:
            errors.append(
                f"aggregation '{self.aggregation}' is not one of {sorted(a for a in VALID_AGGREGATIONS if a)}"
            )
        if self.sort_direction not in VALID_SORT_DIRECTIONS:
            errors.append(f"sort_direction '{self.sort_direction}' must be 'asc', 'desc', or null")
        if self.chart_type not in VALID_CHART_TYPES:
            errors.append(f"chart_type '{self.chart_type}' is not one of {sorted(VALID_CHART_TYPES)}")
        if self.limit is not None and (not isinstance(self.limit, int) or self.limit <= 0):
            errors.append(f"limit must be a positive integer, got {self.limit!r}")
        if self.is_answerable and not self.is_profile_only and self.metric_column is None:
            errors.append("an answerable, non-profile-only plan must set metric_column")
        if errors:
            raise PlanValidationError("; ".join(errors))


def describe_schema_text(schema: dict[str, TableSchema], semantic_schema: Any = None) -> str:
    """Render the schema in the compact pipe format the mock client (and the
    real-LLM prompt) both parse. Includes semantic type metadata when provided."""
    lines = []
    sem_cols = (
        {c.name: c for c in semantic_schema.columns} if semantic_schema and hasattr(semantic_schema, "columns") else {}
    )
    for table in schema.values():
        lines.append(f"TABLE {table.name}: ({table.row_count} rows)")
        for col_name, col_type in table.columns:
            sc = sem_cols.get(col_name)
            sem_info = f", semantic_type={sc.semantic_type}" if sc and sc.semantic_type != "unknown" else ""
            flags = []
            if sc and sc.is_identifier:
                flags.append("identifier")
            if sc and sc.is_potential_target:
                flags.append("target")
            flag_str = f" [{', '.join(flags)}]" if flags else ""
            samples = table.column_samples.get(col_name) if table.column_samples else None
            if samples:
                lines.append(f"- {col_name} ({col_type}{sem_info}){flag_str} values: [{', '.join(samples)}]")
            else:
                lines.append(f"- {col_name} ({col_type}{sem_info}){flag_str}")
    return "\n".join(lines) if lines else "(no tables loaded)"


class AnalysisPlanner:
    def __init__(self, llm_client: LLMClient):
        self._llm = llm_client

    def plan(
        self,
        question: str,
        schema: dict[str, TableSchema],
        semantic_schema: Any = None,
    ) -> AnalysisPlan:
        schema_text = describe_schema_text(schema, semantic_schema=semantic_schema)
        retrieved = retrieve(question, schema)
        user_prompt = build_planner_user_prompt(question, schema_text, retrieved.to_prompt_text())
        raw = self._llm.complete(PLANNER_SYSTEM_PROMPT, user_prompt)
        try:
            data = json.loads(_strip_code_fence(raw))
        except (json.JSONDecodeError, TypeError):
            return AnalysisPlan(
                intent="unsupported",
                table=None,
                metric_column=None,
                aggregation=None,
                dimension_column=None,
                date_column=None,
                filters=[],
                chart_type="table",
                clarification_needed="The planning step returned a response that could not be parsed as JSON.",
                question=question,
            )

        if not isinstance(data, dict):
            data = {}
        intent = _INTENT_ALIASES.get(data.get("intent"), data.get("intent", "unsupported"))
        aggregation = data.get("aggregation")
        if isinstance(aggregation, str):
            aggregation = _AGGREGATION_ALIASES.get(aggregation.lower(), aggregation.lower())
        metric_column = data.get("metric_column")
        if metric_column is None and aggregation == "count":
            metric_column = "*"  # "how many orders": count rows
        sort_direction = data.get("sort_direction")
        if sort_direction is None and "sort_desc" in data:
            sort_direction = "desc" if data.get("sort_desc") else "asc"

        plan = AnalysisPlan(
            intent=intent,
            table=data.get("table"),
            metric_column=metric_column,
            aggregation=aggregation,
            dimension_column=data.get("dimension_column"),
            date_column=data.get("date_column"),
            filters=data.get("filters") or [],
            chart_type=data.get("chart_type", "table"),
            clarification_needed=data.get("clarification_needed"),
            sort_desc=data.get("sort_desc", True),
            sort_direction=sort_direction,
            limit=data.get("limit"),
            time_granularity=data.get("time_granularity") or "month",
            # The alias metrics are read from; derived the same way the SQL
            # prompt is told to alias the value when the model omits it.
            metric_alias=data.get("metric_alias")
            or (compute_metric_alias(aggregation, metric_column) if metric_column else None),
            ambiguous_options=data.get("ambiguous_options") or [],
            missing_reference=data.get("missing_reference"),
            question=question,
        )

        try:
            plan.validate()
        except PlanValidationError as exc:
            return AnalysisPlan(
                intent="unsupported",
                table=plan.table,
                metric_column=None,
                aggregation=None,
                dimension_column=plan.dimension_column,
                date_column=plan.date_column,
                filters=[],
                chart_type="table",
                clarification_needed=f"The analysis plan failed validation and was discarded: {exc}",
                question=question,
            )
        return plan


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        lines = lines[1:] if lines and lines[0].startswith("```") else lines
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines)
    return text
