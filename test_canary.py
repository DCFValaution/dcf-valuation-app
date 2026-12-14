"""The daily check's own check.

WHY THIS FILE EXISTS
--------------------
`check_relative` looked for `peer_selection` at the top level of the
/relative response. It is nested under `relative_valuation`. Against a
live Microsoft response carrying SIX peers, the check reported:

    MSFT relative: only 0 peer(s), need 3 - excluded: nothing was even
    considered

A canary that cries wolf every morning is worse than no canary: the alert
it exists to carry arrives in a stream of identical false ones and nobody
reads it. The response shape is the only thing this check depends on, so
the shape is what these tests pin.
"""

import sys

import pytest

import tools.canary as C
from tools.canary import (CURRENCY_EXPECTED, CURRENCY_SOURCES,
                          report_share_crosscheck,
                          RELATIVE_MIN_PEERS, RELATIVE_TICKER,
                          _relative_selection, check, check_currency,
                          check_currency_source, check_relative)

TICKER = RELATIVE_TICKER


def body(peers, *, excluded=(), note=None, extra=None):
    """A /relative response shaped the way the API really shapes one."""
    out = {
        "company": {"ticker": TICKER},
        "intrinsic_valuation": {"intrinsic_value_per_share": 300.0},
        "relative_valuation": {
            "peer_selection": {
                "mode": "automatic",
                "rule": "...",
                "note": note,
                "peers": [{"ticker": t, "provenance": "same industry"}
                          for t in peers],
                "excluded": [{"ticker": t, "reason": r}
                             for t, r in excluded],
            },
            "relative_value_per_share": 250.0,
            "multiples": [],
        },
    }
    out.update(extra or {})
    return out


class TestItReadsTheRealShape:

    def test_a_full_group_passes(self):
        """The live Microsoft group, at the place the API really puts it."""
        found = check_relative(TICKER, body(["ADBE", "CDNS", "CRM", "CRWD",
                                             "DDOG", "INTU"]))
        assert found == [], found

    def test_exactly_the_minimum_passes(self):
        found = check_relative(TICKER, body(["ADBE", "CRM", "INTU"]))
        assert found == [], found

    def test_peers_at_the_top_level_are_not_where_it_looks(self):
        """The bug, as a test.

        A body with the selection ONLY at the top level is not a response
        this API produces. If the check passes on it, it is reading the
        wrong place and will read nothing on a real one.
        """
        wrong_shape = {
            "peer_selection": {
                "peers": [{"ticker": t} for t in ("ADBE", "CRM", "INTU")],
            },
        }
        assert check_relative(TICKER, wrong_shape), \
            "the check read the top level, where the API puts nothing"


class TestItStillCatchesTheFailureItIsFor:

    def test_a_short_group_fails_and_quotes_the_reasons(self):
        """The reasons ARE the diagnosis, so they must reach the alert."""
        found = check_relative(TICKER, body(
            ["ADBE"],
            excluded=[("AAPL", "it is in another industry"),
                      ("AMZN", "it is in another industry")]))

        assert len(found) == 1
        assert "only 1 peer" in found[0]
        assert "another industry" in found[0], \
            "the reason the group was short is the point of the alert"

    def test_no_peers_at_all_fails(self):
        """What production actually did before the SIC pool landed."""
        found = check_relative(TICKER, body([]))
        assert found and "0 peer" in found[0]

    def test_an_upstream_error_is_reported_as_one(self):
        found = check_relative(TICKER, {"code": "upstream_error",
                                        "message": "Yahoo returned 429"})
        assert found and "upstream error" in found[0]
        assert "429" in found[0]

    @pytest.mark.parametrize("count", range(RELATIVE_MIN_PEERS))
    def test_every_count_below_the_minimum_fails(self, count):
        found = check_relative(TICKER, body([f"P{i}" for i in range(count)]))
        assert found, f"{count} peers passed a check needing " \
                      f"{RELATIVE_MIN_PEERS}"

    def test_the_minimum_is_the_one_the_user_asked_for(self):
        assert RELATIVE_MIN_PEERS == 3
        assert RELATIVE_TICKER == "MSFT"


