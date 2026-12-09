"""The trailing figures the multiples divide by, when Yahoo retires those too.

WHAT HAPPENED
-------------
On 9 December 2026, with the first two outages of the week already fixed,
the relative lens still refused Microsoft:

    Only one of the multiples appropriate to Microsoft Corporation could
    be applied (P/E), and a relative valuation resting on a single
    multiple is too fragile to report.

`company_figures` carried a market cap, an enterprise value, net income,
debt, cash, shares and common equity - and `revenue: None`,
`ebitda: None`. Measured that day:

    trailingTotalRevenue                 0 rows
    trailingOperatingRevenue             346.44B
    trailingEBITDA                       0 rows
    trailingOperatingIncome              163.19B
    trailingDepreciationAndAmortization  42.13B

The third retired field name of the week, served the same way as the
other two: HTTP 200 with a meta block and no rows. Everything in
`_FIGURE_SERIES` that still had a working name was present; the two that
did not were the two that fed EV/EBITDA and Price/Sales.

WHAT IS ASSERTED
----------------
That each figure now has several candidate series and takes the first
that answers, with the retired name kept at the front so a restored one
is used again. That EBITDA is CALCULATED - operating income plus
depreciation and amortisation, both off the filings - rather than taken
from Yahoo's trailingNormalizedEBITDA, which still answers and is
deliberately not used. That the same arithmetic runs for the company and
for every peer. And that a company missing either component has no
EBITDA, which drops it from the EV/EBITDA median alone and leaves it in
the group for the other multiples.

Run with:  python -m pytest test_market_figures.py -v
"""

from datetime import date

import pytest

import market_data as M
import relative as R
from price_source import LatestClose


@pytest.fixture(autouse=True)
def _clear_caches():
    M.clear_caches()
    yield
    M.clear_caches()


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


def _row(as_of, raw, currency="USD"):
    return {"dataId": 1, "asOfDate": as_of, "periodType": "TTM",
            "currencyCode": currency,
            "reportedValue": {"raw": raw, "fmt": "x"}}


def _result(series, rows):
    """One result entry, the way the endpoint shapes it.

    A retired series is `meta` and nothing else - which is exactly how it
    arrives, and why `rows=[]` here is the outage rather than a company
    that does not report the figure.
    """
    entry = {"meta": {"symbol": ["MSFT"], "type": [series]}}
    if rows:
        entry["timestamp"] = [1767139200] * len(rows)
        entry[series] = rows
    return entry


# What production received: the two retired names present and empty, the
# replacements carrying rows.
PRODUCTION_BODY = {"timeseries": {"result": [
    _result("trailingTotalRevenue", []),
    _result("trailingEBITDA", []),
    _result("trailingOperatingRevenue", [_row("2026-09-30", 346_441_000_000.0)]),
    _result("trailingOperatingIncome", [_row("2026-09-30", 163_191_000_000.0)]),
    _result("trailingDepreciationAndAmortization",
            [_row("2026-09-30", 42_131_000_000.0)]),
    _result("trailingNetIncomeCommonStockholders",
            [_row("2026-09-30", 142_631_000_000.0)]),
    _result("quarterlyTotalDebt", [_row("2026-09-30", 57_200_000_000.0)]),
    _result("quarterlyCashCashEquivalentsAndShortTermInvestments",
            [_row("2026-09-30", 64_294_000_000.0)]),
    _result("quarterlyOrdinarySharesNumber", [_row("2026-09-30", 7_427_000_000.0)]),
    _result("quarterlyCommonStockEquity", [_row("2026-09-30", 470_509_000_000.0)]),
], "error": None}}


def serve(monkeypatch, payload, record=None):
    """Answer the figures request without a network, and pin the price."""
    class Session:
        def get(self, url, params=None, timeout=None):
            if record is not None:
                record.append({"url": url, "params": params})
            return FakeResponse(payload)

    monkeypatch.setattr(M, "_browser_session", lambda: Session())
    monkeypatch.setattr(M.price_source, "latest_close",
                        lambda symbol: LatestClose(
                            symbol=symbol, price=476.88, as_of=date(2026, 12, 8),
                            currency="USD", name="Microsoft Corporation"))


def _body_without(*series):
    """PRODUCTION_BODY with some series retired as well."""
    kept = []
    for entry in PRODUCTION_BODY["timeseries"]["result"]:
        name = entry["meta"]["type"][0]
        kept.append(_result(name, []) if name in series
                    else {k: v for k, v in entry.items()})
    return {"timeseries": {"result": kept, "error": None}}


