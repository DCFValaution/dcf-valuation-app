"""The denominator, when Yahoo retires the field it used to come from.

WHAT HAPPENED
-------------
On 9 December 2026 the fundamentals-timeseries endpoint was measured for
AAPL. Asked for the share counts the statements had always carried:

    annualDilutedAverageShares       0 rows
    annualBasicAverageShares         0 rows
    quarterlyDilutedAverageShares    0 rows
    annualOrdinarySharesNumber       4 rows
    quarterlyOrdinarySharesNumber    5 rows

The averages had been retired, the same week and the same way
`annualTotalRevenue` was: served as HTTP 200 with a meta block and no
rows. So every income statement row arrived with
`weightedAverageShsOutDil` set to None, on every path, including from a
developer's own machine.

`_resolve_shares` has five fallbacks and the last two - the profile's
`sharesOutstanding`, then `marketCap / price` - both read a profile built
from quoteSummary, which needs a crumb a datacentre IP does not get. So
on Render there was nothing left: every company was refused for want of a
denominator, before suitability was ever evaluated, with the sentence
about the discount rate that `MARKET_DATA_UNAVAILABLE` carries.

Locally none of this showed, because the quote endpoint answers a
residential IP and `sharesOutstanding` covered it. That is the whole
reason this file asserts against the shape rather than against a number.

WHAT IS ASSERTED
----------------
That a point-in-time count is recovered from the endpoint that still
answers; that it is chosen by its date rather than its position in the
response, because this endpoint serves oldest-first while the statements
serve newest-first; that it never displaces a count the quote endpoint
did supply; and that it is labelled as the point-in-time figure it is,
rather than inheriting the "quote: sharesOutstanding" wording that was
true before December 2026 and is not always true now.

Run with:  python -m pytest test_share_count.py -v
"""

import pytest

import market_data as M
from test_market_data import (AAPL_BALANCE, AAPL_CASHFLOW, AAPL_INCOME,
                              AAPL_INFO, FakeTicker, frame, install)
from test_warning_tiers import _fin


@pytest.fixture(autouse=True)
def _clear_caches():
    M.clear_caches()
    yield
    M.clear_caches()


@pytest.fixture(autouse=True)
def _no_live_calls(monkeypatch):
    """Nothing in this file may reach the network.

    Both lookups are guarded, not just the one under test: a test that
    fell through to the real endpoint would pass or fail with Yahoo's
    mood, and this file exists precisely because the live data changed
    underneath a passing suite.
    """
    def no_shares(ticker):
        raise AssertionError("unexpected live share-count lookup")

    def no_currency(ticker):
        raise AssertionError("unexpected live currency lookup")

    monkeypatch.setattr(M, "fetch_ordinary_share_count", no_shares)
    monkeypatch.setattr(M, "fetch_reporting_currency", no_currency)
    monkeypatch.setattr(M, "_reporting_currency_lookup", no_currency)


class FakeResponse:
    def __init__(self, text, status_code=200):
        self.text = text
        self.status_code = status_code


def serve(monkeypatch, response, record=None):
    """Answer the timeseries request without a network."""
    class Session:
        def get(self, url, params=None, timeout=None):
            if record is not None:
                record.append({"url": url, "params": params})
            return response
    monkeypatch.setattr(M, "_browser_session", lambda: Session())


def _cell(as_of, raw):
    return ('{"dataId":20100,"asOfDate":"' + as_of + '","periodType":"12M",'
            '"currencyCode":"USD","reportedValue":{"raw":' + str(raw) + ','
            '"fmt":"x"}}')


# What the endpoint served on 9 December 2026: the averages present and
# empty, the ordinary counts carrying rows, OLDEST FIRST.
RETIRED_AVERAGES_BODY = (
    '{"timeseries":{"result":['
    '{"meta":{"symbol":["AAPL"],"type":["annualDilutedAverageShares"]}},'
    '{"meta":{"symbol":["AAPL"],"type":["annualOrdinarySharesNumber"]},'
    '"timestamp":[1696032000,1727654400,1759190400],'
    '"annualOrdinarySharesNumber":['
    + _cell("2023-09-30", 15550061000) + ','
    + _cell("2025-09-30", 14772000000) + ','
    + _cell("2026-09-30", 14532259000) +
    ']}'
    '],"error":null}}'
)

