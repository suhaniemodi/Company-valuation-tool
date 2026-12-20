"""The Export tab of the app."""

from __future__ import annotations

from datetime import date

import streamlit as st

from valuation.export import build_workbook
from valuation.financials import CompanyFinancials
from valuation.history import build_history


def render_export(co: CompanyFinancials) -> None:
    st.subheader("Export to Excel")
    st.markdown(
        "Downloads one workbook with five sheets: **Summary**, **Historical**, **DCF**, **Comps** and "
        "**Sources**. Every calculated number is a live Excel formula, so if you change an input in Excel "
        "(the yellow cells), everything updates.\n\n"
        "- **Blue** = a typed value: from SEC filings (hover over the cell to see its source) or entered by you\n"
        "- **Black** = a formula · **Green** = a link to another sheet · **Yellow fill** = an input you can change\n"
        "- **Missing** (red) = not in the filings. Nothing is estimated; cells that depend on it show *n/a*"
    )

    dcf = st.session_state.get("dcf")
    dcf = dcf if dcf and dcf.get("ticker") == co.ticker else None
    comps = st.session_state.get("comps")
    peers = comps["peers"] if comps and comps.get("ticker") == co.ticker else []

    if dcf is None:
        st.info("The DCF tab doesn't have a complete set of inputs yet, so the DCF sheet will use the filing "
                "values where they exist and the placeholder assumptions. You can fill in the rest in Excel.")
    st.caption(f"Includes: DCF inputs {'from the DCF tab' if dcf else '(defaults)'} · "
               f"{len(peers)} peer compan{'y' if len(peers) == 1 else 'ies'} from the Comparables tab.")

    hist = build_history(co)
    data = build_workbook(co, hist["fcf"][co.fiscal_year_ends[-1]],
                          dcf["inputs"] if dcf else None, dcf.get("price") if dcf else None, peers)
    st.download_button("Download Excel workbook", data=data,
                       file_name=f"{co.ticker}_valuation_{date.today().isoformat()}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       type="primary")
    st.caption("Tip: Excel recalculates when the file opens. In some viewers (e.g. a phone preview) "
               "formulas may show blank until opened in Excel, Google Sheets or LibreOffice.")
