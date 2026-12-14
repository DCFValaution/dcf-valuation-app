"""
Offline tests for the WACC derivation guards.

These use synthetic CompanyFinancials so the bad-data paths can be exercised
deterministically - the live API will not reliably serve a company with a
beta of 90 on demand.

Run with:  python -m pytest test_wacc_fallbacks.py -v
"""

import pytest

import assumptions as A
from assumptions import DEFAULT_BETA, DEFAULT_WACC, derive_assumptions
from market_data import CompanyFinancials


def make_fin(*, beta=1.0, market_cap=1_000_000e6, interest=40e6,
             short_debt=0.0, long_debt=1_000e6, years=4) -> CompanyFinancials:
    """A minimal but internally consistent profitable company."""
    income, balance, cashflow = [], [], []
    for i in range(years):
        revenue = 10_000e6 * (1.05 ** (years - 1 - i))
        income.append({
            "fiscalYear": str(2025 - i),
            "revenue": revenue,
            "operatingIncome": revenue * 0.25,
            "incomeBeforeTax": revenue * 0.24,
            "incomeTaxExpense": revenue * 0.24 * 0.20,
            "interestExpense": interest,
            "weightedAverageShsOutDil": 1_000e6,
        })
        balance.append({
            "fiscalYear": str(2025 - i),
            "totalCurrentAssets": revenue * 0.40,
            "totalCurrentLiabilities": revenue * 0.25,
            "cashAndCashEquivalents": revenue * 0.10,
            "shortTermInvestments": 0.0,
            "totalInvestments": revenue * 0.10,
            "shortTermDebt": short_debt,
            "longTermDebt": long_debt,
        })
        cashflow.append({
            "fiscalYear": str(2025 - i),
            "depreciationAndAmortization": revenue * 0.05,
            "capitalExpenditure": -revenue * 0.04,
        })
    return CompanyFinancials(
        ticker="TEST",
        profile={"companyName": "Test Co", "beta": beta, "marketCap": market_cap,
                 "price": 100.0, "sector": "Technology", "exchange": "NASDAQ"},
        income=income, balance=balance, cashflow=cashflow,
    )


@pytest.fixture(autouse=True)
def _fixed_risk_free(monkeypatch):
    """Pin the risk-free rate so these tests do not depend on the Treasury curve."""
    monkeypatch.setattr(A, "fetch_risk_free_rate", lambda tenor="year10": (0.045, "pinned for test"))


# --- Happy path ------------------------------------------------------------

def test_wacc_is_derived_for_clean_data():
    d = derive_assumptions(make_fin())
    assert d.provenance["wacc"].source == "derived"
    assert 0.04 <= d.assumptions.wacc <= 0.20


def test_wacc_components_recorded():
    d = derive_assumptions(make_fin())
    for name in ("risk_free_rate", "equity_risk_premium", "beta", "cost_of_debt"):
        assert name in d.wacc_inputs
    assert d.diagnostics["wacc_components"]["cost_of_equity"] > 0


# --- Beta guards -----------------------------------------------------------

def test_absurd_beta_falls_back_to_the_industry():
    d = derive_assumptions(make_fin(beta=90.0))
    prov = d.wacc_inputs["beta"]
    assert prov.source == "derived (industry)"
    assert "outside plausible range" in prov.detail
    # A test ticker has no SIC code, so the whole market stands in - and
    # the detail has to say that rather than name an industry it guessed.
    assert "whole-market beta" in prov.detail


def test_missing_beta_falls_back_to_the_industry():
    d = derive_assumptions(make_fin(beta=0.0))
    prov = d.wacc_inputs["beta"]
    assert prov.source == "derived (industry)"
    assert prov.value != DEFAULT_BETA


# --- Cost-of-debt guards ---------------------------------------------------

def test_zero_interest_expense_is_skipped_not_treated_as_zero_rate():
    """The Apple case: FMP reports 0 interest against real debt."""
    d = derive_assumptions(make_fin(interest=0.0))
    prov = d.wacc_inputs["cost_of_debt"]
    assert prov.source == "default"
    assert prov.value > 0, "a 0% cost of debt would understate WACC"
    assert "no usable interest expense in any year" in prov.detail
    # And whose gap it is. Salesforce and Nike both land here, and
    # both report interest expense in their own 10-Ks.
    assert "our data source" in prov.detail
    assert "no year with usable" not in prov.detail