# Rows deliberately out of order, with the newest in the MIDDLE.
#
# RETIRED_AVERAGES_BODY is oldest-first, which is how Yahoo serves it -
# and that makes "take the last row" and "take the newest row"
# indistinguishable against it. Mutation testing found exactly that:
# deleting the date comparison altogether left the suite green. Nothing
# promises an order on this endpoint, so the only safe reading is by
# date, and this is the fixture that can tell the two apart.
SCRAMBLED_BODY = (
    '{"timeseries":{"result":['
    '{"meta":{"symbol":["AAPL"],"type":["annualOrdinarySharesNumber"]},'
    '"annualOrdinarySharesNumber":['
    + _cell("2024-09-30", 15116786000) + ','
    + _cell("2026-09-30", 14532259000) + ','
    + _cell("2023-09-30", 15550061000) +
    ']}'
    '],"error":null}}'
)


# Every requested type retired: HTTP 200, meta only. The outage shape.
NO_ROWS_BODY = (
    '{"timeseries":{"result":['
    '{"meta":{"symbol":["AAPL"],"type":["annualOrdinarySharesNumber"]}},'
    '{"meta":{"symbol":["AAPL"],"type":["quarterlyOrdinarySharesNumber"]}}'
    '],"error":null}}'
)


class TestTheCountComesOffTheEndpointThatStillAnswers:
    def test_a_count_is_recovered_when_the_averages_are_retired(
            self, monkeypatch):
        monkeypatch.undo()
        serve(monkeypatch, FakeResponse(RETIRED_AVERAGES_BODY))

        count, as_of = M.fetch_ordinary_share_count("AAPL")

        assert count == 14532259000.0
        assert as_of == "2026-09-30"

    def test_the_newest_row_wins_not_the_first_one(self, monkeypatch):
        """THE ORDERING TRAP.

        This endpoint serves oldest-first; the statements serve
        newest-first. Reading position 0 here - the habit the rest of the
        module teaches - yields a count from 2023, three years stale, off
        by a billion shares, and nothing in the output would say so.
        """
        monkeypatch.undo()
        serve(monkeypatch, FakeResponse(RETIRED_AVERAGES_BODY))

        count, as_of = M.fetch_ordinary_share_count("AAPL")

        assert count != 15550061000.0, "that is the OLDEST row, not the newest"
        assert as_of != "2023-09-30"

    def test_the_date_decides_not_the_position(self, monkeypatch):
        """Not first, not last: by date.

        The previous test only rules out the first row, and against an
        oldest-first body that is also what "take the last one" does. So
        this body puts the newest row in the middle, where neither end
        finds it.
        """
        monkeypatch.undo()
        serve(monkeypatch, FakeResponse(SCRAMBLED_BODY))

        count, as_of = M.fetch_ordinary_share_count("AAPL")

        assert as_of == "2026-09-30", "the newest date, wherever it sits"
        assert count == 14532259000.0
        assert count != 15550061000.0, "that is the last row in this body"
        assert count != 15116786000.0, "and that is the first"

    def test_the_averages_are_still_asked_for(self, monkeypatch):
        """Only outstanding-share names, and both of them.

        annualShareIssued is deliberately absent: it counts stock held in
        treasury as well as outstanding stock, and only the outstanding
        count belongs under a per-share figure. For AAPL the two are
        identical, because Apple retires its buybacks - so this assertion
        is the only thing that notices, and a company holding treasury
        stock would be divided by too large a number with nothing at all
        to show it.
        """
        monkeypatch.undo()
        record = []
        serve(monkeypatch, FakeResponse(RETIRED_AVERAGES_BODY), record)

        M.fetch_ordinary_share_count("AAPL")

        asked = record[0]["params"]["type"].split(",")
        assert "annualOrdinarySharesNumber" in asked
        assert "quarterlyOrdinarySharesNumber" in asked
        assert "annualShareIssued" not in asked, \
            "issued shares are not outstanding shares"
        assert len(asked) > 1, \
            "one name is what took the site down twice in a week"