# ---------------------------------------------------------------------------
# A refusal has to arrive with its reason
# ---------------------------------------------------------------------------
# On 8 December 2026 production refused every ticker with a 422 whose body
# read "The data provider did not say which currency AAPL reports in", and
# the issue this canary filed said:
#
#     AAPL: not suitable, with no reason given
#
# `check` tested for `code == "upstream_error"` and for `reasons`, and a
# 422 carrying neither fell through to that line. The cause was on the
# wire, in a full sentence, and the alert threw it away - which turned a
# named fault into a day of guessing. Crying wolf is one way to make a
# canary useless; this is the other.
# ---------------------------------------------------------------------------

UNSUPPORTED = {
    "code": "unsupported_listing",
    "message": ("The data provider did not say which currency AAPL reports "
                "in.\n  Without the reporting currency its figures cannot "
                "be placed on the same footing as its share price."),
}


class TestARefusalKeepsItsReason:

    def test_the_code_and_the_message_both_survive(self):
        problems = check("AAPL", UNSUPPORTED)
        assert len(problems) == 1
        said = problems[0]
        assert "unsupported_listing" in said, "the code names the branch"
        assert "did not say which currency" in said, "and the message, the cause"
        assert "no reason given" not in said

    def test_an_upstream_error_is_still_reported(self):
        problems = check("AAPL", {"code": "upstream_error",
                                  "message": "Yahoo returned nothing usable"})
        assert len(problems) == 1
        assert "upstream_error" in problems[0]
        assert "Yahoo returned nothing usable" in problems[0]

    def test_a_refusal_with_reasons_keeps_those_too(self):
        problems = check("AAPL", {"code": "relative_not_applicable",
                                  "message": "No.",
                                  "reasons": ["only 1 peer, need 3"]})
        assert len(problems) == 1
        assert "only 1 peer, need 3" in problems[0]

    def test_a_silent_refusal_says_that_it_was_silent(self):
        """The generic line is correct ONLY when there is nothing to quote."""
        problems = check("AAPL", {"suitable": False})
        assert len(problems) == 1
        assert "no code, message or reason" in problems[0]

    def test_a_healthy_response_is_not_read_as_a_refusal(self):
        """The guard above must not swallow a valuation that is fine.

        `suitable` true and no code, so none of the refusal branches may
        fire and the band checks below them have to run.
        """
        problems = check("AAPL", {"suitable": True})
        assert problems, "a body with no figures in it fails the bands"
        assert not any("refused" in p for p in problems)


# ---------------------------------------------------------------------------
# Did production establish a reporting currency?
# ---------------------------------------------------------------------------

class TestTheReportingCurrencyIsChecked:

    def test_the_expected_currency_passes(self):
        assert check_currency(TICKER, {
            "company_figures": {"reporting_currency": CURRENCY_EXPECTED}}) == []

    def test_a_missing_currency_fails_and_names_the_endpoint(self):
        problems = check_currency(TICKER, {
            "company_figures": {"reporting_currency": None}})
        assert len(problems) == 1
        assert "no reporting currency" in problems[0]
        assert "crumb" in problems[0], "which says where to look"

    def test_no_company_figures_at_all_fails(self):
        assert check_currency(TICKER, {}) != []

    def test_an_unexpected_currency_fails(self):
        problems = check_currency(TICKER, {
            "company_figures": {"reporting_currency": "EUR"}})
        assert len(problems) == 1
        assert "EUR" in problems[0]

    def test_the_comparison_ignores_case_and_padding(self):
        """A provider that answers " usd " has still answered."""
        assert check_currency(TICKER, {
            "company_figures": {"reporting_currency": " usd "}}) == []


