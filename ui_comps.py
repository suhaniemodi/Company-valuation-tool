"""The Comparables tab of the app."""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from valuation.comps import MULTIPLES, Peer, implied_values, summarize, target_metrics
from valuation.dcf import run_dcf
from valuation.financials import CompanyFinancials, Value

BAR = "#257de0"
INK = "#191919"

HOW_IT_WORKS = """
**The idea:** similar companies should sell for similar prices *relative to their size and profits*.
If similar companies sell for about 20 times their earnings, this company may be worth about 20 times its earnings too.

**Multiples** compare a company's value to one of its numbers:
""" + "\n".join(f"- **{m.label}**: {m.explain}" for m in MULTIPLES) + """

**EV (enterprise value)** is the value of the whole business: share value + debt − cash.

**Steps:**
1. Pick 3–8 companies in the same industry with a similar size and business model.
2. Look up their multiples on a finance website or in a broker report, and type them in below.
   Note where and when you got them in the Source column.
3. The app takes the **median** (the middle value, so one odd peer doesn't skew it) and applies it
   to this company's latest numbers.
"""

COLUMNS = ["Ticker", "Company", "EV / Revenue", "EV / EBITDA", "P / E", "Source of multiples"]
KEYS = {"EV / Revenue": "ev_revenue", "EV / EBITDA": "ev_ebitda", "P / E": "pe"}


BLANK_ROWS = 5


def _empty_peers() -> pd.DataFrame:
    """A table with a few blank rows ready to type into (more can be added)."""
    df = pd.DataFrame({c: pd.Series(dtype="float" if c in KEYS else "str") for c in COLUMNS})
    return df.reindex(range(BLANK_ROWS))


def _text(v) -> str:
    """Cell text, treating empty cells (None/NaN) as blank."""
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()


def _peers_from_df(df: pd.DataFrame) -> list[Peer]:
    peers = []
    for _, row in df.iterrows():
        ticker = _text(row.get("Ticker")).upper()
        name = _text(row.get("Company"))
        vals = {KEYS[c]: row.get(c) for c in KEYS}
        if not ticker and not name and all(pd.isna(v) for v in vals.values()):
            continue  # skip completely empty rows
        peers.append(Peer(ticker, name, **{k: (None if pd.isna(v) else float(v)) for k, v in vals.items()},
                          source=_text(row.get("Source of multiples"))))
    return peers


def _source_text(v: Value) -> str:
    if v.is_missing:
        return f"Missing: {v.missing_reason}"
    tags = ", ".join(f"{s.tag} ({s.form} filed {s.filed})" for s in v.sources)
    return f"{v.note + ': ' if v.note else ''}{tags}"


def _fmt_metric(key: str, v: Value) -> str:
    if v.is_missing:
        return "Missing"
    return f"${v.value:,.2f}" if key == "eps_diluted" else f"${v.value / 1e6:,.0f}M"


def balance_inputs(co: CompanyFinancials) -> tuple[float | None, float | None, float | None]:
    """Cash, debt and shares as entered on the DCF tab (so both tabs agree)."""
    k = f"dcf_{co.ticker}_"
    cash, debt, shares = (st.session_state.get(k + x) for x in ("cash", "debt", "shares"))
    return (None if cash is None else cash * 1e6, None if debt is None else debt * 1e6,
            None if shares is None else shares * 1e6)


