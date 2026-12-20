"""Runs the real Streamlit app end to end, with made-up company data (no internet)."""

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import valuation.financials as fin
from tests.test_financials import fact, make_facts
from ui_comps import _empty_peers, _peers_from_df


def fake_company(ticker, user_agent=None):
    facts = make_facts()
    g = facts["facts"]["us-gaap"]
    g["OperatingIncomeLoss"] = {"units": {"USD": [fact(150, "2025-12-31", "2025-01-01")]}}
    g["DepreciationDepletionAndAmortization"] = {"units": {"USD": [fact(50, "2025-12-31", "2025-01-01")]}}
    g["EarningsPerShareDiluted"] = {"units": {"USD/shares": [fact(2.0, "2025-12-31", "2025-01-01")]}}
    g["CashAndCashEquivalentsAtCarryingValue"] = {"units": {"USD": [fact(100, "2025-12-31")]}}
    return fin.build_financials(ticker, "Test Co", 1, facts)


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("SEC_NAME", "Test")
    monkeypatch.setenv("SEC_EMAIL", "test@example.org")
    monkeypatch.setattr(fin, "load_company", fake_company)
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.run()
    at.text_input[0].input("test")
    at.button[0].click()
    at.run()
    return at


def test_blank_rows_are_not_peers():
    assert _peers_from_df(_empty_peers()) == []


def test_app_end_to_end_with_peers(app):
    assert not app.exception
    # Seed the peer table as if typed in, then rerun.
    peers = pd.DataFrame({"Ticker": ["AAA", "BBB", None], "Company": ["A", "B", None],
                          "EV / Revenue": [2.0, 4.0, None], "EV / EBITDA": [10.0, 12.0, None],
                          "P / E": [20.0, -5.0, None], "Source of multiples": ["test", "test", None]})
    app.session_state["comps_TEST_peers_init"] = peers
    app.run()
    assert not app.exception

    tables = [t.value for t in app.dataframe]
    stats = next(t for t in tables if "Peers used" in t.columns)
    assert stats.set_index("Multiple").loc["EV / Revenue", "Median"] == "3.00x"
    assert "BBB" in stats.set_index("Multiple").loc["P / E", "Left out"]

    applied = next(t for t in tables if "Company figure" in t.columns).set_index("Method")
    # Revenue 1004 x 3.0 = 3012 EV; + cash 100 - debt 420 = 2692; / 100 shares = 26.92
    assert applied.loc["EV / Revenue", "(median)"] == "$26.92"
    # EBITDA 200 x 11 = 2200; + 100 - 420 = 1880; / 100 = 18.80
    assert applied.loc["EV / EBITDA", "(median)"] == "$18.80"
    # P/E: only AAA (20x) counts; 20 x EPS 2.00 = 40.00
    assert applied.loc["P / E", "(median)"] == "$40.00"


def test_dcf_tab_runs(app):
    assert not app.exception
    assert any(m.label == "Value per share" for m in app.metric)


def test_export_tab_offers_download(app):
    assert not app.exception
    # Streamlit's test harness has no download_button accessor; check it rendered without errors
    # and the tab text is present.
    assert any("Export to Excel" in s.value for s in app.subheader)
