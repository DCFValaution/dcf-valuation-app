"""Tests that the DCF engine reproduces the AAPL_DCF_Model.xlsx figures exactly."""

import pytest
from dcf import BaseYearData, Assumptions, run_dcf

# --- Apple FY2025 actuals & market data (from spreadsheet) ---
AAPL_BASE = BaseYearData(
    revenue=416_161,
    total_debt=98_657,
    cash=132_420,
    shares=14_773.3,
    current_price=296.42,
)

AAPL_ASSUMPTIONS = Assumptions(
    revenue_growth=0.06,
    operating_margin=0.32,
    tax_rate=0.16,
    da_pct=0.028,
    capex_pct=0.031,
    nwc_pct=0.03,
    wacc=0.085,
    terminal_growth=0.03,
    projection_years=5,
)

# Tolerance: $0.01 per share is sufficient given the spreadsheet uses rounded intermediates
SHARE_PRICE_TOL = 0.01


@pytest.fixture(scope="module")
def result():
    return run_dcf(AAPL_BASE, AAPL_ASSUMPTIONS)


# ---------------------------------------------------------------------------
# Revenue projection
# ---------------------------------------------------------------------------

def test_revenue_year1(result):
    assert abs(result.years[0].revenue - 441_131) < 1

def test_revenue_year5(result):
    assert abs(result.years[4].revenue - 556_917) < 1


# ---------------------------------------------------------------------------
# UFCF line items (Year 1)
# ---------------------------------------------------------------------------

def test_ebit_year1(result):
    assert abs(result.years[0].ebit - 141_162) < 1

def test_nopat_year1(result):
    assert abs(result.years[0].nopat - 118_576) < 1

def test_ufcf_year1(result):
    assert abs(result.years[0].ufcf - 116_503) < 1

def test_ufcf_year5(result):
    assert abs(result.years[4].ufcf - 147_083) < 1


# ---------------------------------------------------------------------------
# Discounting
# ---------------------------------------------------------------------------

def test_discount_factor_year1(result):
    assert abs(result.years[0].discount_factor - 0.922) < 0.001

def test_pv_ufcf_year1(result):
    assert abs(result.years[0].pv_ufcf - 107_376) < 1

def test_pv_ufcf_sum(result):
    assert abs(result.pv_ufcf_sum - 512_705) < 1


# ---------------------------------------------------------------------------
# Terminal value
# ---------------------------------------------------------------------------

def test_terminal_value(result):
    assert abs(result.terminal_value - 2_754_462) < 1

def test_pv_terminal_value(result):
    assert abs(result.pv_terminal_value - 1_831_842) < 1


# ---------------------------------------------------------------------------
# Enterprise & equity value
# ---------------------------------------------------------------------------

def test_enterprise_value(result):
    assert abs(result.enterprise_value - 2_344_547) < 1

def test_equity_value(result):
    assert abs(result.equity_value - 2_378_310) < 1

def test_intrinsic_value_per_share(result):
    assert abs(result.intrinsic_value_per_share - 160.99) <= SHARE_PRICE_TOL

def test_upside_downside(result):
    # -45.7% implied downside
    assert abs(result.upside_downside - (-0.457)) < 0.001

def test_tv_pct_of_ev(result):
    assert abs(result.tv_pct_of_ev - 0.781) < 0.001


# ---------------------------------------------------------------------------
# Sensitivity table  (WACC rows x g columns)
# Spreadsheet values: rows 7.5%→9.5%, cols 2.0%→4.0%
# ---------------------------------------------------------------------------

EXPECTED_SENSITIVITY = [
    [166.57, 180.12, 196.69, 217.40, 244.02],  # WACC 7.5%
    [152.66, 163.75, 177.05, 193.31, 213.64],  # WACC 8.0%
    [140.89, 150.10, 160.99, 174.05, 190.01],  # WACC 8.5%
    [130.81, 138.56, 147.60, 158.29, 171.11],  # WACC 9.0%
    [122.08, 128.67, 136.28, 145.16, 155.65],  # WACC 9.5%
]

def test_sensitivity_shape(result):
    assert len(result.sensitivity) == 5
    assert all(len(row) == 5 for row in result.sensitivity)

