"""The DCF tab of the app."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from valuation.dcf import DCFError, DCFInputs, run_dcf, sensitivity, steps_around
from valuation.financials import CompanyFinancials, Value
from valuation.history import build_history, cagr

# Starting values only: placeholders for you to change, not recommendations.
DEFAULT_GROWTH = 5.0
DEFAULT_DISCOUNT = 9.0
DEFAULT_TERMINAL = 2.5

HOW_IT_WORKS = """
1. **Start** from the company's free cash flow (FCF) for the latest year.
2. **Grow it** for 5 years at your *growth rate*.
3. **Terminal value:** after year 5, assume FCF grows slowly forever at your
   *terminal growth* rate. The formula is FCF in year 6 ÷ (discount rate − terminal growth).
4. **Discount:** money later is worth less than money now. Each future amount
   is divided by (1 + discount rate) once for every year you wait. The result
   is its *present value*.
5. **Enterprise value** = the sum of all those present values. It's what the
   whole business is worth.
6. **Equity value** = enterprise value + cash − debt. That's what the shares are worth.
   Divide by the number of shares to get **value per share**.

*Discount rate:* the yearly return an investor wants for taking the risk.
A riskier company gets a higher rate, which makes its future cash worth less today.
"""


def _m(x: float) -> str:
    return f"${x / 1e6:,.0f}M"


def _source_line(v: Value) -> str:
    if v.is_missing:
        return f"⚠️ Not found in filings: {v.missing_reason}"
    if not v.sources:
        return v.note
    s = v.sources[0]
    more = f" (+{len(v.sources) - 1} more)" if len(v.sources) > 1 else ""
    warn = f" ⚠️ {v.note}" if "WARNING" in v.note else ""
    return f"Source: [{s.taxonomy}:{s.tag}, {s.form} filed {s.filed}]({s.url}){more}{warn}"


def _money_input(label: str, v: Value, key: str, help_: str) -> float | None:
    """Number input in $ millions, prefilled from filings; blank if missing."""
    default = None if v.is_missing else round(v.value / 1e6, 1)
    x = st.number_input(f"{label} ($ millions)", value=default, step=100.0, format="%.1f",
                        key=key, help=help_, placeholder="Not in filings: enter a value")
    st.caption(_source_line(v))
    return None if x is None else x * 1e6


def render_dcf(co: CompanyFinancials) -> None:
    hist = build_history(co)
    latest = co.fiscal_year_ends[-1]
    k = f"dcf_{co.ticker}_"

    st.subheader("Discounted cash flow (DCF)")
    with st.expander("How a DCF works (in plain English)", expanded=False):
        st.markdown(HOW_IT_WORKS)

    left, right = st.columns(2)

    with left:
        st.markdown("#### Your assumptions")
        st.caption("The starting values are **placeholders**, not recommendations. Change them.")
        g = st.number_input("FCF growth rate, years 1–5 (%)", value=DEFAULT_GROWTH, step=0.5,
                            format="%.2f", key=k + "g",
                            help="How fast you expect free cash flow to grow each year for the next 5 years.")
        r = st.number_input("Discount rate (%)", value=DEFAULT_DISCOUNT, step=0.5, format="%.2f",
                            key=k + "r",
                            help="The yearly return an investor demands for the risk. Often 8–10% for large, stable companies.")
        tg = st.number_input("Terminal growth rate (%)", value=DEFAULT_TERMINAL, step=0.25,
                             format="%.2f", key=k + "tg",
                             help="Growth forever after year 5. Usually around long-run inflation/GDP growth (2–3%).")

        rev_cagr = cagr(hist["revenue"], co.fiscal_year_ends)
        fcf_cagr = cagr(hist["fcf"], co.fiscal_year_ends)
        n = len(co.fiscal_year_ends) - 1
        st.markdown("**For reference: past growth** (not used automatically)")
        st.caption(
            f"Revenue grew {rev_cagr.value * 100:.1f}% a year over the last {n} years."
            if not rev_cagr.is_missing else f"Past revenue growth: can't calculate ({rev_cagr.missing_reason}).")
        st.caption(
            f"Free cash flow grew {fcf_cagr.value * 100:.1f}% a year over the last {n} years."
            if not fcf_cagr.is_missing else f"Past FCF growth: can't calculate ({fcf_cagr.missing_reason}).")

    with right:
        st.markdown("#### From the filings (you can edit)")
        base = _money_input(f"Starting free cash flow (FY ending {latest})", hist["fcf"][latest], k + "fcf",
                            "Cash from operations − capital expenditures for the latest year.")
        cash = _money_input("Cash & cash equivalents", co.latest("cash"), k + "cash",
                            "Added to enterprise value. Short-term investments are not included; add them here if you want.")
        debt = _money_input("Total debt", co.latest("total_debt"), k + "debt",
                            "Subtracted from enterprise value. Long-term debt incl. current portion. "
                            "Leases and short-term borrowings are not included; add them here if you want.")
        sh = co.shares_outstanding
        shares_m = st.number_input("Shares outstanding (millions)",
                                   value=None if sh.is_missing else round(sh.value / 1e6, 3),
                                   step=1.0, format="%.3f", key=k + "shares",
                                   placeholder="Not in filings: enter a value")
        st.caption(_source_line(sh) + (f" · {sh.note}" if sh.note and "WARNING" not in sh.note else ""))
        price = st.number_input("Current share price ($), optional", value=None, step=1.0, format="%.2f",
                                key=k + "price", placeholder="Enter today's price to compare",
                                help="SEC filings don't include stock prices, so type it in yourself.")

    missing = [name for name, val in [("starting free cash flow", base), ("cash", cash),
                                      ("total debt", debt), ("shares outstanding", shares_m)] if val is None]
    if missing:
        st.error("Can't value the company yet. Please enter: " + ", ".join(missing) + ".")
        st.session_state["dcf"] = None
        return

    inp = DCFInputs(base_fcf=base, growth_rate=g / 100, discount_rate=r / 100, terminal_growth=tg / 100,
                    cash=cash, debt=debt, shares=shares_m * 1e6)
    try:
        res = run_dcf(inp)
    except DCFError as exc:
        st.error(str(exc))
        st.session_state["dcf"] = None
        return
    st.session_state["dcf"] = {"ticker": co.ticker, "inputs": inp, "price": price}

    if base <= 0:
        st.warning("Starting free cash flow is zero or negative, so the DCF value is not meaningful. "
                   "You can type in a 'normal year' FCF instead.", icon="⚠️")

    st.markdown("#### Result")
    c = st.columns(4)
    c[0].metric("Enterprise value", _m(res.enterprise_value))
    c[1].metric("Equity value", _m(res.equity_value))
    c[2].metric("Value per share", f"${res.value_per_share:,.2f}")
    if price:
        diff = res.value_per_share / price - 1
        c[3].metric("vs. current price", f"${price:,.2f}", f"{diff * 100:+.1f}% {'above' if diff >= 0 else 'below'} price",
                    delta_color="normal")
    else:
        c[3].metric("vs. current price", "—", help="Enter the current share price to compare.")

    share_tv = res.terminal_share_of_ev
    msg = (f"{share_tv * 100:.0f}% of the enterprise value comes from the terminal value "
           f"(the years after year 5).")
    if share_tv > 0.75:
        st.warning(msg + " That's a lot, so the result depends heavily on your discount and terminal "
                   "growth rates. Check the sensitivity table below.", icon="⚠️")
    else:
        st.caption(msg)

    a, b = st.columns([3, 2])
    with a:
        st.markdown("**Forecast**")
        proj = pd.DataFrame({
            "Year": [f"Year {x.year}" for x in res.rows],
            "Free cash flow ($M)": [x.fcf / 1e6 for x in res.rows],
            "Discount factor": [x.discount_factor for x in res.rows],
            "Present value ($M)": [x.present_value / 1e6 for x in res.rows],
        })
        st.dataframe(proj.style.format({"Free cash flow ($M)": "{:,.0f}", "Discount factor": "{:.4f}",
                                        "Present value ($M)": "{:,.0f}"}),
                     hide_index=True, width="stretch")
        st.caption(f"Terminal value at end of year 5: {_m(res.terminal_value)} "
                   f"→ present value {_m(res.pv_terminal_value)}.")
    with b:
        st.markdown("**From enterprise value to value per share**")
        bridge = pd.DataFrame({"": [
            "Present value of 5 years of FCF", "+ Present value of terminal value", "= Enterprise value",
            "+ Cash", "− Debt", "= Equity value", "÷ Shares (millions)", "= Value per share"],
            "Amount": [_m(res.sum_pv_fcf), _m(res.pv_terminal_value), _m(res.enterprise_value),
                       _m(cash), _m(debt), _m(res.equity_value), f"{shares_m:,.1f}",
                       f"${res.value_per_share:,.2f}"]})
        st.dataframe(bridge, hide_index=True, width="stretch")

    render_sensitivity(inp, price)


def render_sensitivity(inp: DCFInputs, price: float | None) -> None:
    st.markdown("#### Sensitivity table: value per share")
    st.caption("Each cell is the value per share if you used that discount rate (rows) and terminal "
               "growth rate (columns), with everything else unchanged. The **bold** cell is your current "
               "choice. Small changes in these two inputs move the answer a lot.")
    rates = steps_around(inp.discount_rate, 0.01)
    tgs = steps_around(inp.terminal_growth, 0.005)
    grid = sensitivity(inp, rates, tgs)
    df = pd.DataFrame(grid, index=[f"{x * 100:.2f}%" for x in rates], columns=[f"{x * 100:.2f}%" for x in tgs])
    df.index.name = "Discount rate ↓ / Terminal growth →"

    def style(_):
        out = pd.DataFrame("", index=df.index, columns=df.columns)
        for i, row in enumerate(grid):
            for j, v in enumerate(row):
                css = []
                if price and v is not None:
                    css.append("background-color: #e3f4e6" if v >= price else "background-color: #fde2e1")
                if i == 2 and j == 2:
                    css.append("font-weight: 700")
                out.iat[i, j] = "; ".join(css)
        return out

    st.dataframe(df.style.apply(style, axis=None).format(lambda v: "n/a" if pd.isna(v) else f"${v:,.2f}"),
                 width="stretch")
    if price:
        st.caption(f"Green = at or above today's price (${price:,.2f}). Red = below it. "
                   "n/a = terminal growth is not below the discount rate, so there's no valid answer.")
    else:
        st.caption("n/a = terminal growth is not below the discount rate, so there's no valid answer. "
                   "Enter a current share price above to color cells above/below it.")
