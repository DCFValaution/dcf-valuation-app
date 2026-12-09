"""One spelling of a class share, everywhere.

WHAT WENT WRONG, AND WHY A TEST DID NOT CATCH IT
------------------------------------------------
Yahoo lists Berkshire's B shares as `BRK-B` and Brown-Forman's as `BF-B`.
Wikipedia's S&P 500 table, and most of the world, writes `BRK.B` and
`BF.B`. The rewrite between the two existed - `_search_query` - and it had
a test. But it was wired into the search box and nowhere else, so:

    BF.B    FAIL  The price source returned no price for BF.B.
    BF-B    OK    cap=13967506350.0  price=30.45
    BRK.B   FAIL  The price source returned no price for BRK.B.
    BRK-B   OK    cap=825728855.0    price=581.95

A reader could find Berkshire in the dropdown and then be told its price
could not be found. And `COMPANY_SIC`, generated from that same Wikipedia
table, carried the dotted form into Coca-Cola's peer group, where `BF.B`
was dropped as "no figures" on every single run - a real peer lost to a
punctuation mark.

The old test asked "does the search box rewrite the ticker?". It passed.
The question that matters is "does ANY path send the dot to the
provider?", so that is what the walk below asks, over the entry points as
they exist at the time the test runs rather than a list written by hand.
"""

import inspect

import pytest

import market_data as M
from company_sic_data import COMPANY_SIC
from market_data import yahoo_symbol

DOTTED, HYPHEN = "BRK.B", "BRK-B"


class TestTheRewrite:

    @pytest.mark.parametrize("given, expected", [
        ("BRK.B", "BRK-B"),
        ("BF.B", "BF-B"),
        ("brk.b", "brk-b"),
    ])
    def test_a_dotted_class_share_becomes_the_hyphenated_one(self, given,
                                                             expected):
        assert yahoo_symbol(given) == expected

    def test_it_is_idempotent_so_layering_it_is_safe(self):
        """Applied at the entry point AND by a caller must be harmless."""
        assert yahoo_symbol(yahoo_symbol(DOTTED)) == HYPHEN
        assert yahoo_symbol(HYPHEN) == HYPHEN

    @pytest.mark.parametrize("ticker", [
        "AAPL", "MSFT", "BRK-B", "", "BRK.XY", "TOOLONGTICKER.B", "BRK..B",
        "RDS.A.B",
    ])
    def test_it_leaves_everything_else_exactly_as_it_was(self, ticker):
        """A narrow pattern on purpose: one to five letters, dot, one letter.

        Anything else is either an ordinary ticker or something this app
        has no business reinterpreting.
        """
        assert yahoo_symbol(ticker) == ticker


def _ticker_entry_points():
    """Every public market_data function whose first argument is a ticker.

    Discovered rather than listed, so an entry point added tomorrow is
    covered by this test on the day it is written. That is the whole
    difference between this test and the one the bug walked past.
    """
    for name, fn in sorted(vars(M).items()):
        if name.startswith("_") or not inspect.isfunction(fn):
            continue
        if getattr(fn, "__module__", None) != M.__name__:
            continue
        params = list(inspect.signature(fn).parameters)
        if params and params[0] == "ticker":
            yield name, fn


class TestEveryPathSendsTheHyphen:

    def test_the_walk_finds_the_entry_points_it_is_meant_to_cover(self):
        """A guard on the guard: silence here would pass vacuously."""
        found = {name for name, _ in _ticker_entry_points()}
        for expected in ("fetch_market_figures", "fetch_financials",
                         "fetch_classification", "fetch_dividends",
                         "fetch_also_watched", "fetch_beta",
                         "fetch_ttm_base", "fetch_reporting_currency"):
            assert expected in found, expected

    @pytest.mark.parametrize("name, fn", list(_ticker_entry_points()),
                             ids=lambda v: v if isinstance(v, str) else "")
    def test_no_entry_point_sends_a_dotted_ticker_to_the_provider(
            self, name, fn, monkeypatch):
        asked: list[str] = []

        def record(url, params, what, ticker):
            asked.append(f"{url} {params!r}")
            raise M.DataUnavailableError(f"stubbed for {what}")

        class Recorder:
            def get(self, url, **kwargs):
                asked.append(f"{url} {kwargs.get('params')!r}")
                raise AssertionError("stubbed session")

        monkeypatch.setattr(M, "_get_json", record)
        monkeypatch.setattr(M, "_browser_session", lambda *a, **k: Recorder())
        M.clear_caches()
        try:
            fn(DOTTED)
        except Exception:
            pass   # Every one of these fails on the stub; what it ASKED is
                   # the whole point, and it asked before it failed.

        joined = " | ".join(asked)
        assert DOTTED not in joined, \
            f"{name} sent the dotted ticker: {joined}"


class TestTheGeneratedTable:

    def test_the_sic_table_holds_no_dotted_tickers(self):
        """It is generated from Wikipedia, which spells them with dots.

        `tools/refresh_company_sic.py` now normalises at that edge. This
        test is what keeps a regeneration from quietly undoing it.
        """
        dotted = [t for t in COMPANY_SIC if "." in t]
        assert dotted == [], dotted

    def test_the_two_class_shares_are_present_under_their_real_symbols(self):
        """Brown-Forman and Berkshire are both real peers to real groups."""
        assert COMPANY_SIC.get("BF-B") == "2080"
        assert COMPANY_SIC.get("BRK-B") == "6331"

    def test_berkshire_is_in_the_table_once(self):
        """`BRK.B` and `BRK-B` were both there, the same company twice.

        Harmless for the beta lookup, not harmless for a peer group: it
        would have offered the same company two slots out of six.
        """
        berkshire = [t for t in COMPANY_SIC if t.replace(".", "-") == "BRK-B"]
        assert berkshire == ["BRK-B"]
