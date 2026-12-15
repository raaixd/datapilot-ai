"""Every clarification option the API offers must lead to a completed answer."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.services.analysis import build_clarifications

AMBIGUOUS_QUESTIONS = [
    "What is the best-selling product?",
    "Which products are declining?",
    "How are sales doing?",
    "What are the most popular items?",
]


def test_labelled_option_keeps_the_question_and_names_the_metric():
    [clarification] = build_clarifications(
        "What is the best-selling product?",
        ["total revenue (revenue)"],
        was_planned=True,
        has_date_column=True,
    )
    assert clarification == {
        "label": "Total revenue",
        "column": "revenue",
        "question": "What is the best-selling product by revenue?",
    }


def test_unplannable_question_becomes_a_concrete_one():
    with_dates = build_clarifications("how are sales doing?", ["revenue"], was_planned=False, has_date_column=True)
    without_dates = build_clarifications("how are sales doing?", ["revenue"], was_planned=False, has_date_column=False)
    assert with_dates[0]["question"] == "How has revenue changed over time?"
    assert without_dates[0]["question"] == "What is the total revenue?"


@pytest.mark.parametrize("sample_id", ["retail-orders", "ecommerce-transactions"])
def test_every_offered_clarification_completes(sample_id):
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": f"clarify-{sample_id}"}).json()
        dataset = client.post(f"/api/v1/projects/{project['id']}/samples/{sample_id}").json()
        analyze = f"/api/v1/datasets/{dataset['id']}/analyze"

        for question in AMBIGUOUS_QUESTIONS:
            first = client.post(analyze, json={"question": question}).json()
            assert first["status"] == "needs_clarification", question
            assert first["clarifications"], question
            for clarification in first["clarifications"]:
                follow_up = client.post(analyze, json={"question": clarification["question"]}).json()
                assert follow_up["status"] == "completed", (question, clarification)

        client.delete(f"/api/v1/projects/{project['id']}")


@pytest.mark.parametrize(
    ("question", "missing"),
    [
        ("Top 3 regions by total sales", "region"),
        ("Which region has the highest total sales?", "region"),
        ("sales by country", "'country'"),
    ],
)
def test_grouping_by_a_column_the_data_lacks_asks_instead_of_guessing(question, missing):
    """The e-commerce sample has no region/country column; answering with an
    ungrouped total would silently answer a different question."""
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "missing-dimension"}).json()
        dataset = client.post(f"/api/v1/projects/{project['id']}/samples/ecommerce-transactions").json()
        result = client.post(f"/api/v1/datasets/{dataset['id']}/analyze", json={"question": question}).json()
        client.delete(f"/api/v1/projects/{project['id']}")

    assert result["status"] == "needs_clarification"
    assert f"no {missing} column" in result["message"]
    assert "sales_channel" in result["message"]


@pytest.mark.parametrize(
    "question",
    ["sales by item", "units sold by channel", "Show sales by month", "Top 3 items by sales"],
)
def test_groupings_the_data_supports_still_complete(question):
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "supported-dimension"}).json()
        dataset = client.post(f"/api/v1/projects/{project['id']}/samples/ecommerce-transactions").json()
        result = client.post(f"/api/v1/datasets/{dataset['id']}/analyze", json={"question": question}).json()
        client.delete(f"/api/v1/projects/{project['id']}")

    assert result["status"] == "completed", result.get("message")