class TestEveryCheckIsActuallyWiredIn:
    """THE CHECKS ABOVE PROVE NOTHING IF MAIN DOES NOT CALL THEM.

    Every other test in this file hands a body straight to a check
    function. That leaves the one thing the canary is for untested: that
    running it reports what the checks find. Mutation testing made the
    gap concrete - deleting `problems.extend(currency)` from main() left
    the entire suite green, so the currency check could have shipped as
    dead code and the next outage of that kind would again have arrived
    as silence.

    It is the same mistake as the one issue #2 was filed on: a check that
    runs, notices, and drops what it noticed on the floor.
    """

    def _run(self, monkeypatch, capsys, *, value_body, relative_body):
        import tools.canary as C

        monkeypatch.setattr(C, "fetch", lambda base, ticker: value_body)
        monkeypatch.setattr(C, "fetch_relative",
                            lambda base, ticker: relative_body)
        monkeypatch.setattr(sys, "argv", ["canary", "--base", "http://x"])
        code = C.main()
        return code, capsys.readouterr().out

    def _healthy_value(self):
        """A response with nothing wrong with it, by check()'s own standards."""
        return {
            "suitable": True,
            "intrinsic_value_per_share": 190.0,
            "current_price": 200.0,
            "wacc_build_up": {"weight_equity": 0.9, "wacc": 0.085,
                              "equity_value_source": "market cap"},
            # A healthy company has a trailing base. Both of these
            # fixtures went without one until the check for a universally
            # lost input was added, which is the fixture being thin
            # rather than the check being wrong.
            "base_year": {"base_period": "ttm",
                          "base_label": "TTM as of 2026-09-30"},
            "reporting_currency": "USD",
            "reporting_currency_source": CURRENCY_SOURCES[0],
            "global_levers": [{"name": "terminal_growth", "value": 0.025}],
            "wacc_inputs": [{"name": "risk_free_rate",
                             "detail": "US Treasury 10-year par yield curve"}],
        }

    def _healthy_relative(self):
        out = body(["A", "B", "C"])
        out["company_figures"] = {"reporting_currency": CURRENCY_EXPECTED}
        return out

    def test_a_clean_run_passes(self, monkeypatch, capsys):
        code, out = self._run(
            monkeypatch, capsys,
            value_body=self._healthy_value(),
            relative_body=self._healthy_relative())

        assert code == 0, out
        assert "all checks passed" in out

    def test_a_wrong_currency_reaches_the_exit_code(self, monkeypatch, capsys):
        """The wiring the mutant deleted."""
        broken = self._healthy_relative()
        broken["company_figures"] = {"reporting_currency": "EUR"}

        code, out = self._run(
            monkeypatch, capsys,
            value_body=self._healthy_value(), relative_body=broken)

        assert code == 1, \
            "a currency check that does not change the outcome is decoration"
        assert "EUR" in out, "and it has to say what it saw"

    def test_a_missing_currency_reaches_the_exit_code(self, monkeypatch,
                                                     capsys):
        broken = self._healthy_relative()
        broken["company_figures"] = {}

        code, out = self._run(
            monkeypatch, capsys,
            value_body=self._healthy_value(), relative_body=broken)

        assert code == 1

    def test_a_refusal_reaches_the_exit_code_with_its_reason(self, monkeypatch,
                                                             capsys):
        """The other half of what issue #2 reported."""
        refused = {"code": "unsupported_listing",
                   "message": "The data provider did not say which currency "
                              "AAPL reports in.",
                   "suitable": False}

        code, out = self._run(
            monkeypatch, capsys, value_body=refused,
            relative_body=self._healthy_relative())

        assert code == 1
        assert "unsupported_listing" in out
        assert "did not say which currency" in out
        assert "no reason given" not in out, \
            "that sentence is what made issue #2 useless"


