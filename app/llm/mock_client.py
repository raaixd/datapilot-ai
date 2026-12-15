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

from app.agents.intent_hints import (
    _RECORD_NOUNS,
    COUNT_HINTS,
    DESCRIPTIVE_STATS_HINTS,
    DUPLICATE_HINTS,
    MISSING_DATA_HINTS,
)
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
_AMBIGUOUS_BEST_SELLING_RE = re.compile("|".join(re.escape(p) for p in _AMBIGUOUS_BEST_SELLING))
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
    value -- never an invented one. Every value named is kept ("online vs
    retail store" filters to both); a value whose match lies inside a longer
    matched value ("North" within "North East") is dropped."""
    matches = []
    for column, values in samples.items():
        for value in values:
            m = re.search(rf"\b{re.escape(value.lower())}\b", qlower)
            if m:
                matches.append((m.start(), m.end(), column, value))
    kept = [
        (start, end, column, value)
        for start, end, column, value in matches
        if not any((s2 <= start and end <= e2) and (e2 - s2) > (end - start) for s2, e2, _, _ in matches)
    ]
    kept.sort(key=lambda m: m[0])
    return [{"column": column, "op": "=", "value": value} for _, _, column, value in kept]


_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
_MONTH_NAMES = [name.capitalize() for name in _MONTHS]
_MONTH_ABBREVIATIONS = {name[:3]: number for name, number in _MONTHS.items()} | {"sept": 9}
_MONTH_WORD = r"(?P<month>" + "|".join(sorted(set(_MONTHS) | set(_MONTH_ABBREVIATIONS), key=len, reverse=True)) + r")"
_MONTH_YEAR = re.compile(rf"\b{_MONTH_WORD}\.?\s*,?\s+(?P<year>(?:19|20)\d{{2}})\b")
_YEAR_MONTH = re.compile(r"\b(?P<year>(?:19|20)\d{2})-(?P<month>0[1-9]|1[0-2])\b")
# A bare month name only counts as a date after a preposition ("revenue in
# March"); "may" never does on its own.
_BARE_MONTH = re.compile(rf"\b(?:in|for|during|of)\s+{_MONTH_WORD}\b(?!\s*,?\s*(?:19|20)\d{{2}})")
_YEAR = re.compile(r"(?<![\d-])\b(?P<year>(?:19|20)\d{2})\b(?!-\d)")
_QUARTER_YEAR = re.compile(
    r"\bq(?P<q>[1-4])\s*[-,/]?\s*(?P<year>(?:19|20)\d{2})\b|\b(?P<year2>(?:19|20)\d{2})\s*[-/]?\s*q(?P<q2>[1-4])\b"
)
_BARE_QUARTER = re.compile(r"\bq(?P<q>[1-4])\b")
_RELATIVE_PERIOD = re.compile(
    r"\b(?:last|this|previous|past|current|next)\s+(?:\d+\s+|few\s+)?"
    r"(?:year|years|quarter|quarters|month|months|week|weeks|day|days)\b|\b(?:ytd|year to date|today|yesterday)\b"
)
_RANGE_CUE = re.compile(r"\b(?:from|between)\b")

# Granularity cues, most specific first. "month" stays the default.
_GRANULARITY_CUES = (
    ("year", re.compile(r"\b(?:yearly|annual|annually|year over year|yoy|by year|per year|each year|by years)\b")),
    ("quarter", re.compile(r"\b(?:quarter|quarters|quarterly)\b")),
    ("week", re.compile(r"\b(?:week|weeks|weekly)\b")),
    ("day", re.compile(r"\b(?:daily|by day|per day|each day|by date|day by day)\b")),
)

# Statistics the SQL path can't compute; asked for by name, they get an
# honest "not supported" instead of a silently different aggregate.
_UNSUPPORTED_STATS = re.compile(
    r"\b(?P<stat>standard deviation|std dev|stddev|stdev|variance|percentile|percentiles|quantile|quantiles|"
    r"quartile|quartiles|interquartile|mode|geometric mean|weighted average|weighted mean|correlation|"
    r"correlated|regression|forecast|predict|projection)\b"
)
_MEDIAN = re.compile(r"\bmedian\b")
_DISTINCT_CUE = re.compile(r"\b(?:unique|distinct|different)\b")
_SHARE_CUE = re.compile(r"\b(?:percent|percentage|share|proportion|fraction|portion)\b|%\s*of\b")
_MAX_WORD = re.compile(r"\bmax\b")
_MIN_WORD = re.compile(r"\bmin\b")


def _date_filters(qlower: str, date_column: str | None) -> tuple[list[dict], list[str]]:
    """Calendar filters named in the question, and the distinct years mentioned.

    Returns `(filters, years)`. Filters use ops the mock SQL generator turns
    into `strftime()` comparisons: `year` ("2024"), `quarter` ("2024-Q1"),
    `month` ("2024-03"), `quarter_of_year` ("1") and `month_of_year` ("03").
    Several filters on the same column are OR'd.
    """
    if not date_column:
        return [], []
    filters: list[dict] = []
    consumed: list[tuple[int, int]] = []

    def month_number(word: str) -> int:
        return _MONTHS.get(word) or _MONTH_ABBREVIATIONS[word]

    for match in _MONTH_YEAR.finditer(qlower):
        value = f"{match.group('year')}-{month_number(match.group('month')):02d}"
        filters.append({"column": date_column, "op": "month", "value": value})
        consumed.append(match.span())
    for match in _YEAR_MONTH.finditer(qlower):
        value = f"{match.group('year')}-{match.group('month')}"
        filters.append({"column": date_column, "op": "month", "value": value})
        consumed.append(match.span())
    for match in _QUARTER_YEAR.finditer(qlower):
        year, quarter = match.group("year") or match.group("year2"), match.group("q") or match.group("q2")
        filters.append({"column": date_column, "op": "quarter", "value": f"{year}-Q{quarter}"})
        consumed.append(match.span())
    if not filters:
        for match in _BARE_QUARTER.finditer(qlower):
            filters.append({"column": date_column, "op": "quarter_of_year", "value": match.group("q")})
    years = [m.group("year") for m in _YEAR.finditer(qlower)]
    bare_years = [m.group("year") for m in _YEAR.finditer(qlower) if not any(a <= m.start() < b for a, b in consumed)]
    if not filters:
        for match in _BARE_MONTH.finditer(qlower):
            if match.group("month") == "may":
                continue
            value = f"{month_number(match.group('month')):02d}"
            filters.append({"column": date_column, "op": "month_of_year", "value": value})
    if bare_years:
        distinct = sorted(set(bare_years))
        if len(distinct) > 1 and _RANGE_CUE.search(qlower):
            distinct = [str(y) for y in range(int(distinct[0]), int(distinct[-1]) + 1)]
        filters.extend({"column": date_column, "op": "year", "value": y} for y in distinct)
    return filters, sorted(set(years))


def _time_granularity(qlower: str) -> str:
    for granularity, pattern in _GRANULARITY_CUES:
        if pattern.search(qlower):
            return granularity
    return "month"


def _text_column_mentions(qlower: str, columns: list[tuple[str, str]]) -> list[tuple[str, int, int]]:
    """Every categorical column the question names, as `(column, start, end)`
    spans of the words that name it ("by region and category")."""
    text_columns = [n for n, t in columns if _is_text_type(t)]
    words = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[a-z0-9]+", qlower)]
    mentions: list[tuple[str, int, int]] = []
    i = 0
    while i < len(words):
        found = None
        for width in (3, 2, 1):
            chunk = words[i : i + width]
            if len(chunk) < width:
                continue
            phrase = normalize(" ".join(w for w, _, _ in chunk))
            for name in text_columns:
                if normalize(name) == phrase:
                    found = (name, chunk[0][1], chunk[-1][2], width)
                    break
            if found is None and width == 1:
                for concept in _GROUPING_CONCEPTS:
                    synonyms = [s for s in CONCEPT_SYNONYMS.get(concept, [concept]) if " " not in s and "_" not in s]
                    if any(_word_matches_synonym(chunk[0][0], syn) for syn in synonyms):
                        candidates = find_columns_for_concept(columns, concept, _is_text_type)
                        if candidates:
                            found = (candidates[0], chunk[0][1], chunk[0][2], 1)
                            break
            if found:
                break
        if found:
            mentions.append(found[:3])
            i += found[3]
        else:
            i += 1
    return mentions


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


def _join_or(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} or {items[-1]}"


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
        and candidate.lower() not in _MONTHS
        and candidate.lower() not in _MONTH_ABBREVIATIONS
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
        explicit_min = bool(_MIN_WORD.search(qlower))
        rank_hint = (
            any(h in qlower for h in _RANK_HINTS)
            or sort_phrase_hint
            or explicit_min
            or bool(_MAX_WORD.search(qlower))
            or bool(re.search(r"\bbottom\b", qlower))
        )
        granularity = _time_granularity(qlower)
        time_hint = any(h in qlower for h in _TIME_HINTS) or granularity != "month"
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
        numeric_names = [n for n, t in columns if _is_numeric_type(t)]

        def explain(message: str) -> str:
            # An honest "can't answer that as asked". metric_column is set so the
            # caller doesn't offer "pick a metric" follow-ups that wouldn't help.
            return json.dumps(
                base_plan(metric_column=metric_column or "*", date_column=date_column, clarification_needed=message)
            )

        # -- statistics and date phrasing the SQL path can't express: say so,
        # rather than silently answering with a different aggregate or period.
        column_words = {w for n, _ in columns for w in normalize(n).split()}
        stat = _UNSUPPORTED_STATS.search(qlower)
        if stat and not (set(normalize(stat.group("stat")).split()) & column_words):
            example = metric_column or (numeric_names[0] if numeric_names else None)
            return explain(
                f"I can't compute a {stat.group('stat')} here. I can give a total, average, median, minimum, "
                "maximum or count instead"
                + (f" -- for example, 'average {humanize_identifier(example)}'." if example else ".")
            )
        relative = _RELATIVE_PERIOD.search(qlower)
        if relative and date_column:
            return explain(
                f"I can't resolve relative dates like '{relative.group(0)}'. Name the period instead, for "
                "example 'in 2024' or 'in March 2024', or ask for the trend over time."
            )
        date_filters, years = _date_filters(qlower, date_column)
        multi_year = len([f for f in date_filters if f["op"] == "year"]) > 1
        if multi_year and granularity == "month" and not any(h in qlower for h in ("month", "monthly")):
            granularity = "year"
        if multi_year:
            time_hint = True

        # -- "online vs retail store", "what share comes from North": several
        # values of one column, or a share of the whole, are answered by
        # breaking the metric down by that column.
        filter_values: dict[str, int] = {}
        for f in filters:
            filter_values[f["column"]] = filter_values.get(f["column"], 0) + 1
        compared_column = next((col for col, n in filter_values.items() if n > 1), None)
        share_question = bool(_SHARE_CUE.search(qlower)) and not percent_change_hint
        share_breakdown = False
        if share_question and filters and dimension_column in (None, filters[0]["column"]):
            share_breakdown = True
            share_column = filters[0]["column"]
            dimension_column = share_column
            filters = [f for f in filters if f["column"] != share_column]
            if not metric_column and not is_count_question:
                metric_column = "*"
        elif compared_column and dimension_column in (None, compared_column):
            dimension_column = compared_column
            compare_hint = True

        # -- "how many unique customers": a distinct count of a categorical column.
        distinct_column = None
        distinct_cue = _DISTINCT_CUE.search(qlower)
        mentions = _text_column_mentions(qlower, columns)
        counted = re.search(
            r"\b(?:how many|number of|count of)\s+(?:different\s+|unique\s+|distinct\s+)?([a-z]+)", qlower
        )
        counted_entity = None
        if counted and counted.group(1) not in _RECORD_NOUNS:
            counted_entity = next((col for col, start, _ in mentions if start == counted.start(1)), None)
        if counted_entity and not distinct_cue:
            # "how many customers bought X" counts customers, not order rows.
            distinct_column = counted_entity
            others = [col for col, _, _ in mentions if col != distinct_column]
            dimension_column = next(iter(others), None) if re.search(r"\b(by|per|each|across)\b", qlower) else None
        elif distinct_cue and (is_count_question or "count" in qlower):
            distinct_column = next((col for col, start, _ in mentions if start > distinct_cue.start()), None)
            if distinct_column is None:
                return explain(
                    "Which column's distinct values should I count? Name one, for example "
                    f"'how many unique {humanize_identifier(mentions[0][0]) if mentions else 'values'}'."
                )
            others = [col for col, _, _ in mentions if col != distinct_column]
            dimension_column = next(iter(others), None) if re.search(r"\b(by|per|each|across)\b", qlower) else None

        # -- two groupings at once ("revenue by region and category"): the
        # plan holds one, so ask which rather than silently dropping one.
        filter_columns = {f["column"] for f in filters}
        grouping_mentions = [m for m in mentions if m[0] not in filter_columns and m[0] != distinct_column]
        grouping_columns = list(dict.fromkeys(m[0] for m in grouping_mentions))
        if dimension_column in filter_columns and not share_breakdown and not compared_column and grouping_columns:
            # "which customer in the North region...": group by the column the
            # question asks about, not the one its filter value belongs to.
            dimension_column = grouping_columns[0]
        if (
            len(grouping_columns) > 1
            and _GROUPING_CUES.search(qlower)
            and not _AMBIGUOUS_BEST_SELLING_RE.search(qlower)
        ):
            first, second = grouping_columns[0], grouping_columns[1]
            start = next(m[1] for m in grouping_mentions if m[0] == first)
            end = next(m[2] for m in grouping_mentions if m[0] == second)
            span = qlower[min(start, end) : max(start, end)] if start < end else None
            return json.dumps(
                base_plan(
                    metric_column=metric_column or "*",
                    ambiguous_options=[first, second],
                    missing_reference=span,
                    clarification_needed=(
                        f"I can break results down by one column at a time. Do you want them by {first} or by {second}?"
                    ),
                )
            )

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
                                f"You could break it down by {_join_or(groupable)} instead."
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

        if distinct_column:
            metric_column = distinct_column
        elif is_count_question:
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
        elif time_hint and date_column and dimension_column and not rank_hint and not singular:
            # "monthly revenue by region": the dimension broken down over time.
            intent = "trend_by_dimension"
        elif (rank_hint or singular) and dimension_column:
            intent = "ranking"
            if singular and limit is None:
                limit = 1
        elif (compare_hint or share_breakdown) and dimension_column:
            intent = "grouped_comparison"
        elif dist_hint and dimension_column:
            intent = "grouped_comparison"
        elif implicit_groupby:
            intent = "grouped_comparison"
        else:
            intent = "aggregation"

        median = bool(_MEDIAN.search(qlower))
        if median and (dimension_column or intent in ("trend", "trend_by_dimension", "percentage_change")):
            return explain(
                "I can compute a median over the whole dataset or a filtered part of it, but not per group "
                "or per period yet. Ask for the average instead, or for the median without a breakdown."
            )

        if distinct_column:
            aggregation = "count_distinct"
        elif is_count_question or metric_column == "*":
            aggregation = "count"
        elif median:
            aggregation = "median"
            intent = "aggregation"
        elif intent == "aggregation" and rank_hint:
            aggregation = "min" if any(h in qlower for h in _MIN_HINTS) or explicit_min else "max"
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
            filters=filters + date_filters,
            time_granularity=granularity,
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
        if agg == "COUNT_DISTINCT":
            agg, metric_expr = "COUNT", f"DISTINCT {metric_expr}"
        if agg == "MEDIAN" and metric and metric != "*":
            return _median_sql(table, metric, alias, plan.get("filters") or [])
        period = _period_expression(date_col, plan.get("time_granularity") or "month") if date_col else None

        filters = plan.get("filters") or []
        # A time series has no place to plot rows without a date.
        dated_where = _build_where_clause(filters, f'"{date_col}" IS NOT NULL') if date_col else where_sql
        if intent in ("trend", "percentage_change") and date_col and metric:
            return (
                f'SELECT {period} AS period, {agg}({metric_expr}) AS "{alias}" '
                f'FROM "{table}"{dated_where} GROUP BY period ORDER BY period{limit_sql}'
            )
        if intent == "trend_by_dimension" and date_col and dim and metric:
            return (
                f'SELECT "{dim}", {period} AS period, {agg}({metric_expr}) AS "{alias}" '
                f'FROM "{table}"{dated_where} GROUP BY "{dim}", period ORDER BY "{dim}", period'
            )
        if intent in ("ranking", "grouped_comparison") and dim and metric:
            order = "DESC" if plan.get("sort_direction", "desc") != "asc" else "ASC"
            # "Top customers" means named customers; rows with no value in the
            # grouping column are left out of a ranking (but kept in a
            # breakdown, where they're part of the total).
            ranked_where = _build_where_clause(filters, f'"{dim}" IS NOT NULL') if intent == "ranking" else where_sql
            return (
                f'SELECT "{dim}", {agg}({metric_expr}) AS "{alias}" FROM "{table}"{ranked_where} '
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

        question_match = re.search(r"QUESTION: (.*?)\nSQL: ", user_prompt, re.DOTALL)
        question = question_match.group(1) if question_match else ""

        if not preview or preview == "(no rows)":
            return "The query returned no rows, so there is nothing to report for this question."
        if metrics.get("no_data"):
            return "There is no data to compute this from: the dataset (or the filtered subset) has zero rows."
        narrative = _narrate_metrics(metrics, sql)
        share = _focus_share_sentence(question, preview, metrics, sql)
        return f"{share} {narrative}" if share else narrative


def _focus_share_sentence(question: str, preview: str, metrics: dict, sql: str) -> str | None:
    """For "what percent of revenue comes from North", the share of the named
    group, read from the grouped result's preview rows."""
    alias, dimension, _, _ = _sql_labels(sql)
    total = metrics.get("total")
    if not (_SHARE_CUE.search(question.lower()) and dimension and total and _is_additive(alias)):
        return None
    for line in preview.splitlines()[1:]:
        label, _, value = line.strip().rpartition(" ")
        label = label.strip()
        try:
            number = float(value)
        except ValueError:
            continue
        if label and re.search(rf"\b{re.escape(label.lower())}\b", question.lower()):
            return (
                f"{label} accounts for {format_percent(number / total * 100)} of {humanize_identifier(alias)} "
                f"({format_number(number)} of {format_number(total)})."
            )
    return None


def _period_noun(sql: str) -> str:
    if "-Q'" in sql:
        return "quarter"
    if "'%Y-W%W'" in sql:
        return "week"
    if "'%Y-%m'" in sql:
        return "month"
    if "strftime('%Y', " in sql and "AS period" in sql:
        return "year"
    if re.search(r"\bdate\(", sql):
        return "day"
    return "period"


def _filter_phrase(sql: str) -> str:
    """'in 2024 for North', recovered from the WHERE clause of generated SQL."""
    where = re.search(r"\bWHERE\b(.*?)(?:\bGROUP BY\b|\bORDER BY\b|\bLIMIT\b|$)", sql, re.DOTALL)
    if not where:
        return ""
    clause = where.group(1)
    parts = []
    dates = re.findall(r"strftime\('%Y(?:-%m)?', \"[^\"]+\"\) = '([^']+)'", clause)
    dates += re.findall(r"= '(\d{4}-Q[1-4])'", clause)
    dates += [_MONTH_NAMES[int(m) - 1] for m in re.findall(r"strftime\('%m', \"[^\"]+\"\) = '(\d{2})'", clause)]
    dates += [f"Q{q}" for q in re.findall(r"AS INTEGER\) \+ 2\) / 3\) = (\d)\b", clause)]
    if dates:
        parts.append("in " + " and ".join(dates))
    values = re.findall(r"(?<!\) )\"[^\"]+\" = '((?:[^']|'')*)'", clause)
    if values:
        parts.append("for " + " and ".join(v.replace("''", "'") for v in values))
    return " ".join(parts)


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
    period_unit = _period_noun(sql)
    period_noun = pluralize(period_unit)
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
            parts.append(f"The latest {period_unit} changed {format_percent(pop, signed=True)} versus the one before.")
        return " ".join(parts)

    # Grouped / ranked result with several rows
    if metrics.get("top_entry") is not None and metrics.get("total") is not None:
        count = metrics.get("row_count") or 0
        # The validator appends a safety LIMIT to every query, so a LIMIT only
        # means "top N" when it actually truncated the result.
        limited = (limit is not None and count >= limit) or re.search(r"\bWHERE\b", sql) is not None
        plural = pluralize(dim_label)
        scope = f"the {count} {plural} shown" if limited else f"all {count} {plural}"
        if metrics.get("top_value") == metrics.get("bottom_value"):
            return f"All {count} {plural} have the same {metric_label}: {n(metrics.get('top_value'))}."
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
        phrase = _filter_phrase(sql)
        return f"{metric_label.capitalize()}{' ' + phrase if phrase else ''} is {n(value)}."

    parts = []
    for key, val in metrics.items():
        if key in ("row_count", "column_count") or val is None or isinstance(val, (list, dict)):
            continue
        parts.append(f"{humanize_identifier(key).capitalize()}: {n(val) if isinstance(val, (int, float)) else val}.")
    if not parts and metrics.get("row_count") is not None:
        parts.append(f"The query returned {n(metrics['row_count'])} rows.")
    return " ".join(parts) or "Results were computed from the executed query."


def _filter_condition(f: dict) -> str | None:
    column, value, op = f.get("column"), f.get("value"), (f.get("op") or "=").lower()
    if not column or value is None:
        return None
    escaped_value = str(value).replace("'", "''")
    if op == "year":
        return f"strftime('%Y', \"{column}\") = '{escaped_value}'"
    if op == "month":
        return f"strftime('%Y-%m', \"{column}\") = '{escaped_value}'"
    if op == "month_of_year":
        return f"strftime('%m', \"{column}\") = '{escaped_value}'"
    if op in ("quarter", "quarter_of_year"):
        quarter = f"((CAST(strftime('%m', \"{column}\") AS INTEGER) + 2) / 3)"
        if op == "quarter":
            return f"strftime('%Y', \"{column}\") || '-Q' || {quarter} = '{escaped_value}'"
        return f"{quarter} = {int(value) if str(value).isdigit() else 0}"
    return f"\"{column}\" = '{escaped_value}'"


def _filter_conditions(filters: list[dict]) -> list[str]:
    """One condition per filtered column; several values of the same column are OR'd."""
    by_column: dict[tuple[str, str], list[str]] = {}
    for f in filters:
        condition = _filter_condition(f)
        if condition:
            by_column.setdefault((f["column"], (f.get("op") or "=").lower()), []).append(condition)
    return [conds[0] if len(conds) == 1 else "(" + " OR ".join(conds) + ")" for conds in by_column.values()]


def _build_where_clause(filters: list[dict], *extra: str) -> str:
    clauses = [*_filter_conditions(filters), *extra]
    return f" WHERE {' AND '.join(clauses)}" if clauses else ""


def _period_expression(date_col: str, granularity: str) -> str:
    col = f'"{date_col}"'
    if granularity == "year":
        return f"strftime('%Y', {col})"
    if granularity == "quarter":
        return f"strftime('%Y', {col}) || '-Q' || ((CAST(strftime('%m', {col}) AS INTEGER) + 2) / 3)"
    if granularity == "week":
        return f"strftime('%Y-W%W', {col})"
    if granularity == "day":
        return f"date({col})"
    return f"strftime('%Y-%m', {col})"


def _median_sql(table: str, metric: str, alias: str, filters: list[dict]) -> str:
    """SQLite has no MEDIAN(): average the middle one or two non-null values."""
    conditions = " AND ".join([f'"{metric}" IS NOT NULL', *_filter_conditions(filters)])
    source = f'FROM "{table}" WHERE {conditions}'
    return (
        f'SELECT AVG(v) AS "{alias}" FROM (SELECT "{metric}" AS v {source} ORDER BY v '
        f"LIMIT 2 - (SELECT COUNT(*) {source}) % 2 OFFSET (SELECT (COUNT(*) - 1) / 2 {source}))"
    )
