"""
Phase 1: the reporting currency, read off the filing's own figures.

WHY IT MOVED
------------
The aggregator's reporting currency was a field name, `annualTotalRevenue`,
and in December 2026 that name was retired. It was served as HTTP 200 with
a meta block and no rows, so a guard on the status code could not see it,
and every company reporting in anything other than US dollars was refused
for four days.

An XBRL monetary fact carries its own unit. There is no separate field to
retire, and a EUR filing cannot be mistaken for a USD one.

WHAT IS NOT VERIFIED HERE
-------------------------
The live companyconcept response shape. Every test below is a fixture
written from the documented shape, and no test in this file reaches the
SEC. Until an instance with a configured contact address has answered,
"EDGAR agrees with the provider on sixteen companies" is not a claim this
file is entitled to make.

That is also why the source is recorded and served rather than kept
internal: a silently broken EDGAR path and a working one are
indistinguishable from the answer alone, which is the shape of every fault
this week.

Run with:  python -m pytest test_currency_source.py -v
"""

import json

import pytest

import edgar_data as E
import market_data as M


@pytest.fixture(autouse=True)
def _clear():
    M.clear_caches()
    yield
    M.clear_caches()


@pytest.fixture(autouse=True)
def _contact(monkeypatch):
    """A configured contact, so the lookup is not skipped before it starts."""
    import public_data

    monkeypatch.setenv(public_data.PUBLIC_DATA_CONTACT_VAR,
                       "Tests nobody@example.com")


def concept(units: dict) -> str:
    """A companyconcept body, in the shape the SEC documents."""
    return json.dumps({
        "cik": 320193, "taxonomy": "us-gaap", "tag": "Assets",
        "label": "Assets", "description": "...", "entityName": "Example",
        "units": units,
    })


def row(val: float, end: str = "2026-09-30") -> dict:
    return {"end": end, "val": val, "accn": "0000320193-26-000001",
            "fy": 2026, "fp": "Q3", "form": "10-Q", "filed": "2026-10-30"}


def serve(monkeypatch, bodies):
    """Answer each companyconcept request from *bodies*, by tag."""
    asked = []

    def fake_fetch(url, **kw):
        # Not rstrip: it strips CHARACTERS, so "Assets.json" came back
        # as "Asset" and every fixture missed.
        tag = url.rsplit("/", 1)[-1].removesuffix(".json")
        asked.append(tag)
        return bodies.get(tag)

    monkeypatch.setattr(E, "_fetch", fake_fetch)
    monkeypatch.setattr(E, "cik_for", lambda t: ("0000320193", "Example"))
    return asked


class TestTheCurrencyIsReadOffTheFigures:

    def test_a_dollar_filer(self, monkeypatch):
        serve(monkeypatch, {"Assets": concept({"USD": [row(1e9)]})})
        assert E.reporting_currency_for("AAPL") == ("USD", None)

    def test_a_euro_filer(self, monkeypatch):
        serve(monkeypatch, {"Assets": concept({"EUR": [row(1e9)]})})
        assert E.reporting_currency_for("SAP") == ("EUR", None)

    def test_units_that_are_not_currencies_are_ignored(self, monkeypatch):
        """shares, pure and USD-per-share all appear in `units`."""
        serve(monkeypatch, {"Assets": concept({
            "shares": [row(1e9)], "pure": [row(0.21)],
            "USD-per-shares": [row(6.1)], "USD": [row(1e9)]})})
        assert E.reporting_currency_for("AAPL") == ("USD", None)

    def test_the_best_supported_currency_wins_a_restatement(self, monkeypatch):
        """A filer that changed presentation currency carries both."""
        serve(monkeypatch, {"Assets": concept({
            "EUR": [row(1e9, "2019-12-31")],
            "USD": [row(2e9, "2025-12-31"), row(2.1e9, "2026-09-30")]})})
        assert E.reporting_currency_for("X") == ("USD", None)


class TestAPresentAndEmptyAnswer:
    """The fault of the week, in EDGAR's shape instead of the provider's."""

    def test_a_currency_key_with_no_rows_is_not_a_currency(self, monkeypatch):
        serve(monkeypatch, {"Assets": concept({"USD": []}),
                            "StockholdersEquity": concept({"USD": []}),
                            "Revenues": concept({"USD": []})})
        code, why = E.reporting_currency_for("AAPL")
        assert code is None
        assert why and "no monetary" in why

    def test_rows_without_a_value_do_not_count(self, monkeypatch):
        serve(monkeypatch, {"Assets": concept({"USD": [{"end": "2026-09-30"}]}),
                            "StockholdersEquity": None, "Revenues": None})
        code, why = E.reporting_currency_for("AAPL")
        assert code is None and why

    def test_it_falls_through_to_the_next_tag(self, monkeypatch):
        """Revenues is the least consistently tagged of the three, which is
        why Assets is asked for first - but a filer missing Assets must not
        cost us the currency."""
        asked = serve(monkeypatch, {
            "Assets": concept({"USD": []}),
            "StockholdersEquity": concept({"GBP": [row(5e8)]})})
        assert E.reporting_currency_for("GSK") == ("GBP", None)
        assert asked[:2] == ["Assets", "StockholdersEquity"]