class TestTheRelativeCheckReadsBothShapes:
    """A /relative response has two shapes and the check has read one.

    On a 200 the peer selection is nested under `relative_valuation`. On a
    422 refusal it is flat at the top level. The first version of
    `_relative_selection` read the top level only, was corrected to read
    the nested place only, and on 9 December 2026 said of Microsoft:

        MSFT relative: only 0 peer(s), need 3 - excluded: nothing was
        even considered

    while the response on the wire listed six peers and refused for an
    entirely different reason - that only P/E could be applied, because
    `trailingTotalRevenue` and `trailingEBITDA` had been retired.

    Two false alarms from one function, in opposite directions, is what
    makes this worth pinning rather than fixing again.
    """

    def _flat_refusal(self, peers, *, reasons=None):
        """A 422 from the relative lens, shaped the way the API shapes one."""
        return {
            "code": "not_suitable",
            "method": "relative",
            "message": "No relative valuation is produced for Microsoft "
                       "Corporation: a comparison with peers could not be "
                       "made meaningfully.",
            "reasons": reasons or [
                "Only one of the multiples appropriate to Microsoft "
                "Corporation could be applied (P/E), and a relative "
                "valuation resting on a single multiple is too fragile."],
            "company": {"ticker": TICKER},
            # FLAT, not nested. This is the whole point.
            "peer_selection": {
                "mode": "automatic",
                "rule": "Companies the SEC classifies in the same industry",
                "note": None,
                "peers": [{"ticker": t, "provenance": "same industry"}
                          for t in peers],
                "excluded": [],
            },
            "multiples": [],
        }

    def test_a_flat_peer_group_is_found(self):
        found = _relative_selection(
            self._flat_refusal(["ADBE", "CDNS", "CRM", "CRWD", "INTU", "NOW"]))

        assert [p["ticker"] for p in found["peers"]] == [
            "ADBE", "CDNS", "CRM", "CRWD", "INTU", "NOW"]

    def test_a_nested_peer_group_is_still_found(self):
        """The shape the correction was made for has to keep working."""
        found = _relative_selection(body(["A", "B", "C"]))
        assert len(found["peers"]) == 3

    def test_a_real_group_is_not_reported_as_no_group(self):
        """The false alarm itself."""
        problems = check_relative(TICKER, self._flat_refusal(
            ["ADBE", "CDNS", "CRM", "CRWD", "INTU", "NOW"]))

        assert not any("0 peer" in p for p in problems), problems
        assert not any("nothing was even considered" in p for p in problems), \
            problems

    def test_the_refusal_is_reported_with_its_reason(self):
        problems = check_relative(TICKER, self._flat_refusal(
            ["ADBE", "CDNS", "CRM", "CRWD", "INTU", "NOW"]))

        assert problems, "a lens that refuses is not a lens that is working"
        said = " ".join(problems)
        assert "not_suitable" in said
        assert "P/E" in said, "the reason names the multiple that survived"

    def test_a_short_group_is_still_caught_on_the_flat_shape(self):
        """Both faults at once, and both reported."""
        problems = check_relative(TICKER, self._flat_refusal(["ADBE"]))

        said = " ".join(problems)
        assert "not_suitable" in said
        assert "1 peer" in said or "need 3" in said, said

    def test_a_healthy_response_reports_nothing(self):
        assert check_relative(TICKER, body(["A", "B", "C"])) == []


