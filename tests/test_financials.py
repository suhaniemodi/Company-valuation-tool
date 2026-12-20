"""Tests for turning SEC company facts into annual numbers.

These use a tiny made-up company so they run without internet access.
"""

import pytest

from valuation.config import ConfigError, load_user_agent
from valuation.financials import build_financials


def fact(val, end, start=None, form="10-K", filed=None, accn=None):
    f = {"val": val, "end": end, "form": form, "fp": "FY",
         "filed": filed or f"{end[:4]}-11-01", "accn": accn or f"0000000001-{end[2:4]}-000001"}
    if start:
        f["start"] = start
    return f


def year(y):
    return f"{y}-01-01", f"{y}-12-31"


def make_facts():
    rev_new = []  # newer revenue tag for 2021-2025
    for y in range(2021, 2026):
        s, e = year(y)
        rev_new.append(fact(1000 + y - 2021, e, s))
    # A quarterly 10-Q value that must be ignored
    rev_new.append(fact(999999, "2025-03-31", "2025-01-01", form="10-Q"))
    # A restatement: 2023 repeated in a later 10-K with a different value
    rev_new.append(fact(2002, "2023-12-31", "2023-01-01", filed="2025-11-01", accn="0000000001-25-000009"))

    # Old tag used only for 2020 (outside the 5-year window) and 2021 (newer tag wins)
    rev_old = [fact(900, "2020-12-31", "2020-01-01"), fact(5, "2021-12-31", "2021-01-01")]

    cost = [fact(600, year(y)[1], year(y)[0]) for y in range(2021, 2026)]
    cfo = [fact(300, year(y)[1], year(y)[0]) for y in range(2021, 2026)]
    capex = [fact(50, year(y)[1], year(y)[0]) for y in range(2022, 2026)]  # 2021 missing
    debt_nc = [fact(400, year(y)[1]) for y in range(2021, 2026)]
    debt_cur = [fact(20, "2025-12-31")]

    return {
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": rev_new}},
                "SalesRevenueNet": {"units": {"USD": rev_old}},
                "CostOfRevenue": {"units": {"USD": cost}},
                "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": cfo}},
                "PaymentsToAcquirePropertyPlantAndEquipment": {"units": {"USD": capex}},
                "LongTermDebtNoncurrent": {"units": {"USD": debt_nc}},
                "LongTermDebtCurrent": {"units": {"USD": debt_cur}},
            },
            "dei": {
                "EntityCommonStockSharesOutstanding": {"units": {"shares": [
                    {"val": 70, "end": "2026-01-15", "accn": "A2", "form": "10-K", "filed": "2026-02-01"},
                    {"val": 30, "end": "2026-01-15", "accn": "A2", "form": "10-K", "filed": "2026-02-01"},
                    {"val": 95, "end": "2025-01-15", "accn": "A1", "form": "10-K", "filed": "2025-02-01"},
                ]}},
            },
        }
    }


@pytest.fixture
def co():
    return build_financials("test", "Test Co", 1, make_facts())


def test_five_fiscal_years_oldest_first(co):
    assert co.fiscal_year_ends == [f"{y}-12-31" for y in range(2021, 2026)]
    assert co.ticker == "TEST"


def test_quarterly_values_ignored(co):
    assert co.get("revenue", "2025-12-31").value == 1004


def test_restated_value_wins_and_source_points_to_later_filing(co):
    v = co.get("revenue", "2023-12-31")
    assert v.value == 2002
    assert v.sources[0].accession == "0000000001-25-000009"
    assert "000000000125000009" in v.sources[0].url


def test_primary_tag_preferred_over_alternative(co):
    v = co.get("revenue", "2021-12-31")
    assert v.value == 1000 and v.note == ""


def test_missing_is_flagged_not_guessed(co):
    v = co.get("capex", "2021-12-31")
    assert v.is_missing and "No 10-K value" in v.missing_reason
    assert any("Capital expenditures: missing for 1 of 5" in w for w in co.warnings)
    assert co.get("operating_income", "2025-12-31").is_missing


def test_gross_profit_calculated_and_labelled(co):
    v = co.get("gross_profit", "2025-12-31")
    assert v.value == 1004 - 600
    assert v.note.startswith("calculated")
    assert len(v.sources) == 2


def test_total_debt_combinations(co):
    both = co.get("total_debt", "2025-12-31")
    assert both.value == 420 and "calculated" in both.note
    only_nc = co.get("total_debt", "2024-12-31")
    assert only_nc.value == 400 and "WARNING" in only_nc.note


def test_shares_sum_classes_from_latest_filing(co):
    s = co.shares_outstanding
    assert s.value == 100
    assert "2 share classes" in s.note


def test_no_data_company():
    c = build_financials("X", "Empty", 2, {"facts": {}})
    assert c.fiscal_year_ends == []
    assert c.shares_outstanding.is_missing
    assert c.warnings


def test_config_rejects_placeholders(tmp_path, monkeypatch):
    monkeypatch.delenv("SEC_NAME", raising=False)
    monkeypatch.delenv("SEC_EMAIL", raising=False)
    p = tmp_path / "config.toml"
    p.write_text('[sec]\nname = "Your Name"\nemail = "you@example.com"\n')
    with pytest.raises(ConfigError):
        load_user_agent(p)
    p.write_text('[sec]\nname = "Jane Doe"\nemail = "jane@test.org"\n')
    assert load_user_agent(p) == "Jane Doe jane@test.org"


def test_config_missing_file(tmp_path, monkeypatch):
    monkeypatch.delenv("SEC_NAME", raising=False)
    monkeypatch.delenv("SEC_EMAIL", raising=False)
    with pytest.raises(ConfigError):
        load_user_agent(tmp_path / "nope.toml")


def test_config_override_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("SEC_NAME", "Env Name")
    monkeypatch.setenv("SEC_EMAIL", "env@test.org")
    assert load_user_agent(tmp_path / "none.toml") == "Env Name env@test.org"
    assert load_user_agent(tmp_path / "none.toml", override=("Hosted", "h@test.org")) == "Hosted h@test.org"
    with pytest.raises(ConfigError):
        load_user_agent(tmp_path / "none.toml", override=("Your Name", "you@example.com"))
