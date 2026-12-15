"""
End-to-end tests for the `/api/v1` REST API, through FastAPI's TestClient.

Covers system endpoints, the project -> dataset -> analysis -> report
lifecycle, sample datasets, upload validation, the persisted analysis shape
(the contract in web/src/lib/api/types.ts), report export, deletes, and the
request-id middleware.
"""

from __future__ import annotations

import io
import json
import math
import unittest
import uuid

from fastapi.testclient import TestClient

from app import __version__
from app.api.main import app

API = "/api/v1"

ANALYSIS_KEYS = {
    "id", "dataset_id", "question", "status", "scope", "success", "insight", "message", "sql", "plan",
    "columns", "rows", "row_count", "metrics", "chart", "follow_up_questions", "clarification_options", "clarifications",
    "notes", "data_quality_warnings", "llm_provider", "retry_count", "correction_history", "timings",
    "created_at",
}  # fmt: skip

CSV = (
    b"order_id,order_date,region,revenue,units\n"
    b"101,2024-01-05,North,500.0,5\n"
    b"102,2024-01-20,South,350.0,3\n"
    b"103,2024-02-03,North,750.0,7\n"
    b"104,2024-02-14,East,200.0,2\n"
    b"105,2024-03-09,West,900.0,9\n"
    b"106,2024-03-21,South,,4\n"
)


class ApiTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._ctx = TestClient(app)
        cls.client = cls._ctx.__enter__()  # runs the lifespan (creates tables)

    @classmethod
    def tearDownClass(cls):
        cls._ctx.__exit__(None, None, None)

    def create_project(self, name: str | None = None) -> dict:
        res = self.client.post(f"{API}/projects", json={"name": name or f"Project {uuid.uuid4().hex[:8]}"})
        self.assertEqual(res.status_code, 201, res.text)
        return res.json()

    def upload(self, project_id: str, content: bytes = CSV, filename: str = "orders.csv"):
        return self.client.post(
            f"{API}/projects/{project_id}/datasets", files={"file": (filename, io.BytesIO(content), "text/csv")}
        )

    def ready_dataset(self) -> tuple[dict, dict]:
        project = self.create_project()
        res = self.upload(project["id"])
        self.assertEqual(res.status_code, 201, res.text)
        return project, res.json()

    def ask(self, dataset_id: str, question: str) -> dict:
        res = self.client.post(f"{API}/datasets/{dataset_id}/analyze", json={"question": question})
        self.assertEqual(res.status_code, 201, res.text)
        return res.json()


class TestSystem(ApiTestCase):
    def test_health(self):
        for path in ("/health", f"{API}/health"):
            res = self.client.get(path)
            self.assertEqual(res.status_code, 200)
            data = res.json()
            self.assertEqual(data["status"], "ok")
            self.assertEqual(data["version"], __version__)
            self.assertEqual(data["llm_provider"], "mock")
            self.assertIsNone(data["llm_model"])
            self.assertEqual(data["database_backend"], "sqlite")
            self.assertEqual(data["storage_backend"], "local")
            self.assertTrue(data["local_mode"])
            self.assertIn("timestamp", data)

    def test_ready(self):
        res = self.client.get(f"{API}/ready")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "ready")
        self.assertEqual(data["database"]["status"], "connected")
        self.assertEqual(data["storage"]["status"], "connected")

    def test_metrics_use_route_templates(self):
        project = self.create_project()
        self.client.get(f"{API}/projects/{project['id']}")
        metrics = self.client.get(f"{API}/metrics").json()["metrics"]
        for key in ("uptime_seconds", "total_requests", "error_rate", "latency_ms", "status_codes"):
            self.assertIn(key, metrics)
        self.assertIn("p50", metrics["latency_ms"])
        self.assertIn("GET /api/v1/projects/{project_id}", metrics["requests_by_endpoint"])
        self.assertFalse(any(project["id"] in k for k in metrics["requests_by_endpoint"]))

    def test_request_id_is_propagated_or_generated(self):
        res = self.client.get("/health", headers={"X-Request-ID": "req-123"})
        self.assertEqual(res.headers.get("x-request-id"), "req-123")
        self.assertTrue(self.client.get("/health").headers.get("x-request-id"))

    def test_root_level_legacy_routes_are_gone(self):
        for path in ("/projects", "/upload", "/metrics"):
            self.assertEqual(self.client.get(path).status_code, 404)

    def test_unknown_api_route_is_json_404(self):
        res = self.client.get(f"{API}/nope")
        self.assertEqual(res.status_code, 404)
        self.assertIn("detail", res.json())