class TestTheCurrencyCheckReadsBothShapesToo:
    """The same defect, in the sibling that was not fixed with it.

    `_relative_selection` was corrected to read both shapes of a
    /relative response. `check_currency` and main's own print were not,
    and within the hour the canary said of a 200 carrying
    `reporting_currency: "USD"`:

        MSFT reporting currency: None -> FAILED
        MSFT: production published no reporting currency. Every source
        for it except the fundamentals-timeseries endpoint needs a
        crumb...

    confidently diagnosing an endpoint that had just answered correctly.
    Three corrections to one mistake, so the reader is shared now and
    both shapes are pinned for every block that has them.
    """

    def _nested(self, currency="USD"):
        """A 200 from the relative lens: blocks under relative_valuation."""
        out = body(["A", "B", "C"])
        out["relative_valuation"]["company_figures"] = {
            "as_of": "2026-09-30",
            "trading_currency": "USD",
            "reporting_currency": currency,
            "revenue": 346_445_000_000.0,
            "ebitda": 205_322_000_000.0,
        }
        return out

    def _flat(self, currency="USD"):
        """A 422 refusal: the same blocks at the top level."""
        return {
            "code": "not_suitable",
            "company": {"ticker": TICKER},
            "peer_selection": {"peers": [{"ticker": t} for t in "ABC"],
                               "excluded": []},
            "company_figures": {"reporting_currency": currency},
        }

    def test_the_nested_currency_is_found(self):
        assert check_currency(TICKER, self._nested()) == []

    def test_the_flat_currency_is_still_found(self):
        assert check_currency(TICKER, self._flat()) == []

    def test_a_wrong_nested_currency_is_still_caught(self):
        problems = check_currency(TICKER, self._nested("EUR"))

        assert problems and "EUR" in problems[0]

    def test_a_wrong_flat_currency_is_still_caught(self):
        problems = check_currency(TICKER, self._flat("EUR"))

        assert problems and "EUR" in problems[0]

    def test_a_genuinely_absent_currency_is_still_reported(self):
        """The check must not be defanged by making it look in two places."""
        out = body(["A", "B", "C"])
        out["relative_valuation"]["company_figures"] = {"revenue": 1.0}

        problems = check_currency(TICKER, out)

        assert problems and "no reporting currency" in problems[0]

    def test_the_peer_selection_reads_both_shapes_through_the_same_helper(self):
        assert len(_relative_selection(self._flat())["peers"]) == 3
        assert len(_relative_selection(body(["A", "B", "C"]))["peers"]) == 3

    def test_main_does_not_fail_a_healthy_nested_response(self, monkeypatch,
                                                          capsys):
        """END TO END, because the print and the verdict read separately.

        main() printed `relative.get("company_figures")` while
        check_currency read its own copy, so the two could disagree about
        the same response - and did.
        """
        import sys as _sys

        import tools.canary as C

        healthy_value = {
            "suitable": True,
            "intrinsic_value_per_share": 190.0,
            "current_price": 200.0,
            "wacc_build_up": {"weight_equity": 0.9, "wacc": 0.085,
                              "equity_value_source": "market cap"},
            # A healthy company has a trailing base. Both of these
            # fixtures went without one until the check for a universally
            # lost input was added, which is the fixture being thin
            # rather than the check being wrong.
            "base_year": {"base_period": "ttm",
                          "base_label": "TTM as of 2026-09-30"},
            "reporting_currency": "USD",
            "reporting_currency_source": CURRENCY_SOURCES[0],
            "global_levers": [{"name": "terminal_growth", "value": 0.025}],
            "wacc_inputs": [{"name": "risk_free_rate",
                             "detail": "US Treasury 10-year par yield curve"}],
        }
        monkeypatch.setattr(C, "fetch", lambda base, ticker: healthy_value)
        monkeypatch.setattr(C, "fetch_relative",
                            lambda base, ticker: self._nested())
        monkeypatch.setattr(_sys, "argv", ["canary", "--base", "http://x"])

        code = C.main()
        out = capsys.readouterr().out

        assert code == 0, out
        assert "'USD'" in out, "the printed line reads the same place"
        assert "no reporting currency" not in out


