"""Excel export with live formulas.

Numbers that come from SEC filings (or that you typed in) are written as
plain values in blue, each with a comment naming its source. Everything that
is calculated is an Excel formula in black, so changing an input in Excel
recalculates the whole workbook. Links to another sheet are green. Cells you
are meant to change have a yellow fill.

Missing data is written as the word "Missing" (red fill) with a comment
explaining why, and formulas that depend on it show "n/a" instead of a number.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import date

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .comps import MULTIPLES, Peer
from .dcf import DCFInputs
from .financials import CompanyFinancials, Value

FONT = "Arial"
BLUE, BLACK, GREEN, GREY = "0000FF", "000000", "008000", "666666"
YELLOW = PatternFill("solid", fgColor="FFFF00")
RED_FILL = PatternFill("solid", fgColor="FDE2E1")
HEAD_FILL = PatternFill("solid", fgColor="E8EEF7")
THIN = Side(style="thin", color="BBBBBB")

MM = '#,##0;(#,##0);"-"'
PCT = '0.0%;(0.0%);"-"'
USD = '$#,##0.00;($#,##0.00);"-"'
MULT = '0.0x;(0.0x);"-"'
SHARES = '#,##0.0;(#,##0.0);"-"'
FACTOR = "0.0000"

DEFAULT_GROWTH, DEFAULT_DISCOUNT, DEFAULT_TERMINAL = 0.05, 0.09, 0.025
MIN_PEER_ROWS = 10


# ------------------------------------------------------------------ helpers

def _font(color=BLACK, bold=False, size=10, italic=False):
    return Font(name=FONT, color=color, bold=bold, size=size, italic=italic)


def _set(ws: Worksheet, ref: str, value, color=BLACK, fmt=None, bold=False, fill=None, comment=None):
    c = ws[ref]
    c.value = value
    c.font = _font(color, bold)
    if fmt:
        c.number_format = fmt
    if fill:
        c.fill = fill
    if comment:
        c.comment = Comment(comment, "Company Valuation app", width=420, height=160)
    return c


def _title(ws: Worksheet, title: str, subtitle: str = ""):
    ws["A1"].value = title
    ws["A1"].font = _font(bold=True, size=14)
    if subtitle:
        ws["A2"].value = subtitle
        ws["A2"].font = _font(GREY, italic=True)


def _header_row(ws: Worksheet, row: int, labels: list[str], start_col: int = 1):
    for i, label in enumerate(labels):
        c = ws.cell(row=row, column=start_col + i, value=label)
        c.font = _font(bold=True)
        c.fill = HEAD_FILL
        c.border = Border(bottom=THIN)
        c.alignment = Alignment(horizontal="center" if i else "left", wrap_text=True)


def _source_comment(v: Value) -> str:
    lines = []
    if v.note:
        lines.append(v.note)
    for s in v.sources:
        lines.append(f"{s.describe()}\n{s.url}")
    return "\n\n".join(lines) or "Source not recorded"


@dataclass
class SourceLog:
    """Collects one row per SEC-sourced cell for the Sources sheet."""
    rows: list[list] = field(default_factory=list)

    def add(self, sheet: str, ref: str, metric: str, period: str, v: Value, display_value):
        if v.is_missing:
            self.rows.append([f"{sheet}!{ref}", metric, period, "Missing", "", "", "", "", "", v.missing_reason])
            return
        for s in v.sources:
            per = f"{s.period_start} to {s.period_end}" if s.period_start else f"as of {s.period_end}"
            self.rows.append([f"{sheet}!{ref}", metric, period, display_value, f"{s.taxonomy}:{s.tag}",
                              s.form, s.filed, s.accession, per, v.note, s.url])


# ------------------------------------------------------------- Historical

# (key, label, kind, unit-scale)  kind: "input" from filings, or a formula name
HIST_ROWS = [
    ("revenue", "Revenue ($mm)", "input", MM),
    ("revenue_growth", "Revenue growth", "growth", PCT),
    ("cost_of_revenue", "Cost of revenue ($mm)", "input", MM),
    ("gross_profit", "Gross profit ($mm)", "gross_profit", MM),
    ("gross_margin", "Gross margin", ("margin", "gross_profit"), PCT),
    ("operating_income", "Operating income ($mm)", "input", MM),
    ("operating_margin", "Operating margin", ("margin", "operating_income"), PCT),
    ("depreciation_amortization", "Depreciation & amortization ($mm)", "input", MM),
    ("ebitda", "EBITDA ($mm)", "ebitda", MM),
    ("net_income", "Net income ($mm)", "input", MM),
    ("net_margin", "Net margin", ("margin", "net_income"), PCT),
    ("eps_diluted", "Diluted EPS ($)", "input", USD),
    ("diluted_shares", "Diluted weighted-average shares (mm)", "input", SHARES),
    ("operating_cash_flow", "Cash from operations ($mm)", "input", MM),
    ("capex", "Capital expenditures ($mm)", "input", MM),
    ("fcf", "Free cash flow ($mm)", "fcf", MM),
    ("fcf_margin", "FCF margin", ("margin", "fcf"), PCT),
    ("cash", "Cash & cash equivalents ($mm)", "input", MM),
    ("long_term_debt", "Long-term debt incl. current portion ($mm)", "input", MM),
    ("long_term_debt_noncurrent", "Long-term debt, non-current ($mm)", "input", MM),
    ("long_term_debt_current", "Long-term debt, current portion ($mm)", "input", MM),
    ("total_debt", "Total debt ($mm)", "total_debt", MM),
]
HIST_FIRST_ROW = 5
HIST_ROW = {key: HIST_FIRST_ROW + i for i, (key, *_rest) in enumerate(HIST_ROWS)}
SCALE = {MM: 1e-6, SHARES: 1e-6, USD: 1.0}


@dataclass
class HistLayout:
    last_col: str                 # column letter of the latest fiscal year
    shares_out_ref: str           # cell with latest shares outstanding (mm)
    prior_revenue_ref: str


def _write_input(ws, ref, v: Value, fmt, log: SourceLog, sheet, metric, period):
    if v.is_missing:
        _set(ws, ref, "Missing", fill=RED_FILL, comment=f"Not found in SEC filings.\n{v.missing_reason}")
        log.add(sheet, ref, metric, period, v, "Missing")
        return
    val = v.value * SCALE.get(fmt, 1.0)
    warn = "WARNING" in v.note
    _set(ws, ref, val, BLUE, fmt, fill=PatternFill("solid", fgColor="FFF3CD") if warn else None,
         comment=_source_comment(v))
    log.add(sheet, ref, metric, period, v, val)


def build_historical(ws: Worksheet, co: CompanyFinancials, log: SourceLog) -> HistLayout:
    _title(ws, f"{co.name} ({co.ticker}): 5-year history",
           "$ in millions except per-share. Blue = from SEC filings (hover for source; full list on the "
           "Sources sheet). Black = formula. Red 'Missing' = not in the filings; dependent formulas show n/a.")
    years = co.fiscal_year_ends
    cols = [get_column_letter(2 + i) for i in range(len(years))]
    _header_row(ws, 4, ["Metric"] + [f"FY ending\n{e}" for e in years])
    ws.row_dimensions[4].height = 28
    ws.column_dimensions["A"].width = 44
    for c in cols:
        ws.column_dimensions[c].width = 17

    # Prior-year revenue (for year-1 growth) sits below the table.
    prior_row = HIST_FIRST_ROW + len(HIST_ROWS) + 1
    shares_row = prior_row + 1
    prior_ref = f"B{prior_row}"
    ws[f"A{prior_row}"].value = "Revenue, prior year ($mm), for 1st-year growth"
    ws[f"A{prior_row}"].font = _font()
    if co.prior_revenue is not None:
        _write_input(ws, prior_ref, co.prior_revenue, MM, log, "Historical", "Revenue (prior year)", "prior year")
    else:
        _set(ws, prior_ref, "Missing", fill=RED_FILL, comment="No 10-K revenue found for the year before the table.")

    ws[f"A{shares_row}"].value = "Shares outstanding, latest (mm)"
    ws[f"A{shares_row}"].font = _font(bold=True)
    _write_input(ws, f"B{shares_row}", co.shares_outstanding, SHARES, log, "Historical",
                 "Shares outstanding (latest)", "latest filing")

    for key, label, kind, fmt in HIST_ROWS:
        r = HIST_ROW[key]
        ws[f"A{r}"].value = label
        ws[f"A{r}"].font = _font(bold=key in ("revenue", "fcf", "ebitda"))
        for i, (end, col) in enumerate(zip(years, cols)):
            ref = f"{col}{r}"
            R = lambda k: f"{col}{HIST_ROW[k]}"  # noqa: E731  same column, another row
            if kind == "input":
                _write_input(ws, ref, co.get(key, end), fmt, log, "Historical", label, end)
            elif kind == "growth":
                prev = prior_ref if i == 0 else f"{cols[i - 1]}{HIST_ROW['revenue']}"
                cur = R("revenue")
                _set(ws, ref, f'=IF(AND(ISNUMBER({cur}),ISNUMBER({prev}),N({prev})>0),{cur}/{prev}-1,"n/a")', fmt=fmt)
            elif kind == "gross_profit":
                v = co.get("gross_profit", end)
                if v.is_missing or v.note.startswith("calculated"):
                    rev, cost = R("revenue"), R("cost_of_revenue")
                    _set(ws, ref, f'=IF(AND(ISNUMBER({rev}),ISNUMBER({cost})),{rev}-{cost},"n/a")', fmt=fmt,
                         comment="Calculated: revenue − cost of revenue (gross profit not reported directly).")
                else:
                    _write_input(ws, ref, v, fmt, log, "Historical", label, end)
            elif isinstance(kind, tuple):  # margin
                num, den = R(kind[1]), R("revenue")
                _set(ws, ref, f'=IF(AND(ISNUMBER({num}),ISNUMBER({den}),N({den})<>0),{num}/{den},"n/a")', fmt=fmt)
            elif kind == "ebitda":
                a, b = R("operating_income"), R("depreciation_amortization")
                _set(ws, ref, f'=IF(AND(ISNUMBER({a}),ISNUMBER({b})),{a}+{b},"n/a")', fmt=fmt, bold=True)
            elif kind == "fcf":
                a, b = R("operating_cash_flow"), R("capex")
                _set(ws, ref, f'=IF(AND(ISNUMBER({a}),ISNUMBER({b})),{a}-{b},"n/a")', fmt=fmt, bold=True)
            elif kind == "total_debt":
                ltd, nonc, cur = R("long_term_debt"), R("long_term_debt_noncurrent"), R("long_term_debt_current")
                v = co.get("total_debt", end)
                if v.is_missing:
                    _set(ws, ref, "Missing", fill=RED_FILL, comment=f"Not found in SEC filings.\n{v.missing_reason}")
                elif not co.get("long_term_debt", end).is_missing:
                    _set(ws, ref, f"={ltd}", fmt=fmt)
                elif not co.get("long_term_debt_current", end).is_missing:
                    _set(ws, ref, f"={nonc}+{cur}", fmt=fmt, comment="Calculated: non-current + current long-term debt.")
                else:
                    _set(ws, ref, f"={nonc}", fmt=fmt, fill=PatternFill("solid", fgColor="FFF3CD"),
                         comment="WARNING: only non-current debt was reported; the current portion wasn't found, "
                                 "so this may be understated.")
    ws.freeze_panes = "B5"
    return HistLayout(cols[-1], f"B{shares_row}", prior_ref)


# --------------------------------------------------------------------- DCF

@dataclass
class DCFLayout:
    per_share: str = "B26"
    price: str = "B11"
    upside: str = "B27"
    cash: str = "B8"
    debt: str = "B9"
    shares: str = "B10"


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-6 * max(1.0, abs(a), abs(b))


def _dcf_input(ws, ref, user: float | None, filing: Value, filing_ref: str, scale: float, fmt: str, what: str):
    """Link to the Historical sheet if you kept the filing value; otherwise write what you typed."""
    if user is None:
        if filing.is_missing:
            _set(ws, ref, None, BLUE, fmt, fill=YELLOW,
                 comment=f"{what}: not found in SEC filings. Type a value here ($ in millions).")
        else:
            _set(ws, ref, f"=Historical!{filing_ref}", GREEN, fmt, fill=YELLOW,
                 comment=f"{what}: linked to the SEC figure on the Historical sheet. Overwrite to change.")
    elif not filing.is_missing and _close(user, filing.value):
        _set(ws, ref, f"=Historical!{filing_ref}", GREEN, fmt, fill=YELLOW,
             comment=f"{what}: linked to the SEC figure on the Historical sheet. Overwrite to change.")
    else:
        was = "not in the filings" if filing.is_missing else f"filing value was {filing.value * scale:,.1f}"
        _set(ws, ref, user * scale, BLUE, fmt, fill=YELLOW,
             comment=f"{what}: entered by you in the app ({was}).")


def build_dcf(ws: Worksheet, co: CompanyFinancials, hist: HistLayout, fcf_latest: Value,
              inp: DCFInputs | None, price: float | None) -> DCFLayout:
    L = DCFLayout()
    _title(ws, f"{co.name} ({co.ticker}): discounted cash flow",
           "Yellow cells are inputs: change them and everything recalculates. Blue = typed value, "
           "green = link to another sheet, black = formula. $ in millions except per-share.")
    ws.column_dimensions["A"].width = 46
    for c in "BCDEF":
        ws.column_dimensions[c].width = 15
    ws.column_dimensions["G"].width = 60

    _header_row(ws, 3, ["Assumptions", "Value", "", "", "", "", "Notes"])
    last = hist.last_col
    rows = [
        (4, "FCF growth rate, years 1–5", inp.growth_rate if inp else DEFAULT_GROWTH, PCT,
         "Your assumption: how fast free cash flow grows each year for 5 years."),
        (5, "Discount rate", inp.discount_rate if inp else DEFAULT_DISCOUNT, PCT,
         "Your assumption: the yearly return an investor demands for the risk."),
        (6, "Terminal growth rate", inp.terminal_growth if inp else DEFAULT_TERMINAL, PCT,
         "Your assumption: growth forever after year 5. Must be below the discount rate."),
    ]
    for r, label, val, fmt, note in rows:
        ws[f"A{r}"].value = label
        ws[f"A{r}"].font = _font()
        src = "entered by you in the app" if inp else "placeholder default from the app (not a recommendation)"
        _set(ws, f"B{r}", val, BLUE, fmt, fill=YELLOW, comment=f"{note}\nValue {src}.")
        _set(ws, f"G{r}", note, GREY)

    labels = {7: "Starting free cash flow ($mm)", 8: "Cash & cash equivalents ($mm)",
              9: "Total debt ($mm)", 10: "Shares outstanding (mm)", 11: "Current share price ($)"}
    for r, label in labels.items():
        ws[f"A{r}"].value = label
        ws[f"A{r}"].font = _font()
    _dcf_input(ws, "B7", inp.base_fcf if inp else None, fcf_latest, f"{last}{HIST_ROW['fcf']}", 1e-6, MM,
               "Starting FCF (latest fiscal year)")
    _dcf_input(ws, "B8", inp.cash if inp else None, co.latest("cash"), f"{last}{HIST_ROW['cash']}", 1e-6, MM, "Cash")
    _dcf_input(ws, "B9", inp.debt if inp else None, co.latest("total_debt"), f"{last}{HIST_ROW['total_debt']}",
               1e-6, MM, "Total debt")
    _dcf_input(ws, "B10", inp.shares if inp else None, co.shares_outstanding, hist.shares_out_ref.split("!")[-1],
               1e-6, SHARES, "Shares outstanding")
    _set(ws, "B11", price, BLUE, USD, fill=YELLOW,
         comment="Share price: SEC filings don't include prices. Entered by you in the app."
         if price else "Optional: type today's share price to compare.")
    notes = {7: "Cash from operations − capital expenditures, latest year.",
             8: "Short-term investments not included; adjust if you want.",
             9: "Long-term debt incl. current portion. Leases and short-term borrowings not included.",
             10: "Latest cover-page share count (or diluted shares if not reported).",
             11: "Optional. SEC filings have no prices."}
    for r, n in notes.items():
        _set(ws, f"G{r}", n, GREY)

    # Forecast
    _header_row(ws, 13, ["Forecast", "Year 1", "Year 2", "Year 3", "Year 4", "Year 5"])
    ws["A14"].value = "Year number"
    ws["A15"].value = "Free cash flow ($mm)"
    ws["A16"].value = "Discount factor = 1 ÷ (1 + discount rate) ^ year"
    ws["A17"].value = "Present value of FCF ($mm)"
    for r in (14, 15, 16, 17):
        ws[f"A{r}"].font = _font()
    for i, c in enumerate("BCDEF"):
        _set(ws, f"{c}14", i + 1, fmt="0")
        prev = "$B$7" if i == 0 else f"{'BCDEF'[i - 1]}15"
        _set(ws, f"{c}15", f"={prev}*(1+$B$4)", fmt=MM)
        _set(ws, f"{c}16", f"=1/(1+$B$5)^{c}14", fmt=FACTOR)
        _set(ws, f"{c}17", f"={c}15*{c}16", fmt=MM)

    ok = "COUNT($B$4:$B$10)=7"
    bridge = [
        (19, "Sum of present values, years 1–5 ($mm)", f'=IF({ok},SUM(B17:F17),"n/a")', MM),
        (20, "Terminal value at end of year 5 ($mm)",
         f'=IF(AND({ok},$B$5>$B$6),F15*(1+$B$6)/($B$5-$B$6),"n/a")', MM),
        (21, "Present value of terminal value ($mm)", '=IF(ISNUMBER(B20),B20*F16,"n/a")', MM),
        (22, "Enterprise value ($mm)", '=IF(AND(ISNUMBER(B19),ISNUMBER(B21)),B19+B21,"n/a")', MM),
        (23, "+ Cash ($mm)", "=B8", MM),
        (24, "− Debt ($mm)", "=B9", MM),
        (25, "Equity value ($mm)", '=IF(ISNUMBER(B22),B22+B23-B24,"n/a")', MM),
        (26, "Value per share ($)", '=IF(AND(ISNUMBER(B25),N(B10)>0),B25/B10,"n/a")', USD),
        (27, "Value vs. current price", '=IF(AND(ISNUMBER(B26),N(B11)>0),B26/B11-1,"n/a")', PCT),
        (28, "Share of enterprise value from terminal value",
         '=IF(AND(ISNUMBER(B21),N(B22)<>0),B21/B22,"n/a")', PCT),
    ]
    for r, label, f, fmt in bridge:
        ws[f"A{r}"].value = label
        ws[f"A{r}"].font = _font(bold=r in (22, 25, 26))
        _set(ws, f"B{r}", f, fmt=fmt, bold=r in (22, 25, 26))
    _set(ws, "G20", "FCF in year 6 ÷ (discount rate − terminal growth).", GREY)
    _set(ws, "G27", "Positive = the DCF value is above today's price.", GREY)
    _set(ws, "G28", "Above ~75% means the answer depends heavily on the discount and terminal growth rates.", GREY)

    # Sensitivity: every cell is a full formula, centred on the inputs above.
    ws["A30"].value = "Sensitivity: value per share ($)"
    ws["A30"].font = _font(bold=True, size=12)
    _set(ws, "A31", "Rows: discount rate. Columns: terminal growth. Centre = your inputs. Recalculates live.", GREY)
    _header_row(ws, 32, ["Discount rate ↓ / Terminal growth →"])
    for j, c in enumerate("BCDEF"):
        _set(ws, f"{c}32", f"=$B$6+({j - 2})*0.005", fmt="0.00%", bold=True, fill=HEAD_FILL)
    for i in range(5):
        r = 33 + i
        _set(ws, f"A{r}", f"=$B$5+({i - 2})*0.01", fmt="0.00%", bold=True, fill=HEAD_FILL)
        for c in "BCDEF":
            disc, tg = f"$A{r}", f"{c}$32"
            _set(ws, f"{c}{r}",
                 f'=IF(OR(NOT({ok}),N($B$10)<=0,{tg}>={disc}),"n/a",'
                 f"(SUMPRODUCT($B$15:$F$15,1/(1+{disc})^$B$14:$F$14)"
                 f"+$F$15*(1+{tg})/({disc}-{tg})/(1+{disc})^$F$14+$B$8-$B$9)/$B$10)",
                 fmt=USD, bold=(i == 2 and c == "D"))
    ws["D35"].fill = YELLOW
    return L


# -------------------------------------------------------------------- Comps

@dataclass
class CompsLayout:
    per_share: dict[str, dict[str, str]] = field(default_factory=dict)   # multiple -> point -> cell


def build_comps(ws: Worksheet, co: CompanyFinancials, hist: HistLayout, dcf: DCFLayout, peers: list[Peer]) -> CompsLayout:
    _title(ws, f"{co.name} ({co.ticker}): comparable companies",
           "Type peers and their multiples in the yellow area (blue). Blank, zero or negative multiples are "
           "left out of the median. Multiples come from you, not the SEC.")
    widths = {"A": 14, "B": 30, "C": 14, "D": 14, "E": 14, "F": 36, "G": 14, "H": 14, "I": 14}
    for k, w in widths.items():
        ws.column_dimensions[k].width = w

    n = max(len(peers) + 5, MIN_PEER_ROWS)
    first, last_r = 5, 5 + n - 1
    _header_row(ws, 4, ["Ticker", "Company", "EV / Revenue", "EV / EBITDA", "P / E", "Source of multiples",
                        "Used: EV/Rev", "Used: EV/EBITDA", "Used: P/E"])
    for i in range(n):
        r = first + i
        p = peers[i] if i < len(peers) else None
        for col, val, fmt in (("A", p.ticker if p else None, None), ("B", p.name if p else None, None),
                              ("C", p.ev_revenue if p else None, MULT), ("D", p.ev_ebitda if p else None, MULT),
                              ("E", p.pe if p else None, MULT), ("F", p.source if p else None, None)):
            _set(ws, f"{col}{r}", val if val not in ("",) else None, BLUE, fmt, fill=YELLOW)
        for src, dst in (("C", "G"), ("D", "H"), ("E", "I")):
            _set(ws, f"{dst}{r}", f'=IF(AND(ISNUMBER({src}{r}),N({src}{r})>0),{src}{r},"")', GREY, MULT)
    if peers:
        ws[f"A{first}"].comment = Comment("Peers and multiples entered by you in the app.", "Company Valuation app")

    s0 = last_r + 2
    ws[f"A{s0}"].value = "Peer multiples"
    ws[f"A{s0}"].font = _font(bold=True, size=12)
    _header_row(ws, s0 + 1, ["Multiple", "", "Peers used", "Low", "Median", "Mean", "High"])
    stat_ref: dict[str, dict[str, str]] = {}
    helper = {"ev_revenue": "G", "ev_ebitda": "H", "pe": "I"}
    for i, m in enumerate(MULTIPLES):
        r = s0 + 2 + i
        rng = f"{helper[m.key]}{first}:{helper[m.key]}{last_r}"
        ws[f"A{r}"].value = m.label
        ws[f"A{r}"].font = _font()
        _set(ws, f"C{r}", f"=COUNT({rng})", fmt="0")
        for col, fn in (("D", "MIN"), ("E", "MEDIAN"), ("F", "AVERAGE"), ("G", "MAX")):
            _set(ws, f"{col}{r}", f'=IF(C{r}>0,{fn}({rng}),"n/a")', fmt=MULT)
        stat_ref[m.key] = {"low": f"D{r}", "median": f"E{r}", "high": f"G{r}"}

    a0 = s0 + 2 + len(MULTIPLES) + 1
    ws[f"A{a0}"].value = f"Applied to {co.name}"
    ws[f"A{a0}"].font = _font(bold=True, size=12)
    _set(ws, f"A{a0 + 1}", "Company figures link to the latest year on the Historical sheet; cash, debt and shares "
                           "link to the DCF sheet.", GREY)
    _header_row(ws, a0 + 2, ["Method", "Company figure", "Value", "Implied EV, median ($mm)",
                             "Per share: low", "Per share: median", "Per share: high"])
    metric_row = {"revenue": HIST_ROW["revenue"], "ebitda": HIST_ROW["ebitda"], "eps_diluted": HIST_ROW["eps_diluted"]}
    out = CompsLayout()
    cash, debt, shares = (f"DCF!${x[0]}${x[1:]}" for x in (dcf.cash, dcf.debt, dcf.shares))
    for i, m in enumerate(MULTIPLES):
        r = a0 + 3 + i
        ws[f"A{r}"].value = m.label
        ws[f"A{r}"].font = _font()
        ws[f"B{r}"].value = f"{m.metric_label} ({'$' if m.metric == 'eps_diluted' else '$mm'})"
        ws[f"B{r}"].font = _font()
        _set(ws, f"C{r}", f"=Historical!{hist.last_col}{metric_row[m.metric]}", GREEN,
             USD if m.metric == "eps_diluted" else MM)
        metric = f"C{r}"
        good = f"ISNUMBER({metric}),N({metric})>0"
        if m.gives == "ev":
            med = stat_ref[m.key]["median"]
            _set(ws, f"D{r}", f'=IF(AND(ISNUMBER({med}),{good}),{med}*{metric},"n/a")', fmt=MM)
        else:
            _set(ws, f"D{r}", "not used for P/E", GREY)
        out.per_share[m.key] = {}
        for col, point in (("E", "low"), ("F", "median"), ("G", "high")):
            st = stat_ref[m.key][point]
            if m.gives == "ev":
                f = (f'=IF(AND(ISNUMBER({st}),{good},COUNT({cash},{debt},{shares})=3,N({shares})>0),'
                     f'({st}*{metric}+{cash}-{debt})/{shares},"n/a")')
            else:
                f = f'=IF(AND(ISNUMBER({st}),{good}),{st}*{metric},"n/a")'
            _set(ws, f"{col}{r}", f, fmt=USD, bold=point == "median")
            out.per_share[m.key][point] = f"{col}{r}"
    ws.freeze_panes = "A5"
    return out


# ------------------------------------------------------------------ Summary

def build_summary(ws: Worksheet, co: CompanyFinancials, dcf: DCFLayout, comps: CompsLayout):
    _title(ws, f"{co.name} ({co.ticker}): valuation summary",
           f"Generated {date.today().isoformat()} by the Company Valuation app from SEC EDGAR data "
           f"(CIK {co.cik}). All results below are live formulas.")
    ws.column_dimensions["A"].width = 34
    for c in "BCD":
        ws.column_dimensions[c].width = 16
    ws.column_dimensions["E"].width = 70

    _header_row(ws, 4, ["Value per share ($)", "Low", "Median", "High"])
    r = 5
    ws[f"A{r}"].value = "DCF (your inputs)"
    ws[f"A{r}"].font = _font()
    _set(ws, f"C{r}", f"=DCF!{dcf.per_share}", GREEN, USD, bold=True)
    for m in MULTIPLES:
        r += 1
        ws[f"A{r}"].value = f"Comparables: {m.label}"
        ws[f"A{r}"].font = _font()
        for col, point in (("B", "low"), ("C", "median"), ("D", "high")):
            _set(ws, f"{col}{r}", f"=Comps!{comps.per_share[m.key][point]}", GREEN, USD, bold=point == "median")
    r += 2
    ws[f"A{r}"].value = "Current share price ($)"
    ws[f"A{r}"].font = _font()
    _set(ws, f"C{r}", f'=IF(ISNUMBER(DCF!{dcf.price}),DCF!{dcf.price},"not entered")', GREEN, USD)
    ws[f"A{r + 1}"].value = "DCF value vs. price"
    ws[f"A{r + 1}"].font = _font()
    _set(ws, f"C{r + 1}", f"=DCF!{dcf.upside}", GREEN, PCT)

    r += 4
    ws[f"A{r}"].value = "How to read this workbook"
    ws[f"A{r}"].font = _font(bold=True, size=12)
    legend = [
        ("Blue text", "A typed value: from SEC filings (hover for the source) or entered by you.", BLUE, None),
        ("Black text", "A formula. Don't type over these.", BLACK, None),
        ("Green text", "A link to another sheet.", GREEN, None),
        ("Yellow fill", "An input you can change. Everything recalculates.", BLACK, YELLOW),
        ("Missing", "Not found in SEC filings. Nothing was estimated; dependent cells show n/a.", BLACK, RED_FILL),
    ]
    for i, (k, v, color, fill) in enumerate(legend):
        _set(ws, f"A{r + 1 + i}", k, color, fill=fill, bold=True)
        _set(ws, f"B{r + 1 + i}", v)
    r += len(legend) + 2
    for w in co.warnings:
        _set(ws, f"A{r}", "Data warning", bold=True)
        _set(ws, f"B{r}", w)
        r += 1


def build_sources(ws: Worksheet, log: SourceLog):
    _title(ws, "Sources: every number taken from SEC EDGAR",
           "One row per source. 'Cell' is where the number sits in this workbook. Click a link to open the filing.")
    headers = ["Cell", "Metric", "Fiscal year end", "Value in workbook", "SEC tag", "Form", "Filed",
               "Accession", "Period", "Note / reason", "Filing link"]
    _header_row(ws, 4, headers)
    widths = [16, 40, 14, 16, 52, 8, 12, 22, 26, 50, 60]
    for i, w in enumerate(widths):
        ws.column_dimensions[get_column_letter(i + 1)].width = w
    for i, row in enumerate(log.rows):
        r = 5 + i
        for j, val in enumerate(row):
            c = ws.cell(row=r, column=j + 1, value=val)
            c.font = _font()
            if j == 3 and isinstance(val, float):
                c.number_format = "#,##0.00"
            if j == 10 and val:
                c.hyperlink = val
                c.font = Font(name=FONT, color="0563C1", underline="single", size=10)
            if row[3] == "Missing":
                c.fill = RED_FILL
    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:K{4 + max(1, len(log.rows))}"


# ------------------------------------------------------------------- entry

def build_workbook(co: CompanyFinancials, fcf_latest: Value, dcf_inputs: DCFInputs | None = None,
                   price: float | None = None, peers: list[Peer] | None = None) -> bytes:
    """Build the workbook and return it as .xlsx bytes."""
    if not co.fiscal_year_ends:
        raise ValueError("No fiscal years to export")
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    hist_ws, dcf_ws, comps_ws, src_ws = (wb.create_sheet(n) for n in ("Historical", "DCF", "Comps", "Sources"))

    log = SourceLog()
    hist = build_historical(hist_ws, co, log)
    dcf = build_dcf(dcf_ws, co, hist, fcf_latest, dcf_inputs, price)
    comps = build_comps(comps_ws, co, hist, dcf, peers or [])
    build_summary(summary, co, dcf, comps)
    build_sources(src_ws, log)

    for ws in wb.worksheets:
        ws.sheet_view.showGridLines = False
        for row in ws.iter_rows():
            for c in row:
                if c.value is not None and c.font.name != FONT:
                    c.font = _font()
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