def test_sensitivity_values(result):
    for i, row in enumerate(EXPECTED_SENSITIVITY):
        for j, expected in enumerate(row):
            actual = result.sensitivity[i][j]
            assert abs(actual - expected) <= SHARE_PRICE_TOL, (
                f"Sensitivity mismatch at WACC={result.sensitivity_waccs[i]:.1%}, "
                f"g={result.sensitivity_gs[j]:.1%}: "
                f"expected {expected}, got {actual:.2f}"
            )


# ---------------------------------------------------------------------------
# A horizon the user chose
#
# The projection length is a slider between 5 and 10 years, so the model's
# shape is an input rather than a constant. These rebuild the whole thing from
# the definition at each length instead of comparing against a stored answer,
# so a horizon that silently kept projecting five years - or attached the
# terminal value to the wrong year - fails here.
# ---------------------------------------------------------------------------

HORIZONS = [5, 6, 7, 8, 9, 10]


def _at(years: int):
    return run_dcf(AAPL_BASE, Assumptions(
        revenue_growth=AAPL_ASSUMPTIONS.revenue_growth,
        operating_margin=AAPL_ASSUMPTIONS.operating_margin,
        tax_rate=AAPL_ASSUMPTIONS.tax_rate,
        da_pct=AAPL_ASSUMPTIONS.da_pct,
        capex_pct=AAPL_ASSUMPTIONS.capex_pct,
        nwc_pct=AAPL_ASSUMPTIONS.nwc_pct,
        wacc=AAPL_ASSUMPTIONS.wacc,
        terminal_growth=AAPL_ASSUMPTIONS.terminal_growth,
        projection_years=years,
    ))


@pytest.mark.parametrize("years", HORIZONS)
def test_the_projection_runs_for_the_length_asked_for(years):
    r = _at(years)
    assert len(r.years) == years
    assert [y.period for y in r.years] == list(range(1, years + 1))


@pytest.mark.parametrize("years", HORIZONS)
def test_revenue_compounds_across_the_whole_horizon(years):
    r = _at(years)
    g = AAPL_ASSUMPTIONS.revenue_growth
    for y in r.years:
        assert y.revenue == pytest.approx(
            AAPL_BASE.revenue * (1 + g) ** y.period, rel=1e-12)


@pytest.mark.parametrize("years", HORIZONS)
def test_each_year_is_discounted_by_its_own_period(years):
    r = _at(years)
    w = AAPL_ASSUMPTIONS.wacc
    for y in r.years:
        assert y.discount_factor == pytest.approx(1 / (1 + w) ** y.period, rel=1e-12)
        assert y.pv_ufcf == pytest.approx(y.ufcf * y.discount_factor, rel=1e-12)


@pytest.mark.parametrize("years", HORIZONS)
def test_the_terminal_value_grows_the_final_year_and_discounts_from_it(years):
    r = _at(years)
    last = r.years[-1]
    assert last.period == years
    g, w = AAPL_ASSUMPTIONS.terminal_growth, AAPL_ASSUMPTIONS.wacc
    assert r.terminal_value == pytest.approx(last.ufcf * (1 + g) / (w - g), rel=1e-12)
    assert r.pv_terminal_value == pytest.approx(
        r.terminal_value * last.discount_factor, rel=1e-12)


@pytest.mark.parametrize("years", HORIZONS)
def test_the_bridge_and_the_headline_recompute_at_any_length(years):
    r = _at(years)
    assert r.pv_ufcf_sum == pytest.approx(sum(y.pv_ufcf for y in r.years), rel=1e-12)
    assert r.enterprise_value == pytest.approx(
        r.pv_ufcf_sum + r.pv_terminal_value, rel=1e-12)
    assert r.equity_value == pytest.approx(
        r.enterprise_value + AAPL_BASE.cash - AAPL_BASE.total_debt, rel=1e-12)
    assert r.intrinsic_value_per_share == pytest.approx(
        r.equity_value / AAPL_BASE.shares, rel=1e-12)


