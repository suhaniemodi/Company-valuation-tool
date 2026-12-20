"""Company valuation web app. Run with:  streamlit run app.py"""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from valuation.config import ConfigError, load_user_agent
from valuation.financials import CompanyFinancials, Value, load_company
from valuation.history import ROWS, build_history, fmt, year_label
from valuation.sec_client import SecDownloadError, TickerNotFound
from ui_dcf import render_dcf
from ui_comps import render_comps
from ui_export import render_export

st.set_page_config(page_title="Company Valuation", layout="wide")

# Chart colors: the first three slots of a colorblind-checked palette.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]


@st.cache_data(ttl=24 * 60 * 60, show_spinner=False)
def fetch(ticker: str, user_agent: str) -> CompanyFinancials:
    return load_company(ticker, user_agent)


def status_of(v: Value) -> str:
    if v.is_missing:
        return "Missing"
    if "WARNING" in v.note:
        return "Check"
    if v.note.startswith("calculated"):
        return "Calculated"
    if v.note.startswith("alternative tag"):
        return "Alternative tag"
    if v.note:
        return "Note"
    return "Reported"


def history_table(co: CompanyFinancials, hist: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (display strings, status per cell) with rows = metrics, columns = years."""
    cols = [year_label(e) for e in co.fiscal_year_ends]
    shown, status = {}, {}
    for r in ROWS:
        vals = [hist[r.key][e] for e in co.fiscal_year_ends]
        marks = []
        for v in vals:
            s = fmt(v.value, r.kind)
            st_ = status_of(v)
            if st_ == "Check":
                s += " †"
            marks.append(st_)
            shown.setdefault(r.label, []).append(s)
        status[r.label] = marks
    return (pd.DataFrame(shown, index=cols).T, pd.DataFrame(status, index=cols).T)


def style_cells(shown: pd.DataFrame, status: pd.DataFrame):
    colors = {"Missing": "background-color: #fde2e1; color: #8a1c1c; font-weight: 600",
              "Check": "background-color: #fff3cd"}
    return shown.style.apply(lambda _: status.map(lambda s: colors.get(s, "")), axis=None)


def sources_table(co: CompanyFinancials, hist: dict) -> pd.DataFrame:
    rows = []
    for r in ROWS:
        for e in co.fiscal_year_ends:
            v = hist[r.key][e]
            base = {"Metric": r.label, "Fiscal year": year_label(e),
                    "Value": fmt(v.value, r.kind), "Status": status_of(v),
                    "Note / reason": v.missing_reason or v.note}
            if not v.sources:
                rows.append(base | {"SEC tag": "", "Filing": "", "Period": "", "Link": None})
            for s in v.sources:
                period = f"{s.period_start} → {s.period_end}" if s.period_start else f"at {s.period_end}"
                rows.append(base | {"SEC tag": f"{s.taxonomy}:{s.tag}",
                                    "Filing": f"{s.form} filed {s.filed} ({s.accession})",
                                    "Period": period, "Link": s.url})
    return pd.DataFrame(rows)


def chart_frame(co: CompanyFinancials, hist: dict, keys: list[str], scale: float) -> pd.DataFrame:
    rows = []
    for k in keys:
        label = next(r.label for r in ROWS if r.key == k)
        for e in co.fiscal_year_ends:
            v = hist[k][e]
            if not v.is_missing:  # missing years are simply not drawn (and flagged in the table)
                rows.append({"Fiscal year end": e, "Series": label, "Value": v.value * scale})
    return pd.DataFrame(rows)


def render_history(co: CompanyFinancials) -> None:
    hist = build_history(co)
    shown, status = history_table(co, hist)

    st.subheader("5-year history")
    st.caption("Dollar amounts in **$ millions**. Red cells are missing from the filings. "
               "Yellow cells marked † need a second look (the reason is in the Sources table).")
    st.dataframe(style_cells(shown, status), width="stretch", height=36 * (len(shown) + 1) + 3)

    c1, c2 = st.columns(2)
    with c1:
        df = chart_frame(co, hist, ["revenue", "fcf"], 1e-6)
        if not df.empty:
            labels = df["Series"].unique().tolist()
            chart = alt.Chart(df).mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
                x=alt.X("Fiscal year end:N", title=None, axis=alt.Axis(labelAngle=0)),
                xOffset=alt.XOffset("Series:N", sort=labels),
                y=alt.Y("Value:Q", title="$ millions"),
                color=alt.Color("Series:N", sort=labels,
                                scale=alt.Scale(domain=labels, range=SERIES[:len(labels)]),
                                legend=alt.Legend(orient="top", title=None)),
                tooltip=["Series", "Fiscal year end", alt.Tooltip("Value:Q", format=",.0f", title="$ millions")],
            ).properties(title="Revenue and free cash flow", height=300)
            st.altair_chart(chart, width="stretch")
        else:
            st.caption("No revenue or free cash flow to chart.")
    with c2:
        df = chart_frame(co, hist, ["gross_margin", "operating_margin", "net_margin", "fcf_margin"], 100)
        if not df.empty:
            labels = df["Series"].unique().tolist()
            base = alt.Chart(df).encode(
                x=alt.X("Fiscal year end:N", title=None, axis=alt.Axis(labelAngle=0)),
                y=alt.Y("Value:Q", title="% of revenue"),
                color=alt.Color("Series:N", sort=labels,
                                scale=alt.Scale(domain=labels, range=SERIES[:len(labels)]),
                                legend=alt.Legend(orient="top", title=None)),
                tooltip=["Series", "Fiscal year end", alt.Tooltip("Value:Q", format=".1f", title="%")],
            )
            chart = (base.mark_line(strokeWidth=2) + base.mark_point(size=80, filled=True)) \
                .properties(title="Margins", height=300)
            st.altair_chart(chart, width="stretch")
        else:
            st.caption("No margins to chart.")

    with st.expander("What do these numbers mean?"):
        for r in ROWS:
            st.markdown(f"**{r.label}** — {r.explain}")

    st.subheader("Sources")
    st.caption("Every number above, where it came from in SEC EDGAR, and a link to the filing.")
    src = sources_table(co, hist)
    pick = st.multiselect("Show metrics", [r.label for r in ROWS], placeholder="All metrics")
    if pick:
        src = src[src["Metric"].isin(pick)]
    st.dataframe(src, width="stretch", hide_index=True,
                 column_config={"Link": st.column_config.LinkColumn("Link", display_text="Open filing")})


# ------------------------------------------------------------------ page

st.title("Company Valuation")
st.write("Enter a US stock ticker to pull its financials from SEC EDGAR.")

def _secrets_contact() -> tuple[str, str] | None:
    """Name and email from Streamlit's private secrets (used when the app is hosted online)."""
    try:
        sec = st.secrets.get("sec")
    except Exception:  # no secrets file: normal when running on your own computer
        return None
    if not sec:
        return None
    return str(sec.get("name", "")), str(sec.get("email", ""))


try:
    user_agent = load_user_agent(override=_secrets_contact())
except ConfigError as exc:
    st.error(str(exc))
    st.stop()

with st.form("ticker_form"):
    c1, c2 = st.columns([3, 1])
    ticker = c1.text_input("Ticker", value=st.session_state.get("ticker", ""), placeholder="e.g. AAPL",
                           label_visibility="collapsed")
    go = c2.form_submit_button("Load company", width="stretch")
if go and ticker.strip():
    st.session_state["ticker"] = ticker.strip().upper()

if "ticker" not in st.session_state:
    st.stop()

try:
    with st.spinner(f"Downloading {st.session_state['ticker']} from SEC EDGAR…"):
        co = fetch(st.session_state["ticker"], user_agent)
except (TickerNotFound, SecDownloadError) as exc:
    st.error(str(exc))
    st.stop()

edgar = f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={co.cik}&type=10-K"
st.header(f"{co.name} ({co.ticker})")
st.caption(f"SEC CIK {co.cik} · [All 10-K filings on EDGAR]({edgar})")

if not co.fiscal_year_ends:
    st.error("No annual 10-K figures were found for this company.")
    st.stop()
missing = [w for w in co.warnings if ": missing for" in w]
for w in co.warnings:
    if w not in missing:
        st.warning(w, icon="⚠️")
if missing:
    st.warning("**Not found in the SEC filings** (shown as Missing, never estimated):\n\n"
               + "\n".join(f"- {w}" for w in missing), icon="⚠️")

tab_hist, tab_dcf, tab_comps, tab_export = st.tabs(["History", "DCF", "Comparables", "Export"])
with tab_hist:
    render_history(co)
with tab_dcf:
    render_dcf(co)
with tab_comps:
    render_comps(co)
with tab_export:
    render_export(co)