class TestItNeverRaisesOnTheValuationPath:

    def test_no_contact_configured_is_a_reason_not_an_exception(self, monkeypatch):
        import public_data

        monkeypatch.delenv(public_data.PUBLIC_DATA_CONTACT_VAR, raising=False)
        code, why = E.reporting_currency_for("AAPL")
        assert code is None
        assert why and "contact address" in why

    def test_a_company_edgar_does_not_list(self, monkeypatch):
        monkeypatch.setattr(E, "cik_for", lambda t: None)
        code, why = E.reporting_currency_for("NESN.SW")
        assert code is None
        assert why and "no filer" in why

    def test_a_transport_failure(self, monkeypatch):
        def explode(url, **kw):
            raise OSError("connection reset")

        monkeypatch.setattr(E, "cik_for", lambda t: ("0000320193", "X"))
        monkeypatch.setattr(E, "_fetch", explode)
        code, why = E.reporting_currency_for("AAPL")
        assert code is None
        assert why and "failed" in why

    def test_an_unreadable_body(self, monkeypatch):
        serve(monkeypatch, {"Assets": "{not json",
                            "StockholdersEquity": None, "Revenues": None})
        code, why = E.reporting_currency_for("AAPL")
        assert code is None and why


class TestTheFallbackAndItsSource:
    """Which source answered, and that it is recorded.

    A broken EDGAR path with a working provider behind it returns the right
    answer and tells nobody. That is what this records.
    """

    def test_edgar_answering_is_recorded_as_edgar(self, monkeypatch):
        serve(monkeypatch, {"Assets": concept({"USD": [row(1e9)]})})
        monkeypatch.setattr(M, "_reporting_currency_lookup",
                            lambda t: (_ for _ in ()).throw(
                                AssertionError("the provider must not be "
                                               "asked when EDGAR answered")))
        assert M.fetch_reporting_currency("AAPL") == "USD"
        assert M.reporting_currency_source("AAPL") == M.CURRENCY_SOURCE_EDGAR

    def test_the_provider_answering_is_recorded_as_the_provider(self, monkeypatch):
        monkeypatch.setattr(E, "reporting_currency_for",
                            lambda t: (None, "EDGAR was not asked"))
        monkeypatch.setattr(M, "_reporting_currency_lookup",
                            lambda t: ("JPY", None))
        assert M.fetch_reporting_currency("TM") == "JPY"
        assert M.reporting_currency_source("TM") == M.CURRENCY_SOURCE_PROVIDER

    def test_neither_answering_records_no_source(self, monkeypatch):
        monkeypatch.setattr(E, "reporting_currency_for", lambda t: (None, "no"))
        monkeypatch.setattr(M, "_reporting_currency_lookup",
                            lambda t: (None, "the provider is down"))
        assert M.fetch_reporting_currency("AAPL") is None
        assert M.reporting_currency_source("AAPL") is None

    def test_the_providers_failure_still_reaches_the_caller(self, monkeypatch):
        """The three-outcome contract. A caller that refuses on a failure
        note must still get one, or an outage reads as a permanent property
        of the listing - which is the mistake this week opened with."""
        monkeypatch.setattr(E, "reporting_currency_for", lambda t: (None, "no"))
        monkeypatch.setattr(M, "_reporting_currency_lookup",
                            lambda t: (None, "the provider is down"))
        code, failure = M._currency_with_source("AAPL")
        assert code is None
        assert failure == "the provider is down"

    def test_a_disagreeing_series_stays_the_third_outcome(self, monkeypatch):
        """(None, None): the provider answered and its rows do not agree.
        Not a failure, and not a currency."""
        monkeypatch.setattr(E, "reporting_currency_for", lambda t: (None, "no"))
        monkeypatch.setattr(M, "_reporting_currency_lookup",
                            lambda t: (None, None))
        assert M._currency_with_source("AAPL") == (None, None)

    def test_edgars_own_reason_is_not_passed_off_as_an_outage(self, monkeypatch):
        """An unconfigured contact address is not the provider being down.
        Returning EDGAR's reason here would make every instance without one
        refuse every foreign listing."""
        monkeypatch.setattr(
            E, "reporting_currency_for",
            lambda t: (None, "no SEC contact address is configured"))
        monkeypatch.setattr(M, "_reporting_currency_lookup",
                            lambda t: ("USD", None))
        code, failure = M._currency_with_source("AAPL")
        assert (code, failure) == ("USD", None)

    def test_clearing_caches_clears_the_recorded_source(self, monkeypatch):
        monkeypatch.setattr(E, "reporting_currency_for", lambda t: (None, "no"))
        monkeypatch.setattr(M, "_reporting_currency_lookup",
                            lambda t: ("USD", None))
        M.fetch_reporting_currency("AAPL")
        assert M.reporting_currency_source("AAPL")
        M.clear_caches()
        assert M.reporting_currency_source("AAPL") is None


