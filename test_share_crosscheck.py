"""
Phase 2, shadow mode: the share count measured against the filings.

Nothing in here changes a figure. It exists because the two share counts we
can get disagreed by 33% for NVO and nothing noticed, and because the
fallback that produces our figure only runs when the quote endpoint gave
nothing - so at the moment it matters there is no second figure to compare
against. From a laptop the quote answers and the divergence is invisible;
from a datacentre IP only the fallback is available and nothing is
watching. See DCFValaution/dcf-valuation-app#4.

WHAT THIS WOULD NOT HAVE CAUGHT
-------------------------------
The ADR fault of 9 December. A foreign filer tags its diluted average as
filed, in ordinary shares, so EDGAR's figure for Toyota sits on the same
basis as the wrong one we used and would have agreed with it. The
depositary ratio shows up only when the count in use is the ADR-basis one,
and even then this reports that the two disagree rather than which is
right.

Run with:  python -m pytest test_share_crosscheck.py -v
"""

import json

import pytest

import edgar_data as E
import market_data as M
from market_data import CompanyFinancials


@pytest.fixture(autouse=True)
def _clear():
    M.clear_caches()
    yield
    M.clear_caches()


@pytest.fixture(autouse=True)
def _contact(monkeypatch):
    import public_data

    monkeypatch.setenv(public_data.PUBLIC_DATA_CONTACT_VAR,
                       "Tests nobody@example.com")


def shares_body(rows, unit="shares"):
    return json.dumps({
        "cik": 320193, "taxonomy": "us-gaap",
        "tag": "WeightedAverageNumberOfDilutedSharesOutstanding",
        "units": {unit: rows},
    })


def row(val, end, form="10-Q"):
    return {"end": end, "val": val, "accn": "x", "fy": 2026, "fp": "Q3",
            "form": form, "filed": end}


def serve(monkeypatch, body):
    monkeypatch.setattr(E, "cik_for", lambda t: ("0000320193", "Example"))
    monkeypatch.setattr(E, "_fetch", lambda url, **kw: body)


class TestFetchingTheDilutedAverage:

    def test_the_newest_period_wins(self, monkeypatch):
        serve(monkeypatch, shares_body([
            row(15_000_000_000, "2024-09-30"),
            row(14_532_182_000, "2026-09-30"),
            row(14_800_000_000, "2025-09-30")]))
        count, as_of, why = E.diluted_share_count_for("AAPL")
        assert (count, as_of, why) == (14_532_182_000.0, "2026-09-30", None)

    def test_the_newest_wins_even_when_it_is_not_last(self, monkeypatch):
        """A tag a filer stopped using keeps answering forever, and a chain
        that falls back by preference rather than by date reaches into the
        past without saying so. A share count from 2013 once did."""
        serve(monkeypatch, shares_body([
            row(14_532_182_000, "2026-09-30"),
            row(20_000_000_000, "2013-09-30")]))
        count, as_of, _why = E.diluted_share_count_for("AAPL")
        assert (count, as_of) == (14_532_182_000.0, "2026-09-30")

    def test_a_non_share_unit_is_ignored(self, monkeypatch):
        serve(monkeypatch, shares_body([row(1e9, "2026-09-30")], unit="USD"))
        count, _as_of, why = E.diluted_share_count_for("AAPL")
        assert count is None
        assert why and "does not tag" in why

    def test_a_present_and_empty_answer(self, monkeypatch):
        serve(monkeypatch, shares_body([]))
        count, _as_of, why = E.diluted_share_count_for("AAPL")
        assert count is None and why

    def test_rows_without_a_value_or_a_date_are_skipped(self, monkeypatch):
        serve(monkeypatch, shares_body([
            {"end": "2026-09-30"}, {"val": 1e9}]))
        count, _as_of, why = E.diluted_share_count_for("AAPL")
        assert count is None and why

    def test_a_zero_count_is_not_a_count(self, monkeypatch):
        serve(monkeypatch, shares_body([row(0, "2026-09-30")]))
        count, _as_of, why = E.diluted_share_count_for("AAPL")
        assert count is None and why

    def test_no_substitute_measurement_is_asked_for(self):
        """ONE TAG, deliberately. A point-in-time count is not a weighted
        average, and substituting one for the other is what put a
        snapshot into the denominator in the first place."""
        assert E._DILUTED_SHARES_TAG == (
            "WeightedAverageNumberOfDilutedSharesOutstanding")
        assert "Basic" not in E._DILUTED_SHARES_TAG
        assert "EntityCommonStock" not in E._DILUTED_SHARES_TAG

    def test_it_never_raises(self, monkeypatch):
        import public_data

        monkeypatch.delenv(public_data.PUBLIC_DATA_CONTACT_VAR, raising=False)
        count, as_of, why = E.diluted_share_count_for("AAPL")
        assert (count, as_of) == (None, None)
        assert why and "contact address" in why

    def test_an_unlisted_company(self, monkeypatch):
        monkeypatch.setattr(E, "cik_for", lambda t: None)
        count, _as_of, why = E.diluted_share_count_for("NESN.SW")
        assert count is None and "no filer" in why

    def test_a_transport_failure(self, monkeypatch):
        monkeypatch.setattr(E, "cik_for", lambda t: ("0000320193", "X"))
        monkeypatch.setattr(
            E, "_fetch",
            lambda url, **kw: (_ for _ in ()).throw(OSError("reset")))
        count, _as_of, why = E.diluted_share_count_for("AAPL")
        assert count is None and "failed" in why