class TestAFailedLookupIsNotAShareCount:
    def test_no_rows_yields_nothing(self, monkeypatch):
        monkeypatch.undo()
        serve(monkeypatch, FakeResponse(NO_ROWS_BODY))
        assert M.fetch_ordinary_share_count("AAPL") == (None, None)

    def test_a_non_200_yields_nothing(self, monkeypatch):
        monkeypatch.undo()
        serve(monkeypatch, FakeResponse(RETIRED_AVERAGES_BODY, status_code=429))
        assert M.fetch_ordinary_share_count("AAPL") == (None, None)

    def test_an_unparseable_body_yields_nothing(self, monkeypatch):
        monkeypatch.undo()
        serve(monkeypatch, FakeResponse("<html>nope</html>"))
        assert M.fetch_ordinary_share_count("AAPL") == (None, None)

    def test_a_raising_session_yields_nothing(self, monkeypatch):
        """No exception escapes: a missing denominator is handled downstream.

        This fetch runs inside fetch_financials, which already has its own
        refusal for a company it cannot describe. Letting a transport
        error out of here would turn one absent figure into a failure of
        the whole fetch.
        """
        monkeypatch.undo()

        class Boom:
            def get(self, *a, **k):
                raise OSError("connection reset")

        monkeypatch.setattr(M, "_browser_session", lambda: Boom())
        assert M.fetch_ordinary_share_count("AAPL") == (None, None)

    def test_a_meta_block_is_never_a_share_count(self, monkeypatch):
        """THE SAME DEFENSIVE GUARD THE CURRENCY PARSER HAS, ASSERTED HERE TOO.

        As Yahoo serves it, `meta` is an object and `timestamp` holds bare
        integers, so the two isinstance guards already skip both and
        naming them changes nothing. Mutation testing duly reported the
        exclusion as unasserted in this parser even after the currency
        parser's copy was pinned - the two are separate lines and a test
        of one says nothing about the other.

        What it would cost here is worse than in the currency parser. A
        currency taken from metadata is wrong and visible. A share count
        taken from metadata is a number, it divides, and the per-share
        figure it produces looks like every other per-share figure.
        """
        monkeypatch.undo()
        body = (
            '{"timeseries":{"result":['
            '{"meta":[' + _cell("2026-09-30", 999000000) + '],'
            '"timestamp":[' + _cell("2026-09-30", 888000000) + ']}'
            '],"error":null}}'
        )
        serve(monkeypatch, FakeResponse(body))

        count, as_of = M.fetch_ordinary_share_count("AAPL")

        assert count is None,             "metadata is not a share count, whatever shape it arrives in"
        assert as_of is None

    def test_a_zero_count_is_not_a_count(self, monkeypatch):
        """Zero shares is not a company; it is a bad row.

        It also divides.
        """
        monkeypatch.undo()
        body = (
            '{"timeseries":{"result":['
            '{"meta":{"symbol":["AAPL"],"type":["annualOrdinarySharesNumber"]},'
            '"annualOrdinarySharesNumber":[' + _cell("2026-09-30", 0) + ']}'
            '],"error":null}}'
        )
        serve(monkeypatch, FakeResponse(body))
        assert M.fetch_ordinary_share_count("AAPL") == (None, None)


