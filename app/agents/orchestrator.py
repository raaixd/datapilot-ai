"""
Workflow orchestrator.

This is the single place that wires the pipeline together:

    question --> AnalysisPlanner --> SQLGenerator --> validate_sql
             --> AnalyticalDatabase.query --> compute_result_metrics
             --> insight narration --> AnalysisResult

Three intents (missing_data, duplicate_analysis, descriptive_stats) skip the
SQL path entirely and are answered directly from the already-computed
DataProfile -- there's nothing to query for those; the profiler already has
the answer, and generating SQL for them would be pure theater.

It never invents data: if planning fails, if SQL is rejected by the
validator, or if execution raises, the resulting AnalysisResult has
success=False and a clear error message instead of a fabricated answer.
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from app.agents.planner import AnalysisPlan, AnalysisPlanner
from app.agents.question_templates import follow_up_questions
from app.agents.scope_classifier import ScopeResult, classify_scope
from app.agents.sql_generator import SQLGenerator
from app.agents.sql_validator import validate_sql
from app.analytics.metrics import compute_result_metrics
from app.core.config import Settings, get_settings
from app.core.formatting import format_number
from app.core.serialization import dataframe_records, to_json_safe
from app.data.database import AnalyticalDatabase
from app.data.profiler import DataProfile, DataQualityWarning
from app.llm.base import LLMClient
from app.llm.prompts import INSIGHT_SYSTEM_PROMPT, build_insight_user_prompt
from app.visualization.grounded_charts import validate_and_select_chart

logger = logging.getLogger(__name__)

# Rows of a result kept on the AnalysisResult for display and persistence.
# Metrics are always computed over the full result, not this preview.
PREVIEW_ROW_LIMIT = 500


def classify_db_error(error: Exception | str) -> str:
    """Classify a database execution error into an actionable category.

    Categories:
      - 'no_such_column'
      - 'no_such_table'
      - 'syntax_error'
      - 'type_mismatch'
      - 'aggregation_error'
      - 'unknown_error'
    """
    msg = str(error).lower()
    if any(k in msg for k in ("no such column", "has no column", "unknown column", "referenced column")) or (
        "column" in msg and any(k in msg for k in ("not found", "does not exist", "no such", "unknown", "missing"))
    ):
        return "no_such_column"
    if any(k in msg for k in ("no such table", "relation", "doesn't exist")) or (
        "table" in msg and any(k in msg for k in ("not found", "does not exist", "no such"))
    ):
        return "no_such_table"
    if any(k in msg for k in ("group by", "misuse of aggregate", "aggregate function", "must appear in the group by")):
        return "aggregation_error"
    if any(k in msg for k in ("syntax error", "parser error", "parse error", 'near "', "unexpected")):
        return "syntax_error"
    if any(
        k in msg for k in ("mismatch", "conversion error", "incompatible types", "cannot cast", "could not convert")
    ):
        return "type_mismatch"
    return "unknown_error"


def _clean_insight(text: str) -> str:
    """Strip any internal reasoning / chain-of-thought blocks so user only sees factual explanation."""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    return cleaned.strip()


@dataclass
class AnalysisResult:
    question: str
    success: bool
    plan: AnalysisPlan | None = None
    sql: str | None = None
    result_preview: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    insight: str | None = None
    chart_type: str | None = None
    data_quality_warnings: list[DataQualityWarning] = field(default_factory=list)
    follow_up_questions: list[str] = field(default_factory=list)
    error: str | None = None
    validation_warnings: list[str] = field(default_factory=list)
    llm_provider: str | None = None  # e.g. "mock" -- never claim a real model answered when it didn't
    scope: str = (
        "in_scope"  # "in_scope" | "ambiguous" | "out_of_scope" | "unsafe" -- see app/agents/scope_classifier.py
    )
    clarification_options: list[str] = field(default_factory=list)
    notes: list[str] = field(
        default_factory=list
    )  # e.g. "I can't email this" -- surfaced alongside a successful answer
    debug_info: str | None = None  # raw technical detail (exception text, validator errors) -- NEVER shown to
    # normal users; only surfaced by a caller when Settings.debug_mode is True
    retry_count: int = 0
    correction_history: list[dict] = field(default_factory=list)
    sql_error_type: str | None = None
    sql_execution_time_ms: int = 0
    llm_latency_ms: int = 0
    total_latency_ms: int = 0
    result_columns: list[str] = field(default_factory=list)  # column order of the result set
    result_row_count: int = 0  # rows in the full result; result_preview may be truncated


class Orchestrator:
    def __init__(
        self,
        db: AnalyticalDatabase,
        llm_client: LLMClient,
        max_result_rows: int = 1000,
        settings: Settings | None = None,
    ):
        self._db = db
        self._planner = AnalysisPlanner(llm_client)
        self._sql_generator = SQLGenerator(llm_client)
        self._llm = llm_client
        self._max_result_rows = max_result_rows
        settings = settings or get_settings()
        self._llm_provider = settings.llm_provider
        self._max_repair_attempts = max(0, settings.max_sql_repair_attempts)

    def analyze(
        self,
        question: str,
        data_profile: DataProfile | None = None,
        semantic_schema: Any = None,
    ) -> AnalysisResult:
        start_time = time.perf_counter()
        total_llm_time_ms = 0
        total_sql_time_ms = 0

        question = (question or "").strip()
        logger.info("analyze() called: question=%r", question)
        if not question:
            return self._fail(
                question,
                "Question is empty.",
                scope="ambiguous",
                total_latency_ms=int((time.perf_counter() - start_time) * 1000),
            )

        schema = self._db.describe_schema()
        if not schema:
            return self._fail(
                question,
                "No dataset has been loaded. Upload a CSV or Excel file before asking a question.",
                scope="out_of_scope",
                total_latency_ms=int((time.perf_counter() - start_time) * 1000),
            )

        warnings = list(data_profile.warnings) if data_profile else []

        scope_result = classify_scope(question, schema)
        logger.info(
            "Scope classification: scope=%s confidence=%.2f reason=%r",
            scope_result.scope,
            scope_result.confidence,
            scope_result.reason,
        )

        if scope_result.scope == "unsafe":
            logger.warning("Unsafe question blocked before planning: %r", question)
            return self._fail(
                question,
                scope_result.user_facing_message,
                warnings=warnings,
                scope="unsafe",
                total_latency_ms=int((time.perf_counter() - start_time) * 1000),
            )

        if scope_result.scope == "out_of_scope":
            return self._fail(
                question,
                scope_result.user_facing_message,
                warnings=warnings,
                scope="out_of_scope",
                total_latency_ms=int((time.perf_counter() - start_time) * 1000),
            )

        if scope_result.scope == "ambiguous":
            return self._fail(
                question,
                scope_result.user_facing_message,
                warnings=warnings,
                scope="ambiguous",
                clarification_options=scope_result.clarification_options,
                total_latency_ms=int((time.perf_counter() - start_time) * 1000),
            )

        # scope_result.scope == "in_scope" from here on: this question has
        # genuine overlap with the loaded schema. Proceed to planning as
        # before, but if planning still can't resolve a concrete plan, that
        # failure is now known to be an "ambiguous" one (has schema overlap,
        # just not specific enough) rather than a generic/misleading error.
        t_llm0 = time.perf_counter()
        plan = self._planner.plan(question, schema, semantic_schema=semantic_schema)
        total_llm_time_ms += int((time.perf_counter() - t_llm0) * 1000)

        if plan.intent == "unsupported" or (plan.clarification_needed and not plan.is_answerable):
            logger.info("In-scope question could not be resolved to a plan: %s", plan.clarification_needed)
            # "Pick a metric" options only help when the metric is what's missing.
            options = plan.ambiguous_options or (
                self._numeric_column_options(schema) if plan.metric_column is None else []
            )
            return self._fail(
                question,
                plan.clarification_needed
                or "I need a bit more detail to answer that -- could you specify a metric to analyze?",
                plan=plan,
                warnings=warnings,
                scope="ambiguous",
                clarification_options=options,
                llm_latency_ms=total_llm_time_ms,
                total_latency_ms=int((time.perf_counter() - start_time) * 1000),
            )

        if plan.is_profile_only:
            res = self._answer_from_profile(question, plan, data_profile, warnings, scope_result)
            res.llm_latency_ms = total_llm_time_ms
            res.total_latency_ms = int((time.perf_counter() - start_time) * 1000)
            return res

        if plan.intent == "anomaly_detection":
            res = self._answer_anomaly_detection(question, plan, schema, data_profile, warnings, scope_result)
            res.llm_latency_ms = total_llm_time_ms
            res.total_latency_ms = int((time.perf_counter() - start_time) * 1000)
            return res

        if not plan.is_answerable:
            return self._fail(
                question,
                plan.clarification_needed or "I need a bit more detail to answer that.",
                plan=plan,
                warnings=warnings,
                scope="ambiguous",
                llm_latency_ms=total_llm_time_ms,
                total_latency_ms=int((time.perf_counter() - start_time) * 1000),
            )

        t_llm0 = time.perf_counter()
        raw_sql = self._sql_generator.generate(plan, schema, semantic_schema=semantic_schema)
        total_llm_time_ms += int((time.perf_counter() - t_llm0) * 1000)

        validation = validate_sql(raw_sql, schema, max_result_rows=self._max_result_rows)
        if not validation.is_valid:
            logger.warning("Generated SQL failed validation: %s", validation.errors)
            return self._fail(
                question,
                "That question produced a query that didn't pass our safety checks, so I didn't run it. "
                "Try rephrasing it more simply, or ask about a different metric.",
                plan=plan,
                sql=raw_sql,
                warnings=warnings,
                scope="in_scope",
                debug_info="SQL validation errors: " + "; ".join(validation.errors),
                llm_latency_ms=total_llm_time_ms,
                total_latency_ms=int((time.perf_counter() - start_time) * 1000),
            )

        current_sql = validation.safe_sql
        result_df = None
        retries_remaining = self._max_repair_attempts
        retry_count = 0
        correction_history: list[dict] = []
        last_error = None
        sql_error_type = None

        while True:
            t_sql0 = time.perf_counter()
            try:
                result_df = self._db.query(current_sql, max_rows=self._max_result_rows)
                total_sql_time_ms += int((time.perf_counter() - t_sql0) * 1000)
                break
            except Exception as exc:  # surfaced, never swallowed
                total_sql_time_ms += int((time.perf_counter() - t_sql0) * 1000)
                last_error = exc
                sql_error_type = classify_db_error(exc)
                logger.warning("Query execution failed (attempt %d, type=%s): %s", retry_count + 1, sql_error_type, exc)
                correction_history.append(
                    {
                        "attempt": retry_count + 1,
                        "sql": current_sql,
                        "error": str(exc),
                        "error_type": sql_error_type,
                    }
                )
                if retries_remaining <= 0:
                    break
                retries_remaining -= 1
                retry_count += 1

                try:
                    t_llm0 = time.perf_counter()
                    corrected_raw = self._sql_generator.correct(
                        failing_sql=current_sql,
                        error_message=str(exc),
                        schema=schema,
                        question=question,
                        semantic_schema=semantic_schema,
                        error_type=sql_error_type,
                    )
                    total_llm_time_ms += int((time.perf_counter() - t_llm0) * 1000)
                except Exception as gen_exc:
                    logger.warning("SQL correction generation failed: %s", gen_exc)
                    break

                # Re-run full SQL safety validation on the regenerated query
                corrected_val = validate_sql(corrected_raw, schema, max_result_rows=self._max_result_rows)
                if not corrected_val.is_valid:
                    logger.warning("Corrected SQL failed safety validation: %s", corrected_val.errors)
                    return self._fail(
                        question,
                        "That question produced a query that failed execution, and the corrected query "
                        "did not pass our safety checks.",
                        plan=plan,
                        sql=corrected_raw,
                        warnings=warnings,
                        scope="in_scope",
                        debug_info="SQL correction validation errors: " + "; ".join(corrected_val.errors),
                        retry_count=retry_count,
                        correction_history=correction_history,
                        sql_error_type=sql_error_type,
                        sql_execution_time_ms=total_sql_time_ms,
                        llm_latency_ms=total_llm_time_ms,
                        total_latency_ms=int((time.perf_counter() - start_time) * 1000),
                    )
                current_sql = corrected_val.safe_sql
                validation = corrected_val

        if result_df is None:
            return self._fail(
                question,
                "I generated a query for that but it failed to run against your data. "
                "This can happen with unusual column types or values -- try a simpler question.",
                plan=plan,
                sql=current_sql,
                warnings=warnings,
                validation_warnings=validation.warnings,
                scope="in_scope",
                debug_info=f"Query execution failed after {retry_count} retries: {last_error!r}",
                retry_count=retry_count,
                correction_history=correction_history,
                sql_error_type=sql_error_type,
                sql_execution_time_ms=total_sql_time_ms,
                llm_latency_ms=total_llm_time_ms,
                total_latency_ms=int((time.perf_counter() - start_time) * 1000),
            )

        metric_alias = plan.metric_alias or "value"
        metrics = compute_result_metrics(result_df, metric_alias, plan.dimension_column)

        is_empty_or_null = result_df.empty or (
            len(result_df) == 1
            and (
                result_df.isna().all().all()
                or (metric_alias in result_df.columns and pd.isna(result_df[metric_alias].iloc[0]))
            )
        )

        if is_empty_or_null:
            insight = "No matching records were found for this query in the dataset."
        else:
            t_llm0 = time.perf_counter()
            insight = self._narrate(question, validation.safe_sql, result_df, metrics)
            total_llm_time_ms += int((time.perf_counter() - t_llm0) * 1000)

        follow_ups = _default_follow_ups(plan, schema)
        notes = [scope_result.unsupported_action_note] if scope_result.unsupported_action_note else []

        # Grounded chart selection
        chart_type = validate_and_select_chart(
            plan.chart_type,
            result_df,
            dimension_col=plan.dimension_column,
            metric_col=plan.metric_alias or plan.metric_column,
        )

        total_latency_ms = int((time.perf_counter() - start_time) * 1000)

        return AnalysisResult(
            question=question,
            success=True,
            plan=plan,
            sql=validation.safe_sql,
            result_preview=dataframe_records(result_df, PREVIEW_ROW_LIMIT),
            result_columns=[str(c) for c in result_df.columns],
            result_row_count=len(result_df),
            metrics=metrics,
            insight=insight,
            chart_type=chart_type,
            data_quality_warnings=warnings,
            follow_up_questions=follow_ups,
            validation_warnings=validation.warnings,
            llm_provider=self._llm_provider,
            scope="in_scope",
            notes=notes,
            retry_count=retry_count,
            correction_history=correction_history,
            sql_error_type=sql_error_type,
            sql_execution_time_ms=total_sql_time_ms,
            llm_latency_ms=total_llm_time_ms,
            total_latency_ms=total_latency_ms,
        )

    def _answer_from_profile(
        self,
        question: str,
        plan: AnalysisPlan,
        data_profile: DataProfile | None,
        warnings: list,
        scope_result: ScopeResult | None = None,
    ) -> AnalysisResult:
        """Answer missing_data / duplicate_analysis / descriptive_stats directly
        from the DataProfile -- no SQL, no query execution. If no profile was
        supplied, this fails honestly rather than fabricating numbers."""
        if data_profile is None:
            return self._fail(
                question,
                "This question needs the dataset's data-quality profile, which hasn't been computed yet.",
                plan=plan,
                warnings=warnings,
                scope="in_scope",
            )

        if plan.intent == "missing_data":
            missing_cols = sorted(
                (c for c in data_profile.columns if c.null_count > 0), key=lambda c: c.null_count, reverse=True
            )
            total_missing = sum(c.null_count for c in missing_cols)
            if missing_cols:
                worst = missing_cols[0]
                verb = "has" if len(missing_cols) == 1 else "have"
                insight = (
                    f"{len(missing_cols)} of {data_profile.column_count} columns {verb} missing values, "
                    f"{total_missing:,} empty cells in total. '{worst.name}' is the most affected, "
                    f"with {worst.null_count:,} missing ({worst.null_pct:.1f}% of rows)."
                )
            else:
                insight = f"No missing values: all {data_profile.column_count} columns are fully populated."
            metrics = {
                "columns_with_missing_values": len(missing_cols),
                "total_missing_cells": total_missing,
            }
            preview = [{"column": c.name, "null_count": c.null_count, "null_pct": c.null_pct} for c in missing_cols]
            follow_ups = ["Are there any duplicate rows?"]
        elif plan.intent == "duplicate_analysis":
            dupes = data_profile.duplicate_row_count
            pct = (dupes / data_profile.row_count * 100) if data_profile.row_count else 0.0
            insight = (
                f"{dupes:,} of {data_profile.row_count:,} rows ({pct:.1f}%) are exact duplicates of another row."
                if dupes
                else f"No duplicate rows: all {data_profile.row_count:,} rows are distinct."
            )
            metrics = {"duplicate_row_count": dupes, "row_count": data_profile.row_count}
            preview = []
            follow_ups = ["Which columns have missing values?"]
        else:  # descriptive_stats
            numeric = sum(1 for c in data_profile.columns if c.mean is not None)
            insight = (
                f"The dataset has {data_profile.row_count:,} rows across {data_profile.column_count} columns, "
                f"{numeric} of them numeric."
            )
            metrics = {"row_count": data_profile.row_count, "column_count": data_profile.column_count}
            preview = [
                {
                    "column": c.name,
                    "type": c.inferred_type,
                    "mean": c.mean,
                    "min": c.min,
                    "max": c.max,
                    "distinct_count": c.distinct_count,
                }
                for c in data_profile.columns
            ]
            follow_ups = ["Which columns have missing values?"]

        notes = [scope_result.unsupported_action_note] if scope_result and scope_result.unsupported_action_note else []
        return AnalysisResult(
            question=question,
            success=True,
            plan=plan,
            sql=None,
            result_preview=to_json_safe(preview),
            result_columns=list(preview[0].keys()) if preview else [],
            result_row_count=len(preview),
            metrics=metrics,
            insight=insight,
            chart_type="table",
            data_quality_warnings=warnings,
            follow_up_questions=follow_ups,
            llm_provider=self._llm_provider,
            scope="in_scope",
            notes=notes,
        )

    def _answer_anomaly_detection(
        self,
        question: str,
        plan: AnalysisPlan,
        schema,
        data_profile: DataProfile | None,
        warnings: list,
        scope_result: ScopeResult | None = None,
        z_threshold: float = 2.0,
    ) -> AnalysisResult:
        """Flag rows whose metric value is more than `z_threshold` standard
        deviations from the column's mean.

        WHY THIS BYPASSES THE NORMAL SQL-GENERATION PATH: SQLite has no
        built-in STDDEV (and no guaranteed SQRT depending on build), so
        asking the LLM to write a self-contained "detect outliers" SQL
        query would either fail outright or require it to invent a mean/
        stddev approximation -- exactly the kind of number-fabrication this
        whole pipeline is built to avoid. The mean and standard deviation
        used here instead come from `app/data/profiler.py`'s ALREADY
        COMPUTED, ALREADY TESTED column statistics (real pandas math, done
        once at profiling time) -- they're substituted into the query as
        literal numbers, so the SQL itself is trivial (a single WHERE
        clause) and still goes through the normal `validate_sql()` safety
        check before running, same as every other query in this app.
        """
        if data_profile is None:
            return self._fail(
                question,
                "Detecting anomalies needs the dataset's data-quality profile, which hasn't been computed yet.",
                plan=plan,
                warnings=warnings,
                scope="in_scope",
            )

        column_profile = next((c for c in data_profile.columns if c.name == plan.metric_column), None)
        if column_profile is None or not all(
            isinstance(v, (int, float)) and math.isfinite(v) for v in (column_profile.mean, column_profile.std)
        ):
            # No usable statistics: an empty or non-numeric column, a single
            # value (std is NaN) or infinite values.
            return self._fail(
                question,
                f"I don't have enough statistics on '{plan.metric_column}' to detect anomalies in it "
                f"(it may be empty, not numeric, or have too few values).",
                plan=plan,
                warnings=warnings,
                scope="in_scope",
            )
        if column_profile.std == 0:
            return AnalysisResult(
                question=question,
                success=True,
                plan=plan,
                sql=None,
                metrics={"anomaly_count": 0, "mean": column_profile.mean, "std": 0},
                insight=f"Every value in '{plan.metric_column}' is the same ({column_profile.mean}), "
                f"so there's no variation to detect anomalies against.",
                chart_type="table",
                data_quality_warnings=warnings,
                llm_provider=self._llm_provider,
                scope="in_scope",
            )

        sql = (
            f'SELECT * FROM "{plan.table}" WHERE ABS("{plan.metric_column}" - {column_profile.mean}) '
            f"> {z_threshold} * {column_profile.std} LIMIT {self._max_result_rows}"
        )
        validation = validate_sql(sql, schema, max_result_rows=self._max_result_rows)
        if not validation.is_valid:
            logger.error("Internally constructed anomaly-detection SQL failed validation: %s", validation.errors)
            return self._fail(
                question,
                "I couldn't safely construct an anomaly-detection query for that column.",
                plan=plan,
                warnings=warnings,
                scope="in_scope",
                debug_info="Anomaly SQL validation errors: " + "; ".join(validation.errors),
            )

        t_sql0 = time.perf_counter()
        try:
            result_df = self._db.query(validation.safe_sql, max_rows=self._max_result_rows)
            sql_exec_ms = int((time.perf_counter() - t_sql0) * 1000)
        except Exception as exc:
            sql_exec_ms = int((time.perf_counter() - t_sql0) * 1000)
            logger.exception("Anomaly-detection query execution failed")
            return self._fail(
                question,
                "I tried to check for anomalies but the query failed to run against your data.",
                plan=plan,
                sql=validation.safe_sql,
                warnings=warnings,
                scope="in_scope",
                debug_info=f"Query execution failed: {exc!r}",
                sql_execution_time_ms=sql_exec_ms,
                sql_error_type=classify_db_error(exc),
            )

        count = len(result_df)
        metrics = {
            "anomaly_count": count,
            "mean": column_profile.mean,
            "std": column_profile.std,
            "z_threshold": z_threshold,
            "row_count": data_profile.row_count,
        }
        mean, std = format_number(column_profile.mean), format_number(column_profile.std)
        if count == 0:
            insight = (
                f"Nothing unusual: no '{plan.metric_column}' value is more than {z_threshold:g} standard "
                f"deviations from the mean of {mean}."
            )
        else:
            share = count / data_profile.row_count * 100 if data_profile.row_count else 0.0
            insight = (
                f"{count:,} of {data_profile.row_count:,} rows ({share:.1f}%) have a '{plan.metric_column}' value "
                f"more than {z_threshold:g} standard deviations from the mean of {mean} (standard deviation {std})."
            )
        notes = [scope_result.unsupported_action_note] if scope_result and scope_result.unsupported_action_note else []

        return AnalysisResult(
            question=question,
            success=True,
            plan=plan,
            sql=validation.safe_sql,
            result_preview=dataframe_records(result_df, PREVIEW_ROW_LIMIT),
            result_columns=[str(c) for c in result_df.columns],
            result_row_count=len(result_df),
            metrics=metrics,
            insight=insight,
            chart_type="table",
            data_quality_warnings=warnings,
            follow_up_questions=_default_follow_ups(plan, schema),
            validation_warnings=validation.warnings,
            llm_provider=self._llm_provider,
            scope="in_scope",
            notes=notes,
            sql_execution_time_ms=sql_exec_ms,
        )

    def _fail(
        self,
        question: str,
        error: str,
        plan: AnalysisPlan | None = None,
        sql: str | None = None,
        warnings: list | None = None,
        validation_warnings: list | None = None,
        scope: str = "out_of_scope",
        clarification_options: list[str] | None = None,
        debug_info: str | None = None,
        retry_count: int = 0,
        correction_history: list[dict] | None = None,
        sql_error_type: str | None = None,
        sql_execution_time_ms: int = 0,
        llm_latency_ms: int = 0,
        total_latency_ms: int = 0,
    ) -> AnalysisResult:
        return AnalysisResult(
            question=question,
            success=False,
            plan=plan,
            sql=sql,
            error=error,
            data_quality_warnings=warnings or [],
            validation_warnings=validation_warnings or [],
            llm_provider=self._llm_provider,
            scope=scope,
            clarification_options=clarification_options or [],
            debug_info=debug_info,
            retry_count=retry_count,
            correction_history=correction_history or [],
            sql_error_type=sql_error_type,
            sql_execution_time_ms=sql_execution_time_ms,
            llm_latency_ms=llm_latency_ms,
            total_latency_ms=total_latency_ms,
        )

    def _numeric_column_options(self, schema) -> list[str]:
        options = []
        for table in schema.values():
            for name, sqltype in table.columns:
                if any(t in sqltype.upper() for t in ("INT", "REAL", "FLOAT", "DOUBLE", "NUM", "DECIMAL")):
                    options.append(name)
        return options[:5]

    def _narrate(self, question: str, sql: str, result_df: pd.DataFrame, metrics: dict) -> str:
        preview = "(no rows)" if result_df.empty else result_df.head(10).to_string(index=False)
        user_prompt = build_insight_user_prompt(question, sql, preview, json.dumps(metrics))
        raw = self._llm.complete(INSIGHT_SYSTEM_PROMPT, user_prompt)
        return _clean_insight(raw)


def _default_follow_ups(plan: AnalysisPlan, schema: dict | None = None) -> list[str]:
    table = (schema or {}).get(plan.table) if plan.table else None
    return follow_up_questions(plan.intent, plan.metric_column, plan.dimension_column, table)