@pytest.mark.parametrize("years", HORIZONS)
def test_the_sensitivity_grid_is_built_at_the_same_horizon(years):
    """Its centre cell is the headline, which is only true if every cell was
    computed over the same number of years as the model above it."""
    r = _at(years)
    centre = len(r.sensitivity) // 2
    assert r.sensitivity[centre][centre] == pytest.approx(
        r.intrinsic_value_per_share, rel=1e-6)


def test_a_longer_horizon_leans_less_on_the_terminal_value():
    """The reason for offering the slider at all: more of the answer comes
    from cash flows that were actually forecast."""
    five, ten = _at(5), _at(10)
    assert ten.tv_pct_of_ev < five.tv_pct_of_ev


def test_five_years_is_unchanged_by_the_horizon_being_adjustable():
    """The default must still produce exactly what it always produced."""
    assert _at(5).intrinsic_value_per_share == pytest.approx(
        run_dcf(AAPL_BASE, AAPL_ASSUMPTIONS).intrinsic_value_per_share, rel=1e-12)


# ---------------------------------------------------------------------------
# The optional growth fade
#
# A flat rate to the final year and then a perpetuity at a much lower one puts
# a cliff in the middle of the model: 18% in year five, 2.5% forever after.
# The fade removes it by holding the starting rate and then gliding to the
# terminal one, arriving exactly at the last projected year.
#
# It is opt-in, and the first test here is the one that matters most: with it
# off, nothing about the model may move.
# ---------------------------------------------------------------------------

from dcf import FADE_EXPONENTIAL, FADE_LINEAR, growth_path  # noqa: E402


def _faded(**kw):
    fields = {f: getattr(AAPL_ASSUMPTIONS, f) for f in (
        "revenue_growth", "operating_margin", "tax_rate", "da_pct",
        "capex_pct", "nwc_pct", "wacc", "terminal_growth", "projection_years")}
    fields.update(kw)
    return Assumptions(**fields)


def test_with_the_fade_off_every_year_grows_at_the_one_rate():
    """The flat projection, unchanged and still the default."""
    a = _faded()
    assert a.fade_enabled is False
    assert growth_path(a) == [a.revenue_growth] * a.projection_years


def test_with_the_fade_off_the_whole_result_is_what_it_always_was():
    """The regression that matters: turning a feature on by accident, or
    changing the arithmetic while adding it, must fail here."""
    plain = run_dcf(AAPL_BASE, AAPL_ASSUMPTIONS)
    explicit_off = run_dcf(AAPL_BASE, _faded(fade_enabled=False))
    for field in ("intrinsic_value_per_share", "pv_ufcf_sum", "terminal_value",
                  "pv_terminal_value", "enterprise_value", "equity_value",
                  "tv_pct_of_ev"):
        assert repr(getattr(plain, field)) == repr(getattr(explicit_off, field)), field
    assert [repr(y.revenue) for y in plain.years] == \
           [repr(y.revenue) for y in explicit_off.years]


@pytest.mark.parametrize("pattern", [FADE_LINEAR, FADE_EXPONENTIAL])
def test_the_rate_holds_flat_and_then_glides(pattern):
    a = _faded(revenue_growth=0.18, terminal_growth=0.025, projection_years=10,
               fade_enabled=True, fade_start_year=3, fade_pattern=pattern)
    path = growth_path(a)

    assert len(path) == 10
    assert path[:3] == [0.18, 0.18, 0.18], "held at the starting rate"
    assert path[-1] == 0.025, "and arrives exactly at the terminal rate"
    # Monotonically down in between, with no step back up.
    glide = path[2:]
    assert all(b <= a_ for a_, b in zip(glide, glide[1:]))


def test_the_last_year_is_the_terminal_rate_to_the_bit():
    """Not approximately: the perpetuity starts from this rate, and daylight
    between them is a seam in the model."""
    for pattern in (FADE_LINEAR, FADE_EXPONENTIAL):
        for years in (5, 7, 10):
            for start in (3, 1, years - 1):
                a = _faded(revenue_growth=0.20, terminal_growth=0.025,
                           projection_years=years, fade_enabled=True,
                           fade_start_year=start, fade_pattern=pattern)
                assert growth_path(a)[-1] == 0.025, (pattern, years, start)


