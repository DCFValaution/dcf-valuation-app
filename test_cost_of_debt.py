"""
The cost of debt: which years it came from, and what the shield is worth.

Both halves of this file answer a question a reader asked of a real
screen. In December 2026 Apple's WACC card said "median interest expense /
average debt (FY2023)" beside an after-tax cost of debt struck at 17% tax
while "Tax rate, long run" on the same screen said 25%.

Neither was a bug in the arithmetic. One was a true line that read as a
stale one, and the other was the wrong tax rate for the question being
asked. These tests pin the answers so they cannot drift back.

Run with:  python -m pytest test_cost_of_debt.py -v
"""

import pytest

import assumptions as A
from assumptions import MARGINAL_TAX_RATE, derive_assumptions
from test_wacc_fallbacks import make_fin


@pytest.fixture(autouse=True)
def _fixed_risk_free(monkeypatch):
    monkeypatch.setattr(A, "fetch_risk_free_rate",
                        lambda tenor="year10": (0.045, "pinned for test"))


def _zero_out(fin, years):
    """Report no interest expense for *years*, as FMP does for Apple."""
    for row in fin.income:
        if row["fiscalYear"] in years:
            row["interestExpense"] = 0.0
    return fin


# ---------------------------------------------------------------------------
# Check 1: one old year, and the reason it is the only one
# ---------------------------------------------------------------------------

class TestWhichYearsTheRateCameFrom:

    def test_the_skipped_years_are_named_not_merely_absent(self):
        """APPLE'S "(FY2023)" IN DECEMBER 2026.

        FY2024 to FY2026 are all on file; the provider reports zero
        interest expense for each against ~$100bn of debt, so they are
        skipped as a reporting gap. A reader shown one three-year-old year
        and no reason reads an app that has stopped looking.
        """
        fin = _zero_out(make_fin(years=4), {"2024", "2025"})

        detail = derive_assumptions(fin).wacc_inputs["cost_of_debt"].detail

        assert "FY2023" in detail, "the year actually used"
        assert "FY2024–FY2025" in detail, "and the span that was skipped"
        assert "our data source has no interest expense" in detail,             "and whose gap it is"
        assert "report no interest expense" not in detail,             "the company reports it; we do not have it"

    def test_a_single_skipped_year_is_named_on_its_own(self):
        """"FY2025" rather than "FY2025–FY2025"."""
        fin = _zero_out(make_fin(years=4), {"2025"})

        detail = derive_assumptions(fin).wacc_inputs["cost_of_debt"].detail

        assert "no interest expense for FY2025)" in detail
        assert "FY2025–" not in detail, "no span for one year"

    def test_nothing_is_claimed_when_no_year_was_skipped(self):
        """The explanation must stay rare, or it stops being read.

        Every year reports interest here, so the parenthesis is a plain
        list of years and nothing more.
        """
        detail = derive_assumptions(make_fin(years=4)).wacc_inputs["cost_of_debt"].detail

        assert "our data source" not in detail
        assert "FY2025" in detail and "FY2022" in detail

    def test_only_years_newer_than_the_newest_used_are_explained(self):
        """HISTORY RUNNING OUT IS NOT A GAP.

        An old year with no interest expense is unremarkable - the company
        had no debt then, or the filing is thin. What misleads is a NEWER
        year being absent, because that is what makes the figure look
        stale. Explaining the old ones would bury the one that matters.
        """
        fin = _zero_out(make_fin(years=4), {"2022", "2023"})

        detail = derive_assumptions(fin).wacc_inputs["cost_of_debt"].detail

        assert "FY2025" in detail and "FY2024" in detail
        assert "no interest expense" not in detail, \
            "nothing newer than FY2025 is missing, so nothing is explained"


# ---------------------------------------------------------------------------
# Check 2: the shield is worth the marginal rate
# ---------------------------------------------------------------------------

class TestWhatTheShieldIsWorth:

    def test_the_shield_uses_the_marginal_rate_not_the_effective_one(self):
        """THE RATE THE NEXT POUND OF DEDUCTION IS WORTH.

        make_fin books tax at 20% of pre-tax income, so the effective rate
        is 20% and the marginal rate is 25%. Interest is deducted against
        the next pound of taxable income, so the shield is worth 25%.
        Damodaran and Koller both say marginal; this used to say effective,
        which understated the shield for exactly the companies whose
        effective rate sits furthest below statutory.
        """
        c = derive_assumptions(make_fin()).diagnostics["wacc_components"]

        gross = c["cost_of_debt"]
        assert c["after_tax_cost_of_debt"] == pytest.approx(
            gross * (1 - MARGINAL_TAX_RATE))

    def test_a_low_effective_rate_does_not_cheapen_the_shield(self):
        """The case that moved: two companies, same debt, same rate.

        A company paying 5% tax on its profits still deducts interest
        against income that would be taxed at the margin. If the effective
        rate were used the shield would be worth almost nothing to it,
        which is the opposite of true.
        """
        light = make_fin()
        for row in light.income:
            row["incomeTaxExpense"] = row["incomeBeforeTax"] * 0.05

        ordinary = make_fin()

        assert (derive_assumptions(light).diagnostics["wacc_components"]["after_tax_cost_of_debt"]
                == pytest.approx(derive_assumptions(ordinary)
                                 .diagnostics["wacc_components"]["after_tax_cost_of_debt"]))

    def test_the_effective_rate_is_still_published_beside_it(self):
        """ALIGNED OR LABELLED, NOT SILENTLY DIFFERENT.

        Both rates are real and they are used for different things: the
        marginal rate prices the shield, the effective rate taxes today's
        cash flows. Two figures on one screen that disagree are only
        confusing while one of them is unnamed.
        """
        c = derive_assumptions(make_fin()).diagnostics["wacc_components"]

        assert c["tax_rate"] == pytest.approx(MARGINAL_TAX_RATE)
        assert c["effective_tax_rate"] == pytest.approx(0.20, abs=0.01)
        assert c["tax_rate"] != c["effective_tax_rate"], \
            "this fixture exists to make the two differ"