class TestAnInputEveryCompanyLost:
    """The check that would have caught 8 December 2026 in hours.

    A retired provider field took the trailing base from every company on
    earth. The app disclosed it per company, honestly, in the sentence it
    is supposed to. Nothing added the sentences up, so nobody could see it
    was true of all of them rather than of the odd awkward filer, and this
    canary passed throughout because the figures stayed inside its
    value-against-price band. It was found four days later by accident.
    """

    def annual(self, ticker="X"):
        """A company valued off the last full financial year."""
        return {"base_year": {"base_period": "annual",
                              "base_label": "FY2025"}}

    def trailing(self, ticker="X"):
        return {"base_year": {"base_period": "ttm",
                              "base_label": "TTM as of 2026-09-30"}}

    def test_the_outage_is_reported_when_every_company_lost_it(self):
        import tools.canary as C

        problems = C.check_universal_degradation(
            {"AAPL": self.annual(), "MSFT": self.annual()})

        assert problems, (
            "every company going without the trailing base on the same "
            "morning is the outage this check exists for")
        assert "trailing twelve-month base" in problems[0]
        assert "AAPL" in problems[0] and "MSFT" in problems[0]

    def test_one_company_without_it_is_not_an_outage(self):
        """A 20-F filer has no quarterly figures and never had a trailing
        base. Reporting that as an outage every single run is how a check
        gets switched off."""
        import tools.canary as C

        assert C.check_universal_degradation(
            {"AAPL": self.trailing(), "MSFT": self.annual()}) == []

    def test_nothing_is_claimed_about_a_single_company(self):
        """With one company, "all of them" is one company."""
        import tools.canary as C

        assert C.check_universal_degradation({"AAPL": self.annual()}) == []

    def test_nothing_is_claimed_when_every_fetch_failed(self):
        """No bodies is not evidence that every company lost anything. The
        failed fetches are already their own problems."""
        import tools.canary as C

        assert C.check_universal_degradation({}) == []

    def test_a_healthy_pair_reports_nothing(self):
        import tools.canary as C

        assert C.check_universal_degradation(
            {"AAPL": self.trailing(), "MSFT": self.trailing()}) == []

    def test_a_missing_base_block_counts_as_lost(self):
        """Absent is not better than stated. A body with no base_year at
        all is not evidence that the base is fine."""
        import tools.canary as C

        assert C.check_universal_degradation({"AAPL": {}, "MSFT": {}})

    def test_it_reaches_the_exit_code(self, monkeypatch, capsys):
        """THE WIRING. A check whose finding main() drops is dead code,
        which is exactly how the currency check shipped once."""
        import tools.canary as C

        value = {
            "suitable": True,
            "intrinsic_value_per_share": 190.0,
            "current_price": 200.0,
            "wacc_build_up": {"weight_equity": 0.9, "wacc": 0.085,
                              "equity_value_source": "market cap"},
            "global_levers": [{"name": "terminal_growth", "value": 0.025}],
            "wacc_inputs": [{"name": "risk_free_rate",
                             "detail": "US Treasury 10-year par yield curve"}],
            # The 8 December state, replayed.
            "base_year": {"base_period": "annual", "base_label": "FY2025"},
        }
        relative = body(["A", "B", "C"])
        relative["company_figures"] = {"reporting_currency": CURRENCY_EXPECTED}

        monkeypatch.setattr(C, "fetch", lambda base, ticker: value)
        monkeypatch.setattr(C, "fetch_relative", lambda base, ticker: relative)
        monkeypatch.setattr(sys, "argv", ["canary", "--base", "http://x"])
        code = C.main()
        out = capsys.readouterr().out

        assert code != 0, out
        assert "trailing twelve-month base" in out
        assert "all checks passed" not in out


class TestWhereTheCurrencyCameFrom:
    """Provenance, not the answer.

    EDGAR is consulted first for the reporting currency and the provider is
    the fallback. If the EDGAR path breaks, the fallback returns the same
    right answer and nothing says the primary stopped working. Four faults
    in December 2026 had exactly that shape and one ran for four days.

    Deliberately NOT "it must be EDGAR". PUBLIC_DATA_CONTACT is set by hand
    in the Render dashboard and EDGAR is skipped without it, so a hard
    check would fail an instance that is merely unconfigured, and a canary
    red for a reason nobody can act on stops being read.
    """

    def test_either_known_source_passes(self):
        for source in CURRENCY_SOURCES:
            assert check_currency_source(
                "AAPL", {"reporting_currency": "USD",
                         "reporting_currency_source": source}) == []

    def test_no_currency_at_all_is_reported(self):
        found = check_currency_source("AAPL", {})
        assert found and "no source named" in found[0]

    def test_a_currency_with_no_source_is_reported(self):
        """The silent fallback, if nothing recorded where it came from."""
        found = check_currency_source("AAPL", {"reporting_currency": "USD"})
        assert found
        assert "nothing recorded where the figure came from" in found[0]

    def test_an_unrecognised_source_is_reported(self):
        """A third source added without telling this check about it."""
        found = check_currency_source(
            "AAPL", {"reporting_currency": "USD",
                     "reporting_currency_source": "a guess"})
        assert found and "not a source this canary knows" in found[0]

    def test_it_reaches_the_exit_code(self, monkeypatch, capsys):
        """THE WIRING, again. The currency check once shipped as dead code
        because main() dropped what it found."""
        import tools.canary as C

        value = {
            "suitable": True,
            "intrinsic_value_per_share": 190.0,
            "current_price": 200.0,
            "wacc_build_up": {"weight_equity": 0.9, "wacc": 0.085,
                              "equity_value_source": "market cap"},
            "global_levers": [{"name": "terminal_growth", "value": 0.025}],
            "wacc_inputs": [{"name": "risk_free_rate",
                             "detail": "US Treasury 10-year par yield curve"}],
            "base_year": {"base_period": "ttm", "base_label": "TTM"},
            # A currency with nothing owning it.
            "reporting_currency": "USD",
            "reporting_currency_source": None,
        }
        relative = body(["A", "B", "C"])
        relative["company_figures"] = {"reporting_currency": CURRENCY_EXPECTED}

        monkeypatch.setattr(C, "fetch", lambda base, ticker: value)
        monkeypatch.setattr(C, "fetch_relative", lambda base, ticker: relative)
        monkeypatch.setattr(sys, "argv", ["canary", "--base", "http://x"])
        code = C.main()
        out = capsys.readouterr().out

        assert code != 0, out
        assert "all checks passed" not in out

    def test_the_source_strings_match_the_backend_exactly(self):
        """One source for the wording. These are compared by equality, so a
        reworded label in market_data turns this canary red everywhere
        rather than quietly passing."""
        import market_data as M

        assert set(CURRENCY_SOURCES) == {M.CURRENCY_SOURCE_EDGAR,
                                         M.CURRENCY_SOURCE_PROVIDER,
                                         M.CURRENCY_SOURCE_PROFILE}


