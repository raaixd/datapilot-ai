"""
Deterministic mock LLM client.

This is NOT a toy stub that returns a fixed string. It parses the actual
schema (including a handful of real sample values for low-cardinality text
columns, and synonym-aware concept matching via app/data/column_matcher.py)
and applies keyword/phrase rules to the actual question text, so the rest
of the pipeline (planner -> validator -> executor -> analytics -> report)
can be exercised end-to-end, deterministically, with no network access and
no API key. This is what the automated test suite and the evaluation
harness (eval/run_eval.py) run against.

It is intentionally simple: it is a stand-in for an LLM, not a
reimplementation of one. Swapping LLM_PROVIDER to "anthropic" or "ollama"
replaces this with a real model; the rest of the app is unaware of the
difference (see app/llm/base.py). The system never claims to have used an
LLM when running in this mode -- see AnalysisResult.llm_provider, set from
config, and surfaced in the UI/API/reports.
"""

from __future__ import annotations

import json
import re

from app.agents.intent_hints import COUNT_HINTS, DESCRIPTIVE_STATS_HINTS, DUPLICATE_HINTS, MISSING_DATA_HINTS
from app.analytics.metrics import compute_metric_alias
from app.core.formatting import format_number, format_percent, humanize_identifier, pluralize
from app.data.column_matcher import (
    CONCEPT_SYNONYMS,
    extract_limit,
    find_columns_for_concept,
    is_singular_ranking_phrase,
    mentioned_in_text,
    normalize,
)
from app.llm.base import LLMClient

_TIME_HINTS = ["trend", "over time", "monthly", "month", "quarter", "quarterly", "weekly", "daily", "yearly"]
_RANK_HINTS = [
    "top",
    "highest",
    "lowest",
    "best",
    "worst",
    "rank",
    "ranking",
    "maximum",
    "minimum",
    "largest",
    "smallest",
    "most",
    "least",
]
_MIN_HINTS = ["lowest", "worst", "bottom", "smallest", "minimum", "least", "declining", "decreasing"]
_COMPARE_HINTS = ["compare", "versus", "vs", "difference between"]
_DIST_HINTS = ["distribution", "breakdown", "split", "by category", "segment"]
_PERCENT_CHANGE_HINTS = ["percentage change", "percent change", "% change", "growth rate", "growth over"]
_ANOMALY_HINTS = ["anomaly", "anomalies", "outlier", "outliers", "unusual value", "irregular value", "suspicious value"]
_DECLINE_HINTS = ["declining", "decreasing", "dropped", "falling", "which products experienced decline"]
_AMBIGUOUS_BEST_SELLING = ["best-selling", "best selling", "best seller", "most popular"]
# Words that, after "by"/"in", make a "best-selling" question unambiguous.
_METRIC_WORDS = ["revenue", "sales", "units", "units sold", "quantity", "amount", "orders"]
_ASC_PHRASES = ["ascending order", "lowest to highest", "smallest to largest", "increasing order"]
_DESC_PHRASES = ["descending order", "highest to lowest", "largest to smallest", "decreasing order"]

_METRIC_CONCEPTS_PRIORITY = ["revenue", "quantity", "price", "profit"]


def _is_numeric_type(sqltype: str) -> bool:
    return any(t in sqltype.upper() for t in ["INT", "REAL", "FLOAT", "DOUBLE", "NUM", "DECIMAL"])


def _is_text_type(sqltype: str) -> bool:
    return any(t in sqltype.upper() for t in ["CHAR", "TEXT", "VARCHAR", "STRING", "OBJECT"])


# One column line of describe_schema_text(). The name is matched greedily up
# to the *last* "(TYPE...)" group so names containing spaces, dots, hyphens
# or their own parentheses ("Revenue (USD)") survive intact.
_SCHEMA_LINE = re.compile(
    r"^-\s+(.+)\s+\(([A-Za-z][A-Za-z0-9_ ]*)(?:,[^\)]*)?\)(?:\s*\[[^\]]*\])?(?:\s*values:\s*\[(.*)\])?$"
)