class TestEbitdaIsCalculatedNotTaken:
    """The arithmetic, on its own."""

    def test_operating_income_plus_depreciation(self):
        value, source = M._ebitda_of(163_191_000_000.0, 42_131_000_000.0)

        assert value == 205_322_000_000.0
        assert "calculated from the filings" in source
        assert "operating income" in source
        assert "depreciation" in source

    def test_no_operating_income_is_no_ebitda(self):
        assert M._ebitda_of(None, 42_131_000_000.0) == (None, None)

    def test_no_depreciation_is_no_ebitda(self):
        """THE CASE THAT DECIDES A PEER'S FATE.

        Not a guess at zero. A company whose D&A we cannot read is a
        company whose EBITDA we do not know, and substituting zero would
        quietly report its operating income as its EBITDA - too low a
        figure, too high a multiple, and nothing on screen to say so.
        """
        assert M._ebitda_of(163_191_000_000.0, None) == (None, None)

    def test_neither_is_no_ebitda(self):
        assert M._ebitda_of(None, None) == (None, None)

    def test_a_genuine_zero_depreciation_still_counts(self):
        """Zero is a figure; absent is not.

        A company that reports no depreciation has an EBITDA equal to its
        operating income. Treating that as missing would refuse a
        multiple we can compute.
        """
        value, source = M._ebitda_of(9_271_000_000.0, 0.0)

        assert value == 9_271_000_000.0
        assert source


class TestTheFiguresComeOffTheSeriesThatAnswer:
    def test_the_production_shape_yields_both_figures(self, monkeypatch):
        serve(monkeypatch, PRODUCTION_BODY)

        figures = M.fetch_market_figures("MSFT")

        assert figures.revenue == 346_441_000_000.0
        assert figures.revenue_source == "trailingOperatingRevenue"
        assert figures.ebitda == 205_322_000_000.0
        assert "calculated from the filings" in figures.ebitda_source

    def test_the_retired_name_is_preferred_if_it_comes_back(self, monkeypatch):
        """Kept at the front of the tuple, so a restoration is picked up."""
        payload = {"timeseries": {"result": [
            _result("trailingTotalRevenue", [_row("2026-09-30", 999.0)]),
            _result("trailingOperatingRevenue", [_row("2026-09-30", 346.0)]),
            _result("trailingOperatingIncome", [_row("2026-09-30", 100.0)]),
            _result("trailingDepreciationAndAmortization",
                    [_row("2026-09-30", 10.0)]),
            _result("quarterlyOrdinarySharesNumber", [_row("2026-09-30", 7.0)]),
        ], "error": None}}
        serve(monkeypatch, payload)

        figures = M.fetch_market_figures("MSFT")

        assert figures.revenue == 999.0
        assert figures.revenue_source == "trailingTotalRevenue"

    def test_a_depreciation_alternative_is_used(self, monkeypatch):
        """trailingDepreciation is absent for CRM and present for MSFT.

        Measured the same minute, which is why the fallbacks are not
        decoration.
        """
        payload = _body_without("trailingDepreciationAndAmortization")
        payload["timeseries"]["result"].append(
            _result("trailingReconciledDepreciation",
                    [_row("2026-09-30", 42_131_000_000.0)]))
        serve(monkeypatch, payload)

        figures = M.fetch_market_figures("MSFT")

        assert figures.ebitda == 205_322_000_000.0

    def test_every_candidate_is_requested(self, monkeypatch):
        record = []
        serve(monkeypatch, PRODUCTION_BODY, record)

        M.fetch_market_figures("MSFT")

        asked = record[0]["params"]["type"].split(",")
        for name in ("trailingTotalRevenue", "trailingOperatingRevenue",
                     "trailingOperatingIncome",
                     "trailingDepreciationAndAmortization",
                     "trailingReconciledDepreciation"):
            assert name in asked, name

    def test_normalised_ebitda_is_not_asked_for_or_used(self, monkeypatch):
        """YAHOO'S OWN ADJUSTMENT, DECLINED.

        trailingNormalizedEBITDA still answers - 218.32B for MSFT against
        205.32B from the filings - and it is not used. Yahoo decides what
        counts as a one off item, the adjustment runs in the direction
        that raises EBITDA and so lowers EV/EBITDA, and nobody outside
        Yahoo can reconstruct it. Served here deliberately, to prove it
        is ignored rather than merely absent.
        """
        payload = _body_without()
        payload["timeseries"]["result"].append(
            _result("trailingNormalizedEBITDA",
                    [_row("2026-09-30", 218_320_000_000.0)]))
        record = []
        serve(monkeypatch, payload, record)

        figures = M.fetch_market_figures("MSFT")

        assert figures.ebitda == 205_322_000_000.0, \
            "the filings figure, not Yahoo's normalised one"
        assert "trailingNormalizedEBITDA" not in record[0]["params"]["type"]

    def test_no_revenue_series_at_all_is_no_revenue(self, monkeypatch):
        serve(monkeypatch, _body_without("trailingTotalRevenue",
                                         "trailingOperatingRevenue"))

        figures = M.fetch_market_figures("MSFT")

        assert figures.revenue is None
        assert figures.revenue_source is None

    def test_no_depreciation_series_at_all_is_no_ebitda(self, monkeypatch):
        serve(monkeypatch, _body_without(
            "trailingDepreciationAndAmortization"))

        figures = M.fetch_market_figures("MSFT")

        assert figures.ebitda is None
        assert figures.ebitda_source is None
        # And the rest of the response is untouched by it.
        assert figures.net_income == 142_631_000_000.0
        assert figures.revenue == 346_441_000_000.0


