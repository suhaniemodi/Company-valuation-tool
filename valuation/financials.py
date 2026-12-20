"""Turns the SEC's raw 'company facts' into 5 years of annual numbers.

Rules this module follows:
  * Every number carries a Source: the XBRL tag, the filing (accession
    number), the form, the filing date, the period, and a link to the filing.
  * Only annual figures from 10-K reports are used.
  * If a number is not in the filings, it is marked missing with a reason.
    Nothing is estimated. The only calculations done here are simple
    arithmetic on reported numbers (e.g. revenue minus cost of revenue), and
    those are labelled "calculated" with the inputs' sources listed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

YEARS_OF_HISTORY = 5
ANNUAL_MIN_DAYS = 350  # a fiscal year is 52 or 53 weeks (364 or 371 days)
ANNUAL_MAX_DAYS = 380


@dataclass
class Source:
    tag: str
    accession: str
    form: str
    filed: str
    period_end: str
    period_start: str | None = None
    cik: int | None = None
    taxonomy: str = "us-gaap"

    @property
    def url(self) -> str:
        """Link to the filing's index page on sec.gov."""
        acc = self.accession.replace("-", "")
        return f"https://www.sec.gov/Archives/edgar/data/{self.cik}/{acc}/{self.accession}-index.htm"

    def describe(self) -> str:
        period = f"{self.period_start} to {self.period_end}" if self.period_start else f"as of {self.period_end}"
        return f"{self.taxonomy}:{self.tag}, {self.form} filed {self.filed} (accession {self.accession}), {period}"


@dataclass
class Value:
    """One number plus where it came from, or why it is missing."""

    value: float | None
    sources: list[Source] = field(default_factory=list)
    note: str = ""          # e.g. "used alternative tag", "calculated"
    missing_reason: str = ""

    @property
    def is_missing(self) -> bool:
        return self.value is None

    @classmethod
    def missing(cls, reason: str) -> "Value":
        return cls(value=None, missing_reason=reason)


@dataclass(frozen=True)
class MetricDef:
    label: str
    tags: tuple[str, ...]           # tried in order; first one found wins
    unit: str = "USD"
    kind: str = "duration"          # "duration" = over a year, "instant" = on a date
    taxonomy: str = "us-gaap"


# The SEC data uses standard names ("tags"). Companies don't always use the
# same tag for the same idea, so a few well-known alternatives are listed.
METRICS: dict[str, MetricDef] = {
    "revenue": MetricDef("Revenue", (
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueGoodsNet",
    )),
    "cost_of_revenue": MetricDef("Cost of revenue", (
        "CostOfRevenue",
        "CostOfGoodsAndServicesSold",
        "CostOfGoodsSold",
    )),
    "gross_profit": MetricDef("Gross profit", ("GrossProfit",)),
    "operating_income": MetricDef("Operating income", ("OperatingIncomeLoss",)),
    "net_income": MetricDef("Net income", ("NetIncomeLoss",)),
    "operating_cash_flow": MetricDef("Cash from operations", (
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    )),
    "capex": MetricDef("Capital expenditures", (
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
    )),
    "depreciation_amortization": MetricDef("Depreciation & amortization", (
        "DepreciationDepletionAndAmortization",
        "DepreciationAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
        "Depreciation",
    )),
    "eps_diluted": MetricDef("Diluted EPS", ("EarningsPerShareDiluted",), unit="USD/shares"),
    "diluted_shares": MetricDef("Diluted weighted-average shares", (
        "WeightedAverageNumberOfDilutedSharesOutstanding",
    ), unit="shares"),
    "cash": MetricDef("Cash & cash equivalents", (
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    ), kind="instant"),
    "long_term_debt": MetricDef("Total long-term debt (incl. current portion)", (
        "LongTermDebt",
    ), kind="instant"),
    "long_term_debt_noncurrent": MetricDef("Long-term debt, non-current", (
        "LongTermDebtNoncurrent",
    ), kind="instant"),
    "long_term_debt_current": MetricDef("Long-term debt, current portion", (
        "LongTermDebtCurrent",
    ), kind="instant"),
}

# Extra warnings for fallback tags that don't mean quite the same thing.
TAG_NOTES = {
    "Depreciation": "depreciation only; amortization not included, so this may be understated",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents": "includes restricted cash",
    "SalesRevenueGoodsNet": "goods sales only; may exclude service revenue",
}