def test_exponential_falls_faster_at_first_than_linear():
    """Which is the point of offering it: decay, rather than a managed glide."""
    kw = dict(revenue_growth=0.18, terminal_growth=0.025, projection_years=10,
              fade_enabled=True, fade_start_year=3)
    lin = growth_path(_faded(fade_pattern=FADE_LINEAR, **kw))
    exp = growth_path(_faded(fade_pattern=FADE_EXPONENTIAL, **kw))
    assert exp[3] < lin[3]
    assert exp[-1] == lin[-1] == 0.025


def test_exponential_falls_back_to_linear_where_a_ratio_has_no_meaning():
    """A constant factor needs both ends positive. Rather than invent one, the
    straight line is used - and the result is still a real fade."""
    a = _faded(revenue_growth=0.0, terminal_growth=0.025, projection_years=6,
               fade_enabled=True, fade_start_year=2,
               fade_pattern=FADE_EXPONENTIAL)
    straight = _faded(revenue_growth=0.0, terminal_growth=0.025,
                      projection_years=6, fade_enabled=True,
                      fade_start_year=2, fade_pattern=FADE_LINEAR)
    assert growth_path(a) == growth_path(straight)


@pytest.mark.parametrize("start_year", [5, 6, 20])
def test_a_fade_with_nowhere_to_run_is_simply_flat(start_year):
    """Starting at or after the final year is not an error; it is the flat
    projection asked for a different way."""
    a = _faded(projection_years=5, fade_enabled=True, fade_start_year=start_year)
    assert growth_path(a) == [a.revenue_growth] * 5
    assert run_dcf(AAPL_BASE, a).intrinsic_value_per_share == pytest.approx(
        run_dcf(AAPL_BASE, AAPL_ASSUMPTIONS).intrinsic_value_per_share)


def test_a_starting_rate_below_terminal_rises_rather_than_failing():
    """Apple's derived growth is below the terminal rate, so its 'fade' goes
    up. Allowed, and still lands on the terminal rate."""
    a = _faded(revenue_growth=0.01, terminal_growth=0.025, projection_years=6,
               fade_enabled=True, fade_start_year=2)
    path = growth_path(a)
    assert path[0] == 0.01
    assert path[-1] == 0.025
    assert all(b >= x for x, b in zip(path, path[1:]))


def test_the_projection_actually_uses_the_faded_rates():
    a = _faded(revenue_growth=0.18, terminal_growth=0.025, projection_years=10,
               fade_enabled=True, fade_start_year=3)
    r = run_dcf(AAPL_BASE, a)
    path = growth_path(a)
    assert [y.revenue_growth for y in r.years] == path
    previous = AAPL_BASE.revenue
    for year, rate in zip(r.years, path):
        assert year.revenue == pytest.approx(previous * (1 + rate), rel=1e-12)
        previous = year.revenue


def test_fading_lowers_the_value_of_a_fast_grower():
    """The sanity check on the whole idea: growth that decays is worth less
    than growth held flat to the cliff edge."""
    kw = dict(revenue_growth=0.18, terminal_growth=0.025, projection_years=10)
    flat = run_dcf(AAPL_BASE, _faded(**kw))
    faded = run_dcf(AAPL_BASE, _faded(fade_enabled=True, fade_start_year=3, **kw))
    assert faded.intrinsic_value_per_share < flat.intrinsic_value_per_share
    assert faded.tv_pct_of_ev < flat.tv_pct_of_ev


# ---------------------------------------------------------------------------
# The sensitivity grid may not show a figure computed at a rate other than
# the one its column names.
#
# The grid used to guard only `g >= wacc`, which left a band three points
# wide where _perpetuity_growth held the rate down and the cell was computed
# at the held rate instead. Two columns then printed the SAME number under
# different headers - a table whose whole purpose is to show that the figure
# moves, reporting that it does not.
# ---------------------------------------------------------------------------

from dataclasses import replace as _replace

from dcf import PERPETUITY_MARGIN, _perpetuity_growth
import assumptions as _A


def _grid_at(wacc: float, growth: float):
    return run_dcf(AAPL_BASE,
                   _replace(AAPL_ASSUMPTIONS, wacc=wacc, terminal_growth=growth))


