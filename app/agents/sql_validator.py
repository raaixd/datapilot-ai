"""
SQL safety validation.

This module is the enforcement point that makes it safe to execute
LLM-generated SQL. It does not trust the prompt to have produced safe SQL --
every rule here is checked in code, deterministically, against the actual
query text and the actual database schema. Nothing here calls the LLM.

Checks performed, in order:
  1. Reject empty / non-string input.
  2. Reject multiple statements (semicolon-separated, except one trailing ';').
  3. Reject anything that is not a single SELECT / WITH...SELECT statement.
  4. Reject a fixed blocklist of DDL/DML keywords, matched as whole tokens
     (so a column literally named "updates" is not blocked).
  5. Reject references to system/catalog tables (sqlite_master, pragma,
     information_schema, ...).
  6. Reject UNION-based statements (common injection / exfiltration vector
     for a single-table analytics tool).
  7. Validate that every table referenced actually exists in the schema,
     and (heuristically) that referenced columns exist somewhere in the
     schema -- catches hallucinated column names before they hit the DB.
  8. Inject a LIMIT clause if the query does not already have one.

`validate_sql` returns a ValidationResult; it never raises for "the SQL is
unsafe" -- it only raises for programmer errors (e.g. bad schema input).
Callers must check `.is_valid` before executing `.safe_sql`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.data.database import TableSchema

_FORBIDDEN_KEYWORDS = {
    "insert",
    "update",
    "delete",
    "drop",
    "alter",
    "truncate",
    "create",
    "replace",
    "grant",
    "revoke",
    "attach",
    "detach",
    "pragma",
    "vacuum",
    "exec",
    "execute",
    "call",
    "load_extension",
    "readfile",
    "writefile",
}

_SYSTEM_TABLE_PATTERNS = [
    # Every sqlite_* name is reserved for the engine (sqlite_master,
    # sqlite_schema, sqlite_sequence, sqlite_stat1, ...); pragma_* are the
    # table-valued PRAGMA functions (pragma_table_info, ...).
    re.compile(r"\bsqlite_\w+\b", re.IGNORECASE),
    re.compile(r"\bpragma_\w+\b", re.IGNORECASE),
    re.compile(r"\binformation_schema\b", re.IGNORECASE),
    re.compile(r"\bpg_catalog\b", re.IGNORECASE),
    re.compile(r"\bduckdb_\w+\b", re.IGNORECASE),
]

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass
class ValidationResult:
    is_valid: bool
    safe_sql: str | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class _UnterminatedSQLError(ValueError):
    pass


def _scrub(sql: str) -> tuple[str, str]:
    """Return `(code, code_without_identifiers)` for a SQL string.

    `code` has comments removed and string literals emptied (`'...'` ->
    `''`), so text inside a literal can never trip a keyword or table check.
    `code_without_identifiers` additionally empties quoted identifiers, for
    the keyword blocklist only -- a column named "Update Date" is data, not
    an UPDATE. Raises _UnterminatedSQLError for an unclosed literal,
    identifier or block comment, which SQLite would otherwise read to the
    end of the input (swallowing anything appended, like a LIMIT).
    """
    code: list[str] = []
    bare: list[str] = []
    i, n = 0, len(sql)
    closers = {"'": "'", '"': '"', "`": "`", "[": "]"}
    while i < n:
        ch = sql[i]
        if ch == "-" and sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end == -1 else end
            code.append(" ")
            bare.append(" ")
            continue
        if ch == "/" and sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            if end == -1:
                raise _UnterminatedSQLError("unterminated comment")
            i = end + 2
            code.append(" ")
            bare.append(" ")
            continue
        if ch in closers:
            close = closers[ch]
            j = i + 1
            while True:
                j = sql.find(close, j)
                if j == -1:
                    raise _UnterminatedSQLError("unterminated quote")
                if close != "]" and sql.startswith(close * 2, j):
                    j += 2  # doubled quote is an escaped quote
                    continue
                break
            literal = sql[i : j + 1]
            if ch == "'":
                code.append("''")
            else:
                code.append(literal)
            bare.append(ch + close)
            i = j + 1
            continue
        code.append(ch)
        bare.append(ch)
        i += 1
    return "".join(code), "".join(bare)


def _strip_trailing_semicolon(sql: str) -> str:
    return sql.strip().rstrip(";").strip()


def _has_multiple_statements(sql: str) -> bool:
    body = _strip_trailing_semicolon(sql)
    # A ';' inside a quoted string literal is legal; only count top-level ones.
    depth_single = depth_double = False
    for ch in body:
        if ch == "'" and not depth_double:
            depth_single = not depth_single
        elif ch == '"' and not depth_single:
            depth_double = not depth_double
        elif ch == ";" and not depth_single and not depth_double:
            return True
    return False


_TABLE_REF = r'["`\[]?([A-Za-z_][A-Za-z0-9_]*)["`\]]?'
# The table list of a FROM clause runs until the next clause keyword.
_FROM_LIST = re.compile(
    r"\bfrom\s+([^()]+?)(?=\b(?:where|group|order|limit|having|window|join|inner|left|right|full|cross|natural|on|using)\b|[()]|$)",
    re.IGNORECASE | re.DOTALL,
)


def _extract_referenced_tables(sql: str) -> set[str]:
    tables = set()
    for match in re.finditer(rf"\bjoin\s+{_TABLE_REF}", sql, re.IGNORECASE):
        tables.add(match.group(1).lower())
    # FROM a, b  (implicit cross join) names every table in the list.
    for match in _FROM_LIST.finditer(sql):
        for item in match.group(1).split(","):
            ref = re.match(rf"\s*{_TABLE_REF}", item)
            if ref:
                tables.add(ref.group(1).lower())
    return tables


def _extract_cte_names(sql: str) -> set[str]:
    """Extract names introduced by a `WITH name AS (...)` (and, for
    `WITH a AS (...), b AS (...)`, every comma-separated definition) so they
    can be treated as known "tables" for the rest of validation. This does
    NOT skip validating what's inside the CTE body -- `_extract_referenced_tables`
    scans the entire SQL text, including inside the parentheses, so a CTE
    that itself selects from a nonexistent table is still caught.

    This is a regex-based heuristic, not a full SQL parser.
    It handles the common case (one or more top-level CTEs before the final
    SELECT) and will not correctly handle deeply nested or exotic CTE
    syntax; that tradeoff is documented rather than silently assumed."""
    if not re.match(r"\s*with\b", sql, re.IGNORECASE):
        return set()
    names = set()
    for match in re.finditer(r"(?:with|,)\s*([A-Za-z_][A-Za-z0-9_]*)\s+as\s*\(", sql, re.IGNORECASE):
        names.add(match.group(1).lower())
    return names


def validate_sql(sql: str, schema: dict[str, TableSchema], max_result_rows: int = 1000) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []

    if not sql or not sql.strip():
        return ValidationResult(is_valid=False, errors=["SQL is empty."])

    if _has_multiple_statements(sql):
        return ValidationResult(is_valid=False, errors=["Multiple SQL statements are not allowed."])

    body = _strip_trailing_semicolon(sql)
    try:
        code, bare = _scrub(body)
    except _UnterminatedSQLError:
        return ValidationResult(is_valid=False, errors=["Query has an unterminated quote or comment."])
    normalized = code.strip().lower()

    if not (normalized.startswith("select") or normalized.startswith("with")):
        return ValidationResult(
            is_valid=False,
            errors=["Only SELECT (or WITH ... SELECT) statements are allowed."],
        )

    tokens = {t.lower() for t in _TOKEN_RE.findall(bare)}
    forbidden_hits = tokens & _FORBIDDEN_KEYWORDS
    if forbidden_hits:
        return ValidationResult(
            is_valid=False,
            errors=[f"Query contains forbidden keyword(s): {', '.join(sorted(forbidden_hits))}."],
        )

    for pattern in _SYSTEM_TABLE_PATTERNS:
        if pattern.search(code):
            return ValidationResult(
                is_valid=False, errors=["Query references a system/catalog table, which is not allowed."]
            )

    if re.search(r"\bunion\b", bare, re.IGNORECASE):
        return ValidationResult(is_valid=False, errors=["UNION queries are not allowed."])

    referenced_tables = _extract_referenced_tables(code)
    cte_names = _extract_cte_names(code)
    known_tables = {name.lower() for name in schema.keys()}
    unknown_tables = referenced_tables - known_tables - cte_names
    if not referenced_tables:
        errors.append("Could not identify a table in the FROM clause.")
    elif unknown_tables:
        errors.append(
            f"Query references unknown table(s): {', '.join(sorted(unknown_tables))}. "
            f"Known tables: {', '.join(sorted(known_tables)) or '(none loaded)'}."
        )

    if referenced_tables and not unknown_tables:
        known_columns: set[str] = set()
        for table_name in referenced_tables:
            table = schema.get(table_name) or next((v for k, v in schema.items() if k.lower() == table_name), None)
            if table:
                known_columns |= {c[0].lower() for c in table.columns}
        select_clause_match = re.search(r"select\s+(.*?)\s+from\s", code, re.IGNORECASE | re.DOTALL)
        if select_clause_match:
            select_clause = select_clause_match.group(1)
            if select_clause.strip() != "*":
                candidate_cols = {
                    t.lower() for t in _TOKEN_RE.findall(select_clause) if t.lower() not in _SQL_FUNCTION_WORDS
                }
                unknown_cols = candidate_cols - known_columns - known_tables
                # Heuristic only (aliases and expressions can produce false
                # positives), so this is surfaced as a warning, not a hard error.
                if unknown_cols:
                    warnings.append(
                        f"Could not confirm these look like real columns (may be aliases/expressions): "
                        f"{', '.join(sorted(unknown_cols))}."
                    )

    if errors:
        return ValidationResult(is_valid=False, errors=errors, warnings=warnings)

    safe_sql = body
    # Only a LIMIT that ends the statement bounds the result; one inside a
    # subquery or CTE does not. Checked on `code`, so a LIMIT in a comment
    # or literal never counts.
    final_limit = re.search(r"\blimit\s+(\d+)\s*(?:offset\s+\d+\s*)?$", code, re.IGNORECASE)
    if final_limit is None:
        # On its own line, so a trailing `-- comment` can't swallow it.
        safe_sql = f"{safe_sql}\nLIMIT {max_result_rows}"
        warnings.append(f"No LIMIT clause found; automatically added LIMIT {max_result_rows}.")
    elif int(final_limit.group(1)) > max_result_rows:
        safe_sql, replaced = re.subn(
            r"\blimit\s+\d+(\s*(?:offset\s+\d+\s*)?)$",
            rf"LIMIT {max_result_rows}\1",
            safe_sql,
            flags=re.IGNORECASE,
        )
        if not replaced:  # e.g. a trailing comment after the LIMIT
            safe_sql = f"SELECT * FROM (\n{body}\n)\nLIMIT {max_result_rows}"
        warnings.append(f"Requested LIMIT exceeded the maximum; capped at {max_result_rows}.")

    return ValidationResult(is_valid=True, safe_sql=safe_sql, errors=[], warnings=warnings)


_SQL_FUNCTION_WORDS = {
    "select",
    "as",
    "sum",
    "avg",
    "count",
    "min",
    "max",
    "distinct",
    "case",
    "when",
    "then",
    "else",
    "end",
    "and",
    "or",
    "not",
    "in",
    "is",
    "null",
    "like",
    "between",
    "order",
    "by",
    "group",
    "having",
    "asc",
    "desc",
    "cast",
    "round",
    "strftime",
    "date",
    "coalesce",
    "over",
    "partition",
    "row_number",
    "rank",
    "with",
    "on",
    "left",
    "right",
    "inner",
    "join",
    "from",
    "where",
    "limit",
    "julianday",
}
