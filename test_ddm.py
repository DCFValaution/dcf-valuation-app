"""
Tests for the dividend discount model engine (ddm.py).

The engine is pure arithmetic, so it is checked three independent ways:
against values worked by hand, against the identity that a two-stage model
with equal growth rates collapses to single-stage Gordon growth, and against
the structural invariants its sensitivity table must satisfy.

Run with:  python -m pytest test_ddm.py -v
"""

import pytest

from dcf import SENSITIVITY_GROWTH_STEP, SENSITIVITY_WACC_STEP
from ddm import (DDMAssumptions, DDMInputs, PERPETUITY_MARGIN,
                 _ddm_cell_is_computable, run_ddm)


def ddm(d0=2.0, price=40.0, r=0.08, g1=0.05, n=5, g2=0.03):
    return run_ddm(DDMInputs(current_dividend=d0, current_price=price),
                   DDMAssumptions(cost_of_equity=r, dividend_growth=g1,
                                  high_growth_years=n, terminal_growth=g2))


# ---------------------------------------------------------------------------
# The arithmetic
# ---------------------------------------------------------------------------

def test_single_stage_is_gordon_growth():
    # D0 x (1 + g) / (r - g) = 2 x 1.03 / 0.05 = 41.2. Stage-one growth is
    # irrelevant when there is no stage one.
    result = ddm(d0=2.0, r=0.08, g1=0.50, n=0, g2=0.03)
    assert result.intrinsic_value_per_share == pytest.approx(41.2, abs=1e-12)
    assert result.years == []
    assert result.pv_dividends_sum == 0
    assert result.tv_pct_of_value == pytest.approx(1.0)


def test_two_stage_matches_a_hand_calculation():
    """
    D0 = 1, g1 = 10% for 2 years, r = 10%, g2 = 0:
        D1 = 1.10, PV 1.00          D2 = 1.21, PV 1.00
        TV = 1.21 x 1.00 / 0.10 = 12.10, PV = 12.10 / 1.21 = 10.00
        value = 12.00; against a price of 10, upside 20%
    """
    result = ddm(d0=1.0, price=10.0, r=0.10, g1=0.10, n=2, g2=0.0)
    assert [y.dividend for y in result.years] == pytest.approx([1.10, 1.21])
    assert [y.pv_dividend for y in result.years] == pytest.approx([1.0, 1.0])
    assert result.pv_dividends_sum == pytest.approx(2.0)
    assert result.terminal_value == pytest.approx(12.10)
    assert result.pv_terminal_value == pytest.approx(10.0)
    assert result.intrinsic_value_per_share == pytest.approx(12.0)
    assert result.upside_downside == pytest.approx(0.20)
    assert result.tv_pct_of_value == pytest.approx(10.0 / 12.0)


@pytest.mark.parametrize("n", [1, 2, 5, 10, 25])
def test_equal_growth_rates_collapse_to_single_stage(n):
    """An identity, so it checks the two-stage code without trusting any
    hand-worked figure."""
    single = ddm(d0=3.0, r=0.09, g1=0.04, n=0, g2=0.04).intrinsic_value_per_share
    two_stage = ddm(d0=3.0, r=0.09, g1=0.04, n=n, g2=0.04).intrinsic_value_per_share
    assert two_stage == pytest.approx(single, rel=1e-12)


def test_dividends_compound_through_stage_one():
    result = ddm(d0=2.0, g1=0.05, n=5)
    assert [y.period for y in result.years] == [1, 2, 3, 4, 5]
    assert [y.dividend for y in result.years] == pytest.approx(
        [2.0 * 1.05 ** t for t in range(1, 6)])


def test_faster_stage_one_growth_is_worth_more():
    assert ddm(g1=0.08).intrinsic_value_per_share > ddm(g1=0.03).intrinsic_value_per_share


def test_higher_cost_of_equity_is_worth_less():
    assert ddm(r=0.07).intrinsic_value_per_share > ddm(r=0.10).intrinsic_value_per_share


# ---------------------------------------------------------------------------
# Inputs the model cannot value
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("g2", [0.08, 0.09])
def test_growth_at_or_above_cost_of_equity_is_rejected(g2):
    with pytest.raises(ValueError, match="below the cost of equity"):
        ddm(r=0.08, g2=g2)


@pytest.mark.parametrize("d0", [0.0, -1.0])
def test_no_dividend_is_rejected(d0):
    with pytest.raises(ValueError, match="positive current dividend"):
        ddm(d0=d0)


def test_no_price_is_rejected():
    with pytest.raises(ValueError, match="share price"):
        ddm(price=0.0)


