"""The three limits on long-run growth, and which one binds.

The ceiling used to be the lower of the risk-free rate and WACC less 1.5
points. At a 5.07% ten-year that let every company compound at 5.07% in
perpetuity - above the 4.0% the Fed projects for long-run US nominal growth,
and above the 3.2% it projects for the policy rate itself. A company growing
faster than its economy forever eventually becomes the economy, so the
figure was indefensible regardless of how much room sat under WACC.

The 1.5-point margin had its own problem. The Gordon denominator is
(WACC - g), and the low-beta names were clearing it by a point and a half
or less - Exxon 1.64, Johnson & Johnson 1.68 - while the terminal value was
over nine tenths of the answer. A half-point error in WACC moved the result
by about a fifth. Those companies came out at 1.5 to 2.2 times their market
price.

So: the lowest of the risk-free rate, long-run nominal growth, and WACC less
three points. The first two are observed figures with sources; the third is
a modelling judgement, and says so wherever it appears.

Run with:  python -m pytest test_terminal_growth_ceiling.py -v
"""

from datetime import date, timedelta

import re

import pytest

import assumptions as A
from assumptions import (LONG_RUN_GROWTH_AS_OF, LONG_RUN_NOMINAL_GROWTH,
                         SEP_GRACE_DAYS, SEP_NEXT_DUE,
                         TERMINAL_GROWTH_SAFETY_MARGIN,
                         derive_assumptions, terminal_growth_ceiling)
from market_data import CompanyFinancials


def make_fin(beta=1.0, t_statistic=6.0) -> CompanyFinancials:
    """These tests are about the terminal-growth ceiling, so the beta is
    measured well: a noisy one would be replaced by the industry's and the
    low-beta cases below would never happen."""
    income, balance, cashflow = [], [], []
    for i in range(3):
        revenue = 10_000e6 * (1.05 ** (2 - i))
        income.append({
            "fiscalYear": str(2025 - i), "revenue": revenue,
            "operatingIncome": revenue * 0.25,
            "incomeBeforeTax": revenue * 0.24,
            "incomeTaxExpense": revenue * 0.24 * 0.21,
            "effectiveTaxRate": 0.21, "interestExpense": 40e6,
            "weightedAverageShsOutDil": 1_000e6,
        })
        balance.append({
            "fiscalYear": str(2025 - i),
            "totalCurrentAssets": revenue * 0.40,
            "totalCurrentLiabilities": revenue * 0.25,
            "cashAndCashEquivalents": revenue * 0.10,
            "shortTermInvestments": 0.0, "totalInvestments": revenue * 0.10,
            "shortTermDebt": 0.0, "longTermDebt": 1_000e6,
        })
        cashflow.append({
            "fiscalYear": str(2025 - i),
            "depreciationAndAmortization": revenue * 0.05,
            "capitalExpenditure": -revenue * 0.04,
        })
    return CompanyFinancials(
        ticker="TEST",
        profile={"companyName": "Test Co", "beta": beta,
                 "betaTStatistic": t_statistic,
                 "betaStdError": (abs(beta / t_statistic)
                                  if t_statistic else 0.0),
                 "marketCap": 1_000_000e6,
                 "price": 100.0, "sector": "Technology", "exchange": "NASDAQ"},
        income=income, balance=balance, cashflow=cashflow,
    )


@pytest.fixture(autouse=True)
def _fixed_risk_free(monkeypatch):
    monkeypatch.setattr(A, "fetch_risk_free_rate",
                        lambda tenor="year10": (0.0507, "pinned for test"))


# --- Which limit binds ------------------------------------------------

class TestTheThreeLimits:
    def test_the_rate_binds_when_it_is_the_lowest(self):
        assert terminal_growth_ceiling(0.030, 0.12) == pytest.approx(0.030)

    def test_long_run_growth_binds_at_todays_rates(self):
        """A 5.07% ten-year against 4.0% long-run growth: the economy is
        what holds the figure down, for any company with room under WACC."""
        assert terminal_growth_ceiling(0.0507, 0.1335) == pytest.approx(
            LONG_RUN_NOMINAL_GROWTH)

    def test_the_discount_rate_binds_for_a_low_wacc_company(self):
        """Coca-Cola's 6.82% leaves less than four points above the margin."""
        assert terminal_growth_ceiling(0.0507, 0.0682) == pytest.approx(
            0.0682 - TERMINAL_GROWTH_SAFETY_MARGIN)

    def test_it_is_always_the_lowest_of_the_three(self):
        for rf in (0.0, 0.02, 0.0507, 0.12):
            for wacc in (0.04, 0.0682, 0.10, 0.1335, 0.25):
                assert terminal_growth_ceiling(rf, wacc) == pytest.approx(
                    min(rf, LONG_RUN_NOMINAL_GROWTH,
                        wacc - TERMINAL_GROWTH_SAFETY_MARGIN))

    def test_the_margin_is_three_points(self):
        assert TERMINAL_GROWTH_SAFETY_MARGIN == pytest.approx(0.030)

    def test_the_spread_under_wacc_is_never_less_than_the_margin(self):
        for beta in (0.15, 0.3, 0.5, 1.0, 1.5, 2.5, 4.0):
            a = derive_assumptions(make_fin(beta=beta)).assumptions
            assert a.wacc - a.terminal_growth >= TERMINAL_GROWTH_SAFETY_MARGIN - 1e-9, \
                f"beta={beta}"