def _figures(ticker, **overrides):
    """A peer with everything the multiples need, minus what a test removes."""
    values = dict(
        ticker=ticker, name=f"{ticker} Inc.", trading_currency="USD",
        reporting_currency="USD", price=100.0, revenue=1_000.0,
        ebitda=200.0, net_income=500.0, total_debt=50.0, cash=20.0,
        shares=100.0, common_equity=1_000.0, as_of="2026-09-30")
    values.update(overrides)
    return M.MarketFigures(**values)


class TestAPeerMissingDepreciationLeavesOneMultipleNotTheGroup:
    """The requirement, asserted at the level where it takes effect.

    A company whose D&A cannot be read has no EBITDA. It must not
    therefore vanish from the comparison: its earnings and its revenue are
    still perfectly good, and dropping it from the group would shrink
    every median to punish one missing field.
    """

    def test_it_has_no_ev_ebitda_of_its_own(self):
        value, reason = R.multiple_of(_figures("CRM", ebitda=None),
                                      "ev_ebitda")

        assert value is None
        assert "EBITDA" in reason

    def test_its_other_multiples_still_compute(self):
        peer = _figures("CRM", ebitda=None)

        for name in ("pe", "ps"):
            value, reason = R.multiple_of(peer, name)
            assert value is not None, f"{name}: {reason}"

    def test_it_is_left_out_of_the_ev_ebitda_median_only(self):
        company = _figures("MSFT", ebitda=250.0)
        peers = [_figures("ADBE"), _figures("CDNS"), _figures("CRM", ebitda=None),
                 _figures("INTU"), _figures("NOW")]

        result = R.run_relative(company, peers, R.STANDARD_MULTIPLES)
        by_name = {m.name: m for m in result.multiples}

        assert by_name["ev_ebitda"].peer_count == 4, \
            "the peer with no EBITDA, and only it, is out"
        assert by_name["pe"].peer_count == 5, "and it is still in the group"
        assert by_name["ps"].peer_count == 5

    def test_the_group_itself_is_unchanged(self):
        """Its row is present and says why it has no value.

        A peer silently absent from the table is indistinguishable from a
        peer that was never selected, which is the confusion the whole
        peer_selection block exists to prevent.
        """
        company = _figures("MSFT", ebitda=250.0)
        peers = [_figures("ADBE"), _figures("CRM", ebitda=None), _figures("NOW")]

        result = R.run_relative(company, peers, R.STANDARD_MULTIPLES)
        ev = next(m for m in result.multiples if m.name == "ev_ebitda")

        rows = {row.ticker: row for row in ev.peers}
        assert set(rows) == {"ADBE", "CRM", "NOW"}
        assert rows["CRM"].value is None
        reason = rows["CRM"].excluded_reason
        assert reason and "EBITDA" in reason

    def test_the_company_losing_its_own_ebitda_drops_the_multiple(self):
        """Not the whole valuation: the other two multiples carry it."""
        company = _figures("MSFT", ebitda=None)
        peers = [_figures("ADBE"), _figures("CDNS"), _figures("CRM"),
                 _figures("INTU"), _figures("NOW")]

        result = R.run_relative(company, peers, R.STANDARD_MULTIPLES)
        by_name = {m.name: m for m in result.multiples}

        assert by_name["ev_ebitda"].applicable is False
        assert by_name["pe"].applicable is True
        assert by_name["ps"].applicable is True
