"""The deterministic narrator: informative, correctly labeled, and grounded in computed metrics."""

from __future__ import annotations

import pandas as pd
import pytest

from app.agents.orchestrator import Orchestrator
from app.data.database import AnalyticalDatabase
from app.llm.mock_client import MockLLMClient


@pytest.fixture(scope="module")
def orchestrator():
    df = pd.DataFrame(
        {
            "order_date": ["2024-01-03", "2024-01-20", "2024-02-11", "2024-03-02", "2024-03-15", "2024-04-09"],
            "region": ["North", "South", "North", "East", "South", "North"],
            "revenue": [1000.0, 250.5, 1500.0, 400.0, 600.0, 750.0],
        }
    )
    db = AnalyticalDatabase()
    db.load_dataframe(df, "sales")
    return Orchestrator(db, MockLLMClient())


def test_grouped_result_names_leader_share_and_laggard(orchestrator):
    result = orchestrator.analyze("What is the total revenue by region?")
    assert result.insight == (
        "North leads with 3,250 in total revenue, 72.2% of the 4,500.50 across all 3 regions. East is lowest at 400."
    )


def test_ascending_single_row_is_labeled_lowest(orchestrator):
    result = orchestrator.analyze("Which region has the lowest total revenue?")
    assert result.insight == "East has the lowest total revenue: 400."


def test_trend_reports_first_last_and_peak(orchestrator):
    result = orchestrator.analyze("Show the monthly revenue trend")
    assert result.insight.startswith("Total revenue fell from 1,250.50 in 2024-01 to 750 in 2024-04 (−40.0%)")
    assert "across 4 months" in result.insight
    assert "The peak was 2024-02 at 1,500." in result.insight


def test_average_is_not_described_as_a_share(orchestrator):
    result = orchestrator.analyze("What is the average revenue by region?")
    assert "%" not in result.insight
    assert result.insight.startswith("North leads with 1,083.33 in average revenue among all 3 regions.")


def test_single_aggregate(orchestrator):
    assert orchestrator.analyze("What is the total revenue?").insight == "Total revenue is 4,500.50."
