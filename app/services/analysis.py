"""Running, persisting and rebuilding analyses.

An analysis is persisted across three tables (run, query, result) plus a
`details_json` blob on the result. `to_payload` rebuilds the exact API shape
from those rows, so a freshly run analysis and one loaded later from history
are indistinguishable to the client.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.agents.orchestrator import AnalysisResult
from app.agents.planner import AnalysisPlan
from app.core.observability import get_metrics_collector
from app.core.serialization import to_json_safe
from app.db.models import AnalysisRun, Dataset
from app.db.repositories.analysis_repo import AnalysisRepository
from app.services.runtime import DatasetRuntime

logger = logging.getLogger(__name__)

_STORED_ROW_LIMIT = 500
_GENERIC_FAILURE = (
    "Something went wrong while analyzing this question. Try rephrasing it, or ask about a different metric."
)

_active_lock = threading.Lock()
_active_count = 0


def derive_status(scope: str, success: bool, clarification_options: list[str]) -> str:
    if scope == "unsafe":
        return "refused"
    if scope == "out_of_scope":
        return "out_of_scope"
    if scope == "ambiguous" or clarification_options:
        return "needs_clarification"
    return "completed" if success else "failed"


_OPTION_COLUMN = re.compile(r"^(?P<label>.*?)\s*\((?P<column>[^()]+)\)\s*$")


def build_clarifications(
    question: str,
    options: list[str],
    *,
    was_planned: bool,
    has_date_column: bool,
    missing_reference: str | None = None,
) -> list[dict[str, str]]:
    """Turn bare clarification options into ready-to-ask follow-up questions.

    Options arrive either as a column name (`revenue`) or as a labelled column
    (`total revenue (revenue)`). A question that was merely missing its metric
    ("best-selling product?") is re-asked with that metric appended; a question
    too vague to plan at all ("how are sales doing?") becomes a concrete
    question about the chosen metric.
    """
    base = question.strip().rstrip("?.! ")
    clarifications = []
    for option in options:
        match = _OPTION_COLUMN.match(option)
        column = (match.group("column") if match else option).strip()
        label = (match.group("label") if match else "").strip() or column.replace("_", " ")
        if missing_reference:
            pattern = rf"\b{re.escape(missing_reference)}\b"
            spoken = column.replace("_", " ")
            if missing_reference.endswith("s") and not spoken.endswith("s"):
                spoken = spoken[:-1] + "ies" if re.search(r"[^aeiou]y$", spoken) else spoken + "s"
            follow_up = (
                re.sub(pattern, spoken, base, count=1, flags=re.IGNORECASE)
                if re.search(pattern, base, re.IGNORECASE)
                else f"{base} by {spoken}"
            ) + "?"
        elif not was_planned:
            spoken = column.replace("_", " ")
            follow_up = f"How did {spoken} change over time?" if has_date_column else f"What is the total {spoken}?"
        else:
            follow_up = f"{base} by {column}?"
        clarifications.append({"label": label[:1].upper() + label[1:], "column": column, "question": follow_up})
    return clarifications


def build_chart_spec(
    chart_type: str | None,
    plan: dict[str, Any] | None,
    columns: list[str],
    rows: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """A plottable chart for the result, or None when a chart would mislead or say nothing."""
    kind = {"bar": "bar", "pie": "bar", "line": "line"}.get((chart_type or "").lower())
    if kind is None or not plan or len(rows) < 2:
        return None

    def numeric(col: str) -> bool:
        values = [r.get(col) for r in rows if r.get(col) is not None]
        return bool(values) and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)

    alias = plan.get("metric_alias")
    y = alias if alias in columns and numeric(alias) else next((c for c in columns if numeric(c)), None)
    if y is None:
        return None

    period = "period" if "period" in columns else None
    dimension = plan.get("dimension_column") if plan.get("dimension_column") in columns else None
    if period and dimension:
        return {"type": "line", "x": period, "y": y, "series": dimension}
    if period:
        return {"type": "line", "x": period, "y": y, "series": None}
    x = dimension or next((c for c in columns if c != y and not numeric(c)), None)
    if x is None:
        return None
    return {"type": kind, "x": x, "y": y, "series": None}


def _plan_dict(plan: AnalysisPlan | None) -> dict[str, Any] | None:
    if plan is None:
        return None
    data = asdict(plan)
    data.pop("sort_desc", None)
    data["filters"] = [
        {"column": f.get("column", ""), "op": f.get("op", "="), "value": str(f.get("value", ""))}
        for f in (data.get("filters") or [])
        if isinstance(f, dict)
    ]
    return to_json_safe(data)


def plan_from_dict(data: dict[str, Any] | None) -> AnalysisPlan | None:
    """Rebuild an AnalysisPlan from its persisted dict (used when compiling reports)."""
    if not data:
        return None
    try:
        return AnalysisPlan(
            intent=data.get("intent", "unsupported"),
            table=data.get("table"),
            metric_column=data.get("metric_column"),
            aggregation=data.get("aggregation"),
            dimension_column=data.get("dimension_column"),
            date_column=data.get("date_column"),
            filters=data.get("filters") or [],
            chart_type=data.get("chart_type") or "table",
            clarification_needed=data.get("clarification_needed"),
            sort_direction=data.get("sort_direction"),
            limit=data.get("limit"),
            time_granularity=data.get("time_granularity") or "month",
            metric_alias=data.get("metric_alias"),
            ambiguous_options=data.get("ambiguous_options") or [],
            question=data.get("question") or "",
        )
    except TypeError:
        return None


def _execute(runtime: DatasetRuntime, question: str) -> AnalysisResult:
    global _active_count
    collector = get_metrics_collector()
    with _active_lock:
        _active_count += 1
        collector.set_active_analyses(_active_count)
    try:
        return runtime.orchestrator.analyze(
            question=question,
            data_profile=runtime.profile,
            semantic_schema=runtime.semantic_schema,
        )
    except Exception:
        logger.exception("Analysis crashed for question %r", question)
        return AnalysisResult(question=question, success=False, error=_GENERIC_FAILURE, scope="in_scope")
    finally:
        with _active_lock:
            _active_count -= 1
            collector.set_active_analyses(_active_count)


def run_analysis(session: Session, dataset: Dataset, runtime: DatasetRuntime, question: str) -> AnalysisRun:
    """Answer `question` against the dataset and persist the full result."""
    result = _execute(runtime, question.strip())
    if result.retry_count > 0:
        get_metrics_collector().record_sql_repair()

    plan = _plan_dict(result.plan)
    rows = to_json_safe(result.result_preview[:_STORED_ROW_LIMIT])
    columns = list(result.result_columns) or (list(rows[0].keys()) if rows else [])
    status = derive_status(result.scope, result.success, result.clarification_options)
    message = None if status == "completed" else (result.error or _GENERIC_FAILURE)

    details = {
        "status": status,
        "message": message,
        "plan": plan,
        "columns": columns,
        "row_count": max(result.result_row_count, len(rows)),
        "chart": build_chart_spec(result.chart_type, plan, columns, rows) if status == "completed" else None,
        "follow_up_questions": list(result.follow_up_questions) if status == "completed" else [],
        "clarification_options": list(result.clarification_options),
        "clarifications": build_clarifications(
            question,
            list(result.clarification_options),
            was_planned=result.plan is not None,
            has_date_column=any(c.inferred_type == "datetime" for c in runtime.profile.columns),
            missing_reference=result.plan.missing_reference if result.plan else None,
        ),
        "notes": list(result.notes),
        "data_quality_warnings": [to_json_safe(vars(w)) for w in result.data_quality_warnings],
        "llm_latency_ms": result.llm_latency_ms,
        "sql_error_type": result.sql_error_type,
    }

    repo = AnalysisRepository(session)
    run = repo.create_analysis_run(
        dataset_id=dataset.id,
        question=result.question or question,
        scope=result.scope,
        llm_provider=result.llm_provider,
    )
    if result.sql or result.correction_history:
        repo.create_analysis_query(
            analysis_id=run.id,
            sql=result.sql or "",
            execution_time_ms=result.sql_execution_time_ms,
            repair_count=result.retry_count,
            status="SUCCESS" if result.success else "FAILED",
            error=None if result.success else message,
            correction_history=to_json_safe(result.correction_history),
        )
    res = repo.create_analysis_result(
        analysis_id=run.id,
        row_count=details["row_count"],
        result_preview=rows,
        metrics=to_json_safe(result.metrics),
        insight_text=result.insight if status == "completed" else None,
        chart_type=result.chart_type,
    )
    res.details_json = to_json_safe(details)
    repo.complete_analysis_run(
        analysis_id=run.id,
        latency_ms=result.total_latency_ms,
        status="COMPLETED" if result.success else "FAILED",
        llm_provider=result.llm_provider,
    )
    session.flush()
    return run


def to_payload(run: AnalysisRun) -> dict[str, Any]:
    """The `Analysis` response shape for a persisted run."""
    result = run.result
    query = run.queries[0] if run.queries else None
    details = (result.details_json if result else None) or {}
    success = run.status == "COMPLETED"
    clarification_options = details.get("clarification_options") or []
    status = details.get("status") or derive_status(run.scope, success, clarification_options)
    message = details.get("message")
    if status != "completed" and not message:
        message = (query.error if query else None) or _GENERIC_FAILURE

    rows = (result.preview_json if result else None) or []
    columns = details.get("columns") or (list(rows[0].keys()) if rows else [])
    created = run.started_at or datetime.now(UTC)
    sql_ms = query.execution_time_ms if query else 0
    return {
        "id": run.id,
        "dataset_id": run.dataset_id,
        "question": run.question,
        "status": status,
        "scope": run.scope or "in_scope",
        "success": success,
        "insight": result.insight_text if result else None,
        "message": message,
        "sql": (query.sql or None) if query else None,
        "plan": details.get("plan"),
        "columns": columns,
        "rows": rows,
        "row_count": details.get("row_count", result.row_count if result else 0),
        "metrics": (result.metrics_json if result else None) or {},
        "chart": details.get("chart"),
        "follow_up_questions": details.get("follow_up_questions") or [],
        "clarification_options": clarification_options,
        "clarifications": details.get("clarifications")
        or build_clarifications(
            run.question,
            clarification_options,
            was_planned=details.get("plan") is not None,
            has_date_column=False,
            missing_reference=(details.get("plan") or {}).get("missing_reference"),
        ),
        "notes": details.get("notes") or [],
        "data_quality_warnings": details.get("data_quality_warnings") or [],
        "llm_provider": run.llm_provider,
        "retry_count": query.repair_count if query else 0,
        "correction_history": (query.correction_history_json if query else None) or [],
        "timings": {
            "llm_ms": int(details.get("llm_latency_ms") or 0),
            "sql_ms": int(sql_ms or 0),
            "total_ms": int(run.latency_ms or 0),
        },
        "created_at": _iso(created),
    }


def to_analysis_result(run: AnalysisRun) -> AnalysisResult:
    """Rebuild the orchestrator-level result (used by the report generator)."""
    payload = to_payload(run)
    return AnalysisResult(
        question=payload["question"],
        success=payload["status"] == "completed",
        plan=plan_from_dict(payload["plan"]),
        sql=payload["sql"],
        result_preview=payload["rows"],
        metrics=payload["metrics"],
        insight=payload["insight"],
        chart_type=(payload["chart"] or {}).get("type") or (run.result.chart_type if run.result else None),
        error=payload["message"],
        retry_count=payload["retry_count"],
        sql_execution_time_ms=payload["timings"]["sql_ms"],
        total_latency_ms=payload["timings"]["total_ms"],
        llm_provider=payload["llm_provider"],
        scope=payload["scope"],
    )


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()