class TestTheShareCountBesideTheFilings:
    """Phase 2 is a shadow, so this reports and does not fail.

    Failing on a divergence would mean going red on every honest buyback,
    and the figure EDGAR reports is not yet the one anything divides by.
    """

    def _body(self, crosscheck):
        return {"base_year": {"shares_crosscheck": crosscheck}}

    def test_agreement_is_printed(self):
        line = report_share_crosscheck("AAPL", self._body({
            "used_millions": 14_532.259, "edgar_millions": 14_532.182,
            "divergence": -5.3e-06, "agrees": True}))
        assert "14532.3M" in line and "14532.2M" in line
        assert "DIVERGES" not in line

    def test_a_divergence_is_named_as_one(self):
        line = report_share_crosscheck("NVO", self._body({
            "used_millions": 3_329.17, "edgar_millions": 4_414.85,
            "divergence": 0.326, "agrees": False}))
        assert "DIVERGES" in line
        assert "+32.60%" in line

    def test_a_count_above_the_filings_prints_its_sign(self):
        """The ADR direction. A gap printed without its sign reads as the
        opposite fault."""
        line = report_share_crosscheck("TM", self._body({
            "used_millions": 11_778.2, "edgar_millions": 1_173.6,
            "divergence": -0.9004, "agrees": False}))
        assert "-90.04%" in line and "DIVERGES" in line

    def test_nothing_to_say_is_said_plainly(self):
        """Which is every instance with no contact address configured."""
        assert report_share_crosscheck("AAPL", self._body(None)) == (
            "shares=unchecked")
        assert report_share_crosscheck("AAPL", {}) == "shares=unchecked"

    def test_its_result_never_reaches_the_problem_list(self):
        """A shadow that can turn the canary red is not a shadow.

        Checked structurally rather than by running main(), because the
        way this would go wrong is someone writing `found +=` in front of
        it - which reads as consistent with every other check in the file
        and would make the canary red for every company that bought back
        a share.
        """
        import ast
        import pathlib

        source = pathlib.Path("tools/canary.py").read_text(encoding="utf-8")
        tree = ast.parse(source)

        # Every expression that feeds the problem list, anywhere in the file.
        feeds_problems = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AugAssign)):
                targets = ([node.target] if isinstance(node, ast.AugAssign)
                           else node.targets)
                names = {t.id for t in targets if isinstance(t, ast.Name)}
                if names & {"found", "problems"} and node.value is not None:
                    feeds_problems.append(node.value)
            elif (isinstance(node, ast.Call)
                  and isinstance(node.func, ast.Attribute)
                  and node.func.attr in ("extend", "append")
                  and isinstance(node.func.value, ast.Name)
                  and node.func.value.id in ("found", "problems")):
                feeds_problems.extend(node.args)

        for value in feeds_problems:
            for inner in ast.walk(value):
                if (isinstance(inner, ast.Call)
                        and isinstance(inner.func, ast.Name)
                        and inner.func.id == "report_share_crosscheck"):
                    raise AssertionError(
                        "report_share_crosscheck feeds the problem list: "
                        "phase 2 is a shadow and must not fail the canary")

        # And it is reached at all, so this is not passing by absence.
        assert "report_share_crosscheck(" in source.split("def main")[-1], (
            "nothing prints the comparison, so nobody will ever see it")


