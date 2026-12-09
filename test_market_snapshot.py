"""The reference card beside the valuation, and the gaps in it.

Most of what matters here is what the card refuses to print. A dash is a
statement - "this figure does not exist for this company" - and these
tests are mostly about keeping it honest.
"""

import pytest

from market_data import CompanyFinancials
from market_snapshot import market_snapshot


def _fin(sector="Technology", industry="Consumer Electronics",
         income=None, balance=None, cashflow=None, **profile):
    return CompanyFinancials(
        ticker="TEST",
        profile={"companyName": "Test Co", "sector": sector,
                 "industry": industry, "currency": "USD", **profile},
        income=[income if income is not None else {
            "revenue": 1000.0, "netIncomeCommon": 100.0, "dilutedEPS": 2.0,
            "weightedAverageShsOutDil": 50.0}],
        balance=[balance if balance is not None else {
            "commonStockEquity": 400.0, "totalCurrentAssets": 300.0,
            "totalCurrentLiabilities": 150.0}],
        cashflow=[cashflow if cashflow is not None else {}],
        trading_currency="USD",
    )


class TestCurrentRatio:
    """Current assets over current liabilities, where that division means
    something."""

    def test_an_ordinary_company_gets_the_ratio(self):
        snapshot = market_snapshot(_fin(), price=40.0)
        assert snapshot.current_ratio == pytest.approx(2.0)

    def test_a_bank_gets_nothing_even_with_both_figures_present(self):
        """The gate is what the company is, not whether the data arrived.

        A bank's balance sheet is not split current and non-current, so a
        pair of figures inferred for one is not a liquidity measure. This
        is the case the data source cannot protect us from: if it ever
        starts reporting the two lines for a lender, the ratio must still
        be withheld.
        """
        snapshot = market_snapshot(
            _fin(sector="Financial Services", industry="Banks - Diversified",
                 balance={"commonStockEquity": 400.0,
                          "totalCurrentAssets": 300.0,
                          "totalCurrentLiabilities": 150.0}),
            price=40.0)
        assert snapshot.current_ratio is None

    def test_an_insurer_gets_nothing(self):
        snapshot = market_snapshot(
            _fin(sector="Financial Services",
                 industry="Insurance - Property & Casualty"),
            price=40.0)
        assert snapshot.current_ratio is None

    def test_a_fee_based_financial_keeps_it(self):
        """Visa and the asset managers do present a classified balance
        sheet; being filed under Financial Services is not the test."""
        snapshot = market_snapshot(
            _fin(sector="Financial Services", industry="Credit Services",
                 income={"revenue": 1000.0, "netIncomeCommon": 100.0,
                         "dilutedEPS": 2.0, "interestExpense": 1.0,
                         "weightedAverageShsOutDil": 50.0},
                 balance={"commonStockEquity": 400.0, "totalAssets": 900.0,
                          "totalCurrentAssets": 300.0,
                          "totalCurrentLiabilities": 150.0}),
            price=40.0)
        assert snapshot.current_ratio == pytest.approx(2.0)

    def test_an_unclassified_financial_gets_nothing(self):
        """In the sector and the data cannot say which kind. The dash says
        the ratio may not apply, which is the honest reading."""
        snapshot = market_snapshot(
            _fin(sector="Financial Services", industry="Unknown"), price=40.0)
        assert snapshot.current_ratio is None

    def test_missing_figures_give_a_dash_not_a_crash(self):
        snapshot = market_snapshot(
            _fin(balance={"commonStockEquity": 400.0}), price=40.0)
        assert snapshot.current_ratio is None

    def test_zero_liabilities_give_a_dash_not_an_infinity(self):
        snapshot = market_snapshot(
            _fin(balance={"commonStockEquity": 400.0,
                          "totalCurrentAssets": 300.0,
                          "totalCurrentLiabilities": 0.0}),
            price=40.0)
        assert snapshot.current_ratio is None

    def test_the_rate_cancels(self):
        """It is a ratio of two fields converted by the same scalar, so a
        foreign listing's ratio is the same number in either currency."""
        plain = market_snapshot(_fin(), price=40.0)
        converted = market_snapshot(
            _fin(balance={"commonStockEquity": 400.0 * 7.2,
                          "totalCurrentAssets": 300.0 * 7.2,
                          "totalCurrentLiabilities": 150.0 * 7.2}),
            price=40.0)
        assert converted.current_ratio == pytest.approx(plain.current_ratio)


class TestTheCardSurvivesOnTheRatioAlone:
    def test_a_snapshot_of_nothing_but_a_current_ratio_is_still_a_snapshot(self):
        """has_anything must count every field it carries. A field left out
        of that check is a field that can silently suppress the card."""
        snapshot = market_snapshot(
            _fin(income={"revenue": None},
                 balance={"totalCurrentAssets": 300.0,
                          "totalCurrentLiabilities": 150.0}),
            price=None)
        assert snapshot is not None
        assert snapshot.current_ratio == pytest.approx(2.0)