def render_comps(co: CompanyFinancials) -> None:
    st.subheader("Comparable company analysis")
    with st.expander("How comparable company analysis works (in plain English)"):
        st.markdown(HOW_IT_WORKS)

    st.markdown("#### 1. Enter peer companies")
    st.caption("Click a cell and type. Use the **+** below the table if you need more rows. You can also paste "
               "rows copied from Excel (same column order). Leave a multiple blank if "
               "you don't have it; blanks and negative values are left out of the median. "
               "Multiples aren't in SEC filings, so they come from you. Please note your source.")
    key = f"comps_{co.ticker}_peers"
    if key + "_init" not in st.session_state:
        st.session_state[key + "_init"] = _empty_peers()
    edited = st.data_editor(
        st.session_state[key + "_init"], key=key, num_rows="dynamic", width="stretch", hide_index=True,
        column_config={
            "Ticker": st.column_config.TextColumn(max_chars=10),
            "Company": st.column_config.TextColumn(),
            **{c: st.column_config.NumberColumn(c, format="%.2fx", step=0.1) for c in KEYS},
            "Source of multiples": st.column_config.TextColumn(help="e.g. 'Yahoo Finance, 2026-12-20'"),
        })
    peers = _peers_from_df(edited)
    stats = summarize(peers)
    metrics = target_metrics(co)
    cash, debt, shares = balance_inputs(co)
    implied = implied_values(stats, metrics, cash, debt, shares)
    st.session_state["comps"] = {"ticker": co.ticker, "peers": peers}

    st.markdown("#### 2. Peer multiples")
    rows = []
    for i in implied:
        s = i.stats
        rows.append({
            "Multiple": i.multiple.label,
            "Peers used": s.n,
            **{k: "—" if v is None else f"{v:.2f}x" for k, v in
               (("Low", s.low), ("Median", s.median), ("Mean", s.mean), ("High", s.high))},
            "Left out": "; ".join(f"{t}: {why}" for t, why in s.excluded if why != "left blank") or "",
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    st.markdown(f"#### 3. Applied to {co.name}")
    st.caption(f"Uses the latest fiscal year (ending {co.fiscal_year_ends[-1]}). Cash, debt and shares come "
               "from the DCF tab, so if you edit them there, they change here too.")
    out = []
    for i in implied:
        m = i.multiple
        out.append({
            "Method": m.label,
            "Company figure": f"{m.metric_label}: {_fmt_metric(m.metric, i.metric)}",
            **{col: (f"${i.per_share[pt]:,.2f}" if i.per_share else "—") for col, pt in
               (("Implied value / share (low)", "low"), ("(median)", "median"), ("(high)", "high"))},
            "Notes": i.problem,
            "Source of company figure": _source_text(i.metric),
        })
    df = pd.DataFrame(out)
    st.dataframe(df, hide_index=True, width="stretch")

    if any("WARNING" in i.metric.note for i in implied if not i.metric.is_missing):
        st.warning("One of this company's figures uses a substitute SEC tag that may be understated. "
                   "See the Source column.", icon="⚠️")

    render_football_field(co, implied)


def render_football_field(co: CompanyFinancials, implied) -> None:
    rows = [{"Method": i.multiple.label, "Low": i.per_share["low"], "Median": i.per_share["median"],
             "High": i.per_share["high"]} for i in implied if i.per_share]
    dcf = st.session_state.get("dcf")
    price = None
    if dcf and dcf["ticker"] == co.ticker:
        v = run_dcf(dcf["inputs"]).value_per_share
        rows.append({"Method": "DCF (your inputs)", "Low": v, "Median": v, "High": v})
        price = dcf.get("price")
    if not rows:
        st.info("Enter at least one peer multiple to see the valuation summary chart.")
        return

    st.markdown("#### Valuation summary: value per share by method")
    st.caption("Bars run from the lowest to the highest peer multiple. The dark tick is the median. "
               "For the DCF, it's the single value from the DCF tab."
               + (f" The dashed line is the share price you entered (${price:,.2f})." if price else ""))
    df = pd.DataFrame(rows)
    order = df["Method"].tolist()
    y = alt.Y("Method:N", sort=order, title=None)
    bars = alt.Chart(df).mark_bar(height=22, cornerRadius=4, color=BAR, opacity=0.85).encode(
        x=alt.X("Low:Q", title="$ per share"), x2="High:Q", y=y,
        tooltip=["Method", alt.Tooltip("Low:Q", format="$,.2f"), alt.Tooltip("Median:Q", format="$,.2f"),
                 alt.Tooltip("High:Q", format="$,.2f")])
    ticks = alt.Chart(df).mark_tick(color=INK, thickness=3, size=30).encode(
        x="Median:Q", y=y, tooltip=["Method", alt.Tooltip("Median:Q", format="$,.2f")])
    labels = alt.Chart(df).mark_text(align="left", dx=8, color=INK).encode(
        x="High:Q", y=y, text=alt.Text("Median:Q", format="$,.2f"))
    layers = [bars, ticks, labels]
    if price:
        layers.append(alt.Chart(pd.DataFrame({"p": [price]})).mark_rule(color=INK, strokeDash=[6, 4], strokeWidth=2)
                      .encode(x="p:Q", tooltip=[alt.Tooltip("p:Q", format="$,.2f", title="Share price")]))
    st.altair_chart(alt.layer(*layers).properties(height=60 * len(rows) + 40), width="stretch")