class TestItFillsTheProfileOnlyWhenTheQuoteEndpointDidNot:
    """The wiring, not the fetcher.

    The fetcher being correct proves nothing about production if nothing
    calls it, and it has to be called from fetch_financials rather than
    from _resolve_shares: base_year_from() is a pure function of
    CompanyFinancials, and a network call inside its call tree walks past
    every test that fakes a company by faking fetch_financials.
    """

    def _crumb_free_info(self):
        """AAPL's info as Render sees it: no quote fields at all."""
        info = dict(AAPL_INFO)
        for key in ("sharesOutstanding", "marketCap", "financialCurrency"):
            info.pop(key, None)
        return info

    def _render(self, monkeypatch):
        """Put fetch_financials on the crumb-free path, offline.

        crumb_free_profile itself is stubbed rather than exercised: it
        reaches the search and chart endpoints, and what is under test
        here is whether fetch_financials fills the count it leaves empty -
        not how that function rebuilds the rest of a profile.
        """
        monkeypatch.setattr(M, "_looks_like_a_real_quote", lambda info: False)
        monkeypatch.setattr(M, "_with_computed_beta",
                            lambda profile, ticker: None)
        monkeypatch.setattr(M, "crumb_free_profile", lambda ticker: {
            "symbol": ticker,
            "companyName": "Apple Inc.",
            "sector": "Technology",
            "industry": "Consumer Electronics",
            "exchange": "NMS",
            "beta": None,
            "marketCap": None,
            "price": 280.0,
            "priceAsOf": "2026-12-08",
            "priceAsOfText": "8 December 2026",
            "priceIsLastKnown": False,
            # What the real one sets, and the whole reason for this fix.
            "sharesOutstanding": None,
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "profileSource": "crumb-free fallback (chart + search)",
        })

    def test_the_count_is_fetched_when_the_profile_has_none(self, monkeypatch):
        monkeypatch.setattr(M, "fetch_ordinary_share_count",
                            lambda t: (14532259000.0, "2026-09-30"))
        monkeypatch.setattr(M, "_reporting_currency_lookup",
                            lambda t: ("USD", None))
        self._render(monkeypatch)
        install(monkeypatch, FakeTicker(
            info=self._crumb_free_info(), income=frame(AAPL_INCOME),
            balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

        fin = M.fetch_financials("AAPL")

        assert fin.profile.get("sharesOutstanding") == 14532259000.0
        assert "OrdinarySharesNumber" in fin.profile.get(
            "sharesOutstandingSource", "")
        assert "2026-09-30" in fin.profile.get("sharesOutstandingSource", "")

    def test_a_quoted_count_is_never_overwritten(self, monkeypatch):
        """Where the quote endpoint works, nothing changes.

        The quoted figure is the same measurement from a source with a
        more recent date, and replacing it with a statement date would
        quietly change the denominator for every company whose data is
        complete.
        """
        def must_not_run(ticker):
            raise AssertionError(
                "the quote endpoint supplied a count; this must not be asked")

        monkeypatch.setattr(M, "fetch_ordinary_share_count", must_not_run)
        monkeypatch.setattr(M, "_reporting_currency_lookup",
                            lambda t: ("USD", None))
        install(monkeypatch, FakeTicker(
            info=dict(AAPL_INFO), income=frame(AAPL_INCOME),
            balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

        fin = M.fetch_financials("AAPL")

        assert fin.profile.get("sharesOutstanding") == \
            AAPL_INFO["sharesOutstanding"]
        assert fin.profile.get("sharesOutstandingSource") is None

    def test_a_failed_lookup_leaves_the_profile_alone(self, monkeypatch):
        """And does not put None where a number should be."""
        monkeypatch.setattr(M, "fetch_ordinary_share_count",
                            lambda t: (None, None))
        monkeypatch.setattr(M, "_reporting_currency_lookup",
                            lambda t: ("USD", None))
        self._render(monkeypatch)
        install(monkeypatch, FakeTicker(
            info=self._crumb_free_info(), income=frame(AAPL_INCOME),
            balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))

        fin = M.fetch_financials("AAPL")

        assert not fin.profile.get("sharesOutstanding")
        assert fin.profile.get("sharesOutstandingSource") is None


class TestTheSourceIsNamedHonestly:
    """A point-in-time count must not be reported as the quote's.

    `_resolve_shares` said "quote: sharesOutstanding" for this branch
    unconditionally. Since December 2026 the figure can just as well have
    come from the fundamentals endpoint, measured on a filing date rather
    than today, and a reader comparing two companies is entitled to know
    which they are looking at.
    """

    def test_the_carried_source_is_used_when_there_is_one(self):
        fin = _fin()
        fin.profile["sharesOutstanding"] = 14532259000.0
        fin.profile["sharesOutstandingSource"] = (
            "statements: OrdinarySharesNumber (point-in-time, no weighted "
            "average, as of 2026-09-30)")
        for row in fin.income:
            row["weightedAverageShsOutDil"] = None
            row["weightedAverageShsOut"] = None

        count, source = M._resolve_shares(fin, 280.0)

        assert count == pytest.approx(14532.259)
        assert "OrdinarySharesNumber" in source
        assert "2026-09-30" in source
        assert not source.startswith("quote:"), \
            "this figure did not come from the quote endpoint"

    def test_the_quote_wording_survives_where_it_is_still_true(self):
        fin = _fin()
        fin.profile["sharesOutstanding"] = 14532182000.0
        fin.profile.pop("sharesOutstandingSource", None)
        for row in fin.income:
            row["weightedAverageShsOutDil"] = None
            row["weightedAverageShsOut"] = None

        _, source = M._resolve_shares(fin, 280.0)

        assert source.startswith("quote:")

    def test_the_statements_still_win_over_both(self):
        """Precedence is unchanged: a weighted average beats a snapshot.

        This is the whole reason the new source sits where it does. A
        company whose statements carry a diluted average must still be
        divided by it.
        """
        fin = _fin()
        fin.profile["sharesOutstanding"] = 999_000_000_000.0
        fin.profile["sharesOutstandingSource"] = "statements: Ordinary"
        fin.income[0]["weightedAverageShsOutDil"] = 15_000_000_000.0

        count, source = M._resolve_shares(fin, 280.0)

        assert count == pytest.approx(15000.0)
        assert "Diluted" in source
