import pytest

from valuation.dcf import DCFError, DCFInputs, run_dcf, sensitivity, steps_around

BASE = DCFInputs(base_fcf=100, growth_rate=0.10, discount_rate=0.10, terminal_growth=0.02,
                 cash=50, debt=150, shares=10)


def test_hand_calculated_example():
    r = run_dcf(BASE)
    # With growth = discount rate, every year's present value equals 100.
    assert [round(x.present_value, 9) for x in r.rows] == [100.0] * 5
    fcf5 = 100 * 1.1 ** 5
    tv = fcf5 * 1.02 / (0.10 - 0.02)
    assert r.terminal_value == pytest.approx(tv)
    assert r.pv_terminal_value == pytest.approx(tv / 1.1 ** 5)  # = 100 * 1.02 / 0.08 = 1275
    assert r.pv_terminal_value == pytest.approx(1275)
    assert r.enterprise_value == pytest.approx(1775)
    assert r.equity_value == pytest.approx(1775 + 50 - 150)
    assert r.value_per_share == pytest.approx(167.5)
    assert r.terminal_share_of_ev == pytest.approx(1275 / 1775)


def test_terminal_growth_must_be_below_discount_rate():
    with pytest.raises(DCFError):
        run_dcf(DCFInputs(100, 0.05, 0.03, 0.03, 0, 0, 1))


def test_shares_must_be_positive():
    with pytest.raises(DCFError):
        run_dcf(DCFInputs(100, 0.05, 0.09, 0.02, 0, 0, 0))


def test_sensitivity_grid_shape_and_center_matches():
    rates = steps_around(0.10, 0.01)
    tgs = steps_around(0.02, 0.005)
    grid = sensitivity(BASE, rates, tgs)
    assert len(grid) == 5 and all(len(row) == 5 for row in grid)
    assert grid[2][2] == pytest.approx(run_dcf(BASE).value_per_share)
    # Higher discount rate -> lower value; higher terminal growth -> higher value
    assert grid[0][2] > grid[2][2] > grid[4][2]
    assert grid[2][0] < grid[2][2] < grid[2][4]


def test_sensitivity_marks_impossible_cells():
    grid = sensitivity(BASE, [0.02, 0.10], [0.02, 0.03])
    assert grid[0] == [None, None]
    assert grid[1][0] is not None


def test_steps_around():
    assert steps_around(0.09, 0.01) == [0.07, 0.08, 0.09, 0.10, 0.11]