def test_negative_stage_one_length_is_rejected():
    with pytest.raises(ValueError, match="high_growth_years"):
        ddm(n=-1)


# ---------------------------------------------------------------------------
# Sensitivity table
# ---------------------------------------------------------------------------

def test_sensitivity_centre_cell_is_the_headline_value():
    # Awkward full-precision rates, like a derived cost of equity, are where a
    # rounded axis would drift off the headline figure.
    result = ddm(r=0.10634, g1=0.09037, n=5, g2=0.025)
    row, col = result.sensitivity_centre_row, result.sensitivity_centre_col
    assert result.sensitivity[row][col] == pytest.approx(
        result.intrinsic_value_per_share, rel=1e-12)
    assert result.sensitivity_costs_of_equity[row] == pytest.approx(0.10634)
    assert result.sensitivity_gs[col] == pytest.approx(0.025)


def test_sensitivity_axes_step_exactly_like_the_dcf():
    result = ddm(r=0.10, g2=0.03)
    costs, growths = result.sensitivity_costs_of_equity, result.sensitivity_gs
    assert len(costs) == len(growths) == 5
    assert all(b - a == pytest.approx(SENSITIVITY_WACC_STEP) for a, b in zip(costs, costs[1:]))
    assert all(b - a == pytest.approx(SENSITIVITY_GROWTH_STEP) for a, b in zip(growths, growths[1:]))


def test_sensitivity_is_monotonic_in_both_directions():
    grid = ddm(r=0.10, g2=0.03).sensitivity
    for row in grid:                       # more growth, more value
        assert row == sorted(row)
    for column in zip(*grid):              # higher cost of equity, less value
        assert list(column) == sorted(column, reverse=True)


# ---------------------------------------------------------------------------
# The band, and the axes that keep out of it
#
# The guard used to be `growth >= cost`, which declines only the cells where
# the perpetuity is infinite or negative. One step below that line it is
# finite and absurd - a tenth of a point of headroom gives a terminal value
# seventy times the dividend - and a single such cell takes the table's
# range and its colour scale with it. The same three points the DCF holds
# its terminal growth below its discount rate now apply here, and the axes
# turn rather than the cells emptying.
# ---------------------------------------------------------------------------

def test_a_company_with_room_on_both_sides_keeps_the_symmetric_grid():
    # 10% against 3% is seven points of headroom; the widest cell needs five.
    result = ddm(r=0.10, g2=0.03)
    assert result.sensitivity_one_sided is False
    assert (result.sensitivity_centre_row, result.sensitivity_centre_col) == (2, 2)
    assert all(v is not None for row in result.sensitivity for v in row)


def test_growth_near_the_cost_of_equity_turns_the_axes():
    # Allstate's shape: 6.71% against 2.50% is 4.21 points, and the widest
    # symmetric cell would be 2.21 - inside the band.
    result = ddm(r=0.0671, g2=0.025)
    assert result.sensitivity_one_sided is True
    assert (result.sensitivity_centre_row, result.sensitivity_centre_col) == (0, 4)
    assert all(v is not None for row in result.sensitivity for v in row), (
        "turning the axes is what keeps the table whole")
    costs, gs = result.sensitivity_costs_of_equity, result.sensitivity_gs
    assert costs == sorted(costs) and costs[0] == pytest.approx(0.0671)
    assert gs == sorted(gs) and gs[-1] == pytest.approx(0.025)
    assert result.sensitivity[0][4] == pytest.approx(
        result.intrinsic_value_per_share, rel=1e-12)


def test_every_computed_cell_uses_the_growth_its_column_names():
    """No cell may be computed at a rate other than its own header's.

    The DCF grid printed figures held at a rate its columns did not name,
    which a reader cannot see and cannot check. This asserts the
    arithmetic directly: every cell equals the model re-run at that cell's
    own two rates.
    """
    for r, g2 in ((0.10, 0.03), (0.0671, 0.025), (0.0718, 0.025),
                  (0.065, 0.025)):
        result = ddm(r=r, g2=g2)
        for i, cost in enumerate(result.sensitivity_costs_of_equity):
            for j, growth in enumerate(result.sensitivity_gs):
                value = result.sensitivity[i][j]
                if value is None:
                    continue
                again = ddm(r=cost, g2=growth)
                assert value == pytest.approx(
                    again.intrinsic_value_per_share, rel=1e-9), (
                    f"cell {i},{j} is not the model at {cost:.4%}/{growth:.4%}")


def test_no_two_growth_columns_show_the_same_figure():
    """The visible shape of a clamped grid: adjacent columns printing the
    same number because both were held at the same rate."""
    for r, g2 in ((0.10, 0.03), (0.0671, 0.025), (0.065, 0.025)):
        result = ddm(r=r, g2=g2)
        for row in result.sensitivity:
            shown = [v for v in row if v is not None]
            assert len(set(shown)) == len(shown)