# --- The provenance says which --------------------------------------

class TestItSaysWhichLimitBound:
    def _prov(self, beta):
        d = derive_assumptions(make_fin(beta=beta))
        return d.provenance["terminal_growth"], d.diagnostics

    def test_a_high_beta_company_is_held_by_the_economy(self):
        prov, diag = self._prov(2.5)
        assert diag["terminal_growth_binding"] == "long_run_growth"
        assert "outgrows its own economy" in prov.detail
        # Named as the Fed names it, not by the acronym of the report
        # it appears in, which meant nothing to a reader.
        assert "the Fed's long-run projections" in prov.detail
        assert "SEP" not in prov.detail

    def test_a_low_beta_company_is_held_by_its_discount_rate(self):
        prov, diag = self._prov(0.15)
        assert diag["terminal_growth_binding"] == "wacc_margin"
        assert "3 percentage points below this company" in prov.detail, (
            "points, not percent: 'held 3% below' reads as a relative cut")

    def test_the_judgement_is_named_as_one(self):
        """The three-point spread is not a published standard and the
        provenance must not imply it is."""
        prov, _ = self._prov(0.15)
        assert "modelling judgement" in prov.detail
        assert "rather than a published standard" in prov.detail

    def test_the_observed_figures_carry_their_source(self):
        """The decomposition reaches the reader through the provenance.

        That the two halves add up to the constant is checked in
        TestTheProjectionsGoStale; this only checks they survive the
        journey into the text a reader actually sees.
        """
        prov, _ = self._prov(2.5)
        assert "2.2% real GDP" in prov.detail
        assert "2.0% PCE inflation" in prov.detail

    def test_the_rate_path_names_the_treasury(self, monkeypatch):
        monkeypatch.setattr(A, "fetch_risk_free_rate",
                            lambda tenor="year10": (0.025, "pinned low"))
        prov, diag = self._prov(1.0)
        assert diag["terminal_growth_binding"] == "risk_free_rate"
        assert "10-year Treasury" in prov.detail


# --- The slider still rests at the ceiling ---------------------------

class TestTheSlider:
    def test_it_rests_at_the_ceiling_and_only_moves_down(self):
        d = derive_assumptions(make_fin(beta=1.0))
        prov = d.provenance["terminal_growth"]
        assert prov.value == pytest.approx(prov.allowed_max)
        assert prov.allowed_min == 0.0

    def test_the_ceiling_is_company_specific_where_wacc_binds(self):
        low = derive_assumptions(make_fin(beta=0.15)).provenance["terminal_growth"]
        high = derive_assumptions(make_fin(beta=2.5)).provenance["terminal_growth"]
        assert low.allowed_max < high.allowed_max
        assert high.allowed_max == pytest.approx(LONG_RUN_NOMINAL_GROWTH)

    def test_the_ceiling_never_goes_negative(self):
        """A company whose WACC is below the margin would otherwise be
        offered a negative ceiling, and a slider that cannot be moved."""
        d = derive_assumptions(make_fin(beta=1.0), overrides={"wacc": 0.02})
        prov = d.provenance["terminal_growth"]
        assert prov.allowed_max >= 0.0
        assert prov.value >= 0.0


# --- The figure has a date on it -------------------------------------

