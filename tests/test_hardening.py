"""Regression tests for edge cases found in review: awkward headers and
delimiters, unusual column names, NULL group labels, out-of-order periods,
and SQL that tries to slip past the validator or the engine."""

import sqlite3
import unittest

import pandas as pd

from app.agents.sql_validator import validate_sql
from app.analytics.metrics import compute_result_metrics
from app.data.database import AnalyticalDatabase, TableSchema
from app.data.loader import load_tabular_file, normalize_column_names
from app.llm.mock_client import _parse_schema_block
from app.services.analysis import build_clarifications

SCHEMA = {
    "sales": TableSchema(
        name="sales",
        columns=[("region", "TEXT"), ("revenue", "REAL"), ("Update Date", "TEXT")],
        row_count=10,
    )
}


class TestLoaderHardening(unittest.TestCase):
    def test_case_insensitive_duplicate_headers_are_renamed(self):
        df = load_tabular_file(b"Region,region,revenue\nN,S,1\n", "dupes.csv")
        self.assertEqual(list(df.columns), ["Region", "region_2", "revenue"])

    def test_blank_headers_get_positional_names(self):
        df = normalize_column_names(pd.DataFrame([[1, 2]], columns=["Unnamed: 0", "  "]))
        self.assertEqual(list(df.columns), ["column_1", "column_2"])

    def test_semicolon_delimited_csv_is_detected(self):
        df = load_tabular_file(b"region;revenue\nNorth;10\nSouth;20\n", "eu.csv")
        self.assertEqual(list(df.columns), ["region", "revenue"])
        self.assertEqual(df["revenue"].sum(), 30)

    def test_duplicate_headers_load_into_sqlite(self):
        df = load_tabular_file(b"Region,region,revenue\nN,S,1\n", "dupes.csv")
        db = AnalyticalDatabase.create_session_database()
        try:
            db.load_dataframe(df, "dupes")
            self.assertEqual(len(db.query('SELECT * FROM "dupes"')), 1)
        finally:
            db.close()


class TestSchemaParsing(unittest.TestCase):
    def test_column_names_with_spaces_and_punctuation_survive(self):
        tables = _parse_schema_block(
            "TABLE t: (3 rows)\n"
            "- Order Date (TEXT, semantic_type=date)\n"
            "- Revenue (USD) (REAL) [target]\n"
            "- sales-rep.name (TEXT) values: [Ann (UK), Bob]\n"
        )
        names = [c for c, _ in tables["t"]["columns"]]
        self.assertEqual(names, ["Order Date", "Revenue (USD)", "sales-rep.name"])
        self.assertEqual(tables["t"]["samples"]["sales-rep.name"], ["Ann (UK)", "Bob"])


class TestMetricsHardening(unittest.TestCase):
    def test_null_group_label_is_readable(self):
        result = pd.DataFrame({"region": [None, "North"], "total": [50, 10]})
        metrics = compute_result_metrics(result, "total", dimension_column="region")
        self.assertEqual(metrics["top_entry"], "(missing)")

    def test_trend_uses_chronological_order(self):
        result = pd.DataFrame({"period": ["2024-03", "2024-01", "2024-02"], "total": [30, 10, 20]})
        metrics = compute_result_metrics(result, "total")
        self.assertEqual(metrics["trend_direction"], "increasing")
        self.assertEqual(metrics["first_period"], "2024-01")


class TestClarificationFollowUps(unittest.TestCase):
    def test_missing_grouping_word_is_replaced_not_appended(self):
        clarifications = build_clarifications(
            "Top 3 regions by total sales",
            ["sales_channel"],
            was_planned=True,
            has_date_column=True,
            missing_reference="regions",
        )
        self.assertEqual(clarifications[0]["question"], "Top 3 sales channels by total sales?")


class TestValidatorHardening(unittest.TestCase):
    def test_keywords_inside_literals_and_quoted_names_are_allowed(self):
        self.assertTrue(validate_sql("SELECT region FROM sales WHERE region = 'drop table'", SCHEMA).is_valid)
        self.assertTrue(validate_sql('SELECT "Update Date" FROM sales', SCHEMA).is_valid)

    def test_system_tables_and_pragma_functions_are_rejected(self):
        for sql in (
            "SELECT * FROM sqlite_schema",
            "SELECT name FROM pragma_table_info('sales')",
            'SELECT * FROM "sqlite_master"',
        ):
            self.assertFalse(validate_sql(sql, SCHEMA).is_valid, sql)

    def test_comma_joined_unknown_table_is_rejected(self):
        self.assertFalse(validate_sql("SELECT * FROM sales, secrets", SCHEMA).is_valid)

    def test_appended_limit_survives_trailing_comment(self):
        result = validate_sql("SELECT region FROM sales -- note", SCHEMA, max_result_rows=50)
        self.assertTrue(result.is_valid)
        self.assertTrue(result.safe_sql.endswith("\nLIMIT 50"))

    def test_limit_inside_subquery_does_not_bound_outer_query(self):
        result = validate_sql("SELECT * FROM (SELECT region FROM sales LIMIT 5)", SCHEMA, max_result_rows=50)
        self.assertTrue(result.safe_sql.endswith("LIMIT 50"))

    def test_unterminated_comment_is_rejected(self):
        self.assertFalse(validate_sql("SELECT region FROM sales /* open", SCHEMA).is_valid)


class TestEngineReadOnly(unittest.TestCase):
    def test_engine_refuses_catalog_reads(self):
        db = AnalyticalDatabase.create_session_database()
        try:
            db.load_dataframe(pd.DataFrame({"a": [1, 2, 3]}), "t")
            self.assertEqual(len(db.query('SELECT * FROM "t"', max_rows=2)), 2)
            with self.assertRaises(sqlite3.DatabaseError):
                db.query("SELECT * FROM sqlite_master")
        finally:
            db.close()


class TestUploadMessages(unittest.TestCase):
    def test_binary_file_renamed_to_csv_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "doesn't look like a text CSV"):
            load_tabular_file(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", "chart.csv")

    def test_unclosed_quote_is_explained(self):
        with self.assertRaisesRegex(ValueError, "quote mark is never closed"):
            load_tabular_file(b'a,b\n1,"oops\n2,3\n', "quote.csv")


if __name__ == "__main__":
    unittest.main()
