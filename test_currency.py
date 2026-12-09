"""
Currency conversion: the statements are restated into the currency the share
trades in, before anything reads them.

Three things are being protected.

That a company which reports and trades in one currency is untouched. Not
"close enough" - untouched, because the conversion never runs for it. That
is the whole no-regression story and it is asserted structurally rather than
numerically: a numeric comparison against live data cannot prove it, since
the same code run twice already differs in the eighth decimal as the market
capitalisation moves.

That a converted company is converted correctly, and in the right direction.
A rate applied the wrong way round is wrong by its own square and still
looks like a number - TSM was valued at $3,958 against a $435 price before
any of this existed.

And that a company whose currency cannot be established is refused. That
case used to proceed, which was tolerable only while nothing converted.

Run with:  python -m pytest test_currency.py -v
"""

import pytest

import market_data as M
from test_market_data import (AAPL_BALANCE, AAPL_CASHFLOW, AAPL_INCOME,
                              AAPL_INFO, FakeTicker, frame, install)


@pytest.fixture(autouse=True)
def _clear_caches():
    M.clear_caches()
    yield
    M.clear_caches()


@pytest.fixture(autouse=True)
def _no_live_calls(monkeypatch):
    """Nothing here may reach the network.

    The reporting-currency lookup and the FX fetch both make their own
    requests, and a test that silently fell through to the real endpoints
    would pass or fail with the weather.
    """
    def no_lookup(ticker):
        raise AssertionError("unexpected live currency lookup")

    monkeypatch.setattr(M, "fetch_reporting_currency", no_lookup)
    # Both of them: currency_pair_of calls the richer one, so guarding only
    # the thin wrapper left the path these tests actually take unguarded.
    monkeypatch.setattr(M, "_reporting_currency_lookup", no_lookup)
    monkeypatch.setattr(M, "_fx_close",
                        lambda symbol: (_ for _ in ()).throw(
                            AssertionError("unexpected live FX call")))


def foreign_info(reporting="TWD", trading="USD", **overrides):
    info = dict(AAPL_INFO)
    info["financialCurrency"] = reporting
    info["currency"] = trading
    info.update(overrides)
    return info


def pin_fx(monkeypatch, rate, as_of="2026-10-12"):
    """Serve one rate, and its exact inverse, without touching the network."""
    def close(symbol):
        if symbol.endswith("=X") and len(symbol) == 8:
            frm, to = symbol[0:3], symbol[3:6]
            if (frm, to) == ("TWD", "USD"):
                return (rate, as_of)
            if (frm, to) == ("USD", "TWD"):
                return (1.0 / rate, as_of)
        return None
    monkeypatch.setattr(M, "_fx_close", close)


# ---------------------------------------------------------------------------
# A company that reports and trades in one currency is untouched
# ---------------------------------------------------------------------------