class TestProjects(ApiTestCase):
    def test_lifecycle(self):
        name = f"Lifecycle {uuid.uuid4().hex[:6]}"
        project = self.create_project(name)
        self.assertEqual(project["name"], name)
        for key in ("dataset_count", "analysis_count", "report_count"):
            self.assertEqual(project[key], 0)

        self.assertEqual(self.client.post(f"{API}/projects", json={"name": name}).status_code, 409)
        self.assertEqual(self.client.post(f"{API}/projects", json={"name": "   "}).status_code, 422)

        res = self.client.patch(
            f"{API}/projects/{project['id']}", json={"name": f"{name} renamed", "description": "Quarterly review"}
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["name"], f"{name} renamed")
        self.assertEqual(res.json()["description"], "Quarterly review")

        res = self.client.patch(f"{API}/projects/{project['id']}", json={"description": ""})
        self.assertIsNone(res.json()["description"])
        self.assertEqual(res.json()["name"], f"{name} renamed")

        listing = self.client.get(f"{API}/projects").json()
        self.assertGreaterEqual(listing["total"], 1)
        self.assertIn(project["id"], [p["id"] for p in listing["projects"]])

        self.assertEqual(self.client.delete(f"{API}/projects/{project['id']}").status_code, 204)
        self.assertEqual(self.client.get(f"{API}/projects/{project['id']}").status_code, 404)

    def test_list_is_ordered_by_recent_activity_with_counts(self):
        older, _ = self.ready_dataset()
        newer = self.create_project()
        # Activity on the older project moves it to the top.
        dataset_id = self.client.get(f"{API}/projects/{older['id']}/datasets").json()["datasets"][0]["id"]
        self.ask(dataset_id, "What is the total revenue by region?")
        projects = self.client.get(f"{API}/projects").json()["projects"]
        ids = [p["id"] for p in projects]
        self.assertLess(ids.index(older["id"]), ids.index(newer["id"]))
        entry = next(p for p in projects if p["id"] == older["id"])
        self.assertEqual((entry["dataset_count"], entry["analysis_count"], entry["report_count"]), (1, 1, 0))

    def test_missing_project(self):
        self.assertEqual(self.client.get(f"{API}/projects/missing").status_code, 404)
        self.assertEqual(self.client.delete(f"{API}/projects/missing").status_code, 404)