class TestTheProductionShape:
    """The card went blank on the cloud while the valuation beside it worked.

    WHAT WAS WRONG
    --------------
    Five of the eight fields showed a dash on production - market cap, P/E,
    P/B, dividend yield and EPS - and the dash was read as "this figure does
    not exist for this company", which is what every other dash on the card
    means. It was not that. The provider's crumb-free profile omits
    `marketCap` and `sharesOutstanding`, and the annual statements it served
    carried no share count and no `dilutedEPS` in any row. This module looked
    in exactly those two places for a share count, found neither, and gave up
    - while `_resolve_shares`, four fallbacks deeper, was at that moment
    handing the valuation a perfectly good 7,427m from the trailing figures.

    So the five dashes were one missing share count, reported five times,
    about our plumbing rather than about the company.

    WHY THIS IS THE SHAPE IT IS
    ---------------------------
    Every omission below was observed on production, not invented: no
    `marketCap`, no `sharesOutstanding`, no `weightedAverageShsOutDil` in any
    income row, no `dilutedEPS`, and a `ttm` that does carry
    `shares_diluted`. Fake the shape and the bug reproduces; fix the resolver
    and it does not.
    """

    @staticmethod
    def _production_like():
        """A company as the cloud deployment actually sees one."""
        from market_data import TTMBase
        fin = CompanyFinancials(
            ticker="TEST",
            # No marketCap and no sharesOutstanding: this is the whole of
            # the crumb-free profile's contribution.
            profile={"companyName": "Test Co", "sector": "Technology",
                     "industry": "Software - Infrastructure",
                     "currency": "USD"},
            # No share count and no dilutedEPS in ANY row.
            income=[{"revenue": 1000.0, "netIncomeCommon": 100.0},
                    {"revenue": 900.0, "netIncomeCommon": 80.0}],
            balance=[{"commonStockEquity": 400.0,
                      "totalCurrentAssets": 300.0,
                      "totalCurrentLiabilities": 150.0}],
            cashflow=[{"dividendsPaid": -20.0}],
            trading_currency="USD",
        )
        fin.ttm = TTMBase(
            values={"shares_diluted": 50_000_000.0},
            as_of={"shares_diluted": "2026-09-30"},
            period_end="2026-09-30",
            currency="USD",
            notes=[],
        )
        return fin

    def test_the_five_dashes_become_figures(self):
        snapshot = market_snapshot(self._production_like(), price=40.0)

        # 40 x 50m shares. The figure the valuation was already using.
        assert snapshot.market_cap == pytest.approx(40.0 * 50_000_000.0)
        # Net income over the diluted count, which is what diluted EPS is.
        assert snapshot.eps == pytest.approx(100.0 / 50_000_000.0)
        assert snapshot.pe_ratio == pytest.approx(40.0 / (100.0 / 50_000_000.0))
        assert snapshot.pb_ratio == pytest.approx(
            40.0 * 50_000_000.0 / 400.0)
        assert snapshot.dividend_yield == pytest.approx(
            20.0 / (40.0 * 50_000_000.0))

    def test_it_says_which_figures_it_worked_out(self):
        """The card has to be able to say where these came from.

        A market capitalisation computed from a filing and a four-day-old
        close is not the same claim as one quoted by an exchange, and the
        reader is entitled to the difference.
        """
        snapshot = market_snapshot(self._production_like(), price=40.0)
        assert set(snapshot.calculated) == {
            "market_cap", "eps", "pe_ratio", "pb_ratio", "dividend_yield"}

    def test_a_quoted_market_cap_is_still_preferred_and_declared_as_such(self):
        """Nothing is "calculated" when the provider did its job.

        Otherwise the note would be permanent, and a permanent note is
        decoration.
        """
        fin = self._production_like()
        fin.profile["marketCap"] = 1_800_000_000.0
        fin.income[0]["dilutedEPS"] = 2.0
        snapshot = market_snapshot(fin, price=40.0)

        assert snapshot.market_cap == pytest.approx(1_800_000_000.0)
        assert snapshot.eps == pytest.approx(2.0)
        assert snapshot.calculated == ()

    def test_a_loss_still_withholds_the_ratio_but_keeps_the_loss(self):
        """The derived path must not smuggle a negative multiple through.

        This is the rule the card already had, and deriving EPS is exactly
        the change that could have broken it.
        """
        fin = self._production_like()
        fin.income[0]["netIncomeCommon"] = -100.0
        snapshot = market_snapshot(fin, price=40.0)

        assert snapshot.eps == pytest.approx(-100.0 / 50_000_000.0)
        assert snapshot.pe_ratio is None
        assert "pe_ratio" not in snapshot.calculated
        assert "eps" in snapshot.calculated

    def test_no_share_count_anywhere_leaves_the_dashes_and_does_not_raise(self):
        """The resolver raises for the valuation; the card must not.

        `_resolve_shares` ends in a `DataUnavailableError`, which is right
        when there is no per-share value to be had. A reference card is not
        worth a 502, so the figures go back to dashes and the rest of the
        card - revenue, margin, current ratio - still renders.
        """
        fin = self._production_like()
        fin.ttm = None
        snapshot = market_snapshot(fin, price=40.0)

        assert snapshot is not None
        assert snapshot.market_cap is None
        assert snapshot.eps is None
        assert snapshot.pe_ratio is None
        assert snapshot.calculated == ()
        # Still worth showing.
        assert snapshot.revenue_ttm == pytest.approx(1000.0)
        assert snapshot.net_margin == pytest.approx(0.1)
        assert snapshot.current_ratio == pytest.approx(2.0)
