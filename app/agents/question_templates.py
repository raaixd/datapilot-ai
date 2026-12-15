"""Schema-aware question templates.

Used for two things the UI shows: starter questions for a freshly loaded
dataset, and follow-up questions after an answer. Both are phrased from the
dataset's real column names so the user never sees a generic placeholder,
and both are phrasings the deterministic engine resolves (see
tests/test_question_templates.py, which runs every suggestion end to end
against the bundled samples).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.formatting import humanize_identifier, pluralize
from app.data.column_matcher import column_matches_concept
from app.data.database import TableSchema

_NUMERIC_TYPES = ("INT", "REAL", "FLOAT", "DOUBLE", "NUM", "DECIMAL")
_IDENTIFIER_PATTERN = re.compile(r"(^id$|_id$|^id_|_key$|_code$|^code$|_number$|_no$)")
_DATE_PATTERN = re.compile(r"(date|time|timestamp|day|month|period)", re.IGNORECASE)

# Metric concepts in order of how good a default headline metric they make.
_METRIC_PRIORITY = ("revenue", "profit", "quantity", "price")
_DIMENSION_PRIORITY = ("category", "region", "channel", "product")


@dataclass
class ColumnRoles:
    metrics: list[str] = field(default_factory=list)
    dimensions: list[str] = field(default_factory=list)
    date_column: str | None = None

    @property
    def metric(self) -> str | None:
        return self.metrics[0] if self.metrics else None


def _is_numeric(sql_type: str) -> bool:
    return any(t in sql_type.upper() for t in _NUMERIC_TYPES)


def _rank(columns: list[str], priority: tuple[str, ...]) -> list[str]:
    def score(name: str) -> int:
        for i, concept in enumerate(priority):
            if column_matches_concept(name, concept):
                return i
        return len(priority)

    return sorted(columns, key=score)


def infer_roles(table: TableSchema) -> ColumnRoles:
    """Pick the headline metric(s), grouping dimensions and date column of a table."""
    names = [name for name, _ in table.columns]
    date_column = next(
        (n for n in names if column_matches_concept(n, "date")),
        next((n for n, t in table.columns if _DATE_PATTERN.search(n) and not _is_numeric(t)), None),
    )
    metrics = [
        n for n, t in table.columns if _is_numeric(t) and not _IDENTIFIER_PATTERN.search(n.lower()) and n != date_column
    ]
    dimensions = [
        n
        for n in table.column_samples
        if n != date_column and not _IDENTIFIER_PATTERN.search(n.lower()) and len(table.column_samples[n]) > 1
    ]
    return ColumnRoles(
        metrics=_rank(metrics, _METRIC_PRIORITY),
        dimensions=_rank(dimensions, _DIMENSION_PRIORITY),
        date_column=date_column,
    )


def starter_questions(table: TableSchema, limit: int = 6) -> list[str]:
    roles = infer_roles(table)
    questions: list[str] = []
    metric = roles.metric
    if metric:
        m = humanize_identifier(metric)
        d1 = humanize_identifier(roles.dimensions[0]) if roles.dimensions else None
        d2 = humanize_identifier(roles.dimensions[1]) if len(roles.dimensions) > 1 else d1
        if d1:
            questions.append(f"Which {d1} has the highest total {m}?")
        if roles.date_column:
            questions.append(f"Show the monthly {m} trend")
        if d2:
            questions.append(f"Top 3 {pluralize(d2)} by total {m}")
            questions.append(f"What is the average {m} by {d2}?")
        questions.append(f"Are there any anomalies in {m}?")
    questions.append("Which columns have missing values?")
    if len(questions) < limit:
        questions.append("How many duplicate rows are there?")
    return questions[:limit]


def follow_up_questions(
    intent: str, metric_column: str | None, dimension_column: str | None, table: TableSchema | None
) -> list[str]:
    """Two or three natural next questions for an answered plan."""
    roles = infer_roles(table) if table is not None else ColumnRoles()
    metric = metric_column if metric_column and metric_column != "*" else roles.metric
    if not metric:
        return ["Which columns have missing values?", "How many duplicate rows are there?"]

    m = humanize_identifier(metric)
    other_dims = [d for d in roles.dimensions if d != dimension_column]
    dim = dimension_column or (roles.dimensions[0] if roles.dimensions else None)
    alt = other_dims[0] if other_dims else None
    has_date = roles.date_column is not None

    candidates: list[str | None]
    if intent in ("ranking", "grouped_comparison"):
        candidates = [
            f"Show the monthly {m} trend" if has_date else None,
            f"Which {humanize_identifier(alt)} has the highest total {m}?" if alt else None,
            f"Which {pluralize(humanize_identifier(dim))} are declining in {m}?" if has_date and dim else None,
            f"Are there any anomalies in {m}?",
        ]
    elif intent in ("trend", "percentage_change"):
        candidates = [
            f"Which {pluralize(humanize_identifier(dim))} are declining in {m}?" if dim else None,
            f"Which {humanize_identifier(dim)} has the highest total {m}?" if dim else None,
            f"Are there any anomalies in {m}?",
        ]
    elif intent == "trend_by_dimension":
        candidates = [
            f"Show the monthly {m} trend" if has_date else None,
            f"Which {humanize_identifier(dim)} has the highest total {m}?" if dim else None,
            f"Are there any anomalies in {m}?",
        ]
    else:  # aggregation, anomaly_detection, anything else
        candidates = [
            f"Which {humanize_identifier(dim)} has the highest total {m}?" if dim else None,
            f"Show the monthly {m} trend" if has_date else None,
            f"Are there any anomalies in {m}?" if intent != "anomaly_detection" else None,
        ]
    return [q for q in candidates if q][:3]