def test_no_cell_is_left_inside_the_band():
    for r, g2 in ((0.10, 0.03), (0.0671, 0.025), (0.0718, 0.025)):
        result = ddm(r=r, g2=g2)
        for i, cost in enumerate(result.sensitivity_costs_of_equity):
            for j, growth in enumerate(result.sensitivity_gs):
                if result.sensitivity[i][j] is not None:
                    assert cost - growth >= PERPETUITY_MARGIN - 1e-12


def test_a_cost_of_equity_below_the_margin_still_computes_what_it_can():
    """A 2% cost of equity is less than the three-point band is wide.

    `cost - PERPETUITY_MARGIN` is then NEGATIVE, so a guard without the
    floor declines every cell including zero growth - a company whose
    perpetuity is perfectly well defined loses its whole table. The floor
    is what keeps it, and nothing else here reaches a rate low enough to
    notice the floor is gone.
    """
    assert _ddm_cell_is_computable(0.02, 0.0) is True
    assert _ddm_cell_is_computable(0.02, 0.005) is False

    result = ddm(r=0.02, g1=0.0, g2=0.0)
    assert result.sensitivity, "the grid must not empty for a low rate"
    assert any(v is not None for row in result.sensitivity for v in row)


def test_a_rate_the_growth_reaches_is_still_declined_at_the_floor():
    """With the floor in play the band no longer separates the two, so the
    original check is the only thing left standing between the grid and a
    division by zero."""
    assert _ddm_cell_is_computable(0.0, 0.0) is False
    assert _ddm_cell_is_computable(0.01, 0.02) is False

    result = ddm(r=0.02, g1=0.0, g2=0.0)
    for i, cost in enumerate(result.sensitivity_costs_of_equity):
        for j, growth in enumerate(result.sensitivity_gs):
            if growth >= cost:
                assert result.sensitivity[i][j] is None, (
                    f"cell {i},{j} divides by {cost - growth:.4f}")


def test_the_two_grids_decline_on_the_same_rule():
    """One sentence in the app describes both. If the two rules drift
    apart, the sentence is wrong about one of them."""
    from dcf import _cell_is_computable

    for cost in (0.04, 0.055, 0.0671, 0.08, 0.10):
        for growth in (0.0, 0.01, 0.025, 0.03, 0.04, 0.05):
            assert (_ddm_cell_is_computable(cost, growth)
                    == _cell_is_computable(cost, growth))


def test_a_centre_inside_the_band_leaves_no_grid_at_all():
    """Reachable only by override: the model validates that terminal growth
    stays below the cost of equity and nothing more, while every company
    that reaches it unaided has at least four points of headroom.

    A table of neighbours around a figure the perpetuity cannot speak for
    is worse than no table."""
    result = ddm(r=0.04, g1=0.03, g2=0.03)
    assert result.sensitivity == []
    assert result.sensitivity_costs_of_equity == []
    assert result.sensitivity_gs == []
    assert result.sensitivity_centre_row == -1
    assert result.sensitivity_centre_col == -1
    # The headline is still produced; only the table is withheld.
    assert result.intrinsic_value_per_share > 0


def test_the_headline_still_computes_inside_the_band():
    """The guard is about what the TABLE may show. It must not quietly
    become a refusal of the valuation itself."""
    assert ddm(r=0.04, g1=0.03, g2=0.03).intrinsic_value_per_share > 0


def test_every_real_dividend_company_keeps_its_centre():
    """Measured on production, 14 December 2026: the fourteen companies
    that reach this model run from Allstate's 4.21 points of headroom to
    Citigroup's 7.68. None has a centre inside the band, so none loses its
    grid - but unlike the DCF that is measurement rather than
    construction, because terminal growth here is a flat default that
    knows nothing about the cost of equity."""
    measured = [0.0946, 0.1005, 0.0942, 0.1018, 0.0953, 0.0928, 0.0930,
                0.0889, 0.0897, 0.0780, 0.0671, 0.0761, 0.0718, 0.0813]
    turned = 0
    for cost in measured:
        result = ddm(r=cost, g2=0.025)
        assert result.sensitivity, f"{cost:.2%} lost its grid"
        assert result.sensitivity_centre_row >= 0
        assert all(v is not None for row in result.sensitivity for v in row)
        turned += result.sensitivity_one_sided
    assert turned == 2, (
        "Allstate and Chubb are the two whose symmetric grid crosses the "
        f"band; {turned} turned")
