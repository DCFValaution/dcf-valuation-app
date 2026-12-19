"""
Rebuilding the top line, rather than substituting something else for it.

Both of the provider's TotalRevenue series were retired in December 2026.
The obvious replacement, OperatingRevenue, was measured against the rest of
the same income statement for seventeen companies: identical for fifteen,
3.6% below for BABA, and 2.36x ABOVE for NVO, where it reported DKK
729.42bn against a statement that reconciles twice to DKK 309.06bn.

    GrossProfit   250.28 + CostOfRevenue   58.79 = 309.06
    TotalExpenses 181.41 + OperatingIncome 127.66 = 309.06

Gross revenue set against net-basis costs. Novo Nordisk was on screen at
$141.56 against a $41.57 price.

Those two sums are identities of the income statement, so where the top
line is missing they rebuild it. Three paths read revenue and all three
had the same fallback: the annual statements, the trailing base, and the
multiples.

Run with:  python -m pytest test_revenue_rebuild.py -v
"""

import pandas as pd
import pytest

import market_data as M


@pytest.fixture(autouse=True)
def _clear():
    M.clear_caches()
    yield
    M.clear_caches()


# The NVO shape, in round numbers: the identities agree with each other and
# the last-resort series is 2.36x both of them.
TRUE_REVENUE = 309.06
WRONG_REVENUE = 729.42
GROSS_PROFIT = 250.28
COST_OF_REVENUE = 58.78
TOTAL_EXPENSES = 181.40
OPERATING_INCOME = 127.66

# Used only where a test has to tell WHICH source answered. The identities
# agree with the top line in real data, so a fixture where they agree
# cannot distinguish "the top line was preferred" from "the rebuild was",
# and a mutation that swapped their order survived against one that did.
UNMISTAKABLE = 1_000.0


class TestTheAnnualStatements:
    """_income_row, which read ("Total Revenue", "Operating Revenue")."""

    def _frame(self, rows: dict):
        return pd.DataFrame(rows, index=["2025-12-31"]).T

    def test_the_top_line_is_preferred_when_it_is_there(self):
        """The identities are deliberately given a different total here, so
        that preferring the wrong one is visible."""
        row = M._income_row(self._frame({
            "Total Revenue": [TRUE_REVENUE],
            "Gross Profit": [UNMISTAKABLE],
            "Cost Of Revenue": [UNMISTAKABLE],
            "Operating Revenue": [WRONG_REVENUE]}), 0)
        assert row["revenue"] == TRUE_REVENUE

    def test_it_is_rebuilt_when_the_top_line_is_retired(self):
        """The fault: Operating Revenue is present and means something else."""
        row = M._income_row(self._frame({
            "Gross Profit": [GROSS_PROFIT],
            "Cost Of Revenue": [COST_OF_REVENUE],
            "Operating Revenue": [WRONG_REVENUE]}), 0)
        assert row["revenue"] == pytest.approx(GROSS_PROFIT + COST_OF_REVENUE)
        assert row["revenue"] != WRONG_REVENUE

    def test_the_second_identity_is_used_when_the_first_is_incomplete(self):
        row = M._income_row(self._frame({
            "Gross Profit": [GROSS_PROFIT],
            "Total Expenses": [TOTAL_EXPENSES],
            "Operating Income": [OPERATING_INCOME],
            "Operating Revenue": [WRONG_REVENUE]}), 0)
        assert row["revenue"] == pytest.approx(TOTAL_EXPENSES + OPERATING_INCOME)

    def test_operating_revenue_is_still_the_last_resort(self):
        """Better than nothing, and only when there is nothing."""
        row = M._income_row(self._frame({
            "Operating Revenue": [WRONG_REVENUE]}), 0)
        assert row["revenue"] == WRONG_REVENUE

    def test_no_revenue_at_all_stays_none(self):
        """Not zero. A caller must be able to tell absent from nil."""
        row = M._income_row(self._frame({"Pretax Income": [10.0]}), 0)
        assert row["revenue"] is None


def ts_row(raw, as_of="2026-09-30", currency="DKK"):
    return {"reportedValue": {"raw": raw}, "asOfDate": as_of,
            "currencyCode": currency}


