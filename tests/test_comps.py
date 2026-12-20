import pytest

from valuation.comps import Peer, ebitda, implied_values, summarize, target_metrics
from valuation.financials import Source, Value, build_financials
from tests.test_financials import fact, make_facts


def peers():
    return [
        Peer("AAA", ev_revenue=2.0, ev_ebitda=10.0, pe=20.0),
        Peer("BBB", ev_revenue=4.0, ev_ebitda=12.0, pe=-5.0),     # negative P/E excluded
        Peer("CCC", ev_revenue=3.0, ev_ebitda=None, pe=30.0),     # blank excluded
        Peer("DDD", ev_revenue=float("nan"), ev_ebitda=14.0, pe=25.0),
    ]


def test_summarize_median_low_high_and_exclusions():
    s = summarize(peers())
    assert s["ev_revenue"].n == 3 and s["ev_revenue"].median == 3.0
    assert (s["ev_revenue"].low, s["ev_revenue"].high) == (2.0, 4.0)
    assert s["ev_ebitda"].median == 12.0
    assert s["pe"].median == 25.0
    reasons = dict(s["pe"].excluded)
    assert "negative" in reasons["BBB"]
    assert dict(s["ev_ebitda"].excluded)["CCC"] == "left blank"


def test_implied_values_math():
    s = summarize(peers())
    metrics = {"revenue": Value(1000), "ebitda": Value(200), "eps_diluted": Value(2.0)}
    res = {i.multiple.key: i for i in implied_values(s, metrics, cash=100, debt=300, shares=10)}
    # EV/Revenue median 3.0 x 1000 = 3000 EV; +100 -300 = 2800; /10 = 280
    assert res["ev_revenue"].ev["median"] == 3000
    assert res["ev_revenue"].per_share["median"] == pytest.approx(280)
    assert res["ev_revenue"].per_share["low"] == pytest.approx((2000 - 200) / 10)
    # EV/EBITDA median 12 x 200 = 2400 -> 2200 / 10
    assert res["ev_ebitda"].per_share["median"] == pytest.approx(220)
    # P/E median 25 x EPS 2 = 50 per share directly
    assert res["pe"].per_share["median"] == pytest.approx(50)


def test_implied_values_problems_are_reported_not_guessed():
    s = summarize([Peer("AAA", ev_revenue=2.0)])
    metrics = {"revenue": Value(1000), "ebitda": Value.missing("no D&A"), "eps_diluted": Value(-1.0)}
    res = {i.multiple.key: i for i in implied_values(s, metrics, cash=None, debt=0, shares=10)}
    assert "Cash, debt and shares" in res["ev_revenue"].problem
    assert res["ev_ebitda"].problem == "No peer values entered"
    assert res["pe"].problem == "No peer values entered"
    s2 = summarize([Peer("AAA", ev_ebitda=10.0, pe=15.0)])
    res2 = {i.multiple.key: i for i in implied_values(s2, metrics, cash=0, debt=0, shares=10)}
    assert "missing" in res2["ev_ebitda"].problem
    assert "negative" in res2["pe"].problem
    assert not res2["pe"].per_share


def test_ebitda_calculated_with_sources():
    facts = make_facts()
    g = facts["facts"]["us-gaap"]
    g["OperatingIncomeLoss"] = {"units": {"USD": [fact(150, "2025-12-31", "2025-01-01")]}}
    g["DepreciationDepletionAndAmortization"] = {"units": {"USD": [fact(30, "2025-12-31", "2025-01-01")]}}
    co = build_financials("T", "Test", 1, facts)
    e = ebitda(co, "2025-12-31")
    assert e.value == 180 and len(e.sources) == 2 and e.note.startswith("calculated")
    assert ebitda(co, "2024-12-31").is_missing
    assert set(target_metrics(co)) == {"revenue", "ebitda", "eps_diluted"}