def fin_with(shadow=None, as_of=None):
    profile = {}
    if shadow is not None:
        profile["edgarDilutedShares"] = shadow
    if as_of is not None:
        profile["edgarDilutedSharesAsOf"] = as_of
    return CompanyFinancials(ticker="X", profile=profile)


class TestTheComparison:

    def test_agreement_is_reported_as_agreement(self):
        """AAPL measured: 14,532,182,000 against 14,532,259,000."""
        got = M.share_count_crosscheck(
            fin_with(14_532_182_000.0, "2026-09-30"), 14_532.259)
        assert got["agrees"] is True
        assert abs(got["divergence"]) < 1e-4

    def test_the_nvo_gap_is_reported_as_disagreement(self):
        """4,414,845,124 against the quote's 3,329,169,869: 33% apart, and
        the whole reason this exists."""
        got = M.share_count_crosscheck(
            fin_with(4_414_845_124.0, "2026-09-30"), 3_329.169869)
        assert got["agrees"] is False
        assert got["divergence"] == pytest.approx(0.326, abs=0.01)

    def test_nothing_is_said_when_edgar_did_not_answer(self):
        """Which is every instance with no contact address configured."""
        assert M.share_count_crosscheck(fin_with(), 14_532.259) is None

    def test_nothing_is_said_without_a_figure_to_compare(self):
        assert M.share_count_crosscheck(fin_with(14_532_182_000.0), None) is None
        assert M.share_count_crosscheck(fin_with(14_532_182_000.0), 0) is None

    def test_the_as_of_date_is_carried(self):
        """A count from an older quarter is not wrong, but a reader
        comparing two figures needs to know they are from one date."""
        got = M.share_count_crosscheck(
            fin_with(14_532_182_000.0, "2026-06-30"), 14_532.259)
        assert got["edgar_as_of"] == "2026-06-30"

    def test_both_figures_are_in_the_same_unit(self):
        """One in millions and one in units is how a 1,000,000x divergence
        gets reported as a finding."""
        got = M.share_count_crosscheck(
            fin_with(14_532_182_000.0), 14_532.259)
        assert got["used_millions"] == pytest.approx(14_532.259)
        assert got["edgar_millions"] == pytest.approx(14_532.182)

    def test_a_buyback_sized_gap_still_agrees(self):
        """The tolerance has to be wider than an ordinary buyback between
        two reporting dates, or this is red for every company forever."""
        got = M.share_count_crosscheck(fin_with(14_400_000_000.0), 14_532.259)
        assert got["agrees"] is True

    def test_the_tolerance_is_far_above_the_measured_agreement(self):
        assert M.SHARE_COUNT_TOLERANCE == 0.01


