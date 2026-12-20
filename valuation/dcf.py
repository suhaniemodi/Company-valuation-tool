"""Discounted cash flow (DCF) valuation.

The idea in plain English:
  1. Start from this year's free cash flow (FCF).
  2. Grow it for 5 years at your growth rate.
  3. After year 5, assume it grows slowly forever at the terminal growth
     rate. The value of all those "forever" years, measured at year 5, is
     the terminal value: FCF in year 6 ÷ (discount rate − terminal growth).
  4. Money later is worth less than money now, so each future amount is
     divided by (1 + discount rate) for every year we wait. That's its
     "present value".
  5. Adding all the present values gives enterprise value: what the whole
     business is worth.
  6. Add cash and subtract debt to get equity value (what the shares are
     worth), then divide by the number of shares.

Cash flows are assumed to arrive at the end of each year.
"""

from __future__ import annotations

from dataclasses import dataclass

FORECAST_YEARS = 5


@dataclass(frozen=True)
class DCFInputs:
    base_fcf: float            # last reported year's free cash flow, $
    growth_rate: float         # yearly FCF growth for years 1-5, e.g. 0.05
    discount_rate: float       # e.g. 0.09
    terminal_growth: float     # e.g. 0.025
    cash: float                # $
    debt: float                # $
    shares: float              # number of shares
    years: int = FORECAST_YEARS


@dataclass(frozen=True)
class YearRow:
    year: int
    fcf: float
    discount_factor: float     # 1 / (1 + r)^year
    present_value: float


@dataclass(frozen=True)
class DCFResult:
    rows: list[YearRow]
    terminal_value: float      # value at end of final year of all later cash flows
    pv_terminal_value: float
    enterprise_value: float
    equity_value: float
    value_per_share: float

    @property
    def sum_pv_fcf(self) -> float:
        return sum(r.present_value for r in self.rows)

    @property
    def terminal_share_of_ev(self) -> float:
        return self.pv_terminal_value / self.enterprise_value if self.enterprise_value else float("nan")


class DCFError(ValueError):
    pass


def validate(inp: DCFInputs) -> None:
    if inp.discount_rate <= inp.terminal_growth:
        raise DCFError(
            "The discount rate must be higher than the terminal growth rate. "
            "Otherwise the 'grows forever' value would be infinite."
        )
    if inp.discount_rate <= -1:
        raise DCFError("The discount rate must be greater than −100%.")
    if inp.shares <= 0:
        raise DCFError("Shares outstanding must be more than zero.")


def run_dcf(inp: DCFInputs) -> DCFResult:
    validate(inp)
    rows = []
    fcf = inp.base_fcf
    for t in range(1, inp.years + 1):
        fcf = fcf * (1 + inp.growth_rate)
        df = 1 / (1 + inp.discount_rate) ** t
        rows.append(YearRow(t, fcf, df, fcf * df))

    terminal_value = rows[-1].fcf * (1 + inp.terminal_growth) / (inp.discount_rate - inp.terminal_growth)
    pv_tv = terminal_value * rows[-1].discount_factor
    ev = sum(r.present_value for r in rows) + pv_tv
    equity = ev + inp.cash - inp.debt
    return DCFResult(rows, terminal_value, pv_tv, ev, equity, equity / inp.shares)


def sensitivity(inp: DCFInputs, discount_rates: list[float], terminal_growths: list[float]) -> list[list[float | None]]:
    """Value per share for each (discount rate, terminal growth) pair.

    Rows follow discount_rates, columns follow terminal_growths. A cell is
    None where terminal growth >= discount rate (no valid answer).
    """
    grid: list[list[float | None]] = []
    for r in discount_rates:
        row: list[float | None] = []
        for g in terminal_growths:
            if g >= r:
                row.append(None)
            else:
                row.append(run_dcf(DCFInputs(inp.base_fcf, inp.growth_rate, r, g,
                                             inp.cash, inp.debt, inp.shares, inp.years)).value_per_share)
        grid.append(row)
    return grid


def steps_around(center: float, step: float, n_each_side: int = 2) -> list[float]:
    return [round(center + step * i, 6) for i in range(-n_each_side, n_each_side + 1)]
