"""ChartSpec construction from a plan and the actual result columns."""

from __future__ import annotations

from app.services.analysis import build_chart_spec, derive_status

PLAN = {"metric_alias": "total_revenue", "dimension_column": "region"}
ROWS = [{"region": "North", "total_revenue": 10.0}, {"region": "South", "total_revenue": 5}]


def test_bar_from_dimension():
    assert build_chart_spec("bar", PLAN, ["region", "total_revenue"], ROWS) == {
        "type": "bar", "x": "region", "y": "total_revenue", "series": None,
    }  # fmt: skip


def test_pie_is_drawn_as_bar_and_table_is_not_charted():
    assert build_chart_spec("pie", PLAN, ["region", "total_revenue"], ROWS)["type"] == "bar"
    for kind in ("table", "scatter", None):
        assert build_chart_spec(kind, PLAN, ["region", "total_revenue"], ROWS) is None


def test_dimension_over_time_is_a_multi_series_line():
    rows = [
        {"region": "N", "period": "2024-01", "total_revenue": 1},
        {"region": "N", "period": "2024-02", "total_revenue": 2},
    ]
    spec = build_chart_spec("bar", PLAN, ["region", "period", "total_revenue"], rows)
    assert spec == {"type": "line", "x": "period", "y": "total_revenue", "series": "region"}


def test_unplottable_results():
    assert build_chart_spec("bar", PLAN, ["region", "total_revenue"], ROWS[:1]) is None  # single row
    text_rows = [{"region": "N", "note": "a"}, {"region": "S", "note": "b"}]
    assert build_chart_spec("bar", PLAN, ["region", "note"], text_rows) is None  # nothing numeric
    assert build_chart_spec("bar", None, ["region", "total_revenue"], ROWS) is None


def test_status_derivation():
    assert derive_status("unsafe", False, []) == "refused"
    assert derive_status("out_of_scope", False, []) == "out_of_scope"
    assert derive_status("ambiguous", False, []) == "needs_clarification"
    assert derive_status("in_scope", False, ["revenue", "quantity"]) == "needs_clarification"
    assert derive_status("in_scope", True, []) == "completed"
    assert derive_status("in_scope", False, []) == "failed"
