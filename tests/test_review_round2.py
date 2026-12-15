"""Regression tests for the second review round: common phrasings that used
to get a silently wrong answer (date filters, comparisons, shares, medians,
distinct counts), odd uploads, and API edge cases."""

from __future__ import annotations

import io
import json
import unittest
import uuid
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient

from app.agents.orchestrator import Orchestrator
from app.agents.planner import AnalysisPlanner
from app.analytics.metrics import compute_result_metrics
from app.api.main import app
from app.data.database import AnalyticalDatabase
from app.data.loader import load_tabular_file
from app.data.profiler import DataProfiler
from app.llm.base import LLMClient
from app.llm.mock_client import MockLLMClient

DATA = Path(__file__).resolve().parent.parent / "data"
API = "/api/v1"


class _SampleCase(unittest.TestCase):
    sample = "sample_sales.csv"

    @classmethod
    def setUpClass(cls):
        cls.frame = pd.read_csv(DATA / cls.sample)
        cls.db = AnalyticalDatabase()
        cls.db.load_dataframe(cls.frame, Path(cls.sample).stem)
        cls.profile = DataProfiler().profile(cls.frame, dataset_name=Path(cls.sample).stem)
        cls.orchestrator = Orchestrator(cls.db, MockLLMClient(), max_result_rows=1000)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def ask(self, question: str):
        return self.orchestrator.analyze(question, data_profile=self.profile)

    def value(self, question: str) -> float:
        result = self.ask(question)
        self.assertTrue(result.success, (question, result.error))
        self.assertEqual(len(result.result_preview), 1, (question, result.sql))
        return next(iter(result.result_preview[0].values()))

    def assert_clarifies(self, question: str):
        result = self.ask(question)
        self.assertFalse(result.success, (question, result.sql))
        self.assertEqual(result.scope, "ambiguous", question)
        return result


class TestSalesQuestions(_SampleCase):
    def test_year_filter_is_applied(self):
        expected = self.frame[self.frame.order_date.str[:4] == "2024"].revenue.sum()
        self.assertAlmostEqual(self.value("revenue in 2024"), expected, places=2)
        self.assertIn("2024", self.ask("revenue in 2024").insight)

    def test_month_and_quarter_filters_are_applied(self):
        dates = self.frame.order_date
        self.assertAlmostEqual(
            self.value("revenue in March 2024"), self.frame[dates.str[:7] == "2024-03"].revenue.sum(), places=2
        )
        q1 = dates.str[:7].isin(["2024-01", "2024-02", "2024-03"])
        self.assertAlmostEqual(self.value("revenue in Q1 2024"), self.frame[q1].revenue.sum(), places=2)
        self.assertEqual(self.value("how many orders in 2025"), int((dates.str[:4] == "2025").sum()))

    def test_year_comparison_is_a_yearly_series(self):
        result = self.ask("compare 2024 vs 2025 revenue")
        self.assertTrue(result.success)
        self.assertEqual([r["period"] for r in result.result_preview], ["2024", "2025"])
        self.assertIn("2 years", result.insight)

    def test_quarter_and_year_granularity(self):
        self.assertEqual(self.ask("revenue by quarter").result_preview[0]["period"], "2024-Q1")
        self.assertEqual([r["period"] for r in self.ask("revenue by year").result_preview], ["2024", "2025"])

    def test_median_is_a_real_median(self):
        self.assertAlmostEqual(self.value("median revenue"), self.frame.revenue.median(), places=4)

    def test_grouped_median_is_refused_honestly(self):
        result = self.assert_clarifies("median revenue by region")
        self.assertEqual(result.clarification_options, [])

    def test_distinct_counts(self):
        self.assertEqual(self.value("number of unique customers"), self.frame.customer_id.nunique())
        electronics = self.frame[self.frame.product_category == "Electronics"]
        self.assertEqual(self.value("how many customers bought Electronics"), electronics.customer_id.nunique())
        self.assertEqual(self.value("how many orders are there"), len(self.frame))

    def test_max_and_min_words(self):
        self.assertEqual(self.value("what is the max order revenue"), self.frame.revenue.max())
        self.assertEqual(self.value("what's the min quantity"), self.frame.quantity.min())

    def test_share_of_a_group(self):
        result = self.ask("what percent of revenue comes from North")
        self.assertTrue(result.success)
        self.assertIn('GROUP BY "region"', result.sql)
        self.assertNotIn("WHERE", result.sql)
        share = self.frame[self.frame.region == "North"].revenue.sum() / self.frame.revenue.sum() * 100
        self.assertIn(f"North accounts for {share:.1f}%", result.insight)

    def test_two_values_of_one_column_are_compared(self):
        result = self.ask("north vs south revenue")
        self.assertTrue(result.success)
        self.assertEqual(sorted(r["region"] for r in result.result_preview), ["North", "South"])

    def test_two_groupings_ask_which_one(self):
        result = self.assert_clarifies("revenue by region and category")
        self.assertEqual(result.clarification_options, ["region", "product_category"])

    def test_dimension_is_not_the_filtered_column(self):
        result = self.ask("which customer in the North region has the highest revenue")
        self.assertIn('GROUP BY "customer_id"', result.sql)
        self.assertIn("\"region\" = 'North'", result.sql)

    def test_bottom_n_limits_rows(self):
        self.assertEqual(len(self.ask("bottom 3 regions by revenue").result_preview), 3)

    def test_monthly_breakdown_keeps_both_axes(self):
        result = self.ask("monthly revenue by region")
        self.assertTrue(result.success)
        self.assertEqual(result.result_columns, ["region", "period", "total_revenue"])

    def test_unsupported_statistics_and_relative_dates_clarify(self):
        for question in ("standard deviation of revenue", "revenue last year", "90th percentile of revenue"):
            result = self.assert_clarifies(question)
            self.assertEqual(result.clarification_options, [], question)


