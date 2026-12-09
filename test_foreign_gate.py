"""
The non-USD refusal, and why it is a refusal.

Measured on 9 December 2026, against the price on the same screen:

    TM      $20.08 against $209.53      10.04x too many shares
    TSM     $70.15 against $340.49       5.00x
    BABA    $21.05 against  $87.89       7.99x
    NVO    $141.56 against  $41.57       revenue 2.36x too high

The first three multiples are depositary ratios: one ADR is ten Toyota
shares, five TSMC, eight Alibaba. The equity value was not wrong - TM's
came to $236.5bn against a $245.9bn market capitalisation - it was divided
by the whole company's ordinary share count and compared with the price of
an ADR.

NVO is separate: both TotalRevenue series are retired and the
OperatingRevenue left in their place reports DKK 729.42bn where its own
statement reconciles twice to DKK 309.06bn.

Run with:  python -m pytest test_foreign_gate.py -v
"""

import pytest

import analysis as An
import market_data as M
from market_data import CompanyFinancials, UnsupportedListingError


def fin(currency: str, name: str = "Example S.A.") -> CompanyFinancials:
    return CompanyFinancials(
        ticker="X", profile={"companyName": name, "sector": "Technology"},
        income=[], balance=[], cashflow=[], reporting_currency=currency)


class TestTheRefusal:

    @pytest.mark.parametrize("currency", ["JPY", "TWD", "CNY", "DKK", "EUR", "GBP"])
    def test_every_non_usd_reporter_is_refused(self, currency):
        with pytest.raises(UnsupportedListingError):
            M.refuse_unless_us_dollars(fin(currency))

    @pytest.mark.parametrize("currency", ["USD", "usd", "Usd"])
    def test_a_dollar_reporter_passes_whatever_the_case(self, currency):
        M.refuse_unless_us_dollars(fin(currency))

    def test_an_unknown_currency_is_left_to_the_existing_refusal(self):
        """An empty reporting currency already has its own refusal, raised
        further up with a different and more specific message. This gate
        must not get in front of it and relabel it."""
        M.refuse_unless_us_dollars(fin(""))

    def test_the_message_says_which_currency_and_does_not_blame_the_company(self):
        with pytest.raises(UnsupportedListingError) as e:
            M.refuse_unless_us_dollars(fin("JPY", "Toyota Motor Corporation"))
        text = str(e.value)
        assert "JPY" in text
        assert "Toyota Motor Corporation" in text
        assert M.REPORTS_IN_ANOTHER_CURRENCY in text
        assert "not a judgement about the company" in text

    def test_the_wording_has_one_source(self):
        """The app shows this sentence too, so it is pinned here rather than
        spelled out twice."""
        assert M.REPORTS_IN_ANOTHER_CURRENCY == (
            "Companies that report in a currency other than US dollars "
            "cannot be valued reliably yet")


class TestEveryEntryPointIsGated:
    """A gate on one route is not a gate.

    Four functions value a company and each fetches for itself. Three of
    them were written after the first, and a reader looking at any one of
    them cannot tell whether the others are covered.

    value_company_relatively has no gate of its own and does not need one:
    it calls value_company first, which refuses. It is still listed here,
    because what has to hold is that the route refuses, not where from - if
    it ever stops going through value_company, this is what notices.
    """

    ROUTES = ["value_company", "value_company_speculatively",
              "value_company_hypothetically", "value_company_relatively"]

    @pytest.mark.parametrize("route", ROUTES)
    def test_the_route_refuses_before_it_models_anything(self, route, monkeypatch):
        called = {"fetched": False}

        def fake_fetch(ticker, *a, **k):
            called["fetched"] = True
            return fin("JPY", "Toyota Motor Corporation")

        monkeypatch.setattr(An, "fetch_financials", fake_fetch)
        fn = getattr(An, route)

        if route == "value_company_hypothetically":
            args = (An.UserAssumptions(revenue_growth=0.05,
                                       target_operating_margin=0.10,
                                       years_to_target=5),)
        else:
            args = ()

        with pytest.raises(UnsupportedListingError):
            fn("TM", *args)
        assert called["fetched"], (
            "the refusal must come from the fetched company, not from the "
            "ticker string, or a US filer could be refused by its name")

    @pytest.mark.parametrize("route", ROUTES)
    def test_the_route_still_serves_a_dollar_reporter(self, route, monkeypatch):
        """The gate must refuse the listing, not the route."""
        monkeypatch.setattr(An, "fetch_financials",
                            lambda ticker, *a, **k: fin("USD", "Apple Inc."))
        fn = getattr(An, route)
        args = ()
        if route == "value_company_hypothetically":
            args = (An.UserAssumptions(revenue_growth=0.05,
                                       target_operating_margin=0.10,
                                       years_to_target=5),)
        try:
            fn("AAPL", *args)
        except UnsupportedListingError:
            pytest.fail("a USD reporter was refused by the non-USD gate")
        except Exception:
            # Any other failure is this fixture being too thin to value,
            # which is not what this test is about.
            pass


class TestTheApiShape:

    def test_a_refused_listing_is_an_unsupported_listing_not_an_outage(self):
        """502 says 'try again shortly' and this will not fix itself."""
        from fastapi.testclient import TestClient

        import api

        client = TestClient(api.app)
        import analysis
        original = analysis.fetch_financials
        analysis.fetch_financials = lambda ticker, *a, **k: fin(
            "JPY", "Toyota Motor Corporation")
        try:
            body = client.get("/valuation/TM").json()
        finally:
            analysis.fetch_financials = original

        assert body.get("code") == "unsupported_listing"
        assert "JPY" in body.get("message", "")