def test_absurd_cost_of_debt_falls_back_to_spread():
    d = derive_assumptions(make_fin(interest=900e6, long_debt=1_000e6))  # 90%
    prov = d.wacc_inputs["cost_of_debt"]
    assert prov.source == "default"
    assert "outside plausible range" in prov.detail


def test_debt_free_company_still_derives_wacc():
    d = derive_assumptions(make_fin(long_debt=0.0, short_debt=0.0, interest=0.0))
    assert d.provenance["wacc"].source == "derived"
    components = d.diagnostics["wacc_components"]
    assert components["weight_debt"] == 0.0
    assert d.assumptions.wacc == pytest.approx(components["cost_of_equity"])


# --- WACC sanity band ------------------------------------------------------

def test_absurd_wacc_falls_back_to_global_default():
    # A very high ERP pushes cost of equity past the sane ceiling.
    d = derive_assumptions(make_fin(), overrides={"equity_risk_premium": 0.90})
    assert d.assumptions.wacc == DEFAULT_WACC
    assert d.provenance["wacc"].source == "default"
    assert "outside the plausible range" in d.provenance["wacc"].detail


def test_no_market_cap_falls_back_to_price_times_shares():
    d = derive_assumptions(make_fin(market_cap=0.0))
    assert d.diagnostics["wacc_components"]["equity_value"] == pytest.approx(100.0 * 1_000e6)


# --- Overrides -------------------------------------------------------------

@pytest.mark.parametrize("name,value", [
    ("risk_free_rate", 0.03),
    ("equity_risk_premium", 0.04),
    ("beta", 1.5),
    ("cost_of_debt", 0.06),
])
def test_wacc_inputs_are_overridable(name, value):
    d = derive_assumptions(make_fin(), overrides={name: value})
    assert d.wacc_inputs[name].value == value
    assert d.wacc_inputs[name].source == "override"


def test_wacc_itself_is_overridable():
    d = derive_assumptions(make_fin(), overrides={"wacc": 0.11})
    assert d.assumptions.wacc == 0.11
    assert d.provenance["wacc"].source == "override"


# --- Sensitivity grid centring ---------------------------------------------

def test_sensitivity_grid_centres_on_derived_wacc_and_growth():
    from dcf import BaseYearData, run_dcf

    fin = make_fin()
    d = derive_assumptions(fin, overrides={"wacc": 0.1053, "terminal_growth": 0.025})
    base = BaseYearData(revenue=10_000, total_debt=1_000, cash=1_000,
                        shares=1_000, current_price=100.0)
    r = run_dcf(base, d.assumptions)

    assert r.sensitivity_waccs == [0.0953, 0.1003, 0.1053, 0.1103, 0.1153]
    assert r.sensitivity_gs == [0.015, 0.020, 0.025, 0.030, 0.035]
    # The centre cell must equal the headline valuation.
    assert r.sensitivity[2][2] == pytest.approx(r.intrinsic_value_per_share)


def test_the_cell_guard_knows_what_is_computable():
    """Gordon growth needs WACC > g, and the perpetuity needs three points
    of room. The predicate the grid is built on, tested on its own terms.

    It used to be reachable by building a degenerate centre and running the
    engine. It is not any more, and that is the point of the test below:
    with the axes adapting, a grid whose headline is valid has no
    uncomputable cell to decline. The guard stays as defence - a caller can
    hand the engine anything - so it is exercised directly instead of
    through a state the engine can no longer be talked into.
    """
    import dcf as Dcf
    from dcf import _cell_is_computable

    assert _cell_is_computable(0.09, 0.04)          # three points clear
    assert _cell_is_computable(0.07, 0.04)          # exactly three points
    assert not _cell_is_computable(0.06, 0.04)      # inside the band
    assert not _cell_is_computable(0.04, 0.04)      # g == WACC
    assert not _cell_is_computable(0.04, 0.05)      # g above WACC
    # Under the margin the floor takes over: growth of nil is still fine.
    assert _cell_is_computable(0.02, 0.0)
    assert not _cell_is_computable(0.02, 0.005)

    # With the margin stood down, Gordon growth's own requirement is the
    # only one left - and it must still be there, or g == WACC divides by
    # zero instead of being declined.
    margin = Dcf.PERPETUITY_MARGIN
    Dcf.PERPETUITY_MARGIN = 0.0
    try:
        assert _cell_is_computable(0.04, 0.039)
        assert not _cell_is_computable(0.04, 0.04)
    finally:
        Dcf.PERPETUITY_MARGIN = margin


