from valuation.financials import Source, Value
from valuation.history import build_history, fmt, free_cash_flow, growth, ratio
from tests.test_financials import make_facts
from valuation.financials import build_financials


def src(tag):
    return Source(tag=tag, accession="0000000001-25-000001", form="10-K", filed="2025-11-01",
                  period_end="2025-12-31", period_start="2025-01-01", cik=1)


def test_fcf_is_cfo_minus_capex_and_keeps_both_sources():
    v = free_cash_flow(Value(300, [src("CFO")]), Value(50, [src("CAPEX")]))
    assert v.value == 250
    assert [s.tag for s in v.sources] == ["CFO", "CAPEX"]
    assert v.note.startswith("calculated")


def test_fcf_missing_when_capex_missing():
    v = free_cash_flow(Value(300, [src("CFO")]), Value.missing("no tag"))
    assert v.is_missing and "Capital expenditures missing" in v.missing_reason


def test_ratio_and_zero_denominator():
    assert ratio("gross_profit", Value(40), "revenue", Value(100)).value == 0.4
    z = ratio("gross_profit", Value(40), "revenue", Value(0))
    assert z.is_missing and "zero" in z.missing_reason


def test_warning_carries_through_to_ratio():
    v = ratio("gross_profit", Value(40, note="alternative tag; WARNING: x"), "revenue", Value(100))
    assert "WARNING" in v.note


def test_growth_rules():
    assert growth(None, Value(100)).is_missing
    assert abs(growth(Value(100), Value(110)).value - 0.10) < 1e-12
    assert growth(Value(-5), Value(110)).is_missing


def test_build_history_end_to_end():
    co = build_financials("T", "Test", 1, make_facts())
    h = build_history(co)
    first, last = co.fiscal_year_ends[0], co.fiscal_year_ends[-1]
    # 2020 revenue (old tag, outside the window) is used for 2021 growth
    assert abs(h["revenue_growth"][first].value - (1000 / 900 - 1)) < 1e-12
    assert co.prior_revenue.note.startswith("alternative tag")
    assert h["fcf"][first].is_missing                       # capex missing in 2021
    assert h["fcf"][last].value == 250
    assert abs(h["fcf_margin"][last].value - 250 / 1004) < 1e-12
    assert h["operating_margin"][last].is_missing           # operating income not reported


def test_fmt():
    assert fmt(None, "usd") == "Missing"
    assert fmt(0.1234, "pct") == "12.3%"
    assert fmt(1_234_000_000, "usd") == "1,234"


def test_growth_missing_without_prior_year():
    facts = make_facts()
    del facts["facts"]["us-gaap"]["SalesRevenueNet"]
    co = build_financials("T", "Test", 1, facts)
    assert co.prior_revenue is None
    assert build_history(co)["revenue_growth"][co.fiscal_year_ends[0]].is_missing


def test_cagr():
    from valuation.history import cagr
    ends = ["a", "b", "c"]
    v = cagr({"a": Value(100), "b": Value(1), "c": Value(121)}, ends)
    assert abs(v.value - 0.10) < 1e-12
    assert cagr({"a": Value(-1), "b": Value(1), "c": Value(121)}, ends).is_missing
    assert cagr({"a": Value.missing("x"), "b": Value(1), "c": Value(121)}, ends).is_missing