def test_a_usd_company_is_never_converted(monkeypatch):
    """The structural no-regression proof.

    convert_statements() is the only thing this feature does to a company's
    figures. If it is never called, nothing downstream can have moved.
    """
    called = []
    real = M.convert_statements
    monkeypatch.setattr(M, "convert_statements",
                        lambda *a, **k: called.append(a) or real(*a, **k))

    install(monkeypatch, FakeTicker(
        info=AAPL_INFO, income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    fin = M.fetch_financials("AAPL")

    assert called == [], "a USD company must not be put through conversion"
    assert fin.fx is None
    assert (fin.reporting_currency, fin.trading_currency) == ("USD", "USD")


def test_a_usd_company_keeps_every_figure_exactly(monkeypatch):
    """Not approximately: the same float objects' values, compared with ==."""
    install(monkeypatch, FakeTicker(
        info=AAPL_INFO, income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))
    fin = M.fetch_financials("AAPL")

    assert fin.income[0]["revenue"] == 416_161e6
    assert fin.balance[0]["longTermDebt"] == 78_328e6
    assert fin.balance[0]["cashAndCashEquivalents"] == 35_934e6
    assert fin.cashflow[0]["capitalExpenditure"] == -12_715e6
    # Share counts are counts, not money, in either currency.
    assert fin.income[0]["weightedAverageShsOutDil"] == 15_004.7e6


def test_the_identity_rate_is_exactly_one():
    """x * 1.0 == x, which is what makes the no-op exact rather than close."""
    rate = M.fetch_fx_rate("USD", "USD")
    assert rate["rate"] == 1.0
    assert rate["pair"] is None


# ---------------------------------------------------------------------------
# A foreign company is converted, in the right direction
# ---------------------------------------------------------------------------

def test_statements_are_restated_into_the_trading_currency(monkeypatch):
    pin_fx(monkeypatch, 0.03134403)
    install(monkeypatch, FakeTicker(
        info=foreign_info(), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    fin = M.fetch_financials("TSM")

    assert fin.fx["pair"] == "TWDUSD=X"
    assert fin.income[0]["revenue"] == pytest.approx(416_161e6 * 0.03134403)
    assert fin.balance[0]["longTermDebt"] == pytest.approx(78_328e6 * 0.03134403)
    assert fin.cashflow[0]["capitalExpenditure"] == pytest.approx(
        -12_715e6 * 0.03134403)


def test_the_rate_is_applied_the_right_way_round(monkeypatch):
    """TWD is worth far less than a dollar, so the figures must get smaller.

    Inverting the rate is the classic silent fault: it is wrong by the square
    of the rate and still produces a plausible-looking number.
    """
    pin_fx(monkeypatch, 0.03134403)
    install(monkeypatch, FakeTicker(
        info=foreign_info(), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    fin = M.fetch_financials("TSM")
    assert fin.income[0]["revenue"] < 416_161e6 / 10


def test_a_currency_worth_more_than_a_dollar_grows_the_figures(monkeypatch):
    """The direction check that the TWD case cannot make: GBP is worth more."""
    def close(symbol):
        return {"GBPUSD=X": (1.3245033, "2026-10-12"),
                "USDGBP=X": (1 / 1.3245033, "2026-10-12")}.get(symbol)
    monkeypatch.setattr(M, "_fx_close", close)
    install(monkeypatch, FakeTicker(
        info=foreign_info(reporting="GBP"), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    fin = M.fetch_financials("BTI")
    assert fin.income[0]["revenue"] == pytest.approx(416_161e6 * 1.3245033)
    assert fin.income[0]["revenue"] > 416_161e6


def test_share_counts_and_the_price_are_left_alone(monkeypatch):
    """They are already in the trading currency, or are not money at all."""
    pin_fx(monkeypatch, 0.03134403)
    install(monkeypatch, FakeTicker(
        info=foreign_info(), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    fin = M.fetch_financials("TSM")
    assert fin.income[0]["weightedAverageShsOutDil"] == 15_004.7e6
    assert fin.profile["price"] == AAPL_INFO["currentPrice"]
    assert fin.profile["marketCap"] == AAPL_INFO["marketCap"]


def test_the_rate_and_its_date_are_recorded_not_just_applied(monkeypatch):
    """The figure now moves with this rate, so it is part of the workings."""
    pin_fx(monkeypatch, 0.03134403)
    install(monkeypatch, FakeTicker(
        info=foreign_info(), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    _, meta = M.base_year_from(M.fetch_financials("TSM"))
    assert meta["reporting_currency"] == "TWD"
    assert meta["currency"] == "USD"
    assert meta["fx"]["pair"] == "TWDUSD=X"
    assert meta["fx"]["as_of"] == "2026-10-12"
    assert "TWD" in meta["currency_source"] and "USD" in meta["currency_source"]


# ---------------------------------------------------------------------------
# The crumb-free reporting-currency lookup
#
# These exercise the function's own body rather than stubbing it out. The
# other tests here replace it wholesale, which is right for them and was
# wrong as the only coverage: a typo inside it - a timeout constant that did
# not exist - was swallowed by its own exception handler and surfaced as
# "the data provider did not say which currency TSM reports in". The suite
# was entirely green while production refused every foreign listing.
# ---------------------------------------------------------------------------

class FakeResponse:
    def __init__(self, text, status_code=200):
        self.text = text
        self.status_code = status_code


def serve(monkeypatch, response, record=None):
    """Answer the timeseries request without a network."""
    class Session:
        def get(self, url, params=None, timeout=None):
            if record is not None:
                record.append({"url": url, "params": params, "timeout": timeout})
            return response
    monkeypatch.setattr(M, "_browser_session", lambda: Session())


# A real response, trimmed: this is the shape Yahoo actually returns.
TSM_TIMESERIES = (
    '{"timeseries":{"result":[{"meta":{"symbol":["TSM"],'
    '"type":["annualTotalRevenue"]},"timestamp":[1767139200],'
    '"annualTotalRevenue":[{"dataId":20100,"asOfDate":"2025-12-31",'
    '"periodType":"12M","currencyCode":"TWD",'
    '"reportedValue":{"raw":3809054300000.0,"fmt":"3.81T"}}]}]}}'
)


def test_the_reporting_currency_is_read_from_the_statements(monkeypatch):
    monkeypatch.undo()
    serve(monkeypatch, FakeResponse(TSM_TIMESERIES))
    assert M.fetch_reporting_currency("TSM") == "TWD"


def test_the_lookup_actually_issues_a_request(monkeypatch):
    """Guards the call itself, which is where the typo was."""
    monkeypatch.undo()
    calls = []
    serve(monkeypatch, FakeResponse(TSM_TIMESERIES), record=calls)

    assert M.fetch_reporting_currency("TSM") == "TWD"
    assert len(calls) == 1
    call = calls[0]
    assert call["url"].endswith("/TSM")
    # SEVERAL FIELDS, not one. Asking for annualTotalRevenue alone is
    # what December 2026 cost us, so the assertion is that more than one
    # is asked for and that the retired one is still among them - if
    # Yahoo brings it back we want it again.
    requested = call["params"]["type"].split(",")
    assert len(requested) > 1, f"one field is a single point of failure: {requested}"
    assert "annualTotalRevenue" in requested
    assert "annualNetIncome" in requested
    assert isinstance(call["timeout"], (int, float)) and call["timeout"] > 0


@pytest.mark.parametrize("body, why", [
    ('{"timeseries":{"result":[{"meta":{}}]}}', "no rows, so no currency"),
    ('{"timeseries":{"result":[{"a":[{"currencyCode":"TWD"}],'
     '"b":[{"currencyCode":"USD"}]}]}}', "restated: two currencies, so a guess"),
])
def test_an_unusable_response_yields_nothing(monkeypatch, body, why):
    monkeypatch.undo()
    serve(monkeypatch, FakeResponse(body))
    assert M.fetch_reporting_currency("TSM") is None, why


def test_a_non_200_yields_nothing(monkeypatch):
    monkeypatch.undo()
    serve(monkeypatch, FakeResponse(TSM_TIMESERIES, status_code=429))
    assert M.fetch_reporting_currency("TSM") is None


def test_a_transport_failure_is_logged_not_silently_swallowed(monkeypatch, caplog):
    monkeypatch.undo()

    class Exploding:
        def get(self, *a, **k):
            raise RuntimeError("connection reset")
    monkeypatch.setattr(M, "_browser_session", lambda: Exploding())

    with caplog.at_level("WARNING"):
        assert M.fetch_reporting_currency("TSM") is None
    assert "connection reset" in caplog.text


# ---------------------------------------------------------------------------
# What cannot be established is refused
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("missing", ["currency", "financialCurrency"])
def test_an_unstated_currency_is_refused(monkeypatch, missing):
    info = {k: v for k, v in AAPL_INFO.items() if k != missing}
    # (None, None): the source ANSWERED and its rows do not name one
    # currency. That is a fact about the listing, so the permanent refusal
    # is right here. The source failing is a different case and gets a
    # different answer - see the test below it.
    monkeypatch.setattr(M, "_reporting_currency_lookup",
                        lambda ticker: (None, None))
    install(monkeypatch, FakeTicker(
        info=info, income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    with pytest.raises(M.UnsupportedListingError, match="did not say which currency"):
        M.fetch_financials("X")


def test_a_missing_rate_refuses_rather_than_valuing_unconverted(monkeypatch):
    """The failure this whole feature exists to avoid."""
    monkeypatch.setattr(M, "_fx_close", lambda symbol: None)
    install(monkeypatch, FakeTicker(
        info=foreign_info(), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    with pytest.raises(M.UnsupportedListingError, match="exchange rate could not"):
        M.fetch_financials("TSM")


def test_a_rate_that_disagrees_with_its_inverse_is_refused(monkeypatch):
    """The only independent check available on a number that scales everything."""
    def close(symbol):
        return {"TWDUSD=X": (0.03134403, "2026-10-12"),
                # Implies 0.0303, about 3% away - far outside quoting noise.
                "USDTWD=X": (33.0, "2026-10-12")}.get(symbol)
    monkeypatch.setattr(M, "_fx_close", close)
    install(monkeypatch, FakeTicker(
        info=foreign_info(), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    with pytest.raises(M.UnsupportedListingError, match="exchange rate could not"):
        M.fetch_financials("TSM")


def test_a_quiet_inverse_does_not_block_a_good_rate(monkeypatch):
    """The cross-check is a veto on disagreement, not a second requirement."""
    monkeypatch.setattr(M, "_fx_close", lambda symbol: (
        (0.03134403, "2026-10-12") if symbol == "TWDUSD=X" else None))
    install(monkeypatch, FakeTicker(
        info=foreign_info(), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    fin = M.fetch_financials("TSM")
    assert fin.fx["cross_check"] is None
    assert fin.income[0]["revenue"] == pytest.approx(416_161e6 * 0.03134403)


def test_a_non_positive_rate_is_refused(monkeypatch):
    monkeypatch.setattr(M, "_fx_close", lambda symbol: (0.0, "2026-10-12"))
    install(monkeypatch, FakeTicker(
        info=foreign_info(), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    with pytest.raises(M.UnsupportedListingError, match="exchange rate could not"):
        M.fetch_financials("TSM")


# ---------------------------------------------------------------------------
# The sentence the exchange rate buys
# ---------------------------------------------------------------------------

class _FakeReport:
    """Just enough of a report for the clause builder."""

    def __init__(self, meta, name="Novo Nordisk A/S"):
        self.meta = meta
        self.company_name = name


def test_a_converted_company_gets_the_exchange_rate_sentence():
    from analysis import fx_conversion_clause

    clause = fx_conversion_clause(_FakeReport({
        "reporting_currency": "DKK", "currency": "USD",
        "fx": {"rate": 0.147841, "pair": "DKK/USD", "as_of": "2026-11-13",
               "basis": "cross-rate computed from the EUR/DKK and EUR/USD "
                        "European Central Bank euro foreign exchange "
                        "reference rates"},
    }))
    assert clause is not None
    assert "reported in DKK" in clause
    assert "converted to USD" in clause
    assert "0.147841" in clause
    assert "DKK/USD, 2026-11-13" in clause
    # The ECB's licence requires a derived figure to say it was derived.
    assert "cross-rate computed" in clause
    assert "European Central Bank" in clause


def test_the_sentence_names_the_basis_the_rate_actually_came_from():
    """A published pair must not be described as a computed one."""
    from analysis import fx_conversion_clause

    clause = fx_conversion_clause(_FakeReport({
        "reporting_currency": "EUR", "currency": "USD",
        "fx": {"rate": 1.1052, "pair": "EUR/USD", "as_of": "2026-11-13",
               "basis": "published European Central Bank euro foreign "
                        "exchange reference rates"},
    }))
    assert "published European Central Bank" in clause
    assert "cross-rate" not in clause


def test_a_company_that_needs_no_conversion_gets_no_sentence():
    """fetch_fx_rate returns a 1.0 identity with pair None for these.

    Without the pair check that identity produced a sentence saying a US
    filer's dollars had been converted into dollars at 1.
    """
    from analysis import fx_conversion_clause

    assert fx_conversion_clause(_FakeReport({
        "reporting_currency": "USD", "currency": "USD",
        "fx": {"rate": 1.0, "pair": None, "as_of": None,
               "cross_check": None},
    })) is None


def test_no_fx_at_all_gets_no_sentence():
    from analysis import fx_conversion_clause

    assert fx_conversion_clause(_FakeReport({"fx": None})) is None
    assert fx_conversion_clause(_FakeReport({})) is None


def test_the_clause_is_the_tail_of_the_full_note(monkeypatch):
    """One source for the wording: the note must end with this exact string."""
    import analysis as A

    pin_fx(monkeypatch, 0.03134403)
    install(monkeypatch, FakeTicker(
        info=foreign_info(), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))
    monkeypatch.setattr(A, "fetch_financials", M.fetch_financials)
    # The non-USD refusal gate is held off for this test ON PURPOSE. It
    # stops any company that reports in another currency from being valued
    # at all, which makes the conversion machinery below unreachable through
    # the API while it is on. The machinery is still correct and still has
    # to stay correct, so it keeps its test rather than rotting behind a
    # gate that is meant to come off once the share basis is established.
    monkeypatch.setattr(M, "refuse_unless_us_dollars", lambda fin: None)
    monkeypatch.setattr(A, "refuse_unless_us_dollars", lambda fin: None)

    report = A.value_company("TSM")
    clause = A.fx_conversion_clause(report)
    note = A.honesty_note(report)
    assert clause, "the fixture company reports in TWD and trades in USD"
    assert note.endswith(clause), (
        "the app appends this clause to a note it rebuilds locally, so the "
        "backend's note must end with exactly it")


def test_the_api_sends_the_clause_for_a_converted_company(monkeypatch):
    """The app cannot append what it was never sent."""
    from fastapi.testclient import TestClient

    import analysis as A
    import api

    pin_fx(monkeypatch, 0.03134403)
    install(monkeypatch, FakeTicker(
        info=foreign_info(), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))
    monkeypatch.setattr(A, "fetch_financials", M.fetch_financials)
    # The non-USD refusal gate is held off for this test ON PURPOSE. It
    # stops any company that reports in another currency from being valued
    # at all, which makes the conversion machinery below unreachable through
    # the API while it is on. The machinery is still correct and still has
    # to stay correct, so it keeps its test rather than rotting behind a
    # gate that is meant to come off once the share basis is established.
    monkeypatch.setattr(M, "refuse_unless_us_dollars", lambda fin: None)
    monkeypatch.setattr(A, "refuse_unless_us_dollars", lambda fin: None)

    body = TestClient(api.app).get("/valuation/TSM").json()
    assert body.get("fx_clause"), "fx_clause was null for a converted company"
    assert "reported in TWD" in body["fx_clause"]
    assert body["note"].endswith(body["fx_clause"])


# ---------------------------------------------------------------------------
# The shape production actually serves
# ---------------------------------------------------------------------------
# Every test above this section hands the fetch a profile with
# financialCurrency on it. That is what a residential IP gets: quoteSummary
# answers, the reporting currency is read straight off it, and the
# timeseries lookup is never reached.
#
# Production is not that. It runs on a datacentre IP, quoteSummary answers
# 401 without a crumb, and the timeseries endpoint is the ONLY source of a
# reporting currency there is. So the single path that every real request
# depends on was the one path nothing here exercised - and when Yahoo
# retired annualTotalRevenue in December 2026 it went down for a day with
# the suite green throughout.
# ---------------------------------------------------------------------------

# A real response, trimmed. annualTotalRevenue is present AND EMPTY, as
# Yahoo serves it since December 2026, so the currency has to come from one
# of the others - which is the whole reason several are asked for.
RETIRED_FIELD_BODY = (
    '{"timeseries":{"result":['
    '{"meta":{"symbol":["AAPL"],"type":["annualTotalRevenue"]}},'
    '{"meta":{"symbol":["AAPL"],"type":["annualNetIncome"]},'
    '"timestamp":[1767139200],'
    '"annualNetIncome":[{"dataId":20100,"asOfDate":"2025-09-27",'
    '"periodType":"12M","currencyCode":"USD",'
    '"reportedValue":{"raw":112010000000.0,"fmt":"112.01B"}}]}'
    '],"error":null}}'
)

# What the endpoint served all through the outage: HTTP 200, a meta block
# for the field asked for, and nothing else in it.
EMPTY_200_BODY = (
    '{"timeseries":{"result":['
    '{"meta":{"symbol":["AAPL"],"type":["annualTotalRevenue"]}}'
    '],"error":null}}'
)


def _no_profile_currency():
    """AAPL's info as a datacentre IP sees it: no quoteSummary fields.

    `currency` survives because it comes from the chart endpoint, which
    needs no crumb and never broke. `financialCurrency` does not.
    """
    info = dict(AAPL_INFO)
    info.pop("financialCurrency", None)
    return info


def test_the_currency_comes_from_the_timeseries_when_the_profile_has_none(
        monkeypatch):
    """The production path, end to end, with a retired field in the way."""
    monkeypatch.undo()
    serve(monkeypatch, FakeResponse(RETIRED_FIELD_BODY))
    install(monkeypatch, FakeTicker(
        info=_no_profile_currency(), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    fin = M.fetch_financials("AAPL")

    assert fin.reporting_currency == "USD", \
        "read off annualNetIncome, because annualTotalRevenue came back empty"
    assert fin.trading_currency == "USD"
    assert fin.fx is None, "nothing to convert between two USDs"


def test_one_retired_field_cannot_take_the_lookup_down(monkeypatch):
    """The same body, at the level of the lookup itself."""
    monkeypatch.undo()
    serve(monkeypatch, FakeResponse(RETIRED_FIELD_BODY))
    assert M._reporting_currency_lookup("AAPL") == ("USD", None)


def test_an_empty_200_is_the_sources_failure_not_the_companys(monkeypatch):
    """The outage, reproduced.

    HTTP 200 carrying no rows used to be indistinguishable from a company
    that does not state its currency, because the only guard was on the
    status code. It is now named as what it is.
    """
    monkeypatch.undo()
    serve(monkeypatch, FakeResponse(EMPTY_200_BODY))

    code, failure = M._reporting_currency_lookup("AAPL")
    assert code is None
    assert failure, "an empty 200 is a failure, not an unknown"
    assert "no data rows" in failure
    # And the thin wrapper still answers None, for the one caller that
    # cannot act on the difference.
    assert M.fetch_reporting_currency("AAPL") is None


def test_the_outage_now_refuses_as_a_market_data_problem(monkeypatch):
    """What a reader is told when the source cannot name the currency.

    `unsupported_listing` reads as though the company were at fault and
    retrying were pointless, and that is what every ticker in the index
    got for a day. This is the transient failure it really was.
    """
    monkeypatch.undo()
    serve(monkeypatch, FakeResponse(EMPTY_200_BODY))
    install(monkeypatch, FakeTicker(
        info=_no_profile_currency(), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    with pytest.raises(M.DataUnavailableError) as caught:
        M.fetch_financials("AAPL")

    message = str(caught.value)
    assert "isn't available right now" in message
    assert "Try again later" in message
    assert "does not value this listing" not in message, \
        "that is the permanent refusal, and this is not permanent"


def test_a_dead_source_is_not_reported_as_an_unsupported_listing(monkeypatch):
    """The two refusals must not be swapped, in either direction."""
    monkeypatch.setattr(M, "_reporting_currency_lookup",
                        lambda ticker: (None, "the lookup returned HTTP 503"))
    install(monkeypatch, FakeTicker(
        info=_no_profile_currency(), income=frame(AAPL_INCOME),
        balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

    with pytest.raises(M.DataUnavailableError):
        M.fetch_financials("AAPL")

    # UnsupportedListingError is not a DataUnavailableError, so a test that
    # only caught the base class would pass with the old behaviour.
    assert not issubclass(M.UnsupportedListingError, M.DataUnavailableError)


def test_a_non_usd_filer_still_resolves_through_the_timeseries(monkeypatch):
    """The fallback has to carry foreign filers too, not just the easy case."""
    monkeypatch.undo()
    serve(monkeypatch, FakeResponse(TSM_TIMESERIES))
    assert M._reporting_currency_lookup("TSM") == ("TWD", None)


def test_a_meta_block_is_never_data(monkeypatch):
    """A DEFENSIVE GUARD, AND IT HAS TO STAY ONE.

    As Yahoo serves it today, `meta` is an object and `timestamp` holds
    bare integers, so both are already skipped by the isinstance guards in
    `_timeseries_rows_and_codes` and the explicit exclusion of their names
    changes nothing. That made the exclusion unasserted: it could be
    deleted and the whole suite stayed green.

    Unasserted is not the same as unnecessary. If `meta` ever arrives as a
    list of objects, counting it would make a response carrying nothing
    but metadata look like a response carrying data - which is precisely
    the December 2026 outage, running in the opposite direction: instead
    of a good response read as empty, an empty one read as good, and a
    currency taken from a block that describes the request rather than the
    company.

    So the shape is fed in deliberately here, and the exclusion is what
    stands between it and a wrong answer.
    """
    monkeypatch.undo()
    body = (
        '{"timeseries":{"result":['
        '{"meta":[{"symbol":"AAPL","type":"annualTotalRevenue",'
        '"currencyCode":"ZWL"}],'
        '"timestamp":[{"value":1767139200,"currencyCode":"ZWL"}]}'
        '],"error":null}}'
    )
    serve(monkeypatch, FakeResponse(body))

    rows, codes = M._timeseries_rows_and_codes(body)
    assert rows == 0, "metadata is not data, whatever shape it arrives in"
    assert codes == set(), "and it cannot supply a currency"

    code, failure = M._reporting_currency_lookup("AAPL")
    assert code is None
    assert failure and "no data rows" in failure, \
        "a response of pure metadata is the source failing, not an answer"