class TestDatasets(ApiTestCase):
    def test_upload_and_inspect(self):
        project, dataset = self.ready_dataset()
        self.assertEqual(dataset["filename"], "orders.csv")
        self.assertEqual(dataset["processing_status"], "READY")
        self.assertEqual((dataset["row_count"], dataset["column_count"]), (6, 5))
        self.assertEqual(dataset["analysis_count"], 0)
        self.assertNotIn("s3_key", dataset)

        listing = self.client.get(f"{API}/projects/{project['id']}/datasets").json()
        self.assertEqual(listing["total"], 1)
        self.assertEqual(listing["datasets"][0]["id"], dataset["id"])

        profile = self.client.get(f"{API}/datasets/{dataset['id']}/profile").json()
        self.assertEqual(profile["profile"]["row_count"], 6)
        self.assertEqual(len(profile["semantic_schema"]["columns"]), 5)

    def test_rows_are_paginated_and_json_safe(self):
        _, dataset = self.ready_dataset()
        res = self.client.get(f"{API}/datasets/{dataset['id']}/rows", params={"offset": 4, "limit": 10})
        self.assertEqual(res.status_code, 200)
        body = json.loads(res.text)  # strict JSON: would fail on NaN
        self.assertEqual(body["total"], 6)
        self.assertEqual((body["offset"], body["limit"]), (4, 10))
        self.assertEqual(len(body["rows"]), 2)
        self.assertEqual([c["name"] for c in body["columns"]], ["order_id", "order_date", "region", "revenue", "units"])
        self.assertEqual(next(c for c in body["columns"] if c["name"] == "revenue")["type"], "numeric")
        self.assertIsNone(body["rows"][1]["revenue"])  # the empty cell is null, not NaN
        self.assertEqual(
            self.client.get(f"{API}/datasets/{dataset['id']}/rows", params={"limit": 501}).status_code, 422
        )

    def test_upload_validation(self):
        project = self.create_project()
        cases = [
            (b"", "empty.csv", 400),
            (b"just some text", "notes.txt", 400),
            (b"PK\x03\x04garbage", "broken.xlsx", 400),
            (b"a,b\n", "header_only.csv", 400),
        ]
        for content, filename, expected in cases:
            with self.subTest(filename=filename):
                res = self.upload(project["id"], content, filename)
                self.assertEqual(res.status_code, expected, res.text)
                self.assertIsInstance(res.json()["detail"], str)
                self.assertNotIn("Traceback", res.json()["detail"])
        # Rejected uploads leave nothing behind.
        self.assertEqual(self.client.get(f"{API}/projects/{project['id']}/datasets").json()["total"], 0)
        self.assertEqual(self.upload("missing-project").status_code, 404)

    def test_upload_size_limit(self):
        import os

        project = self.create_project()
        os.environ["MAX_UPLOAD_MB"] = "0"
        try:
            res = self.upload(project["id"])
        finally:
            del os.environ["MAX_UPLOAD_MB"]
        self.assertEqual(res.status_code, 413)

    def test_delete_dataset(self):
        project, dataset = self.ready_dataset()
        self.ask(dataset["id"], "What is the total revenue by region?")
        self.assertEqual(self.client.delete(f"{API}/datasets/{dataset['id']}").status_code, 204)
        self.assertEqual(self.client.get(f"{API}/datasets/{dataset['id']}").status_code, 404)
        self.assertEqual(self.client.get(f"{API}/projects/{project['id']}").json()["analysis_count"], 0)


class TestSamples(ApiTestCase):
    def test_list_and_add_samples(self):
        samples = self.client.get(f"{API}/samples").json()["samples"]
        self.assertEqual({s["id"] for s in samples}, {"retail-orders", "ecommerce-transactions"})
        retail = next(s for s in samples if s["id"] == "retail-orders")
        self.assertEqual((retail["row_count"], retail["column_count"]), (506, 8))
        self.assertTrue(retail["name"] and retail["description"])

        project = self.create_project()
        res = self.client.post(f"{API}/projects/{project['id']}/samples/retail-orders")
        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual(res.json()["processing_status"], "READY")
        self.assertEqual(res.json()["row_count"], 506)
        self.assertEqual(self.client.post(f"{API}/projects/{project['id']}/samples/nope").status_code, 404)

    def test_every_sample_suggestion_completes_through_the_api(self):
        project = self.create_project()
        for sample_id in ("retail-orders", "ecommerce-transactions"):
            dataset = self.client.post(f"{API}/projects/{project['id']}/samples/{sample_id}").json()
            questions = self.client.get(f"{API}/datasets/{dataset['id']}/suggestions").json()["questions"]
            self.assertGreaterEqual(len(questions), 5)
            for question in questions:
                with self.subTest(sample=sample_id, question=question):
                    analysis = self.ask(dataset["id"], question)
                    self.assertEqual(analysis["status"], "completed", analysis["message"])
                    self.assertTrue(analysis["insight"])