class TestItIsShadowOnly:
    """The claim that matters: no figure moves."""

    def test_the_resolved_count_ignores_edgar_entirely(self):
        used, _source = M._resolve_shares(
            CompanyFinancials(
                ticker="X",
                profile={"sharesOutstanding": 1_000_000_000.0,
                         "edgarDilutedShares": 9_999_999_999.0}),
            100.0)
        assert used == pytest.approx(1_000.0), (
            "the share count in use must not move while this is a shadow")

    def test_the_crosscheck_does_no_io(self, monkeypatch):
        """It is reached from base_year_from(), which is a pure function of
        its argument and has to stay one: a second I/O path down there
        once valued the placeholder ticker GOOD with a real company's
        revenue."""
        def explode(*a, **k):
            raise AssertionError("share_count_crosscheck must not fetch")

        monkeypatch.setattr(E, "diluted_share_count_for", explode)
        monkeypatch.setattr(M, "edgar_diluted_shares", explode)
        monkeypatch.setattr(M, "_browser_session", explode)

        got = M.share_count_crosscheck(fin_with(14_532_182_000.0), 14_532.259)
        assert got is not None


class TestTheSignOfTheGap:
    """Which side the gap falls on must not decide whether it is reported.

    A mutant that compared the divergence without taking its absolute value
    survived the first round: every case above had EDGAR's count ABOVE the
    one in use, and an unsigned comparison passes all of them. The case it
    would have waved through is the one shaped like the ADR fault - our
    count far higher than the filings' - which is the direction that
    produced a $20.08 valuation against a $209.53 price.
    """

    def test_a_count_far_above_the_filings_is_a_disagreement(self):
        """Toyota's shape: 11,778M in use against 1,173M filed."""
        got = M.share_count_crosscheck(fin_with(1_173_600_000.0), 11_778.2)
        assert got["divergence"] < 0, "our count is the larger one here"
        assert got["agrees"] is False, (
            "a count 10x the filings' is not agreement, whichever side it "
            "falls on")

    def test_both_directions_of_a_small_gap_still_agree(self):
        above = M.share_count_crosscheck(fin_with(10_050_000_000.0), 10_000.0)
        below = M.share_count_crosscheck(fin_with(9_950_000_000.0), 10_000.0)
        assert above["agrees"] is True and below["agrees"] is True

    def test_both_directions_of_a_large_gap_disagree(self):
        above = M.share_count_crosscheck(fin_with(12_000_000_000.0), 10_000.0)
        below = M.share_count_crosscheck(fin_with(8_000_000_000.0), 10_000.0)
        assert above["agrees"] is False and below["agrees"] is False


class TestTheApiServesTheFiguresAndNotJustTheKey:
    """A response-shape test is satisfied by a null. Twice now a mutant has
    survived by serving one, so these assert the values."""

    def _body(self, monkeypatch, shadow):
        import api
        from test_market_data import (AAPL_BALANCE, AAPL_CASHFLOW,
                                      AAPL_INCOME, AAPL_INFO, FakeTicker,
                                      frame, install)
        from fastapi.testclient import TestClient

        monkeypatch.setattr(M, "edgar_diluted_shares",
                            lambda t: (shadow, "2026-09-30", None)
                            if shadow else (None, None, "nothing"))
        install(monkeypatch, FakeTicker(
            info=dict(AAPL_INFO), income=frame(AAPL_INCOME),
            balance=frame(AAPL_BALANCE), cashflow=frame(AAPL_CASHFLOW)))
        return TestClient(api.app).get("/valuation/AAPL").json()

    def test_the_comparison_reaches_the_response(self, monkeypatch):
        body = self._body(monkeypatch, 14_532_182_000.0)
        got = (body.get("base_year") or {}).get("shares_crosscheck")
        assert got is not None, body.get("message")
        assert got["edgar_millions"] == pytest.approx(14_532.182)
        assert got["used_millions"] > 0
        assert "agrees" in got

    def test_a_disagreement_reaches_the_response_as_one(self, monkeypatch):
        """Serving the figures while always reporting agreement would be
        worse than serving nothing."""
        body = self._body(monkeypatch, 1_000_000_000.0)
        got = (body.get("base_year") or {}).get("shares_crosscheck")
        assert got is not None and got["agrees"] is False

    def test_it_is_null_when_edgar_did_not_answer(self, monkeypatch):
        body = self._body(monkeypatch, None)
        assert (body.get("base_year") or {}).get("shares_crosscheck") is None

    def test_the_valuation_itself_is_unaffected(self, monkeypatch):
        """The whole point of a shadow."""
        with_shadow = self._body(monkeypatch, 1_000_000_000.0)
        without = self._body(monkeypatch, None)
        assert (with_shadow["intrinsic_value_per_share"]
                == without["intrinsic_value_per_share"])
