"""The as-filed operating income shadow.

Nothing in the model forecasts, margins or values from EDGAR's operating
income. These tests are about the COMPARISON: that it compares the same
period on both sides, that it says why where it cannot, and that a
reconstruction never reaches it dressed as a filed figure.
"""

import datetime

import pytest

import edgar_data as E
import market_data as M
from market_data import (
    OPERATING_INCOME_TOLERANCE,
    PERIOD_END_TOLERANCE_DAYS,
    operating_income_crosscheck,
    _nearest_period,
)
from tools.canary import report_operating_income_crosscheck


class _Fin:
    """The two fields the crosscheck reads, and nothing else."""

    def __init__(self, income, profile=None):
        self.income = income
        self.profile = profile or {}


def _row(end, operating_income, fiscal_year="2025"):
    return {"date": end, "operatingIncome": operating_income,
            "fiscalYear": fiscal_year, "revenue": 100e9}


# ---------------------------------------------------------------------------
# Matching the period
# ---------------------------------------------------------------------------

class TestThePeriodsAreMatched:
    """The newest from one source against the newest from another is a
    comparison of two different years whenever the sources are a filing
    apart. It would report a divergence for a company that agrees and miss
    one for a company that does not."""

    def test_the_same_period_is_compared(self):
        fin = _Fin([_row("2025-12-31", 14.91e9)],
                   {"edgarOperatingIncome": {"2025-12-31": 13.76e9,
                                             "2024-12-31": 9.99e9}})
        got = operating_income_crosscheck(fin)
        assert got["edgar"] == pytest.approx(13.76e9)
        assert got["edgar_period_end"] == "2025-12-31"
        assert got["divergence"] == pytest.approx((13.76 - 14.91) / 14.91,
                                                  rel=1e-3)
        assert got["agrees"] is False

    def test_a_newer_edgar_year_is_not_borrowed(self):
        """EDGAR files before the aggregator catches up. Taking its newest
        would compare next year's figure against this year's."""
        fin = _Fin([_row("2024-12-31", 9.99e9)],
                   {"edgarOperatingIncome": {"2025-12-31": 13.76e9,
                                             "2024-12-31": 9.99e9}})
        got = operating_income_crosscheck(fin)
        assert got["edgar_period_end"] == "2024-12-31"
        assert got["agrees"] is True

    @pytest.mark.parametrize("used_end,filed_end", [
        ("2026-09-30", "2026-09-26"),   # Apple
        ("2026-01-31", "2026-01-25"),   # NVIDIA
        ("2025-12-31", "2025-12-27"),   # PepsiCo
        ("2025-11-30", "2025-11-28"),   # Adobe
    ])
    def test_a_52_week_year_end_still_matches(self, used_end, filed_end):
        """The aggregator rounds a 52/53-week year-end to the month end it
        is nearest. Matching on the exact date finds nothing for any of
        these, which is a disagreement about how to write a date down and
        not about operating income."""
        fin = _Fin([_row(used_end, 100e9)],
                   {"edgarOperatingIncome": {filed_end: 100e9}})
        got = operating_income_crosscheck(fin)
        assert got["edgar"] == pytest.approx(100e9)
        assert got["edgar_period_end"] == filed_end

    def test_a_year_apart_is_never_matched(self):
        fin = _Fin([_row("2025-12-31", 10e9)],
                   {"edgarOperatingIncome": {"2024-12-31": 9e9}})
        got = operating_income_crosscheck(fin)
        assert got["edgar"] is None
        assert "2024-12-31" in got["why"]

    def test_the_nearer_of_two_candidates_wins(self):
        fin = _Fin([_row("2025-12-31", 10e9)],
                   {"edgarOperatingIncome": {"2025-12-28": 8e9,
                                             "2025-12-30": 9e9}})
        got = operating_income_crosscheck(fin)
        assert got["edgar_period_end"] == "2025-12-30"

    def test_the_tolerance_is_the_tolerance(self):
        inside = (datetime.date(2025, 12, 31)
                  - datetime.timedelta(days=PERIOD_END_TOLERANCE_DAYS))
        outside = inside - datetime.timedelta(days=1)
        assert _nearest_period({inside.isoformat(): 1.0}, "2025-12-31")[1] == 1.0
        assert _nearest_period({outside.isoformat(): 1.0}, "2025-12-31")[1] is None

    def test_an_unreadable_date_is_declined_not_guessed(self):
        assert _nearest_period({"2025-12-31": 1.0}, "?") == (None, None)
        assert _nearest_period({"?": 1.0}, "2025-12-31") == (None, None)


# ---------------------------------------------------------------------------
# Saying why
# ---------------------------------------------------------------------------