def _parse_schema_block(schema_description: str) -> dict[str, dict]:
    """Parse the pipe-formatted schema text produced by
    app.agents.planner.describe_schema_text(). Returns, per table:
        {"columns": [(name, type), ...], "samples": {col_name: [value, ...]}}
    """
    tables: dict[str, dict] = {}
    current_table = None
    for line in schema_description.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("TABLE "):
            current_table = line[len("TABLE ") :].split(" ")[0].strip(":")
            tables[current_table] = {"columns": [], "samples": {}}
        elif line.startswith("- ") and current_table:
            m = _SCHEMA_LINE.match(line)
            if m:
                col_name, col_type, values_blob = m.group(1), m.group(2).strip(), m.group(3)
                tables[current_table]["columns"].append((col_name, col_type))
                if values_blob:
                    tables[current_table]["samples"][col_name] = [
                        v.strip() for v in values_blob.split(",") if v.strip()
                    ]
    return tables


def _extract_filters(qlower: str, samples: dict[str, list[str]]) -> list[dict]:
    """Match real sample values against the question text, so a phrase like
    '...for the North region' becomes a WHERE filter on an actual known
    value -- never an invented one."""
    filters = []
    for column, values in samples.items():
        for value in values:
            if re.search(rf"\b{re.escape(value.lower())}\b", qlower):
                filters.append({"column": column, "op": "=", "value": value})
                break
    return filters


_INTERROGATIVE_STOPWORDS = {
    "which",
    "what",
    "who",
    "whom",
    "whose",
    "show",
    "list",
    "compare",
    "rank",
    "give",
    "find",
    "tell",
    "how",
    "are",
    "is",
    "the",
    "total",
    "average",
    "display",
}


# Words that legitimately follow "by" without naming a categorical column.
_BY_NON_DIMENSIONS = set(_METRIC_WORDS) | {
    "month",
    "months",
    "monthly",
    "year",
    "years",
    "yearly",
    "quarter",
    "quarters",
    "week",
    "weeks",
    "day",
    "days",
    "date",
    "time",
    "period",
    "periods",
    "value",
    "volume",
    "count",
    "number",
    "percentage",
    "percent",
    "far",
    "how",
    "much",
    "default",
    "itself",
    "name",
}
_BY_NON_DIMENSIONS |= {
    "row",
    "rows",
    "record",
    "records",
    "entry",
    "entries",
    "transaction",
    "transactions",
    "order",
    "orders",
    "sale",
    "sales",
    "result",
    "results",
    "item",
    "items",
    "one",
    "ones",
    "performer",
    "performers",
    "performing",
    "selling",
    "seller",
    "sellers",
    "earning",
    "earners",
    "highest",
    "lowest",
    "most",
    "least",
    "biggest",
    "largest",
    "smallest",
}
_GROUPING_CONCEPTS = ("product", "region", "category", "channel", "customer")
_GROUPING_CUES = re.compile(r"\b(by|per|each|which|what|top|bottom|across|between)\b")
# Phrases that name the thing being grouped: "by country", "per store",
# "top 5 cities", "which warehouse".
_GROUPING_NOUN_PATTERNS = (
    re.compile(r"\b(?:by|per)\s+(?:the\s+|each\s+|total\s+)?([a-z]+)"),
    re.compile(r"\b(?:top|bottom)\s+(?:\d+\s+|ten\s+|five\s+|three\s+)?([a-z]+)"),
    re.compile(r"\bwhich\s+([a-z]+)"),
)


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if re.search(r"(s|x|ch|sh)es$", word):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _word_matches_synonym(word: str, synonym: str) -> bool:
    return word == synonym or _singular(word) == synonym


def _is_known_grouping_word(word: str, columns: list[tuple[str, str]]) -> bool:
    if word in _BY_NON_DIMENSIONS or _singular(word) in _BY_NON_DIMENSIONS:
        return True
    for name, _ in columns:
        parts = normalize(name).split()
        if mentioned_in_text(name, word) or word in parts or _singular(word) in parts:
            return True
    return any(
        _word_matches_synonym(word, syn)
        for synonyms in CONCEPT_SYNONYMS.values()
        for syn in synonyms
        if " " not in syn and "_" not in syn
    )