class TestTheEdgarCurrencyCheckIsHardNow:
    """It was soft for as long as the order was aspirational.

    _currency_with_source tried EDGAR before the provider, but it was only
    reached where the provider had already said nothing - so on any
    instance whose quote endpoint worked, the provider answered every time
    and a hard check would have failed a healthy instance. The order is
    real now, so the check can be.
    """

    def test_the_provider_answering_is_now_a_failure(self):
        got = C.check_currency_is_edgars(
            "AAPL",
            {"reporting_currency_source":
             "the data provider's financialCurrency field"},
            configured=True)
        assert got and "rather than from EDGAR" in got[0]

    def test_edgar_answering_passes(self):
        assert C.check_currency_is_edgars(
            "AAPL", {"reporting_currency_source": C.EDGAR_CURRENCY_SOURCE},
            configured=True) == []

    def test_an_unconfigured_instance_is_skipped_not_failed(self):
        """EDGAR is genuinely not asked without a contact address, so the
        provider answering is correct there. Failing would turn a local run
        red for a reason nobody running it can act on."""
        assert C.check_currency_is_edgars(
            "AAPL",
            {"reporting_currency_source":
             "the data provider's financialCurrency field"},
            configured=False) == []

    def test_a_company_edgar_cannot_speak_for_is_not_expected_to(self):
        """A foreign private issuer files under a taxonomy the currency
        lookup does not ask for. Ten of forty large caps."""
        assert "SAP" not in C.EDGAR_CURRENCY_EXPECTED
        assert C.check_currency_is_edgars(
            "SAP",
            {"reporting_currency_source":
             "the data provider's financialCurrency field"},
            configured=True) == []

    def test_every_expected_company_is_one_the_canary_fetches(self):
        """A ticker in the list that is never fetched is a check that never
        runs and always passes."""
        assert set(C.EDGAR_CURRENCY_EXPECTED) <= set(C.TICKERS)

    def test_a_missing_source_is_a_failure_not_a_pass(self):
        assert C.check_currency_is_edgars("AAPL", {}, configured=True)

    def test_the_source_string_is_the_one_market_data_sets(self):
        """Two copies of a string, compared with ==. If market_data renames
        it, this check silently fails every company instead of passing."""
        import market_data as M
        assert C.EDGAR_CURRENCY_SOURCE == M.CURRENCY_SOURCE_EDGAR


class TestTheInstanceIsAskedWhetherItIsConfigured:
    def test_a_configured_instance_says_so(self, monkeypatch):
        monkeypatch.setattr(C, "urllib", _fake_urllib(
            '{"sec_contact_configured": true}'))
        assert C.sec_contact_configured("http://x") is True

    def test_an_unconfigured_instance_says_so(self, monkeypatch):
        monkeypatch.setattr(C, "urllib", _fake_urllib(
            '{"sec_contact_configured": false}'))
        assert C.sec_contact_configured("http://x") is False

    def test_an_unreachable_instance_is_treated_as_unconfigured(
            self, monkeypatch):
        """The conservative direction: a skipped check beats a canary that
        goes red because /health timed out."""
        monkeypatch.setattr(C, "urllib", _fake_urllib(None))
        assert C.sec_contact_configured("http://x") is False


def _fake_urllib(payload):
    import types

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return payload.encode("utf-8")

    def urlopen(url, timeout=None):
        if payload is None:
            raise OSError("unreachable")
        return _Response()

    return types.SimpleNamespace(
        request=types.SimpleNamespace(urlopen=urlopen),
        error=types.SimpleNamespace(HTTPError=Exception))