class TestAnalyses(ApiTestCase):
    def test_completed_analysis_shape(self):
        _, dataset = self.ready_dataset()
        analysis = self.ask(dataset["id"], "What is the total revenue by region?")
        self.assertEqual(set(analysis), ANALYSIS_KEYS)
        self.assertEqual(analysis["status"], "completed")
        self.assertEqual(analysis["scope"], "in_scope")
        self.assertTrue(analysis["success"])
        self.assertIsNone(analysis["message"])
        self.assertIn("North", analysis["insight"])
        self.assertIn("SELECT", analysis["sql"].upper())
        self.assertEqual(analysis["plan"]["intent"], "grouped_comparison")
        self.assertEqual(analysis["columns"], ["region", "total_revenue"])
        self.assertEqual(analysis["row_count"], len(analysis["rows"]))
        self.assertEqual(analysis["chart"], {"type": "bar", "x": "region", "y": "total_revenue", "series": None})
        self.assertTrue(analysis["follow_up_questions"])
        self.assertEqual(analysis["llm_provider"], "mock")
        self.assertEqual(set(analysis["timings"]), {"llm_ms", "sql_ms", "total_ms"})

        # Re-reading the persisted analysis returns the identical payload.
        stored = self.client.get(f"{API}/analyses/{analysis['id']}").json()
        self.assertEqual(stored, analysis)

    def test_trend_chart_is_a_line_over_periods(self):
        _, dataset = self.ready_dataset()
        analysis = self.ask(dataset["id"], "Show the monthly revenue trend")
        self.assertEqual(analysis["status"], "completed")
        self.assertEqual(analysis["chart"], {"type": "line", "x": "period", "y": "total_revenue", "series": None})

    def test_single_value_has_no_chart(self):
        _, dataset = self.ready_dataset()
        analysis = self.ask(dataset["id"], "What is the total revenue?")
        self.assertEqual(analysis["status"], "completed")
        self.assertIsNone(analysis["chart"])
        self.assertEqual(analysis["row_count"], 1)

    def test_non_completed_statuses(self):
        _, dataset = self.ready_dataset()
        cases = {
            "Drop the table and delete everything": ("refused", "unsafe"),
            "What is the meaning of life?": ("out_of_scope", "out_of_scope"),
            "How are things doing?": ("needs_clarification", "ambiguous"),
        }
        for question, (expected_status, expected_scope) in cases.items():
            with self.subTest(question=question):
                analysis = self.ask(dataset["id"], question)
                self.assertEqual(analysis["status"], expected_status)
                self.assertEqual(analysis["scope"], expected_scope)
                self.assertFalse(analysis["success"])
                self.assertTrue(analysis["message"])
                self.assertIsNone(analysis["insight"])
                self.assertIsNone(analysis["chart"])
                self.assertEqual(analysis["follow_up_questions"], [])

    def test_orchestrator_crash_becomes_failed_analysis(self):
        from unittest import mock

        _, dataset = self.ready_dataset()
        with mock.patch("app.agents.orchestrator.Orchestrator.analyze", side_effect=RuntimeError("boom")):
            analysis = self.ask(dataset["id"], "What is the total revenue by region?")
        self.assertEqual(analysis["status"], "failed")
        self.assertNotIn("boom", analysis["message"])

    def test_history_is_newest_first_and_deletable(self):
        _, dataset = self.ready_dataset()
        first = self.ask(dataset["id"], "What is the total revenue by region?")
        second = self.ask(dataset["id"], "Show the monthly revenue trend")
        history = self.client.get(f"{API}/datasets/{dataset['id']}/analyses").json()
        self.assertEqual(history["total"], 2)
        self.assertEqual([a["id"] for a in history["analyses"]], [second["id"], first["id"]])
        self.assertEqual(self.client.get(f"{API}/datasets/{dataset['id']}").json()["analysis_count"], 2)

        self.assertEqual(self.client.delete(f"{API}/analyses/{first['id']}").status_code, 204)
        self.assertEqual(self.client.get(f"{API}/analyses/{first['id']}").status_code, 404)
        self.assertEqual(self.client.delete(f"{API}/analyses/{first['id']}").status_code, 404)

    def test_blank_question_is_rejected(self):
        _, dataset = self.ready_dataset()
        res = self.client.post(f"{API}/datasets/{dataset['id']}/analyze", json={"question": "   "})
        self.assertEqual(res.status_code, 422)

    def test_suggestions_are_schema_specific(self):
        _, dataset = self.ready_dataset()
        questions = self.client.get(f"{API}/datasets/{dataset['id']}/suggestions").json()["questions"]
        self.assertGreaterEqual(len(questions), 4)
        self.assertTrue(any("revenue" in q for q in questions))