class TestTheTrailingBase:

    def _rows(self, extra: dict):
        base = {
            "quarterlyCurrentDebt": ts_row(10.0),
            "quarterlyLongTermDebt": ts_row(40.0),
            "quarterlyCashCashEquivalentsAndShortTermInvestments": ts_row(30.0),
            "quarterlyOrdinarySharesNumber": ts_row(1000.0),
        }
        base.update(extra)
        return base

    def _base(self, monkeypatch, extra):
        rows = self._rows(extra)
        monkeypatch.setattr(M, "_ttm_rows", lambda ticker: rows)
        return M.fetch_ttm_base("TEST")

    def test_the_top_line_wins(self, monkeypatch):
        base = self._base(monkeypatch, {
            "trailingTotalRevenue": ts_row(TRUE_REVENUE),
            "trailingOperatingRevenue": ts_row(WRONG_REVENUE),
            "trailingGrossProfit": ts_row(UNMISTAKABLE),
            "trailingCostOfRevenue": ts_row(UNMISTAKABLE)})
        assert base.values["revenue"] == TRUE_REVENUE

    def test_it_is_rebuilt_rather_than_substituted(self, monkeypatch):
        base = self._base(monkeypatch, {
            "trailingOperatingRevenue": ts_row(WRONG_REVENUE),
            "trailingGrossProfit": ts_row(GROSS_PROFIT),
            "trailingCostOfRevenue": ts_row(COST_OF_REVENUE)})
        assert base.values["revenue"] == pytest.approx(
            GROSS_PROFIT + COST_OF_REVENUE)

    def test_the_rebuild_is_disclosed(self, monkeypatch):
        """A figure the provider did not report is not a figure to pass off
        as one."""
        base = self._base(monkeypatch, {
            "trailingOperatingRevenue": ts_row(WRONG_REVENUE),
            "trailingGrossProfit": ts_row(GROSS_PROFIT),
            "trailingCostOfRevenue": ts_row(COST_OF_REVENUE)})
        assert any("rebuilt from the income statement" in n
                   for n in base.notes), base.notes

    def test_the_second_identity_is_used_when_the_first_is_incomplete(self, monkeypatch):
        base = self._base(monkeypatch, {
            "trailingOperatingRevenue": ts_row(WRONG_REVENUE),
            "trailingTotalExpenses": ts_row(TOTAL_EXPENSES),
            "trailingOperatingIncome": ts_row(OPERATING_INCOME)})
        assert base.values["revenue"] == pytest.approx(
            TOTAL_EXPENSES + OPERATING_INCOME)

    def test_operating_revenue_is_kept_when_nothing_can_be_rebuilt(self, monkeypatch):
        """A base is better than no base, and this is still the top line for
        fifteen of the seventeen companies measured."""
        base = self._base(monkeypatch, {
            "trailingOperatingRevenue": ts_row(WRONG_REVENUE)})
        assert base is not None
        assert base.values["revenue"] == WRONG_REVENUE

    def test_a_rebuildable_company_keeps_its_base(self, monkeypatch):
        """The rebuild runs BEFORE the guard that declines without revenue,
        so a company with no revenue series but a complete statement is not
        pushed onto its annual base."""
        base = self._base(monkeypatch, {
            "trailingGrossProfit": ts_row(GROSS_PROFIT),
            "trailingCostOfRevenue": ts_row(COST_OF_REVENUE)})
        assert base is not None, M.ttm_declined_reason("TEST")
        assert base.values["revenue"] == pytest.approx(
            GROSS_PROFIT + COST_OF_REVENUE)

    def test_nothing_at_all_still_declines(self, monkeypatch):
        base = self._base(monkeypatch, {})
        assert base is None
        assert "no trailing revenue" in (M.ttm_declined_reason("TEST") or "")


class TestTheMultiples:
    """fetch_market_figures, which feeds every revenue multiple."""

    def _figures(self, monkeypatch, series: dict):
        from datetime import date

        from price_source import LatestClose

        def fake_json(url, params, *a, **k):
            return {"timeseries": {"result": [
                {"meta": {"type": [name]}, name: [row]}
                for name, row in series.items()]}}

        monkeypatch.setattr(M, "_get_json", fake_json)
        monkeypatch.setattr(M.price_source, "latest_close",
                            lambda symbol: LatestClose(
                                symbol=symbol, price=100.0,
                                as_of=date(2026, 12, 10), currency="USD",
                                name="Test"))
        return M.fetch_market_figures("TEST")

    def test_it_is_rebuilt_and_the_source_says_so(self, monkeypatch):
        figures = self._figures(monkeypatch, {
            "trailingOperatingRevenue": ts_row(WRONG_REVENUE),
            "trailingGrossProfit": ts_row(GROSS_PROFIT),
            "trailingCostOfRevenue": ts_row(COST_OF_REVENUE)})
        assert figures.revenue == pytest.approx(GROSS_PROFIT + COST_OF_REVENUE)
        assert "GrossProfit" in (figures.revenue_source or "")
        assert "CostOfRevenue" in (figures.revenue_source or "")

    def test_the_top_line_is_still_preferred(self, monkeypatch):
        figures = self._figures(monkeypatch, {
            "trailingTotalRevenue": ts_row(TRUE_REVENUE),
            "trailingOperatingRevenue": ts_row(WRONG_REVENUE),
            "trailingGrossProfit": ts_row(UNMISTAKABLE),
            "trailingCostOfRevenue": ts_row(UNMISTAKABLE)})
        assert figures.revenue == TRUE_REVENUE
        assert figures.revenue_source == "trailingTotalRevenue"

    def test_operating_revenue_remains_the_last_resort(self, monkeypatch):
        figures = self._figures(monkeypatch, {
            "trailingOperatingRevenue": ts_row(WRONG_REVENUE)})
        assert figures.revenue == WRONG_REVENUE
        assert figures.revenue_source == "trailingOperatingRevenue"


