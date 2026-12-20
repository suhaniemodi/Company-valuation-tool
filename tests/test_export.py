"""Checks the Excel export: formulas (not pasted values), sources, and missing data."""

import io

import pytest
from openpyxl import load_workbook

from tests.test_app import fake_company
from valuation.comps import Peer
from valuation.dcf import DCFInputs
from valuation.export import HIST_ROW, build_workbook
from valuation.history import build_history


def make(inp=True, peers=True, price=250.0):
    co = fake_company("TEST")
    h = build_history(co)
    fcf = h["fcf"][co.fiscal_year_ends[-1]]
    dcf = DCFInputs(fcf.value, 0.05, 0.09, 0.025, co.latest("cash").value, co.latest("total_debt").value,
                    co.shares_outstanding.value) if inp else None
    pl = [Peer("AAA", "A", 2.0, 10.0, 20.0, "test"), Peer("BBB", "B", 4.0, 12.0, -5.0, "test")] if peers else []
    data = build_workbook(co, fcf, dcf, price if inp else None, pl)
    return co, load_workbook(io.BytesIO(data))


def test_sheets_present():
    _, wb = make()
    assert wb.sheetnames == ["Summary", "Historical", "DCF", "Comps", "Sources"]


def test_calculations_are_formulas_not_values():
    co, wb = make()
    h, d = wb["Historical"], wb["DCF"]
    last = "F"
    for key in ("revenue_growth", "gross_margin", "fcf", "fcf_margin", "ebitda", "total_debt"):
        assert str(h[f"{last}{HIST_ROW[key]}"].value).startswith("="), key
    for ref in ("B15", "F15", "B16", "B19", "B20", "B22", "B25", "B26", "B33", "F37", "A33", "B32"):
        assert str(d[ref].value).startswith("="), ref
    assert d["C15"].value == "=B15*(1+$B$4)"
    assert d["B4"].value == 0.05 and d["B5"].value == 0.09  # inputs are values


def test_filing_inputs_link_to_historical_sheet():
    _, wb = make()
    d = wb["DCF"]
    assert d["B7"].value == f"=Historical!F{HIST_ROW['fcf']}"
    assert d["B8"].value == f"=Historical!F{HIST_ROW['cash']}"
    assert d["B9"].value == f"=Historical!F{HIST_ROW['total_debt']}"


def test_user_override_is_written_and_explained():
    co = fake_company("TEST")
    h = build_history(co)
    fcf = h["fcf"][co.fiscal_year_ends[-1]]
    inp = DCFInputs(999e6, 0.05, 0.09, 0.025, 0, 0, 100)
    wb = load_workbook(io.BytesIO(build_workbook(co, fcf, inp)))
    assert wb["DCF"]["B7"].value == pytest.approx(999)
    assert "entered by you" in wb["DCF"]["B7"].comment.text


def test_sec_values_have_source_comments_and_rows():
    _, wb = make()
    cell = wb["Historical"][f"F{HIST_ROW['revenue']}"]
    assert "RevenueFromContractWithCustomerExcludingAssessedTax" in cell.comment.text
    assert "sec.gov/Archives" in cell.comment.text
    src = wb["Sources"]
    refs = [src.cell(r, 1).value for r in range(5, src.max_row + 1)]
    assert f"Historical!F{HIST_ROW['revenue']}" in refs


def test_missing_data_is_flagged_not_guessed():
    _, wb = make()
    h = wb["Historical"]
    cell = h[f"B{HIST_ROW['capex']}"]  # capex missing for the first year in the test company
    assert cell.value == "Missing"
    assert "Not found" in cell.comment.text
    assert "n/a" in h[f"B{HIST_ROW['fcf']}"].value  # dependent formula guards against it


def test_comps_sheet_uses_formulas_and_peer_inputs():
    _, wb = make()
    c = wb["Comps"]
    assert c["A5"].value == "AAA" and c["C5"].value == 2.0
    formulas = [str(c.cell(r, col).value) for r in range(1, c.max_row + 1) for col in range(1, 8)]
    assert any(f.startswith("=IF(C") and "MEDIAN(" in f for f in formulas)
    assert any("DCF!$B$8" in f for f in formulas)


def test_export_without_dcf_inputs_or_peers():
    _, wb = make(inp=False, peers=False)
    d = wb["DCF"]
    assert d["B4"].value == 0.05
    assert "placeholder" in d["B4"].comment.text
