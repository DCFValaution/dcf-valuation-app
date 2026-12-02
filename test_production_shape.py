"""The data production is actually served, not the data tests imagine.

WHY THIS FILE EXISTS
--------------------
Three fixes in one day passed the whole suite and failed in production.
Each time the model was right and the data under it was not what the
fixtures assumed:

  * the profile carries NO market cap, because Yahoo withholds the crumb
    that authenticates its quote endpoint from a datacentre IP - measured
    at roughly one attempt in fourteen from Render;
  * the ANNUAL income statements carry no share count at all, in any row,
    so anything reading `weightedAverageShsOutDil` finds nothing;
  * a trailing-twelve-month base IS present, and carries the share count
    the annual statements do not - which is where the base year has been
    getting its denominator all along;
  * the sector is sometimes absent, which refuses the company outright.

Every fixture in the suite is more generous than that, which is why the
suite kept passing. This one is not. It is the shape that took the site
down, and the core of the valuation runs against it here.

These are not tests of the model's arithmetic - the engine suite covers
that. They ask one question: given exactly what production receives,
does a figure come out, and is it a possible figure?
"""

import pytest

import analysis as An
import assumptions as Asm
from assumptions import equity_value_of
from market_data import TTMBase
from test_warning_tiers import _fin


def _trailing_base(diluted=14_778.629e6, ordinary=None):
    """A trailing base carrying the share count the annual rows lack.

    The REAL TTMBase, not a stand-in. A hand-rolled stub was tried first
    and was missing fields the trailing path reads, which is the same
    class of mistake this file exists to catch.

    Carries the series production's trailing base actually carries. A
    first attempt filled in only the share count, and the trailing path
    rejected the whole base for having no revenue - which is right, and
    is also proof that a trailing base reaching the valuation at all has
    these fields. The share count is the one the ANNUAL statements lack,
    which is the point of the fixture.
    """
    values = {
        "revenue": 416_161e6,
        "capex": 12_000e6,
        "current_debt": 10_000e6,
        "long_term_debt": 80_111e6,
        "cash_and_short_term": 30_000e6,
    }
    if diluted:
        values["shares_diluted"] = diluted
    if ordinary:
        values["shares_ordinary"] = ordinary
    return TTMBase(values=values,
                   as_of={k: "2026-06-30" for k in values},
                   period_end="2026-06-30",
                   currency="USD",
                   notes=[])


def production_shape(*, trailing=True, sector="Technology",
                     price=351.19):
    """A company exactly as production receives it."""
    fin = _fin()

    # The crumb-free profile: no market cap, no share count, and a price
    # recovered from the chart endpoint.
    fin.profile["marketCap"] = None
    fin.profile["sharesOutstanding"] = None
    fin.profile["beta"] = None
    fin.profile["price"] = price
    fin.profile["priceAsOfText"] = "close as of 1 December 2026"
    fin.profile["sector"] = sector

    # The annual statements, with no share count in ANY row.
    for row in fin.income:
        row.pop("weightedAverageShsOutDil", None)
        row.pop("weightedAverageShsOut", None)

    fin.ttm = _trailing_base() if trailing else None
    return fin


@pytest.fixture
def pinned(monkeypatch):
    monkeypatch.setattr(Asm, "fetch_risk_free_rate",
                        lambda tenor="year10": (0.0507, "pinned"))
    return monkeypatch


class TestTheShapeThatTookTheSiteDown:
    def test_a_figure_comes_out_at_all(self, pinned):
        fin = production_shape()
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        report = An.value_company("TEST")

        assert report.suitable, (
            f"production's own data refused the company: "
            f"{report.suitability.reasons}")
        assert report.result.intrinsic_value_per_share > 0

    def test_the_capital_structure_is_not_all_debt(self, pinned):
        """The whole outage in one assertion. Equity weight was 0.000 for
        days, so WACC was the after-tax cost of debt and every figure was
        discounted at a third of the right rate."""
        fin = production_shape()
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        report = An.value_company("TEST")

        components = report.derived.diagnostics["wacc_components"]
        assert components["weight_equity"] > 0.5, components
        assert 0.05 <= components["wacc"] <= 0.15, (
            f"WACC {components['wacc']:.4f} - it was 0.0294 in production")

    def test_the_equity_value_comes_from_price_times_shares(self, pinned):
        """There is no market cap to take it from, so the fallback IS the
        path, not an edge case."""
        value, source = equity_value_of(production_shape())
        assert source == "price x shares"
        assert value > 0

    def test_terminal_growth_stays_below_the_discount_rate(self, pinned):
        """It read 4.00% against a WACC of 2.94% in production. That is not
        a perpetuity; it is a division by a negative number waiting to
        happen."""
        fin = production_shape()
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        report = An.value_company("TEST")

        wacc = report.derived.diagnostics["wacc_components"]["wacc"]
        growth = report.derived.assumptions.terminal_growth
        assert growth < wacc, f"g {growth:.4f} >= WACC {wacc:.4f}"

    def test_the_value_is_in_the_same_world_as_the_price(self, pinned):
        """Microsoft came out at $1,134 against a $475 price."""
        fin = production_shape()
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        report = An.value_company("TEST")

        value = report.result.intrinsic_value_per_share
        price = fin.profile["price"]
        assert 0.2 * price <= value <= 5 * price, (
            f"${value:,.2f} against a ${price:,.2f} price")


class TestWhenEvenTheTrailingBaseIsMissing:
    """No market cap, no annual share count, no trailing count either.

    WHICH MESSAGE THE READER GETS, and it is not the friendly one.

    `_resolve_shares` raises from inside `base_year_from`, which runs
    BEFORE suitability, so the request fails with "Could not determine a
    share count" rather than reaching the market-data refusal written for
    exactly this situation. Both are honest and neither invents a rate.
    This records which one it is rather than asserting the one that would
    be nicer, because a test that describes the wrong path is worse than
    no test.
    """

    def test_it_fails_loudly_rather_than_inventing_a_rate(self, pinned):
        from market_data import DataUnavailableError

        fin = production_shape(trailing=False)
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        with pytest.raises(DataUnavailableError) as caught:
            An.value_company("TEST")
        assert "share count" in str(caught.value)

    def test_the_equity_value_itself_still_reports_the_reason(self, pinned):
        """The guard's own diagnosis is intact even though the request
        never reaches it - which is what makes the two messages worth
        unifying later rather than urgently."""
        value, source = equity_value_of(production_shape(trailing=False))
        assert value == 0
        assert source.startswith("no share count")


class TestWhenTheSectorIsMissing:
    """Production returned this for Tesla while the rest was being fixed:
    "the market data provider did not report a sector just now". It has
    to fail loudly - a company whose sector is unknown cannot be told
    whether this model fits it - and it must not be mistaken for the
    valuation itself being wrong."""

    def test_it_does_not_quietly_produce_a_figure(self, pinned):
        fin = production_shape(sector=None)
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        try:
            report = An.value_company("TEST")
        except Exception as e:
            assert "sector" in str(e).lower(), str(e)
            return
        assert not report.suitable, (
            "a company with no sector cannot be judged suitable for this "
            "model, because suitability is partly a question about its "
            "sector")