class TestItSaysWhyItSaidNothing:
    """Three real cases a reader cannot tell apart from a bare absence: the
    filer tags no operating income at all, the filer stopped tagging it
    years ago, and EDGAR was never asked."""

    def test_an_untagged_filer_is_named_as_one(self):
        fin = _Fin([_row("2025-12-31", 33.94e9)],
                   {"edgarOperatingIncomeWhy":
                    "the filer does not tag an annual operating income"})
        got = operating_income_crosscheck(fin)
        assert got["edgar"] is None
        assert "does not tag" in got["why"]
        assert got["used"] == pytest.approx(33.94e9)

    def test_a_filer_that_stopped_is_told_when_it_stopped(self):
        """Johnson & Johnson last tagged OperatingIncomeLoss for 2014. A
        series that ends eleven years ago is not a comparison."""
        fin = _Fin([_row("2025-12-31", 25.60e9)],
                   {"edgarOperatingIncome": {"2014-12-28": 21.59e9}})
        got = operating_income_crosscheck(fin)
        assert got["edgar"] is None
        assert "2014-12-28" in got["why"]
        assert "2025-12-31" in got["why"]

    def test_edgar_unasked_is_not_edgar_agreeing(self):
        fin = _Fin([_row("2025-12-31", 10e9)],
                   {"edgarOperatingIncomeWhy":
                    "no SEC contact address is configured"})
        got = operating_income_crosscheck(fin)
        assert got["edgar"] is None
        assert "contact address" in got["why"]
        assert "agrees" not in got

    def test_nothing_at_all_is_still_a_reason(self):
        got = operating_income_crosscheck(_Fin([_row("2025-12-31", 10e9)]))
        assert got["edgar"] is None and got["why"]


class TestWhereThereIsNothingToSay:
    def test_no_income_rows_means_no_crosscheck(self):
        assert operating_income_crosscheck(_Fin([])) is None

    def test_no_operating_income_in_use_means_no_crosscheck(self):
        fin = _Fin([_row("2025-12-31", None)],
                   {"edgarOperatingIncome": {"2025-12-31": 13.76e9}})
        assert operating_income_crosscheck(fin) is None

    def test_a_loss_is_compared_on_its_size(self):
        """A negative operating income divided by itself flips the sign of
        every divergence, so the gap is taken against the magnitude."""
        fin = _Fin([_row("2025-12-31", -10e9)],
                   {"edgarOperatingIncome": {"2025-12-31": -12e9}})
        got = operating_income_crosscheck(fin)
        assert got["divergence"] == pytest.approx(-0.2)
        assert got["agrees"] is False


class TestTheTolerance:
    @pytest.mark.parametrize("gap,agrees", [
        (0.0, True),
        (OPERATING_INCOME_TOLERANCE * 0.5, True),
        (OPERATING_INCOME_TOLERANCE * 1.5, False),
        (-OPERATING_INCOME_TOLERANCE * 1.5, False),
    ])
    def test_the_verdict_follows_the_gap(self, gap, agrees):
        used = 100e9
        fin = _Fin([_row("2025-12-31", used)],
                   {"edgarOperatingIncome": {"2025-12-31": used * (1 + gap)}})
        assert operating_income_crosscheck(fin)["agrees"] is agrees


# ---------------------------------------------------------------------------
# The fetcher
# ---------------------------------------------------------------------------