@pytest.mark.parametrize("wacc,growth", [
    (0.085, 0.030),   # the golden case: nothing near the band
    (0.070, 0.040),   # growth sitting exactly on its own ceiling
    (0.060, 0.030),   # ditto, lower down
    (0.035, 0.005),   # a WACC low enough that the band covers most of it
    (0.020, 0.000),   # a WACC BELOW the margin, where the floor does the work
])
def test_every_computed_cell_uses_the_growth_its_column_names(wacc, growth):
    r = _grid_at(wacc, growth)
    for i, w in enumerate(r.sensitivity_waccs):
        for j, g in enumerate(r.sensitivity_gs):
            if r.sensitivity[i][j] is None:
                continue
            assert _perpetuity_growth(g, w) == g, (
                f"cell ({w:.3%}, {g:.3%}) was computed at a held rate, not "
                f"at the rate its column header names")


@pytest.mark.parametrize("wacc,growth", [
    (0.085, 0.030), (0.070, 0.040), (0.060, 0.030), (0.035, 0.005),
    (0.020, 0.000),
])
def test_no_two_growth_columns_show_the_same_figure(wacc, growth):
    """The clamped-duplicate check.

    Within one WACC row, a higher terminal growth is worth strictly more.
    Two equal figures in different columns can only mean both were computed
    at the same held rate.
    """
    r = _grid_at(wacc, growth)
    for w, row in zip(r.sensitivity_waccs, r.sensitivity):
        shown = [(g, c) for g, c in zip(r.sensitivity_gs, row) if c is not None]
        values = [c for _, c in shown]
        assert len(values) == len(set(values)), (
            f"WACC row {w:.3%} repeats a figure across growth columns: "
            f"{[(f'{g:.2%}', c) for g, c in shown]}")
        # And strictly increasing, which is the same statement with a
        # direction: a clamp would flatten the row, not reverse it.
        assert values == sorted(values), (
            f"WACC row {w:.3%} is not increasing in terminal growth")


def test_growth_at_its_ceiling_turns_the_axes_rather_than_emptying_the_grid():
    """The case that decides the shape of the table.

    A company whose terminal growth sits at WACC less three points has no
    room above it. Walking growth up and WACC down from there crosses into
    the band at once. Blanking those cells is honest and costs most of the
    table; computing them is dishonest and costs nothing visible, which is
    what used to happen. So the axes turn: growth steps down, WACC steps
    up, and every cell is computable at the rate its own column names.
    """
    r = _grid_at(0.070, 0.040)

    assert r.sensitivity_one_sided is True
    assert all(c is not None for row in r.sensitivity for c in row), (
        "turning the axes is meant to keep the whole table")

    # Growth runs down from the company's own rate, WACC up from it.
    assert r.sensitivity_gs[-1] == pytest.approx(0.040)
    assert r.sensitivity_gs == sorted(r.sensitivity_gs)
    assert max(r.sensitivity_gs) == pytest.approx(0.040)
    assert r.sensitivity_waccs[0] == pytest.approx(0.070)
    assert r.sensitivity_waccs == sorted(r.sensitivity_waccs)
    assert min(r.sensitivity_waccs) == pytest.approx(0.070)

    # The company's own case is the corner where the two axes run closest,
    # and it still carries the headline figure.
    assert (r.sensitivity_centre_row, r.sensitivity_centre_col) == (0, 4)
    centre = r.sensitivity[r.sensitivity_centre_row][r.sensitivity_centre_col]
    assert centre == pytest.approx(r.intrinsic_value_per_share, abs=1e-9)


def test_a_company_with_room_on_both_sides_keeps_the_symmetric_grid():
    """Turning the axes costs the reader the optimistic quadrant, so it
    happens only where the alternative is a half-empty table."""
    r = _grid_at(0.120, 0.030)

    assert r.sensitivity_one_sided is False
    assert all(c is not None for row in r.sensitivity for c in row)
    assert (r.sensitivity_centre_row, r.sensitivity_centre_col) == (2, 2)
    assert r.sensitivity_waccs[2] == pytest.approx(0.120)
    assert r.sensitivity_gs[2] == pytest.approx(0.030)
    # It really does straddle: a lower discount rate and a faster perpetuity
    # are both on the table here.
    assert min(r.sensitivity_waccs) < 0.120 < max(r.sensitivity_waccs)
    assert min(r.sensitivity_gs) < 0.030 < max(r.sensitivity_gs)
    centre = r.sensitivity[2][2]
    assert centre == pytest.approx(r.intrinsic_value_per_share, abs=1e-9)


