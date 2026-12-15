"""Starter and follow-up questions must be answerable, not just plausible.

Runs every suggested question, and every follow-up reachable from them, end to
end against both bundled samples with the deterministic engine.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from app.agents.orchestrator import Orchestrator
from app.agents.question_templates import infer_roles, starter_questions
from app.data.database import AnalyticalDatabase
from app.data.profiler import DataProfiler
from app.llm.mock_client import MockLLMClient

DATA = Path(__file__).resolve().parents[1] / "data"


def _load(filename: str):
    df = pd.read_csv(DATA / filename)
    table = filename.rsplit(".", 1)[0]
    db = AnalyticalDatabase()
    db.load_dataframe(df, table)
    return db, db.describe_schema()[table], DataProfiler().profile(df, dataset_name=table)


@pytest.mark.parametrize("filename", ["sample_sales.csv", "sample_ecommerce.csv"])
def test_every_suggestion_and_follow_up_completes(filename):
    db, table, profile = _load(filename)
    orchestrator = Orchestrator(db, MockLLMClient())

    suggestions = starter_questions(table)
    assert 5 <= len(suggestions) <= 6
    assert len(set(suggestions)) == len(suggestions)

    queue, seen = list(suggestions), set(suggestions)
    while queue:
        question = queue.pop(0)
        result = orchestrator.analyze(question, data_profile=profile)
        assert result.success, f"{question!r} did not complete: {result.error}"
        assert result.insight
        for follow_up in result.follow_up_questions:
            assert follow_up != question
            if follow_up not in seen:
                seen.add(follow_up)
                queue.append(follow_up)
    assert len(seen) > len(suggestions)  # follow-ups lead somewhere new


def test_roles_prefer_business_columns_over_identifiers():
    _, table, _ = _load("sample_sales.csv")
    roles = infer_roles(table)
    assert roles.metric == "revenue"
    assert roles.date_column == "order_date"
    assert "order_id" not in roles.metrics and "customer_id" not in roles.dimensions
    assert roles.dimensions[0] == "product_category"


def test_suggestions_without_metrics_fall_back_to_profile_questions():
    db = AnalyticalDatabase()
    db.load_dataframe(pd.DataFrame({"name": ["a", "b"], "city": ["x", "y"]}), "people")
    questions = starter_questions(db.describe_schema()["people"])
    assert questions == ["Which columns have missing values?", "How many duplicate rows are there?"]