class TestTheFetcherReadsAndNeverReconstructs:
    """edgar_financials() falls back to `income before tax + interest
    expense` where a filer tags no operating income, and for Johnson &
    Johnson that fallback IS the figure. A reconstruction is our
    arithmetic, not the filing's, and comparing one against the
    aggregator's figure measures our own derivation while reporting it as
    a source disagreement."""

    def test_an_untagged_filer_gets_no_reconstruction(self, monkeypatch):
        monkeypatch.setattr(E, "sec_user_agent", lambda: "x y@z")
        monkeypatch.setattr(E, "cik_for", lambda t: ("0000034088", "X"))
        monkeypatch.setattr(E, "_fetch", lambda url, timeout=30: None)
        series, why = E.annual_operating_income("XOM")
        assert series is None
        assert "does not tag" in why

    def test_a_quarter_is_not_mistaken_for_a_year(self, monkeypatch):
        body = {"units": {"USD": [
            {"start": "2025-01-01", "end": "2025-03-31", "val": 3e9,
             "form": "10-K"},
            {"start": "2025-01-01", "end": "2025-12-31", "val": 13.76e9,
             "form": "10-K"},
        ]}}
        _stub(monkeypatch, body)
        series, why = E.annual_operating_income("KO")
        assert series == {"2025-12-31": 13.76e9}

    def test_a_two_year_comparative_is_not_a_year(self, monkeypatch):
        body = {"units": {"USD": [
            {"start": "2024-01-01", "end": "2025-12-31", "val": 25e9,
             "form": "10-K"},
        ]}}
        _stub(monkeypatch, body)
        assert E.annual_operating_income("KO")[0] is None

    def test_a_quarterly_filing_is_not_an_annual_figure(self, monkeypatch):
        body = {"units": {"USD": [
            {"start": "2025-01-01", "end": "2025-12-31", "val": 13.76e9,
             "form": "10-Q"},
        ]}}
        _stub(monkeypatch, body)
        assert E.annual_operating_income("KO")[0] is None

    def test_a_per_share_unit_is_not_money(self, monkeypatch):
        body = {"units": {"USD-per-shares": [
            {"start": "2025-01-01", "end": "2025-12-31", "val": 3.2,
             "form": "10-K"},
        ]}}
        _stub(monkeypatch, body)
        assert E.annual_operating_income("KO")[0] is None

    def test_a_restatement_wins_over_the_original(self, monkeypatch):
        body = {"units": {"USD": [
            {"start": "2025-01-01", "end": "2025-12-31", "val": 13.00e9,
             "form": "10-K"},
            {"start": "2025-01-01", "end": "2025-12-31", "val": 13.76e9,
             "form": "10-K/A"},
        ]}}
        _stub(monkeypatch, body)
        assert E.annual_operating_income("KO")[0] == {"2025-12-31": 13.76e9}

    def test_no_contact_address_is_said_rather_than_asked(self, monkeypatch):
        def refuse():
            raise E.EdgarNotConfigured("no contact")
        monkeypatch.setattr(E, "sec_user_agent", refuse)
        asked = []
        monkeypatch.setattr(E, "_fetch",
                            lambda *a, **k: asked.append(a) or None)
        series, why = E.annual_operating_income("KO")
        assert series is None and "contact address" in why
        assert asked == [], "EDGAR must not be asked without an address"


def _stub(monkeypatch, body):
    import json
    monkeypatch.setattr(E, "sec_user_agent", lambda: "x y@z")
    monkeypatch.setattr(E, "cik_for", lambda t: ("0000021344", "KO"))
    monkeypatch.setattr(E, "_fetch", lambda url, timeout=30: json.dumps(body))


# ---------------------------------------------------------------------------
# The canary line
# ---------------------------------------------------------------------------

class TestTheCanaryLine:
    def test_a_divergence_is_named_as_one(self):
        line = report_operating_income_crosscheck("KO", {"base_year": {
            "operating_income_crosscheck": {
                "used": 14.91e9, "edgar": 13.76e9,
                "divergence": -0.077, "agrees": False}}})
        assert "DIVERGES" in line and "14.91B" in line and "13.76B" in line

    def test_agreement_is_not_shouted_about(self):
        line = report_operating_income_crosscheck("MSFT", {"base_year": {
            "operating_income_crosscheck": {
                "used": 155.24e9, "edgar": 155.24e9,
                "divergence": 0.0, "agrees": True}}})
        assert "DIVERGES" not in line

    @pytest.mark.parametrize("why,word", [
        ("the filer does not tag an annual operating income", "untagged"),
        ("EDGAR has no annual operating income for a period ending near "
         "2025-12-31; the newest it has is 2014-12-28", "nomatch"),
        ("no SEC contact address is configured", "unchecked"),
    ])
    def test_the_three_silences_are_told_apart(self, why, word):
        """A bare "unchecked" reads as agreement to anyone skimming, and
        four of the canary's companies tag no operating income at all."""
        line = report_operating_income_crosscheck("XOM", {"base_year": {
            "operating_income_crosscheck": {"used": 1.0, "edgar": None,
                                            "why": why}}})
        assert line == f"opinc={word}"

    def test_a_body_without_the_field_is_unchecked(self):
        assert report_operating_income_crosscheck("KO", {}) == "opinc=unchecked"


# ---------------------------------------------------------------------------
# It stays a shadow
# ---------------------------------------------------------------------------

def test_nothing_in_the_model_reads_the_shadow():
    """The whole point. If a future change divides, forecasts or margins by
    EDGAR's operating income, this fails and whoever did it has to say so
    here first."""
    import pathlib
    root = pathlib.Path(__file__).parent
    readers = []
    for path in root.glob("*.py"):
        if path.name in {"market_data.py", "api.py", "edgar_data.py",
                         pathlib.Path(__file__).name}:
            continue
        if "edgarOperatingIncome" in path.read_text(encoding="utf-8"):
            readers.append(path.name)
    assert readers == [], (
        f"{readers} read EDGAR's operating income. It is a shadow: nothing "
        "forecasts or values from it.")