def _missing_dimension_reference(
    qlower: str, columns: list[tuple[str, str]], rank_hint: bool
) -> tuple[str, str] | None:
    """Name a grouping the question asks for but the schema lacks.

    Returns `(word_in_question, display_name)` or None. Only fires when the
    question actually groups ("by region", "top regions", "which region")
    and the word appears whole -- a stray substring is never enough.
    """
    if not (rank_hint or _GROUPING_CUES.search(qlower)):
        return None
    # "sales by country", "top 5 cities": a grouping noun no column or concept explains.
    for pattern in _GROUPING_NOUN_PATTERNS:
        match = pattern.search(qlower)
        if match and not _is_known_grouping_word(match.group(1), columns):
            word = match.group(1)
            return word, f"'{_singular(word)}'"
    for concept in _GROUPING_CONCEPTS:
        synonyms = [syn for syn in CONCEPT_SYNONYMS.get(concept, [concept]) if " " not in syn and "_" not in syn]
        mentioned = next(
            (w for w in re.findall(r"[a-z]+", qlower) if any(_word_matches_synonym(w, syn) for syn in synonyms)),
            None,
        )
        if mentioned is None:
            continue
        if find_columns_for_concept(columns, concept, _is_text_type):
            return None
        return mentioned, concept
    return None


def _detect_unrecognized_filter_reference(
    question: str, dimension_column: str | None, samples: dict[str, list[str]]
) -> str | None:
    """Catches a real correctness bug found via direct testing: a question
    like 'revenue for the Northwest region' (a value that doesn't exist in
    the data -- only North/South/East/West do) would otherwise silently
    drop the unrecognized filter and return the UNFILTERED total, with
    nothing telling the user their requested filter was ignored. This
    looks for a capitalized word positioned like a filter value (either
    immediately before the dimension's own name -- "Northwest region" --
    or right after "for"/"in"[, "the"] -- "for Northwest") and, if it
    doesn't match any of that column's known sampled values, returns it so
    the caller can ask for clarification instead of silently answering a
    different question than the one asked.

    Deliberately conservative: only runs when `dimension_column` was
    already resolved (so there's a concrete set of known values to check
    against) and that column's values were actually sampled (see
    app/data/database.py's column_samples -- capped at 30 distinct
    values, so a high-cardinality dimension isn't checked this way at
    all, which is a known/accepted gap for a rule-based mock).
    """
    if not dimension_column or dimension_column not in samples:
        return None
    known_values_lower = {v.lower() for v in samples[dimension_column]}

    dim_last_word = re.escape(normalize(dimension_column).split()[-1])
    candidate = None
    m = re.search(rf"\b([A-Z][a-zA-Z]*)\s+{dim_last_word}\b", question)
    if m and m.start() != 0:  # sentence-initial capitalization is just grammar, not a named value
        candidate = m.group(1)
    if candidate is None:
        m2 = re.search(r"\b(?:for|in)\s+(?:the\s+)?([A-Z][a-zA-Z]*)\b", question)
        if m2:
            candidate = m2.group(1)

    if (
        candidate
        and candidate.lower() not in _INTERROGATIVE_STOPWORDS
        and candidate.lower() not in known_values_lower
        and candidate.lower() not in normalize(dimension_column).split()
    ):
        return candidate
    return None