class TestTheProjectionsGoStale:
    def test_it_is_the_fed_december_2026_figure(self):
        assert LONG_RUN_NOMINAL_GROWTH == pytest.approx(0.042)
        assert LONG_RUN_GROWTH_AS_OF == date(2026, 12, 9)

    def test_the_stated_halves_add_up_to_the_constant(self):
        """The sentence tells the reader 2.2% real GDP + 2.0% PCE inflation.

        Changing the constant without changing the sentence - or the
        other way round - puts a false sum in front of someone who can
        check it in their head, and leaves them no way to tell which of
        the three numbers to believe. So the halves are read back out of
        the sentence the app actually produces.
        """
        text = A.long_run_growth_source(LONG_RUN_GROWTH_AS_OF)
        halves = [float(m) / 100 for m in
                  re.findall(r"(\d+\.\d+)% (?:real GDP|PCE inflation)", text)]
        assert len(halves) == 2, f"expected two percentages in: {text}"
        assert sum(halves) == pytest.approx(LONG_RUN_NOMINAL_GROWTH)

    def test_a_current_set_says_nothing_about_its_age(self):
        """Three months old is still the current one for most of a quarter.

        The old rule called a figure stale after a hundred days, which was
        a proxy for "a newer set exists" and disagreed with the calendar
        whenever the gap between meetings ran longer than that.
        """
        fresh = LONG_RUN_GROWTH_AS_OF + timedelta(days=90)
        assert not A.sep_is_stale(fresh)
        assert "newer set" not in A.long_run_growth_source(fresh)

    def test_it_is_not_stale_on_the_day_the_next_one_lands(self):
        """The SEP is released at 2pm; nobody is warned that afternoon."""
        assert not A.sep_is_stale(SEP_NEXT_DUE)

    def test_the_grace_runs_out_and_then_it_is_stale(self):
        assert not A.sep_is_stale(SEP_NEXT_DUE + timedelta(days=SEP_GRACE_DAYS))
        late = SEP_NEXT_DUE + timedelta(days=SEP_GRACE_DAYS + 1)
        assert A.sep_is_stale(late)
        assert "a newer set was published" in A.long_run_growth_source(late)

    def test_the_grace_is_a_few_days_and_not_a_quarter(self):
        """It exists so nobody is warned on the release afternoon.

        Expressed as a constant, every other test here moves with it, so
        a grace widened to ninety days would pass everything while
        quietly meaning the warning can never fire: the next SEP arrives
        first and resets the clock. The shortest gap between projection
        meetings on the FOMC's own calendar is 63 days (September to
        November 2027), so the grace has to stay well inside that.
        """
        assert 0 < SEP_GRACE_DAYS <= 30

    def test_the_next_one_comes_after_the_one_in_hand(self):
        """The two move together or the staleness check is nonsense.

        Updating the figure and leaving SEP_NEXT_DUE in the past would
        warn about a figure published after the set it is waiting for.
        """
        assert SEP_NEXT_DUE > LONG_RUN_GROWTH_AS_OF

    def test_the_stale_sentence_survives_a_windows_strftime(self):
        """%-d raises ValueError on Windows and the suite runs there.

        The message is built only on the stale branch, so a platform
        difference inside it is invisible until the day it fires.
        """
        text = A.long_run_growth_source(
            SEP_NEXT_DUE + timedelta(days=SEP_GRACE_DAYS + 1))
        assert f"{SEP_NEXT_DUE.day} March 2027" in text


# --- What it did not touch -------------------------------------------

def test_the_dividend_model_keeps_its_own_terminal_growth():
    """DEFAULT_TERMINAL_GROWTH serves five unrelated purposes and this rule
    is only one of them. The dividend model's terminal growth is not the
    DCF's ceiling and was deliberately left where it was.
    """
    assert A.DEFAULT_TERMINAL_GROWTH == pytest.approx(0.025)
    assert A.DEFAULT_TERMINAL_GROWTH != LONG_RUN_NOMINAL_GROWTH

    import ddm_assumptions as D
    assert D.DEFAULT_TERMINAL_GROWTH == pytest.approx(0.025)


def test_the_revenue_growth_fallback_is_not_the_ceiling_either():
    import inspect
    source = inspect.getsource(A.derive_assumptions)
    assert "insufficient revenue history" in source
    assert "DEFAULT_TERMINAL_GROWTH" in source, (
        "the revenue-growth fallback still uses the conservative default, "
        "not the long-run growth figure")


# --- The sentence the app repeats ------------------------------------

def test_the_honesty_note_describes_the_rule_it_actually_uses():
    """The note is duplicated in Dart so it can update mid-drag, and the
    parity fixtures pin the Dart copy against a recorded backend string.
    Nothing pinned the backend string itself, so a revert here would have
    gone unnoticed until someone read it.
    """
    import analysis
    import market_data
    from dcf import BaseYearData, run_dcf

    fin = make_fin(beta=1.2)
    base, meta = market_data.base_year_from(fin)
    d = derive_assumptions(fin)
    report = analysis.ValuationReport(
        ticker="TEST", company_name="Test Co", sector="Technology",
        exchange="NASDAQ", fiscal_year="2025",
        suitability=analysis.assess_suitability(fin, d, base),
        base=base, derived=d, meta=meta, result=run_dcf(base, d.assumptions))
    note = analysis.honesty_note(report)

    assert "lowest of the risk-free rate" in note
    assert "long-run US nominal growth" in note
    assert "discount rate less three points" in note
    assert "moved down but not up" in note
    assert "defaults to the current risk-free rate" not in note