class TestTheCheapEndpoint:

    def test_companyfacts_is_not_what_is_fetched(self):
        """companyfacts carries every fact a filer ever tagged and runs to
        megabytes. Paying that per company for three letters, on the
        valuation path, is the trade this avoids."""
        assert "companyconcept" in E._CONCEPT_URL
        assert "companyfacts" not in E._CONCEPT_URL

    def test_assets_is_asked_for_before_revenue(self):
        """Revenues is among the least consistently used tags in US GAAP."""
        assert E.CURRENCY_TAGS[0] == "Assets"
        assert E.CURRENCY_TAGS.index("Revenues") == len(E.CURRENCY_TAGS) - 1


# ---------------------------------------------------------------------------
# The field is served, with the real value in it
# ---------------------------------------------------------------------------
#
# Mutation testing put both API fields back to a hardcoded None and the
# whole suite stayed green: the response-shape tests pin that the KEYS
# exist, which a null satisfies. A provenance field that is always null is
# worse than no field, because the canary reads it and would report
# "nothing recorded where the figure came from" for every company forever.

from fastapi.testclient import TestClient

import api
from test_market_data import (AAPL_BALANCE, AAPL_CASHFLOW, AAPL_INCOME,
                              AAPL_INFO, FakeTicker, frame, install)


class TestTheApiServesTheSourceNotJustTheKey:

    def _body(self, monkeypatch, *, crumbed=True):
        """crumbed=True is a laptop: quoteSummary answers and carries
        financialCurrency. crumbed=False is Render, where it 401s and the
        field is absent, which is the path EDGAR and the timeseries lookup
        are reached by."""
        info = dict(AAPL_INFO)
        if not crumbed:
            info.pop("financialCurrency", None)
        install(monkeypatch, FakeTicker(
            info=info, income=frame(AAPL_INCOME),
            balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))
        return TestClient(api.app).get("/valuation/AAPL").json()

    def test_the_currency_itself_is_served(self, monkeypatch):
        monkeypatch.setattr(E, "reporting_currency_for",
                            lambda t: (None, "not configured"))
        body = self._body(monkeypatch)
        assert body.get("reporting_currency") == "USD", body.get("message")

    def test_the_profile_field_is_named_when_it_answers(self, monkeypatch):
        """The laptop path, which recorded nothing until it was noticed."""
        monkeypatch.setattr(E, "reporting_currency_for",
                            lambda t: (None, "not configured"))
        body = self._body(monkeypatch)
        assert body.get("reporting_currency_source") == M.CURRENCY_SOURCE_PROFILE

    def test_the_provider_lookup_is_named_when_it_answers(self, monkeypatch):
        monkeypatch.setattr(E, "reporting_currency_for",
                            lambda t: (None, "not configured"))
        # Stubbed because with no financialCurrency this path makes a real
        # request, and a test that reaches the network is a test that fails
        # for the wrong reason.
        monkeypatch.setattr(M, "_reporting_currency_lookup",
                            lambda t: ("USD", None))
        body = self._body(monkeypatch, crumbed=False)
        assert body.get("reporting_currency_source") == M.CURRENCY_SOURCE_PROVIDER

    def test_the_edgar_source_reaches_the_response(self, monkeypatch):
        """The case the canary will eventually require."""
        monkeypatch.setattr(E, "reporting_currency_for", lambda t: ("USD", None))
        body = self._body(monkeypatch, crumbed=False)
        assert body.get("reporting_currency_source") == M.CURRENCY_SOURCE_EDGAR

    def test_the_canary_would_accept_what_the_api_serves(self, monkeypatch):
        """End to end, in the direction that matters: the backend's label
        and the canary's list are the same strings. Pinned separately in
        test_canary.py, and checked here against a real response rather
        than against a constant."""
        from tools.canary import check_currency_source

        monkeypatch.setattr(E, "reporting_currency_for",
                            lambda t: (None, "not configured"))
        body = self._body(monkeypatch)
        assert check_currency_source("AAPL", body) == []