# Rows shown to the user, in order. "total_debt" is assembled below.
DISPLAY_ORDER = [
    "revenue", "cost_of_revenue", "gross_profit", "operating_income", "net_income",
    "operating_cash_flow", "capex", "depreciation_amortization",
    "eps_diluted", "diluted_shares", "cash", "total_debt",
]
LABELS = {k: m.label for k, m in METRICS.items()} | {"total_debt": "Total debt"}


@dataclass
class CompanyFinancials:
    ticker: str
    name: str
    cik: int
    fiscal_year_ends: list[str]                     # oldest -> newest, "YYYY-MM-DD"
    data: dict[str, dict[str, Value]]               # metric -> fiscal year end -> Value
    shares_outstanding: Value                       # latest count, for per-share value
    prior_revenue: Value | None = None              # year before the window, for growth
    warnings: list[str] = field(default_factory=list)

    def get(self, metric: str, fy_end: str) -> Value:
        return self.data.get(metric, {}).get(fy_end, Value.missing("not looked up"))

    def latest(self, metric: str) -> Value:
        return self.get(metric, self.fiscal_year_ends[-1]) if self.fiscal_year_ends else Value.missing("no fiscal years found")


# ---------------------------------------------------------------- helpers

def _days(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def _is_10k(fact: dict) -> bool:
    return str(fact.get("form", "")).startswith("10-K")


def _annual_facts(facts: dict, taxonomy: str, tag: str, unit: str, kind: str) -> dict[str, dict]:
    """Return {period_end: fact} for annual 10-K values of one tag.

    If several filings report the same period (a later 10-K repeats last
    year's figures as a comparison), the most recently filed one is kept,
    so restated numbers win.
    """
    entries = facts.get("facts", {}).get(taxonomy, {}).get(tag, {}).get("units", {}).get(unit, [])
    best: dict[str, dict] = {}
    for f in entries:
        if not _is_10k(f):
            continue
        if kind == "duration":
            if "start" not in f or not (ANNUAL_MIN_DAYS <= _days(f["start"], f["end"]) <= ANNUAL_MAX_DAYS):
                continue
        elif "start" in f:
            continue
        end = f["end"]
        if end not in best or f["filed"] > best[end]["filed"]:
            best[end] = f
    return best


def _source(fact: dict, tag: str, cik: int, taxonomy: str = "us-gaap") -> Source:
    return Source(
        tag=tag, accession=fact["accn"], form=fact["form"], filed=fact["filed"],
        period_end=fact["end"], period_start=fact.get("start"), cik=cik, taxonomy=taxonomy,
    )


def _find_fiscal_year_ends(facts: dict, n: int = YEARS_OF_HISTORY) -> list[str]:
    """Use the annual periods of revenue, net income and operating cash flow."""
    ends: set[str] = set()
    for key in ("revenue", "net_income", "operating_cash_flow"):
        m = METRICS[key]
        for tag in m.tags:
            ends.update(_annual_facts(facts, m.taxonomy, tag, m.unit, "duration").keys())
    return sorted(ends)[-n:]


def _extract_metric(facts: dict, key: str, fy_ends: list[str], cik: int) -> dict[str, Value]:
    m = METRICS[key]
    per_tag = [(tag, _annual_facts(facts, m.taxonomy, tag, m.unit, m.kind)) for tag in m.tags]
    out: dict[str, Value] = {}
    for end in fy_ends:
        for i, (tag, by_end) in enumerate(per_tag):
            if end in by_end:
                f = by_end[end]
                note = "" if i == 0 else f"alternative tag used ({tag})"
                if tag in TAG_NOTES:
                    note += f"; WARNING: {TAG_NOTES[tag]}"
                out[end] = Value(float(f["val"]), [_source(f, tag, cik, m.taxonomy)], note=note)
                break
        else:
            out[end] = Value.missing(
                f"No 10-K value for fiscal year ending {end} under tags: {', '.join(m.tags)}"
            )
    return out


def _shares_outstanding(facts: dict, data: dict, fy_ends: list[str], cik: int) -> Value:
    """Latest share count from the cover page of the most recent 10-K/10-Q.

    Companies with several share classes (e.g. Class A and Class C) report
    one cover-page number per class; those are added together.
    """
    entries = facts.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding", {}) \
        .get("units", {}).get("shares", [])
    if entries:
        latest = max(entries, key=lambda f: (f["filed"], f["end"]))
        same = [f for f in entries if f["accn"] == latest["accn"] and f["end"] == latest["end"]]
        total = float(sum(f["val"] for f in same))
        note = "cover page of latest filing"
        if len(same) > 1:
            note += f"; sum of {len(same)} share classes"
        return Value(total, [_source(f, "EntityCommonStockSharesOutstanding", cik, "dei") for f in same], note=note)

    if fy_ends:
        dil = data["diluted_shares"][fy_ends[-1]]
        if not dil.is_missing:
            return Value(dil.value, dil.sources,
                         note="cover-page share count not reported; using latest diluted weighted-average shares")
    return Value.missing("No share count found (dei:EntityCommonStockSharesOutstanding or diluted shares)")


def _assemble_derived(data: dict[str, dict[str, Value]], fy_ends: list[str]) -> None:
    """Fill gaps using simple arithmetic on reported numbers (labelled)."""
    data["total_debt"] = {}
    for end in fy_ends:
        # Gross profit = revenue - cost of revenue, only if not reported directly.
        gp = data["gross_profit"][end]
        rev, cor = data["revenue"][end], data["cost_of_revenue"][end]
        if gp.is_missing and not rev.is_missing and not cor.is_missing:
            data["gross_profit"][end] = Value(
                rev.value - cor.value, rev.sources + cor.sources,
                note="calculated: revenue − cost of revenue",
            )

        # Total debt: prefer the LongTermDebt tag (which includes the current
        # portion). Otherwise add the non-current and current pieces.
        ltd = data["long_term_debt"][end]
        nonc, cur = data["long_term_debt_noncurrent"][end], data["long_term_debt_current"][end]
        if not ltd.is_missing:
            data["total_debt"][end] = Value(ltd.value, ltd.sources, note=ltd.note)
        elif not nonc.is_missing and not cur.is_missing:
            data["total_debt"][end] = Value(
                nonc.value + cur.value, nonc.sources + cur.sources,
                note="calculated: non-current + current long-term debt",
            )
        elif not nonc.is_missing:
            data["total_debt"][end] = Value(
                nonc.value, nonc.sources,
                note="WARNING: only non-current debt reported; current portion not found, so this may be understated",
            )
        else:
            data["total_debt"][end] = Value.missing(
                "No long-term debt tags found (LongTermDebt, LongTermDebtNoncurrent). "
                "The company may have no debt, or may use a different tag. Check the 10-K."
            )


# Banks and insurers don't report cost of revenue or capital expenditures the
# way other companies do, so free cash flow (and a DCF built on it) doesn't
# mean the same thing for them.
FINANCIAL_COMPANY_TAGS = ("InterestAndDividendIncomeOperating", "Deposits", "PremiumsEarnedNet")


def looks_like_financial_company(facts: dict) -> bool:
    gaap = facts.get("facts", {}).get("us-gaap", {})
    return any(tag in gaap for tag in FINANCIAL_COMPANY_TAGS)


def build_financials(ticker: str, name: str, cik: int, facts: dict) -> CompanyFinancials:
    fy_ends = _find_fiscal_year_ends(facts)
    warnings: list[str] = []
    if not fy_ends:
        warnings.append("No annual (10-K) figures were found for this company in SEC data.")
    elif len(fy_ends) < YEARS_OF_HISTORY:
        warnings.append(f"Only {len(fy_ends)} fiscal year(s) of 10-K data found (wanted {YEARS_OF_HISTORY}).")

    if looks_like_financial_company(facts):
        warnings.append(
            "This looks like a bank or insurer. Their filings don't separate cost of revenue or "
            "capital expenditures the usual way, so free cash flow and a DCF based on it are "
            "not reliable for this company."
        )

    data = {key: _extract_metric(facts, key, fy_ends, cik) for key in METRICS}
    _assemble_derived(data, fy_ends)
    shares = _shares_outstanding(facts, data, fy_ends, cik)

    for key in DISPLAY_ORDER:
        n_missing = sum(1 for end in fy_ends if data[key][end].is_missing)
        if n_missing:
            warnings.append(f"{LABELS[key]}: missing for {n_missing} of {len(fy_ends)} years.")

    # Revenue for the year before the 5-year window, so year 1 growth can be shown.
    all_ends = _find_fiscal_year_ends(facts, YEARS_OF_HISTORY + 1)
    prior = None
    if len(all_ends) > len(fy_ends):
        prior = _extract_metric(facts, "revenue", [all_ends[0]], cik)[all_ends[0]]

    return CompanyFinancials(ticker.upper(), name, cik, fy_ends, data, shares, prior, warnings)


def load_company(ticker: str, user_agent: str | None = None) -> CompanyFinancials:
    """Download and parse a company's financials by ticker."""
    from .sec_client import get_company_facts, lookup_cik

    cik, name = lookup_cik(ticker, user_agent)
    facts = get_company_facts(cik, user_agent)
    return build_financials(ticker, name, cik, facts)
