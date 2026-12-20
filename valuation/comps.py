"""Comparable company analysis ("comps").

The idea in plain English: if similar companies sell for about 20 times
their earnings, this company might be worth about 20 times its earnings too.

You type in peer companies and their multiples (SEC filings have no stock
prices, so multiples can't come from EDGAR). The app takes the median
(middle value) of each multiple and applies it to this company's numbers:

  * EV / Revenue  × this company's revenue -> enterprise value
  * EV / EBITDA   × this company's EBITDA  -> enterprise value
  * P / E         × this company's diluted EPS -> price per share directly

Enterprise value (EV) is then turned into value per share the same way as in
the DCF: + cash − debt, ÷ shares.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from statistics import mean, median

from .financials import CompanyFinancials, Value


@dataclass(frozen=True)
class Multiple:
    key: str           # column name in the peer table
    label: str
    metric: str        # which of this company's numbers it multiplies
    metric_label: str
    gives: str         # "ev" (enterprise value) or "price" (per share)
    explain: str


MULTIPLES = [
    Multiple("ev_revenue", "EV / Revenue", "revenue", "Revenue", "ev",
             "Company value ÷ yearly sales. Useful when profits are small or negative."),
    Multiple("ev_ebitda", "EV / EBITDA", "ebitda", "EBITDA", "ev",
             "Company value ÷ EBITDA (operating profit before depreciation and amortization). "
             "The most common multiple for comparing businesses."),
    Multiple("pe", "P / E", "eps_diluted", "Diluted EPS", "price",
             "Share price ÷ earnings per share. Tells you how many years of current profit the share price represents."),
]


@dataclass
class Peer:
    ticker: str
    name: str = ""
    ev_revenue: float | None = None
    ev_ebitda: float | None = None
    pe: float | None = None
    source: str = ""        # where you got the multiples, e.g. "Yahoo Finance, 2026-12-20"


@dataclass
class MultipleStats:
    multiple: Multiple
    used: list[tuple[str, float]] = field(default_factory=list)       # (ticker, value)
    excluded: list[tuple[str, str]] = field(default_factory=list)     # (ticker, reason)

    @property
    def n(self) -> int:
        return len(self.used)

    def _vals(self) -> list[float]:
        return [v for _, v in self.used]

    @property
    def low(self) -> float | None:
        return min(self._vals()) if self.used else None

    @property
    def high(self) -> float | None:
        return max(self._vals()) if self.used else None

    @property
    def median(self) -> float | None:
        return median(self._vals()) if self.used else None

    @property
    def mean(self) -> float | None:
        return mean(self._vals()) if self.used else None


def _clean(x) -> float | None:
    if x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def summarize(peers: list[Peer]) -> dict[str, MultipleStats]:
    """Collect each multiple across peers. Blank, zero or negative values are left out."""
    out = {m.key: MultipleStats(m) for m in MULTIPLES}
    for p in peers:
        label = p.ticker or p.name or "(unnamed peer)"
        for m in MULTIPLES:
            v = _clean(getattr(p, m.key))
            if v is None:
                out[m.key].excluded.append((label, "left blank"))
            elif v <= 0:
                out[m.key].excluded.append((label, f"{v:g} is zero or negative, so it isn't meaningful"))
            else:
                out[m.key].used.append((label, v))
    return out


def ebitda(co: CompanyFinancials, fy_end: str) -> Value:
    """EBITDA = operating income + depreciation & amortization (calculated, labelled)."""
    oi, da = co.get("operating_income", fy_end), co.get("depreciation_amortization", fy_end)
    gone = [n for n, v in (("Operating income", oi), ("Depreciation & amortization", da)) if v.is_missing]
    if gone:
        return Value.missing(f"Can't calculate EBITDA: {', '.join(gone)} missing")
    note = "calculated: operating income + depreciation & amortization"
    warn = [v.note for v in (oi, da) if "WARNING" in v.note]
    if warn:
        note += "; " + "; ".join(warn)
    return Value(oi.value + da.value, oi.sources + da.sources, note=note)


def target_metrics(co: CompanyFinancials) -> dict[str, Value]:
    """This company's latest-year numbers that the multiples are applied to."""
    end = co.fiscal_year_ends[-1]
    return {
        "revenue": co.get("revenue", end),
        "ebitda": ebitda(co, end),
        "eps_diluted": co.get("eps_diluted", end),
    }


@dataclass
class Implied:
    multiple: Multiple
    stats: MultipleStats
    metric: Value
    per_share: dict[str, float] = field(default_factory=dict)   # "low"/"median"/"high" -> $ per share
    ev: dict[str, float] = field(default_factory=dict)          # same keys, only for EV multiples
    problem: str = ""


def implied_values(stats: dict[str, MultipleStats], metrics: dict[str, Value],
                   cash: float | None, debt: float | None, shares: float | None) -> list[Implied]:
    out = []
    for m in MULTIPLES:
        s, metric = stats[m.key], metrics[m.metric]
        imp = Implied(m, s, metric)
        if s.n == 0:
            imp.problem = "No peer values entered"
        elif metric.is_missing:
            imp.problem = f"This company's {m.metric_label} is missing: {metric.missing_reason}"
        elif metric.value <= 0:
            imp.problem = f"This company's {m.metric_label} is zero or negative, so this multiple doesn't apply"
        elif m.gives == "ev" and None in (cash, debt, shares):
            imp.problem = "Cash, debt and shares are needed (enter them on the DCF tab)"
        elif m.gives == "ev" and shares <= 0:
            imp.problem = "Shares must be more than zero"
        else:
            for point in ("low", "median", "high"):
                mult = getattr(s, point)
                if m.gives == "ev":
                    ev = mult * metric.value
                    imp.ev[point] = ev
                    imp.per_share[point] = (ev + cash - debt) / shares
                else:
                    imp.per_share[point] = mult * metric.value
        out.append(imp)
    return out
