"""
Analytical database layer.

Veridex is file-first: a user uploads an arbitrary business CSV or Excel
file and it becomes a table in an in-process analytical database. This means the schema is not known in
advance, so schema introspection (`describe_schema`) is a first-class
operation used by both the SQL validator and the prompt builder.

Two backends are supported behind one small interface:
  - "sqlite" (default): Python's built-in sqlite3, zero extra dependencies.
    This is the backend exercised by the automated test suite.
  - "duckdb": used the same way if the `duckdb` package is installed --
    better suited to larger analytical CSVs. Selected via
    DATABASE_BACKEND=duckdb.

The connection is opened read-only for querying (see `AnalyticalDatabase.query`)
so that even a validated-but-unexpected statement cannot mutate data.

THREAD SAFETY: the API runs synchronous endpoints on a thread pool, so the
same dataset can be queried from different threads. A single long-lived
sqlite3.Connection breaks the moment it's touched from a thread other than
the one that created it:

    ProgrammingError: SQLite objects created in a thread can only be used
    in that same thread.

Alternatives considered:
  1. `check_same_thread=False` on a single shared connection. Silences the
     error, but doesn't make concurrent access actually safe -- SQLite
     connections are not free-threaded, so two threads touching the same
     connection object at once can corrupt cursor state or raise
     "database is locked" nondeterministically. Rejected: this trades a
     loud, honest error for an intermittent, hard-to-reproduce one.
  2. A fresh connection per operation, opened against `:memory:`. Rejected
     outright: each new connection to `:memory:` gets its OWN empty
     database -- SQLite's in-memory mode is not shared across connections.
     This would silently "lose" the loaded dataset on the very next call.
  3. **A fresh, short-lived connection per operation, opened against a
     real FILE-backed SQLite database (chosen).** A file-backed database
     IS visible to any new connection, from any thread, so "open, do one
     operation, close" is both simple and genuinely safe -- there is no
     connection object that outlives the call that created it, so there is
     no thread that can touch a connection it didn't create. This is the
     standard, textbook-simple way to use SQLite from a multi-threaded
     Python app, and it's what `AnalyticalDatabase.create_session_database()`
     below uses. Write operations (`load_dataframe`) are brief enough
     (one `to_sql` call) that no additional locking was needed in testing
     (see tests/test_database_thread_safety.py) -- SQLite's own file
     locking serializes them if it ever matters.
  4. A per-session connection pool / persistent worker thread. Rejected as
     unnecessary complexity for this app's access pattern (load once, then
     read-only queries). Worth revisiting for concurrent writes, very large
     files or high query volume.

The plain `:memory:` mode (a single held-open connection) is KEPT as the
default for `AnalyticalDatabase(...)` because it's what the test suite,
the evaluation harness, and the CLI demo want: fast, single-threaded,
automatically cleaned up, no temp files left behind. The API instead uses
`AnalyticalDatabase.create_session_database()` (see app/services/runtime.py),
which returns a thread-safe, file-backed instance whose temp file is
cleaned up by `close()`.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import tempfile
from dataclasses import dataclass

import pandas as pd

logger = logging.getLogger(__name__)


class UnsupportedBackendError(Exception):
    pass


@dataclass
class TableSchema:
    name: str
    columns: list[tuple[str, str]]  # (column_name, sql_type)
    row_count: int
    column_samples: dict[str, list[str]] = None  # low-cardinality column -> sample distinct values

    def __post_init__(self):
        if self.column_samples is None:
            self.column_samples = {}


_ALLOWED_SQLITE_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
_BLOCKED_SQLITE_FUNCTIONS = {"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer"}


def _read_only_authorizer(action, arg1, arg2, _db_name, _trigger):
    """sqlite3 authorizer used while running generated SQL: allow reading
    user tables and calling ordinary functions, deny everything else."""
    recursive = getattr(sqlite3, "SQLITE_RECURSIVE", None)
    if action == recursive:
        return sqlite3.SQLITE_OK
    if action not in _ALLOWED_SQLITE_ACTIONS:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_READ and arg1 and arg1.lower().startswith("sqlite_"):
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION and arg2 and arg2.lower() in _BLOCKED_SQLITE_FUNCTIONS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


class AnalyticalDatabase:
    """A small, backend-agnostic wrapper around an in-process analytical DB.

    Two usage modes:
      - `AnalyticalDatabase(backend="sqlite", path=":memory:")` (default):
        a single held-open connection. Fast, simple, NOT thread-safe --
        use only in single-threaded contexts (tests, CLI, eval).
      - `AnalyticalDatabase.create_session_database()`: file-backed,
        thread-safe (a fresh connection is opened and closed for every
        operation). Use this from the API -- see the module docstring for why.
    """

    def __init__(self, backend: str = "sqlite", path: str = ":memory:", thread_safe: bool = False):
        self.backend = backend
        self.path = path
        self._owns_temp_file = False
        self._thread_safe = bool(thread_safe) and backend == "sqlite" and path != ":memory:"

        if backend == "sqlite":
            # thread_safe mode: no persistent connection is held -- see _connect()/_disconnect().
            # Default (non-thread_safe) mode deliberately does NOT pass
            # check_same_thread=False: this is single-threaded-only by
            # design (tests/eval/CLI), and leaving Python's own thread
            # check enabled is what gives an honest, loud error if it's
            # ever misused across threads -- silencing it here would be
            # exactly the rejected "alternative 1" from the module
            # docstring above, just moved to the wrong code path.
            self._conn = None if self._thread_safe else sqlite3.connect(path)
        elif backend == "duckdb":
            try:
                import duckdb  # type: ignore
            except ImportError as exc:  # pragma: no cover - exercised only without duckdb installed
                raise UnsupportedBackendError(
                    "DATABASE_BACKEND=duckdb requires the optional `duckdb` package. "
                    "Install it with `pip install duckdb`, or set DATABASE_BACKEND=sqlite."
                ) from exc
            self._conn = duckdb.connect(path)
        else:
            raise UnsupportedBackendError(f"Unknown DATABASE_BACKEND '{backend}'. Use 'sqlite' or 'duckdb'.")

    @classmethod
    def create_session_database(cls, backend: str = "sqlite") -> AnalyticalDatabase:
        """Create a thread-safe, file-backed database for one dataset.

        Each call gets its own unique temp file, so two datasets can never
        share a path, connection or cache key. Call `.close()` when done to
        delete the temp file."""
        suffix = ".duckdb" if backend == "duckdb" else ".sqlite3"
        fd, path = tempfile.mkstemp(suffix=suffix, prefix="veridex_dataset_")
        os.close(fd)
        instance = cls(backend=backend, path=path, thread_safe=(backend == "sqlite"))
        instance._owns_temp_file = True
        logger.info("Created session database at %s (backend=%s)", path, backend)
        return instance

    # -- connection lifecycle (sqlite only; duckdb keeps a single connection) --

    def _connect(self):
        if self.backend != "sqlite":
            return self._conn
        if self._thread_safe:
            return sqlite3.connect(self.path, check_same_thread=False)
        return self._conn

    def _disconnect(self, conn) -> None:
        if self.backend == "sqlite" and self._thread_safe:
            conn.close()

    def load_dataframe(self, df: pd.DataFrame, table_name: str) -> TableSchema:
        """Register a DataFrame as a table, replacing any existing table of
        the same name. Numeric-looking string columns (e.g. a CSV where
        "revenue" was exported as text, possibly with thousands
        separators like "1,234.56") are coerced to a real numeric dtype
        first -- see _coerce_numeric_like_columns() docstring for why this
        matters and its documented tradeoff."""
        table_name = _safe_identifier(table_name)
        df = _normalize_date_like_columns(_coerce_numeric_like_columns(df))
        if self.backend == "sqlite":
            conn = self._connect()
            try:
                df.to_sql(table_name, conn, if_exists="replace", index=False)
                conn.commit()
            finally:
                self._disconnect(conn)
        else:  # duckdb
            self._conn.register("_incoming_df", df)
            self._conn.execute(f'CREATE OR REPLACE TABLE "{table_name}" AS SELECT * FROM _incoming_df')
            self._conn.unregister("_incoming_df")
        return self.describe_table(table_name)

    def describe_table(self, table_name: str) -> TableSchema:
        table_name = _safe_identifier(table_name)
        if self.backend == "sqlite":
            conn = self._connect()
            try:
                cursor = conn.execute(f'PRAGMA table_info("{table_name}")')
                columns = [(row[1], row[2]) for row in cursor.fetchall()]
                row_count = conn.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]
                column_samples = self._sample_low_cardinality_columns(conn, table_name, columns)
            finally:
                self._disconnect(conn)
        else:
            info = self._conn.execute(f'DESCRIBE "{table_name}"').fetchall()
            columns = [(row[0], row[1]) for row in info]
            row_count = self._conn.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]
            column_samples = self._sample_low_cardinality_columns(self._conn, table_name, columns)

        return TableSchema(name=table_name, columns=columns, row_count=row_count, column_samples=column_samples)

    def _sample_low_cardinality_columns(
        self, conn, table_name: str, columns: list[tuple[str, str]], max_distinct: int = 30, sample_size: int = 8
    ) -> dict[str, list[str]]:
        """Fetch a handful of real distinct values for text-like, low-cardinality
        columns. This is what lets a filter like "...for the North region" be
        matched against an actual value that exists in the data, instead of the
        planner guessing at filter values it has never seen."""
        samples: dict[str, list[str]] = {}
        text_types = ("CHAR", "TEXT", "VARCHAR", "STRING", "OBJECT")
        for name, sqltype in columns:
            if not any(t in sqltype.upper() for t in text_types):
                continue
            try:
                distinct_count = conn.execute(f'SELECT COUNT(DISTINCT "{name}") FROM "{table_name}"').fetchone()[0]
                if distinct_count == 0 or distinct_count > max_distinct:
                    continue
                rows = conn.execute(
                    f'SELECT DISTINCT "{name}" FROM "{table_name}" WHERE "{name}" IS NOT NULL LIMIT {sample_size}'
                ).fetchall()
                samples[name] = [str(r[0]) for r in rows]
            except Exception:
                continue
        return samples

    def list_tables(self) -> list[str]:
        if self.backend == "sqlite":
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            finally:
                self._disconnect(conn)
        else:
            rows = self._conn.execute("SHOW TABLES").fetchall()
        return [r[0] for r in rows]

    def drop_table(self, table_name: str) -> None:
        """Drop a specific table if it exists."""
        clean = _safe_identifier(table_name)
        if self.backend == "sqlite":
            conn = self._connect()
            try:
                conn.execute(f'DROP TABLE IF EXISTS "{clean}"')
                conn.commit()
            finally:
                self._disconnect(conn)
        else:
            self._conn.execute(f'DROP TABLE IF EXISTS "{clean}"')

    def drop_all_tables(self) -> None:
        """Drop every table currently loaded."""
        for table_name in self.list_tables():
            self.drop_table(table_name)

    def describe_schema(self) -> dict[str, TableSchema]:
        return {name: self.describe_table(name) for name in self.list_tables()}

    def detect_relationships(self, schema: dict[str, TableSchema] | None = None) -> list[dict]:
        """Discover potential relationships (foreign keys or shared keys) across loaded tables.

        Uses deterministic column-name heuristics:
        - Common identifiers across tables (e.g. 'customer_id', 'product_id', 'order_id')
        - Suffix matches (table 'customer' with 'id' <-> table 'orders' with 'customer_id')
        """
        if schema is None:
            schema = self.describe_schema()

        relationships: list[dict] = []
        table_names = list(schema.keys())

        for i, t1 in enumerate(table_names):
            cols1 = {col[0].lower(): col[0] for col in schema[t1].columns}
            for t2 in table_names[i + 1 :]:
                cols2 = {col[0].lower(): col[0] for col in schema[t2].columns}

                for col_lower, orig1 in cols1.items():
                    if col_lower in cols2:
                        orig2 = cols2[col_lower]
                        is_key = any(k in col_lower for k in ["id", "code", "key", "num", "no"])
                        relationships.append(
                            {
                                "from_table": t1,
                                "from_column": orig1,
                                "to_table": t2,
                                "to_column": orig2,
                                "confidence": "high" if is_key else "medium",
                                "type": "shared_key" if is_key else "shared_column",
                            }
                        )

                t1_stem = t1.lower().rstrip("s_")
                t2_stem = t2.lower().rstrip("s_")
                if "id" in cols1 and f"{t1_stem}_id" in cols2:
                    relationships.append(
                        {
                            "from_table": t2,
                            "from_column": cols2[f"{t1_stem}_id"],
                            "to_table": t1,
                            "to_column": cols1["id"],
                            "confidence": "high",
                            "type": "foreign_key",
                        }
                    )
                if "id" in cols2 and f"{t2_stem}_id" in cols1:
                    relationships.append(
                        {
                            "from_table": t1,
                            "from_column": cols1[f"{t2_stem}_id"],
                            "to_table": t2,
                            "to_column": cols2["id"],
                            "confidence": "high",
                            "type": "foreign_key",
                        }
                    )
        return relationships

    def query(self, sql: str, max_rows: int = 1000) -> pd.DataFrame:
        """Execute an already-validated, read-only SQL statement and return a DataFrame."""
        if self.backend == "sqlite":
            conn = self._connect()
            # Defense in depth behind app.agents.sql_validator: the engine
            # itself refuses anything but reads of user tables while this
            # statement runs, and only max_rows rows are ever materialized.
            conn.set_authorizer(_read_only_authorizer)
            try:
                cursor = conn.execute(sql)
                columns = [d[0] for d in cursor.description or ()]
                df = pd.DataFrame.from_records(cursor.fetchmany(max_rows), columns=columns)
            finally:
                conn.set_authorizer(None)
                self._disconnect(conn)
        else:
            df = self._conn.execute(sql).fetch_df()
        if len(df) > max_rows:
            df = df.head(max_rows)
        return df

    def close(self) -> None:
        """Close the held connection (if any) and delete the temp file (if
        this instance owns one -- see create_session_database())."""
        if self.backend == "sqlite" and self._conn is not None:
            self._conn.close()
        elif self.backend != "sqlite":
            self._conn.close()
        if self._owns_temp_file and os.path.exists(self.path):
            try:
                os.remove(self.path)
                logger.info("Removed session database file %s", self.path)
            except OSError:
                logger.warning("Could not remove session database file %s", self.path, exc_info=True)


def _safe_identifier(name: str) -> str:
    """Reduce a free-form name (e.g. an uploaded filename) to a safe SQL identifier."""
    cleaned = "".join(ch if ch.isalnum() else "_" for ch in name)
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"t_{cleaned}"
    return cleaned.lower()


_NUMERIC_COERCION_THRESHOLD = 0.9  # a column must be at least this numeric-parseable to be coerced


_CURRENCY_AND_THOUSANDS_PATTERN = re.compile(r"[,$€£¥₹]")


def _clean_numeric_string_series(series: pd.Series) -> pd.Series:
    """Strip thousands-separator commas, common currency symbols, and
    surrounding whitespace from a string series, in preparation for
    pd.to_numeric(). Used identically by both the detection pass (does
    this column qualify for coercion?) and the actual coercion, so the two
    can never silently disagree about what counts as 'numeric-looking'."""
    return series.str.strip().str.replace(_CURRENCY_AND_THOUSANDS_PATTERN, "", regex=True)


def _coerce_numeric_like_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Coerce string/object columns that are overwhelmingly numeric (after
    stripping thousands-separator commas, common currency symbols, and
    surrounding whitespace) to a real numeric dtype, BEFORE the data is
    written to SQL.

    WHY THIS MATTERS: every numeric-column check in this app (mock LLM
    metric resolution, the SQL validator's aggregation checks, chart
    building) inspects the column's actual SQL type. A revenue column
    that's numeric in spirit but was exported as text in the source CSV
    (common with Excel exports, or values formatted like "1,234.56" or
    "$1,234.56") would otherwise be written to SQLite as TEXT and become
    invisible to every one of those checks -- "what is the total revenue?"
    would fail to find a metric column at all, even though a human looking
    at the data would immediately recognize it as numeric.

    KNOWN TRADEOFF: a column of purely-numeric-looking identifiers (e.g.
    a zip code or an all-digit order ID with no letters) will also be
    coerced to numeric and could then be mistakenly offered as a
    fallback "the only numeric column" metric candidate. This was judged
    the safer default -- the alternative (never coercing) makes a much
    more common real-world case (a formatted numeric metric) silently
    unusable. The 90% threshold means a column needs to be OVERWHELMINGLY
    numeric-looking, not just partially, to be affected. Percent signs
    ("5%") are deliberately NOT stripped -- coercing "%"-suffixed values
    would silently change their scale/meaning, which is a materially
    different (and riskier) transformation than removing a thousands
    separator or a currency symbol.
    """
    df = df.copy()
    for col in df.columns:
        if not (pd.api.types.is_object_dtype(df[col]) or pd.api.types.is_string_dtype(df[col])):
            continue
        non_null = df[col].dropna().astype(str)
        if len(non_null) == 0:
            continue
        cleaned = _clean_numeric_string_series(non_null)
        parsed = pd.to_numeric(cleaned, errors="coerce")
        if parsed.notna().mean() >= _NUMERIC_COERCION_THRESHOLD:
            # astype("string") (pandas' nullable string dtype), not astype(str)
            # (plain Python str) -- the latter would turn actual missing
            # values into the literal text "nan" before reparsing, which
            # risks corrupting null-handling for this column.
            cleaned_full = _clean_numeric_string_series(df[col].astype("string"))
            df[col] = pd.to_numeric(cleaned_full, errors="coerce")
    return df