class TestTheIdentitiesThemselves:

    def test_both_are_the_same_statement_rearranged(self):
        """Not two guesses at revenue: two ways of writing one identity."""
        assert M._REVENUE_IDENTITIES == (("GrossProfit", "CostOfRevenue"),
                                         ("TotalExpenses", "OperatingIncome"))

    def test_a_half_present_identity_is_not_used(self):
        """Adding a present figure to a missing one is not arithmetic."""
        got, how = M._rebuilt_revenue(
            {"trailingGrossProfit": GROSS_PROFIT}.get, "trailing")
        assert (got, how) == (None, None)

    def test_a_zero_half_is_still_a_figure(self):
        """A company with no cost of revenue reports zero, not nothing, and
        `if not value` would throw that away."""
        got, _how = M._rebuilt_revenue(
            {"trailingGrossProfit": GROSS_PROFIT,
             "trailingCostOfRevenue": 0.0}.get, "trailing")
        assert got == pytest.approx(GROSS_PROFIT)


class TestACompanyWithNoRevenueAtAll:
    """QuantumScape's shape: a complete quarterly income statement, and
    nothing sold.

    With no sales, total expenses and the operating loss cancel exactly, so
    the identity rebuilds a top line of 0.0 - which is correct, and is also
    not a figure anything downstream can divide by. Before the guard, the
    trailing base was handed on and `_ttm_base_year_from` refused it with
    DataUnavailableError, which the API served as

        502 "The trailing revenue for 'QS' did not convert to a usable
             figure."

    That reports a company's own plain state as a fault in our data. The
    annual path says the same thing and reaches a refusal that names the
    company, so the trailing base declines and lets it.
    """

    #: Expenses and the operating loss, as a pre-revenue filer reports them.
    EXPENSES = 500.0
    OPERATING_LOSS = -500.0

    def _rows(self, extra: dict):
        base = {
            "quarterlyCurrentDebt": ts_row(10.0),
            "quarterlyLongTermDebt": ts_row(40.0),
            "quarterlyCashCashEquivalentsAndShortTermInvestments": ts_row(30.0),
            "quarterlyOrdinarySharesNumber": ts_row(1000.0),
        }
        base.update(extra)
        return base

    def _base(self, monkeypatch, extra):
        monkeypatch.setattr(M, "_ttm_rows", lambda ticker: self._rows(extra))
        return M.fetch_ttm_base("QSLIKE")

    def test_the_identity_really_does_rebuild_to_zero(self):
        """The premise, stated on its own: without it the test below could
        pass because the rebuild never ran."""
        got, how = M._rebuilt_revenue(
            {"trailingTotalExpenses": self.EXPENSES,
             "trailingOperatingIncome": self.OPERATING_LOSS}.get, "trailing")
        assert got == pytest.approx(0.0)
        assert how is not None

    def test_the_trailing_base_is_declined(self, monkeypatch):
        base = self._base(monkeypatch, {
            "trailingTotalExpenses": ts_row(self.EXPENSES),
            "trailingOperatingIncome": ts_row(self.OPERATING_LOSS)})
        assert base is None

    def test_and_says_so_without_blaming_the_source(self, monkeypatch):
        """The reason is read back to a maintainer, and in one case to a
        reader. "The data source reported no trailing revenue figure" would
        be false here - it reported figures, and they come to nothing."""
        self._base(monkeypatch, {
            "trailingTotalExpenses": ts_row(self.EXPENSES),
            "trailingOperatingIncome": ts_row(self.OPERATING_LOSS)})
        why = M.ttm_declined_reason("QSLIKE")
        assert why == "the trailing figures show no revenue"

    def test_a_reported_zero_is_declined_the_same_way(self, monkeypatch):
        """Not only the rebuilt case. A provider that reports a flat zero
        says the same thing about the same company, and used to reach the
        same 502."""
        base = self._base(monkeypatch, {
            "trailingTotalRevenue": ts_row(0.0)})
        assert base is None

    def test_a_negative_top_line_is_declined_too(self, monkeypatch):
        """Revenue below zero is not a company; it is a figure to refuse
        rather than divide by."""
        base = self._base(monkeypatch, {
            "trailingTotalRevenue": ts_row(-10.0)})
        assert base is None

    def test_a_company_that_does_sell_something_is_untouched(self, monkeypatch):
        """The guard is about nothing sold, not about a thin margin: a
        rebuilt top line of any positive size keeps its trailing base."""
        base = self._base(monkeypatch, {
            "trailingTotalExpenses": ts_row(self.EXPENSES),
            "trailingOperatingIncome": ts_row(self.OPERATING_LOSS + 1.0)})
        assert base is not None, M.ttm_declined_reason("QSLIKE")
        assert base.values["revenue"] == pytest.approx(1.0)
