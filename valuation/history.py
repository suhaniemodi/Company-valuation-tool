"""5-year history: revenue, growth, margins and free cash flow.

Each calculated number keeps the sources of the reported numbers it was
built from. If an input is missing, the result is missing too, with a reason
naming the missing input. Nothing is filled in or estimated.
"""

from __future__ import annotations

from dataclasses import dataclass

from .financials import LABELS, CompanyFinancials, Value


@dataclass(frozen=True)
class Row:
    key: str
    label: str
    kind: str          # "usd", "pct" or "per_share"
    explain: str       # plain-English meaning shown in the app


ROWS = [
    Row("revenue", "Revenue", "usd", "Total sales for the year."),
    Row("revenue_growth", "Revenue growth", "pct", "How much revenue grew versus the year before."),
    Row("gross_profit", "Gross profit", "usd", "Revenue minus the direct cost of making what was sold."),
    Row("gross_margin", "Gross margin", "pct", "Gross profit ÷ revenue."),
    Row("operating_income", "Operating income", "usd", "Profit after all running costs (staff, rent, R&D), before interest and tax."),
    Row("operating_margin", "Operating margin", "pct", "Operating income ÷ revenue."),
    Row("net_income", "Net income", "usd", "Profit after everything, including interest and tax."),
    Row("net_margin", "Net margin", "pct", "Net income ÷ revenue."),
    Row("operating_cash_flow", "Cash from operations", "usd", "Cash the business brought in from its day-to-day activity."),
    Row("capex", "Capital expenditures", "usd", "Cash spent on equipment, buildings and other long-lived assets."),
    Row("fcf", "Free cash flow", "usd", "Cash from operations − capital expenditures. The cash left over for owners."),
    Row("fcf_margin", "FCF margin", "pct", "Free cash flow ÷ revenue."),
]
ROW_BY_KEY = {r.key: r for r in ROWS}


def _label(key: str) -> str:
    return ROW_BY_KEY[key].label if key in ROW_BY_KEY else LABELS.get(key, key)


def _missing_inputs(inputs: dict[str, Value]) -> Value | None:
    gone = [_label(k) for k, v in inputs.items() if v.is_missing]
    if gone:
        return Value.missing(f"Can't calculate: {', '.join(gone)} missing")
    return None


def _combine_notes(*vals: Value) -> str:
    notes = [v.note for v in vals if v.note and "WARNING" in v.note]
    return "; ".join(notes)


def ratio(num_key: str, num: Value, den_key: str, den: Value) -> Value:
    if (m := _missing_inputs({num_key: num, den_key: den})) is not None:
        return m
    if den.value == 0:
        return Value.missing(f"Can't calculate: {_label(den_key)} is zero")
    note = f"calculated: {_label(num_key)} ÷ {_label(den_key)}"
    if extra := _combine_notes(num, den):
        note += f"; {extra}"
    return Value(num.value / den.value, num.sources + den.sources, note=note)


def free_cash_flow(cfo: Value, capex: Value) -> Value:
    if (m := _missing_inputs({"operating_cash_flow": cfo, "capex": capex})) is not None:
        return m
    note = "calculated: cash from operations − capital expenditures"
    if extra := _combine_notes(cfo, capex):
        note += f"; {extra}"
    return Value(cfo.value - capex.value, cfo.sources + capex.sources, note=note)


def growth(prev: Value | None, cur: Value) -> Value:
    if prev is None:
        return Value.missing("No 10-K revenue found for the year before this one")
    if (m := _missing_inputs({"revenue": cur})) is not None:
        return m
    if prev.is_missing:
        return Value.missing("Can't calculate: previous year's revenue missing")
    if prev.value <= 0:
        return Value.missing("Can't calculate: previous year's revenue is zero or negative")
    return Value(cur.value / prev.value - 1, prev.sources + cur.sources,
                 note="calculated: this year's revenue ÷ last year's − 1")


def build_history(co: CompanyFinancials) -> dict[str, dict[str, Value]]:
    """Return {row key: {fiscal year end: Value}} for every row in ROWS."""
    out: dict[str, dict[str, Value]] = {r.key: {} for r in ROWS}
    prev_rev: Value | None = co.prior_revenue
    for end in co.fiscal_year_ends:
        g = lambda k: co.get(k, end)  # noqa: E731
        rev = g("revenue")
        fcf = free_cash_flow(g("operating_cash_flow"), g("capex"))
        for k in ("revenue", "gross_profit", "operating_income", "net_income", "operating_cash_flow", "capex"):
            out[k][end] = g(k)
        out["fcf"][end] = fcf
        out["revenue_growth"][end] = growth(prev_rev, rev)
        out["gross_margin"][end] = ratio("gross_profit", g("gross_profit"), "revenue", rev)
        out["operating_margin"][end] = ratio("operating_income", g("operating_income"), "revenue", rev)
        out["net_margin"][end] = ratio("net_income", g("net_income"), "revenue", rev)
        out["fcf_margin"][end] = ratio("fcf", fcf, "revenue", rev)
        prev_rev = rev
    return out


# ------------------------------------------------------------- formatting

def fmt(value: float | None, kind: str) -> str:
    if value is None:
        return "Missing"
    if kind == "pct":
        return f"{value * 100:.1f}%"
    if kind == "per_share":
        return f"${value:,.2f}"
    # Show dollars in millions, the usual way financial tables are written.
    return f"{value / 1e6:,.0f}"


def year_label(fy_end: str) -> str:
    return f"FY ending {fy_end}"


def cagr(by_year: dict[str, Value], fy_ends: list[str]) -> Value:
    """Compound annual growth rate from the first to the last year.

    Only calculated when both ends are reported and positive.
    """
    if len(fy_ends) < 2:
        return Value.missing("Need at least two years")
    first, last = by_year[fy_ends[0]], by_year[fy_ends[-1]]
    if first.is_missing or last.is_missing:
        return Value.missing("First or last year is missing")
    if first.value <= 0 or last.value <= 0:
        return Value.missing("Can't calculate growth when a value is zero or negative")
    n = len(fy_ends) - 1
    return Value((last.value / first.value) ** (1 / n) - 1, first.sources + last.sources,
                 note=f"calculated: ({fy_ends[-1]} ÷ {fy_ends[0]})^(1/{n}) − 1")