def test_building_a_grid_logs_no_backstop_warning(caplog):
    """The backstop says 'something upstream let it through'. The grid WAS
    the something; now that it guards properly the warning must be silent,
    or it goes back to crying wolf."""
    with caplog.at_level("WARNING", logger="dcf"):
        for wacc, growth in ((0.085, 0.030), (0.070, 0.040), (0.060, 0.030)):
            _grid_at(wacc, growth)
    held = [r for r in caplog.records if "let it through" in r.getMessage()]
    assert not held, (
        f"{len(held)} backstop warnings from building sensitivity grids: "
        f"{[r.getMessage() for r in held[:3]]}")


def test_the_centre_cell_can_never_be_blanked_by_the_band():
    """Two constants, two modules, one meaning.

    The grid blanks a cell when growth is within PERPETUITY_MARGIN of that
    cell's WACC; the derivation caps growth at WACC less
    TERMINAL_GROWTH_SAFETY_MARGIN. If the second were ever the looser of the
    two, the centre cell would blank - and a grid with no centre is dropped
    whole, so the table would vanish from the screen with nothing to say why.
    """
    assert _A.TERMINAL_GROWTH_SAFETY_MARGIN >= PERPETUITY_MARGIN


def test_a_wacc_below_the_margin_still_computes_the_cells_it_can():
    """The floor under `wacc - PERPETUITY_MARGIN`, which is not decoration.

    For a company whose cost of capital is under three points that
    subtraction is negative, and comparing against the raw figure would
    blank every cell in the row - including growth of zero, which the
    perpetuity handles perfectly well and which the ceiling has already
    held it to. The floor is what keeps those cells on the table.
    """
    r = _grid_at(0.020, 0.000)
    low = min(range(len(r.sensitivity_waccs)), key=lambda i: r.sensitivity_waccs[i])
    row = r.sensitivity[low]
    computed = [(g, c) for g, c in zip(r.sensitivity_gs, row) if c is not None]
    assert computed, (
        f"WACC row {r.sensitivity_waccs[low]:.3%} blanked every cell; a "
        f"non-positive terminal growth is computable at any discount rate")
    assert all(g <= 0.0 for g, _ in computed), (
        "a WACC under the margin may only compute non-positive growth")


def test_a_three_phase_company_is_guarded_too():
    """The shape where a clamped cell does NOT look like a duplicate.

    Terminal growth feeds the projection for a three-phase company - it is
    where the decay path lands - as well as the perpetuity. So when the
    backstop held the perpetuity down, the projected years still moved with
    the column header and each cell came back a different number. The cell
    was not a visible duplicate; it was a projection at the growth rate its
    header named bolted to a terminal value at a rate it did not, which is
    harder to spot and no more true. Most mature large caps take this path.
    """
    three_phase = _replace(
        AAPL_ASSUMPTIONS,
        year_one_growth=0.04,
        years_two_to_five_growth=0.03,
        projection_years=10,
        wacc=0.060,
        terminal_growth=0.030,
    )
    r = run_dcf(AAPL_BASE, three_phase)

    moved = False
    for i, w in enumerate(r.sensitivity_waccs):
        for j, g in enumerate(r.sensitivity_gs):
            if r.sensitivity[i][j] is None:
                continue
            assert _perpetuity_growth(g, w) == g, (
                f"cell ({w:.3%}, {g:.3%}) projects at {g:.3%} but discounts "
                f"its perpetuity at {_perpetuity_growth(g, w):.3%}")
        row = [c for c in r.sensitivity[i] if c is not None]
        if len(row) > 1 and len(set(row)) > 1:
            moved = True
    assert moved, "the grid should still vary where it is defined"