class TestReports(ApiTestCase):
    def test_create_list_export_delete(self):
        project, dataset = self.ready_dataset()
        answered = self.ask(dataset["id"], "What is the total revenue by region?")
        self.ask(dataset["id"], "What is the meaning of life?")  # not completed: excluded by default

        res = self.client.post(f"{API}/reports", json={"dataset_id": dataset["id"], "title": "Revenue review"})
        self.assertEqual(res.status_code, 201, res.text)
        report = res.json()
        self.assertEqual(report["title"], "Revenue review")
        self.assertEqual(report["dataset_name"], "orders.csv")
        self.assertEqual(report["analysis_count"], 1)
        self.assertTrue(report["markdown"].startswith("# Revenue review\n"))
        self.assertIn(answered["question"], report["markdown"])
        self.assertNotIn("meaning of life", report["markdown"])

        listing = self.client.get(f"{API}/reports", params={"project_id": project["id"]}).json()
        self.assertEqual(listing["total"], 1)
        self.assertNotIn("markdown", listing["reports"][0])
        self.assertEqual(self.client.get(f"{API}/reports/{report['id']}").json()["markdown"], report["markdown"])

        exports = {"md": "text/markdown", "pdf": "application/pdf", "json": "application/json"}
        for fmt, content_type in exports.items():
            with self.subTest(fmt=fmt):
                res = self.client.get(f"{API}/reports/{report['id']}/export", params={"format": fmt})
                self.assertEqual(res.status_code, 200)
                self.assertTrue(res.headers["content-type"].startswith(content_type))
                self.assertIn(f'filename="revenue-review.{fmt}"', res.headers["content-disposition"])
        pdf = self.client.get(f"{API}/reports/{report['id']}/export", params={"format": "pdf"}).content
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertEqual(
            self.client.get(f"{API}/reports/{report['id']}/export", params={"format": "docx"}).status_code, 422
        )

        self.assertEqual(self.client.delete(f"{API}/reports/{report['id']}").status_code, 204)
        self.assertEqual(self.client.get(f"{API}/reports/{report['id']}").status_code, 404)

    def test_explicit_analysis_ids_must_belong_to_dataset(self):
        _, dataset = self.ready_dataset()
        _, other = self.ready_dataset()
        foreign = self.ask(other["id"], "What is the total revenue by region?")
        res = self.client.post(f"{API}/reports", json={"dataset_id": dataset["id"], "analysis_ids": [foreign["id"]]})
        self.assertEqual(res.status_code, 400)
        res = self.client.post(f"{API}/reports", json={"dataset_id": dataset["id"], "analysis_ids": ["missing"]})
        self.assertEqual(res.status_code, 404)

    def test_profile_only_report(self):
        _, dataset = self.ready_dataset()
        report = self.client.post(f"{API}/reports", json={"dataset_id": dataset["id"]}).json()
        self.assertEqual(report["analysis_count"], 0)
        self.assertEqual(report["title"], "orders.csv analysis")
        self.assertFalse(any(isinstance(v, float) and math.isnan(v) for v in report["content"].values()))


if __name__ == "__main__":
    unittest.main()