_ISO_DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}")
# A full date carries a year: three digit groups ("01/02/24") or a
# four-digit year ("5-Apr-2024", "March 5 2024"). Month names, scores
# ("3-1") and fractions ("10/20") never qualify.
_DATE_LIKE_VALUE = re.compile(r"\d+\D+\d+\D+\d+|\b\d{4}\b")


def _normalize_date_like_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Rewrite text date columns in mixed formats ("01/02/2024", "5-Apr-2024")
    as ISO-8601 text before they reach SQL.

    SQLite's date functions only understand ISO-8601, so `strftime('%Y-%m',
    "order_date")` returns NULL for every non-ISO value: a monthly trend
    over such a column would silently drop or mislabel those rows. Columns
    that are already ISO are left untouched, as are columns where fewer than
    90% of values parse as dates. Ambiguous day/month orders are read
    month-first, pandas' default.
    """
    copied = False
    for col in df.columns:
        if not (pd.api.types.is_object_dtype(df[col]) or pd.api.types.is_string_dtype(df[col])):
            continue
        values = df[col].dropna().astype(str).str.strip()
        values = values[values != ""]
        if values.empty or values.str.match(_ISO_DATE_PREFIX).all():
            continue
        if values.str.contains(_DATE_LIKE_VALUE).mean() < _NUMERIC_COERCION_THRESHOLD:
            continue
        try:
            parsed = pd.to_datetime(values, errors="coerce", format="mixed")
        except (ValueError, TypeError):  # e.g. mixed time zones
            continue
        if parsed.notna().mean() < _NUMERIC_COERCION_THRESHOLD:
            continue
        valid = parsed.dropna()
        has_time = bool((valid != valid.dt.normalize()).any())
        iso = parsed.dt.strftime("%Y-%m-%d %H:%M:%S" if has_time else "%Y-%m-%d")
        if not copied:
            df, copied = df.copy(), True
        # Values that didn't parse keep their original text.
        df[col] = iso.reindex(df.index).fillna(df[col])
    return df