class TestEcommerceQuestions(_SampleCase):
    sample = "sample_ecommerce.csv"

    def test_online_vs_retail_store(self):
        result = self.ask("compare online vs retail store sales")
        self.assertTrue(result.success)
        got = {r["sales_channel"]: r["total_sales_amount"] for r in result.result_preview}
        expected = self.frame[self.frame.sales_channel.isin(["Online", "Retail Store"])]
        self.assertEqual(set(got), {"Online", "Retail Store"})
        self.assertAlmostEqual(sum(got.values()), expected.sales_amount.sum(), places=2)

    def test_share_question_names_the_group(self):
        result = self.ask("what percentage of sales are online")
        share = (
            self.frame[self.frame.sales_channel == "Online"].sales_amount.sum() / self.frame.sales_amount.sum() * 100
        )
        self.assertTrue(result.insight.startswith(f"Online accounts for {share:.1f}%"))

    def test_tied_groups_are_described_as_tied(self):
        result = self.ask("how many transactions per channel")
        self.assertEqual(result.insight, "All 3 sales channels have the same row count: 100.")


class _ScriptedLLM(LLMClient):
    def __init__(self, plan: dict):
        self.plan = plan

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        return json.dumps(self.plan)


class TestPlannerNormalizesModelOutput(unittest.TestCase):
    """The planner prompt used to offer intents the validator rejects."""

    def test_comparison_intent_and_missing_alias(self):
        plan = AnalysisPlanner(
            _ScriptedLLM(
                {
                    "intent": "comparison",
                    "table": "sales",
                    "metric_column": "revenue",
                    "aggregation": "sum",
                    "dimension_column": "region",
                    "chart_type": "bar",
                    "sort_desc": False,
                }
            )
        ).plan("revenue by region", {})
        self.assertEqual(plan.intent, "grouped_comparison")
        self.assertEqual(plan.metric_alias, "total_revenue")
        self.assertEqual(plan.sort_direction, "asc")

    def test_count_without_metric_counts_rows(self):
        plan = AnalysisPlanner(
            _ScriptedLLM({"intent": "aggregation", "table": "sales", "metric_column": None, "aggregation": "count"})
        ).plan("how many orders", {})
        self.assertEqual((plan.intent, plan.metric_column, plan.metric_alias), ("aggregation", "*", "row_count"))