def test_a_valid_centre_never_leaves_a_cell_the_grid_must_decline():
    """The property that replaced the blanks.

    Whatever the company, if its own case can be valued then the axes can
    be arranged so every cell can be - symmetrically where there is room,
    one-sided where there is not. A blank in a real valuation would mean
    this broke.
    """
    from dcf import PERPETUITY_MARGIN, _cell_is_computable, _sensitivity_axes

    checked = 0
    for wacc in (0.02, 0.035, 0.045, 0.06, 0.07, 0.09, 0.12, 0.15, 0.30):
        # The highest growth the derivation would ever hand this WACC.
        for growth in (0.0, max(wacc - PERPETUITY_MARGIN, 0.0)):
            if not _cell_is_computable(wacc, growth):
                continue
            waccs, gs, row, col, one_sided = _sensitivity_axes(wacc, growth)
            assert waccs[row] == wacc and gs[col] == growth, (
                f"wacc={wacc}: the centre indices must point at the "
                f"company's own case")
            for w in waccs:
                for g in gs:
                    assert _cell_is_computable(w, g), (
                        f"wacc={wacc} growth={growth}: cell ({w:.3%}, "
                        f"{g:.3%}) cannot be computed, so the grid would "
                        f"have to decline it")
            checked += 1
    assert checked >= 10, "the sweep should have covered more than a corner"


def test_a_derived_centre_never_produces_a_clamped_grid():
    """What the three-point margin bought, beyond the headline.

    This test used to assert that every cell of the grid is DEFINED. That
    was the wrong promise, and it held only because the grid was computing
    cells it had no business computing: a cell whose growth sits inside the
    three-point band was built at the rate the backstop held it to, not at
    the rate its own column header names. The table looked complete and
    part of it was not true.

    The promise now is the one worth keeping: no cell is ever computed at a
    growth rate other than its own. Cells inside the band are declined and
    render as blanks, like cells where growth reaches the discount rate.

    That is a visible change. A company's derived growth is the lowest of
    the risk-free rate, long-run nominal growth and WACC less three points,
    so for any company with a WACC under about 9% the centre sits at or near
    the band's edge and the grid's own excursions cross it. Measured over 47
    large caps, 33 now show blank cells and 23 of those blank 10 to 12 of
    their 25. Those cells were previously filled with figures computed at a
    different growth rate from the one written above them.
    """
    import assumptions as A
    from dcf import BaseYearData, PERPETUITY_MARGIN, _perpetuity_growth, run_dcf

    assert PERPETUITY_MARGIN <= A.TERMINAL_GROWTH_SAFETY_MARGIN, (
        "the derivation must not hand the grid a centre the grid declines")

    base = BaseYearData(revenue=10_000, total_debt=1_000, cash=1_000,
                        shares=1_000, current_price=100.0)
    for wacc in (0.045, 0.06, 0.09, 0.15):
        d = derive_assumptions(make_fin(), overrides={"wacc": wacc})
        r = run_dcf(base, d.assumptions)

        for i, w in enumerate(r.sensitivity_waccs):
            for j, g in enumerate(r.sensitivity_gs):
                if r.sensitivity[i][j] is None:
                    continue
                assert _perpetuity_growth(g, w) == g, (
                    f"wacc={wacc}: cell ({w:.3%}, {g:.3%}) was computed at a "
                    f"held rate, not the one its column names")

        # The centre is the headline figure and may never be declined,
        # whatever else the band takes: the app drops a grid whose centre is
        # empty, so the table would vanish with nothing to say why.
        centre = r.sensitivity[len(r.sensitivity) // 2][
            len(r.sensitivity[0]) // 2]
        assert centre is not None, f"wacc={wacc}: the centre cell was declined"


def test_unknown_override_is_rejected_and_lists_valid_names():
    with pytest.raises(ValueError) as excinfo:
        derive_assumptions(make_fin(), overrides={"bogus": 1})
    assert "bogus" in str(excinfo.value)
    assert "risk_free_rate" in str(excinfo.value)