class MockLLMClient(LLMClient):
    def complete(self, system_prompt: str, user_prompt: str) -> str:
        if "TASK: plan" in user_prompt:
            return self._plan(user_prompt)
        if "TASK: sql" in user_prompt:
            return self._sql(user_prompt)
        if "TASK: correct_sql" in user_prompt:
            return self._correct_sql(user_prompt)
        if "TASK: insight" in user_prompt:
            return self._insight(user_prompt)
        return ""

    def _correct_sql(self, user_prompt: str) -> str:
        sql_match = re.search(r"FAILING_SQL:\n(.*?)(?:\nERROR:|$)", user_prompt, re.DOTALL)
        err_match = re.search(r"ERROR:\n(.*?)(?:\nSCHEMA:|$)", user_prompt, re.DOTALL)
        schema_match = re.search(r"SCHEMA:\n([\s\S]*)", user_prompt)
        failing_sql = (sql_match.group(1) if sql_match else "").strip()
        error_msg = (err_match.group(1) if err_match else "").strip()
        schema_text = schema_match.group(1) if schema_match else ""
        tables = _parse_schema_block(schema_text)

        col_err = re.search(r"no such column:\s*([A-Za-z0-9_.]+)", error_msg, re.IGNORECASE)
        if col_err and tables:
            bad_col = col_err.group(1).split(".")[-1]
            all_cols = [c[0] for t in tables.values() for c in t["columns"]]
            if all_cols:
                target_col = all_cols[0]
                return failing_sql.replace(f'"{bad_col}"', f'"{target_col}"').replace(bad_col, target_col)

        tbl_err = re.search(r"no such table:\s*([A-Za-z0-9_.]+)", error_msg, re.IGNORECASE)
        if tbl_err and tables:
            bad_tbl = tbl_err.group(1)
            valid_tbl = next(iter(tables))
            return failing_sql.replace(f'"{bad_tbl}"', f'"{valid_tbl}"').replace(bad_tbl, valid_tbl)

        return failing_sql

    # -- planning -----------------------------------------------------
    def _plan(self, user_prompt: str) -> str:
        question_match = re.search(r"QUESTION:\s*(.*)", user_prompt)
        schema_match = re.search(r"SCHEMA:\n([\s\S]*)", user_prompt)
        question = (question_match.group(1) if question_match else "").strip()
        schema_text = schema_match.group(1) if schema_match else ""
        tables = _parse_schema_block(schema_text)

        def base_plan(**overrides) -> dict:
            plan = {
                "intent": "unsupported",
                "table": tables and table_name or None,
                "metric_column": None,
                "aggregation": None,
                "dimension_column": None,
                "date_column": None,
                "filters": [],
                "chart_type": "table",
                "sort_direction": None,
                "limit": None,
                "time_granularity": "month",
                "metric_alias": None,
                "ambiguous_options": [],
                "missing_reference": None,
                "clarification_needed": None,
            }
            plan.update(overrides)
            return plan

        if not tables:
            return json.dumps(
                base_plan(
                    table=None,
                    clarification_needed="No dataset has been loaded yet.",
                )
            )

        qlower = question.lower()
        if len(tables) == 1:
            table_name = next(iter(tables))
        else:
            best_table = next(iter(tables))
            best_score = -1
            for t_name, t_data in tables.items():
                score = 0
                if t_name.lower() in qlower:
                    score += 5
                for col, _ in t_data["columns"]:
                    if col.lower() in qlower:
                        score += 3
                for smp_list in t_data["samples"].values():
                    for s in smp_list:
                        if s.lower() in qlower:
                            score += 2
                if score > best_score:
                    best_score = score
                    best_table = t_name
            table_name = best_table

        columns = tables[table_name]["columns"]
        samples = tables[table_name]["samples"]

        is_count_question = any(re.search(rf"\b{re.escape(h)}s?\b", qlower) for h in COUNT_HINTS)
        sort_phrase_hint = any(p in qlower for p in _ASC_PHRASES + _DESC_PHRASES)
        rank_hint = any(h in qlower for h in _RANK_HINTS) or sort_phrase_hint
        time_hint = any(h in qlower for h in _TIME_HINTS)
        compare_hint = any(h in qlower for h in _COMPARE_HINTS)
        dist_hint = any(h in qlower for h in _DIST_HINTS)
        percent_change_hint = any(h in qlower for h in _PERCENT_CHANGE_HINTS)
        decline_hint = any(h in qlower for h in _DECLINE_HINTS)
        anomaly_hint = any(h in qlower for h in _ANOMALY_HINTS)

        # -- meta intents answerable straight from the DataProfile, no SQL at all
        if any(h in qlower for h in MISSING_DATA_HINTS):
            return json.dumps(base_plan(intent="missing_data", chart_type="table"))
        if any(h in qlower for h in DUPLICATE_HINTS):
            return json.dumps(base_plan(intent="duplicate_analysis", chart_type="table"))
        if any(h in qlower for h in DESCRIPTIVE_STATS_HINTS):
            return json.dumps(base_plan(intent="descriptive_stats", chart_type="table"))

        # -- ambiguity: a phrase with more than one plausible metric interpretation,
        # unless the question already names the metric ("best-selling product by revenue")
        names_metric = any(
            _is_numeric_type(sqltype) and mentioned_in_text(name, qlower) for name, sqltype in columns
        ) or any(re.search(rf"\b(by|in|of)\s+(total\s+)?{re.escape(word)}\b", qlower) for word in _METRIC_WORDS)
        if any(h in qlower for h in _AMBIGUOUS_BEST_SELLING) and not names_metric:
            revenue_cols = find_columns_for_concept(columns, "revenue", _is_numeric_type)
            quantity_cols = find_columns_for_concept(columns, "quantity", _is_numeric_type)
            if revenue_cols and quantity_cols:
                return json.dumps(
                    base_plan(
                        ambiguous_options=[
                            f"total revenue ({revenue_cols[0]})",
                            f"units sold ({quantity_cols[0]})",
                        ],
                        clarification_needed=(
                            "This could mean the highest total revenue or the highest number of units sold. "
                            f"Do you mean ranking by '{revenue_cols[0]}' or by '{quantity_cols[0]}'?"
                        ),
                    )
                )
            # only one candidate metric exists, so there's nothing actually ambiguous here

        # -- column resolution, synonym-aware -------------------------------
        metric_column = self._resolve_metric_column(columns, qlower)
        dimension_column = self._resolve_dimension_column(columns, qlower)
        date_column = self._resolve_date_column(columns, qlower)
        filters = _extract_filters(qlower, samples)

        # -- a grouping the data can't support: "top regions" on a dataset with no
        # region column must ask, not silently answer a different question.
        if dimension_column is None:
            missing = _missing_dimension_reference(qlower, columns, rank_hint)
            if missing:
                word, display = missing
                # Sampled columns are the low-cardinality categoricals -- the ones worth grouping by.
                groupable = [n for n, _ in columns if n in samples] or [n for n, t in columns if _is_text_type(t)]
                return json.dumps(
                    base_plan(
                        ambiguous_options=groupable,
                        missing_reference=word,
                        clarification_needed=(
                            f"This dataset has no {display} column to group by. "
                            + (
                                f"You could break it down by {', '.join(groupable)} instead."
                                if groupable
                                else "It has no categorical columns to group by."
                            )
                        ),
                    )
                )

        if not filters:
            unrecognized = _detect_unrecognized_filter_reference(question, dimension_column, samples)
            if unrecognized:
                known = ", ".join(samples.get(dimension_column, []))
                return json.dumps(
                    base_plan(
                        dimension_column=dimension_column,
                        clarification_needed=(
                            f"I don't see '{unrecognized}' as a value in the '{dimension_column}' column, so I "
                            f"can't filter by it. Known values include: {known}."
                        ),
                    )
                )

        if is_count_question:
            metric_column = "*"
        elif not metric_column:
            generic_agg_cue = (
                any(w in qlower for w in ["total", "sum", "average", "avg", "mean"]) or rank_hint or anomaly_hint
            )
            numeric_cols = [n for n, t in columns if _is_numeric_type(t)]
            if generic_agg_cue and len(numeric_cols) == 1:
                metric_column = numeric_cols[0]
            else:
                return json.dumps(
                    base_plan(
                        dimension_column=dimension_column,
                        date_column=date_column,
                        clarification_needed=(
                            f"I can see you're asking about '{table_name}', but I'm not sure which "
                            f"measurement you'd like — could you specify one of: "
                            f"{', '.join(n for n, t in columns if _is_numeric_type(t))}?"
                        ),
                    )
                )

        # A resolved dimension_column already required either the literal
        # column name or a concept synonym to appear somewhere in the
        # question (see _resolve_dimension_column above) -- so once that's
        # true, a bare "by" anywhere in the question is a strong enough
        # signal of an intended group-by. (Previously this required an
        # exact "by <full column name>" phrase immediately adjacent, which
        # missed phrasing like "revenue by categories" against a column
        # literally named "product_category" -- the concept word alone,
        # not the full column name, is what appears in real questions.)
        implicit_groupby = dimension_column is not None and re.search(r"\b(by|per)\b", qlower)
        limit = extract_limit(qlower)
        singular = is_singular_ranking_phrase(qlower) and dimension_column is not None

        # -- intent classification -------------------------------------------
        if anomaly_hint:
            intent = "anomaly_detection"
        elif percent_change_hint:
            intent = "percentage_change"
        elif decline_hint and dimension_column and date_column:
            intent = "trend_by_dimension"
        elif decline_hint and date_column and not dimension_column:
            # "What's declining in sales?" with no named dimension: still
            # show the time trend (so the user can SEE the direction) rather
            # than collapsing to one flat total that says nothing about
            # decline at all.
            intent = "trend"
        elif time_hint and date_column and not dimension_column:
            intent = "trend"
        elif (rank_hint or singular) and dimension_column:
            intent = "ranking"
            if singular and limit is None:
                limit = 1
        elif compare_hint and dimension_column:
            intent = "grouped_comparison"
        elif dist_hint and dimension_column:
            intent = "grouped_comparison"
        elif implicit_groupby:
            intent = "grouped_comparison"
        else:
            intent = "aggregation"

        if is_count_question:
            aggregation = "count"
        elif intent == "aggregation" and rank_hint:
            aggregation = "min" if any(h in qlower for h in _MIN_HINTS) else "max"
        elif any(w in qlower for w in ["average", "avg", "mean"]):
            aggregation = "avg"
        else:
            aggregation = "sum"

        if any(p in qlower for p in _ASC_PHRASES):
            sort_direction = "asc"
        elif any(p in qlower for p in _DESC_PHRASES):
            sort_direction = "desc"
        elif any(h in qlower for h in _MIN_HINTS):
            sort_direction = "asc"
        else:
            sort_direction = "desc"

        chart_type = (
            "line"
            if intent in ("trend", "trend_by_dimension", "percentage_change")
            else "bar"
            if intent in ("ranking", "grouped_comparison")
            else "table"
        )
        metric_alias = compute_metric_alias(aggregation, metric_column)

        plan = base_plan(
            intent=intent,
            metric_column=metric_column,
            aggregation=aggregation,
            dimension_column=dimension_column,
            date_column=date_column,
            filters=filters,
            chart_type=chart_type,
            sort_direction=sort_direction,
            sort_desc=(sort_direction == "desc"),
            limit=limit,
            metric_alias=metric_alias,
        )
        return json.dumps(plan)

    def _resolve_metric_column(self, columns: list[tuple[str, str]], qlower: str) -> str | None:
        # 1. A numeric column literally (or via underscore/space normalization) named in the question.
        for name, sqltype in columns:
            if _is_numeric_type(sqltype) and mentioned_in_text(name, qlower):
                return name
        # 2. Synonym-based concept matching, tried in a fixed priority order, restricted
        #    to concepts actually referenced by some word in the question.
        for concept in _METRIC_CONCEPTS_PRIORITY:
            if not self._concept_hinted_in_question(concept, qlower):
                continue
            candidates = find_columns_for_concept(columns, concept, _is_numeric_type)
            if candidates:
                return candidates[0]
        return None

    @staticmethod
    def _concept_hinted_in_question(concept: str, qlower: str) -> bool:
        from app.data.column_matcher import CONCEPT_SYNONYMS, normalize

        norm_q = normalize(qlower)
        return any(syn in qlower or normalize(syn) in norm_q for syn in CONCEPT_SYNONYMS.get(concept, [concept]))

    def _resolve_dimension_column(self, columns: list[tuple[str, str]], qlower: str) -> str | None:
        for name, sqltype in columns:
            if _is_text_type(sqltype) and mentioned_in_text(name, qlower):
                return name
        for concept in ("product", "region", "category", "channel", "customer"):
            if not self._concept_hinted_in_question(concept, qlower):
                continue
            candidates = find_columns_for_concept(columns, concept, _is_text_type)
            if candidates:
                return candidates[0]
        return None

    def _resolve_date_column(self, columns: list[tuple[str, str]], qlower: str) -> str | None:
        candidates = find_columns_for_concept(columns, "date")
        if candidates:
            return candidates[0]
        return next((n for n, t in columns if "date" in n.lower() or "time" in n.lower()), None)

    # -- SQL generation -------------------------------------------------
    def _sql(self, user_prompt: str) -> str:
        plan_match = re.search(r"PLAN:\n([\s\S]*?)\nSCHEMA:", user_prompt)
        plan = json.loads(plan_match.group(1)) if plan_match else {}

        if plan.get("intent") in (
            "unsupported",
            "missing_data",
            "duplicate_analysis",
            "descriptive_stats",
        ) or not plan.get("table"):
            return "SELECT 1 WHERE 1=0"

        table = plan["table"]
        agg = (plan.get("aggregation") or "sum").upper()
        metric = plan.get("metric_column")
        dim = plan.get("dimension_column")
        date_col = plan.get("date_column")
        intent = plan.get("intent")
        limit = plan.get("limit")
        alias = plan.get("metric_alias") or "value"
        where_sql = _build_where_clause(plan.get("filters") or [])
        metric_expr = "*" if metric == "*" else f'"{metric}"'
        limit_sql = f" LIMIT {int(limit)}" if limit else ""

        if intent in ("trend", "percentage_change") and date_col and metric:
            return (
                f'SELECT strftime(\'%Y-%m\', "{date_col}") AS period, {agg}({metric_expr}) AS "{alias}" '
                f'FROM "{table}"{where_sql} GROUP BY period ORDER BY period{limit_sql}'
            )
        if intent == "trend_by_dimension" and date_col and dim and metric:
            return (
                f'SELECT "{dim}", strftime(\'%Y-%m\', "{date_col}") AS period, {agg}({metric_expr}) AS "{alias}" '
                f'FROM "{table}"{where_sql} GROUP BY "{dim}", period ORDER BY "{dim}", period'
            )
        if intent in ("ranking", "grouped_comparison") and dim and metric:
            order = "DESC" if plan.get("sort_direction", "desc") != "asc" else "ASC"
            return (
                f'SELECT "{dim}", {agg}({metric_expr}) AS "{alias}" FROM "{table}"{where_sql} '
                f'GROUP BY "{dim}" ORDER BY "{alias}" {order}{limit_sql}'
            )
        if metric:
            return f'SELECT {agg}({metric_expr}) AS "{alias}" FROM "{table}"{where_sql}{limit_sql}'
        return f'SELECT * FROM "{table}"{where_sql}{limit_sql}'

    # -- insight narration ------------------------------------------------
    def _insight(self, user_prompt: str) -> str:
        """Deterministic narrative built strictly from the computed metrics.

        Every number in the output comes from METRICS (computed in pandas from
        the executed query's full result), never from guesswork. The SQL is
        read only to recover labels: the metric alias, the grouping column and
        the sort direction.
        """
        metrics_match = re.search(r"METRICS:\n([\s\S]*)", user_prompt)
        preview_match = re.search(r"RESULT_PREVIEW:\n([\s\S]*?)\nMETRICS:", user_prompt)
        sql_match = re.search(r"SQL: (.*?)\nRESULT_PREVIEW:", user_prompt, re.DOTALL)
        preview = preview_match.group(1).strip() if preview_match else ""
        sql = sql_match.group(1) if sql_match else ""
        try:
            metrics = json.loads(metrics_match.group(1)) if metrics_match else {}
        except json.JSONDecodeError:
            metrics = {}

        if not preview or preview == "(no rows)":
            return "The query returned no rows, so there is nothing to report for this question."
        if metrics.get("no_data"):
            return "There is no data to compute this from: the dataset (or the filtered subset) has zero rows."
        return _narrate_metrics(metrics, sql)