class TestUploadParsing(unittest.TestCase):
    def test_trailing_comma_rows_do_not_shift_columns(self):
        df = load_tabular_file(b"a,b\n1,2,\n3,4,\n", "t.csv")
        self.assertEqual(df.to_dict("list"), {"a": [1, 3], "b": [2, 4]})

    def test_extra_fields_are_rejected_not_reindexed(self):
        with self.assertRaisesRegex(ValueError, "more values than the header"):
            load_tabular_file(b"a,b\n1,2,3,4\n5,6\n", "t.csv")

    def test_semicolon_csv_with_decimal_commas(self):
        df = load_tabular_file(b"region;amount\nN;1,5\nS;1.234,25\n", "eu.csv")
        self.assertEqual(df["amount"].tolist(), [1.5, 1234.25])

    def test_mixed_date_formats_are_normalized_for_sql(self):
        db = AnalyticalDatabase()
        frame = pd.DataFrame(
            {
                "date": ["2024-01-05", "01/20/2024", "March 5 2024", "5-Apr-2024"],
                "score": ["3-1", "2-0", "10/20", "1-1"],
                "amount": [1, 2, 3, 4],
            }
        )
        db.load_dataframe(frame, "t")
        out = db.query("SELECT strftime('%Y-%m', \"date\") AS p, score FROM t")
        self.assertEqual(out["p"].tolist(), ["2024-01", "2024-01", "2024-03", "2024-04"])
        self.assertEqual(out["score"].tolist(), ["3-1", "2-0", "10/20", "1-1"])

    def test_null_period_is_not_a_series_endpoint(self):
        frame = pd.DataFrame({"period": ["2024-01", None, "2024-02"], "total": [1.0, 5.0, 2.0]})
        metrics = compute_result_metrics(frame, "total")
        self.assertEqual((metrics["first_period"], metrics["last_period"]), ("2024-01", "2024-02"))


class TestOrchestratorEdges(unittest.TestCase):
    def test_anomalies_on_a_single_value_fail_cleanly(self):
        frame = pd.DataFrame({"region": ["N"], "amount": [1.0]})
        db = AnalyticalDatabase()
        db.load_dataframe(frame, "one")
        result = Orchestrator(db, MockLLMClient()).analyze(
            "any outliers in amount", data_profile=DataProfiler().profile(frame, dataset_name="one")
        )
        self.assertFalse(result.success)
        self.assertIsNone(result.sql)
        self.assertIn("too few values", result.error)


class TestApiEdges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._ctx = TestClient(app)
        cls.client = cls._ctx.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls._ctx.__exit__(None, None, None)

    def setUp(self):
        res = self.client.post(f"{API}/projects", json={"name": f"Edge {uuid.uuid4().hex[:8]}"})
        self.project = res.json()

    def upload(self, content: bytes, filename: str = "t.csv"):
        return self.client.post(
            f"{API}/projects/{self.project['id']}/datasets", files={"file": (filename, io.BytesIO(content), "text/csv")}
        )

    def test_file_with_only_empty_cells_is_rejected(self):
        res = self.upload(b",,\n,,\n,,\n")
        self.assertEqual(res.status_code, 400)
        self.assertIn("no data rows", res.json()["detail"])

    def test_nul_characters_are_dropped(self):
        dataset = self.upload(b"region,revenue\nN,1\nS,2\n").json()
        res = self.client.post(f"{API}/datasets/{dataset['id']}/analyze", json={"question": "total\x00 revenue"})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["question"], "total revenue")

    def test_dataset_deleted_mid_analysis_is_404_not_500(self):
        from app.services import analysis as analysis_service

        dataset = self.upload(b"region,revenue\nN,1\nS,2\n").json()
        original = analysis_service._execute

        def delete_then_execute(runtime, question):
            self.assertEqual(self.client.delete(f"{API}/datasets/{dataset['id']}").status_code, 204)
            return original(runtime, question)

        analysis_service._execute = delete_then_execute
        try:
            res = self.client.post(f"{API}/datasets/{dataset['id']}/analyze", json={"question": "total revenue"})
        finally:
            analysis_service._execute = original
        self.assertEqual(res.status_code, 404, res.text)


if __name__ == "__main__":
    unittest.main()


class TestFallbackIsCounted(unittest.TestCase):
    def test_primary_failure_increments_the_fallback_metric(self):
        from app.core.observability import get_metrics_collector
        from app.llm.fallback_client import FallbackLLMClient

        class Failing(LLMClient):
            def complete(self, system_prompt: str, user_prompt: str) -> str:
                raise RuntimeError("down")

        collector = get_metrics_collector()
        before = collector.get_metrics_summary()["llm_fallback_count"]
        FallbackLLMClient(Failing(), MockLLMClient()).complete("", "TASK: insight\n")
        self.assertEqual(collector.get_metrics_summary()["llm_fallback_count"], before + 1)