def _sql_labels(sql: str) -> tuple[str | None, str | None, bool, int | None]:
    """(metric alias, grouping column, ascending order?, LIMIT value) recovered from generated SQL."""
    aliases = re.findall(r'AS "([^"]+)"', sql)
    alias = aliases[-1] if aliases else None
    dim_match = re.search(r'GROUP BY "([^"]+)"', sql)
    dimension = dim_match.group(1) if dim_match else None
    order_match = re.search(r"ORDER BY .*?\b(ASC|DESC)\b", sql, re.IGNORECASE)
    ascending = bool(order_match and order_match.group(1).upper() == "ASC")
    limit_match = re.search(r"\bLIMIT\s+(\d+)", sql, re.IGNORECASE)
    limit = int(limit_match.group(1)) if limit_match else None
    return alias, dimension, ascending, limit


def _is_additive(alias: str | None) -> bool:
    return bool(alias) and alias.startswith(("total_", "count_", "row_count"))


def _narrate_metrics(metrics: dict, sql: str) -> str:
    alias, dimension, ascending, limit = _sql_labels(sql)
    period_noun = "months" if "'%Y-%m'" in sql else "periods"
    metric_label = humanize_identifier(alias) if alias else "value"
    dim_label = humanize_identifier(dimension) if dimension else "group"
    n = format_number

    # Per-entity trend ("which products are declining?")
    if "entities_analyzed" in metrics:
        analyzed = metrics.get("entities_analyzed") or 0
        declining = metrics.get("declining_entities") or []
        increasing = metrics.get("increasing_entities") or []
        if not analyzed:
            return f"No {pluralize(dim_label)} have at least two periods of data, so no trend can be measured."
        plural = pluralize(dim_label)
        if declining and len(declining) == analyzed:
            return f"All {analyzed} {plural} declined between their first and last period: {', '.join(declining)}."
        if increasing and len(increasing) == analyzed:
            return f"All {analyzed} {plural} grew between their first and last period: {', '.join(increasing)}."
        if not declining:
            return f"None of the {analyzed} {plural} declined between their first and last period."
        sentence = (
            f"{len(declining)} of {analyzed} {plural} declined between their first and last period "
            f"({', '.join(declining)})"
        )
        if increasing:
            sentence += f", while {', '.join(increasing)} grew"
        return sentence + "."

    # Time series
    if "first_period" in metrics:
        first_v, last_v = metrics.get("first_value"), metrics.get("last_value")
        direction = "rose" if (last_v or 0) > (first_v or 0) else "fell" if (last_v or 0) < (first_v or 0) else "held"
        overall = metrics.get("overall_change_pct")
        sentence = (
            f"{metric_label.capitalize()} {direction} from {n(first_v)} in {metrics['first_period']} "
            f"to {n(last_v)} in {metrics['last_period']}"
        )
        if overall is not None and direction != "held":
            sentence += f" ({format_percent(overall, signed=True)})"
        sentence += f" across {metrics.get('period_count', metrics.get('row_count'))} {period_noun}."
        parts = [sentence]
        if metrics.get("top_entry") is not None:
            parts.append(f"The peak was {metrics['top_entry']} at {n(metrics.get('top_value'))}.")
        pop = metrics.get("period_over_period_change_pct")
        if pop is not None:
            latest = "month" if period_noun == "months" else "period"
            parts.append(f"The latest {latest} changed {format_percent(pop, signed=True)} versus the one before.")
        return " ".join(parts)

    # Grouped / ranked result with several rows
    if metrics.get("top_entry") is not None and metrics.get("total") is not None:
        count = metrics.get("row_count") or 0
        # The validator appends a safety LIMIT to every query, so a LIMIT only
        # means "top N" when it actually truncated the result.
        limited = limit is not None and count >= limit
        plural = pluralize(dim_label)
        scope = f"the {count} {plural} shown" if limited else f"all {count} {plural}"
        if ascending:
            lead = f"{metrics['bottom_entry']} has the lowest {metric_label} at {n(metrics.get('bottom_value'))}"
            tail = f"{metrics['top_entry']} is highest at {n(metrics.get('top_value'))}."
        else:
            lead = f"{metrics['top_entry']} leads with {n(metrics.get('top_value'))} in {metric_label}"
            tail = f"{metrics.get('bottom_entry')} is lowest at {n(metrics.get('bottom_value'))}."
        if _is_additive(alias) and metrics.get("total"):
            focus = metrics.get("bottom_value") if ascending else metrics.get("top_value")
            share = (focus or 0) / metrics["total"] * 100
            lead += f", {format_percent(share)} of the {n(metrics['total'])} across {scope}."
        else:
            lead += f" among {scope}."
        return f"{lead} {tail}"

    # Single row: a plain aggregate, or a ranking narrowed to one entry
    if alias and alias in metrics:
        value = metrics[alias]
        if metrics.get("top_entry") is not None:
            superlative = "lowest" if ascending else "highest"
            return f"{metrics['top_entry']} has the {superlative} {metric_label}: {n(value)}."
        return f"{metric_label.capitalize()} is {n(value)}."

    parts = []
    for key, val in metrics.items():
        if key in ("row_count", "column_count") or val is None or isinstance(val, (list, dict)):
            continue
        parts.append(f"{humanize_identifier(key).capitalize()}: {n(val) if isinstance(val, (int, float)) else val}.")
    if not parts and metrics.get("row_count") is not None:
        parts.append(f"The query returned {n(metrics['row_count'])} rows.")
    return " ".join(parts) or "Results were computed from the executed query."


def _build_where_clause(filters: list[dict]) -> str:
    clauses = []
    for f in filters:
        column, value = f.get("column"), f.get("value")
        if not column or value is None:
            continue
        escaped_value = str(value).replace("'", "''")
        clauses.append(f"\"{column}\" = '{escaped_value}'")
    return f" WHERE {' AND '.join(clauses)}" if clauses else ""
