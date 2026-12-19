"""No market cap, no discount rate, no figure.

THE BUG THIS EXISTS FOR
-----------------------
Production served inflated valuations for several days and nothing said
so. The profile feed stopped carrying `marketCap`, the price-times-shares
fallback did not fire either, and `capital_values` returned equity of
exactly zero. The only check was `capital <= 0`, and debt alone kept the
sum positive - so the weights came out 0% equity against 100% debt, and
WACC became the after-tax cost of debt with the cost of equity computed
and then thrown away.

Measured on production, 2 December 2026:

    AAPL   cost of equity  9.66%   WACC 2.94%   $235.50 vs $351 price
    AMZN                  10.92%   WACC 3.32%    $78.11 vs $262
    TSLA                  11.70%   WACC 4.07%    $30.70 vs $424
    MSFT                   9.67%   WACC 4.49%   $1,134   vs $475

Microsoft at $1,134 against a $475 price is the one that should have
been impossible to miss. Every per-share figure was discounted at about
a third of the right rate.

WHY REFUSE RATHER THAN FALL BACK
--------------------------------
There is a DEFAULT_WACC, and 8.5% would have been far closer than 2.94%.
But a discount rate invented for a company whose market data is missing
is a figure nobody can check, offered at the exact moment the inputs are
known to be unreliable. Refusing says something true and stops; a wrong
number says something false and persists.
"""

import re

import pytest

import analysis as An
import assumptions as Asm
from assumptions import MIN_EQUITY_WEIGHT, equity_value_of
from test_warning_tiers import _fin


MESSAGE = ("Market data for this company isn't available right now, so the "
           "discount rate can't be worked out. Try again later.")


def _valued(monkeypatch, *, market_cap, debt=1_000e6, price=0.0,
            shares=1_000e6):
    """Market cap absent, and the price-times-shares fallback absent with
    it - which is production's shape, not a contrived one. The crumb-free
    profile carries a price from the chart endpoint, but
    `capital_values` reads `profile["price"]`, which that path does not
    populate."""
    fin = _fin()
    fin.profile["marketCap"] = market_cap
    fin.profile["price"] = price
    for row in fin.balance:
        row["longTermDebt"] = debt
        row["shortTermDebt"] = 0.0
    for row in fin.income:
        row["weightedAverageShsOutDil"] = shares
    monkeypatch.setattr(Asm, "fetch_risk_free_rate",
                        lambda tenor="year10": (0.0507, "pinned"))
    monkeypatch.setattr(An, "fetch_financials", lambda t, **k: fin)
    return An.value_company("TEST")


class TestItRefuses:
    def test_when_the_market_cap_is_absent(self, monkeypatch):
        r = _valued(monkeypatch, market_cap=0)
        assert not r.suitable
        assert "market_data_unavailable" in r.suitability.codes
        assert MESSAGE in r.suitability.reasons

    def test_when_there_is_no_debt_either(self, monkeypatch):
        """A debt-free company with no market cap has no capital structure
        at all. The implausible-weight test cannot see it - there is
        nothing to take a share of - so the absent equity value has to be
        caught on its own terms."""
        r = _valued(monkeypatch, market_cap=0, debt=0.0)
        assert not r.suitable
        assert "market_data_unavailable" in r.suitability.codes

    def test_when_the_market_cap_is_negative(self, monkeypatch):
        r = _valued(monkeypatch, market_cap=-1.0)
        assert "market_data_unavailable" in r.suitability.codes

    def test_when_the_equity_weight_is_implausibly_small(self, monkeypatch):
        """Not a view about leverage. A listed company financed 0.1% by
        equity at market value is a missing number, not a borrower."""
        r = _valued(monkeypatch, market_cap=1e6, debt=10_000e6)
        assert "market_data_unavailable" in r.suitability.codes

    def test_the_message_says_what_to_do(self, monkeypatch):
        r = _valued(monkeypatch, market_cap=0)
        reason = next(x for x in r.suitability.reasons if "available" in x)
        assert "Try again later" in reason
        # Not the model's vocabulary, and no blame on the company: this is
        # our feed, and it is temporary.
        for word in ("WACC", "capital structure", "equity weight",
                     "loss", "unsuitable"):
            assert word not in reason

    def test_no_figure_is_produced_at_all(self, monkeypatch):
        r = _valued(monkeypatch, market_cap=0)
        assert r.result is None, (
            "a refusal must not carry a number computed on the inputs "
            "that caused it")


class TestItDoesNotOverreach:
    def test_a_normal_company_is_untouched(self, monkeypatch):
        r = _valued(monkeypatch, market_cap=1_000_000e6, debt=1_000e6)
        assert "market_data_unavailable" not in r.suitability.codes

    def test_a_heavily_borrowed_company_is_still_valued(self, monkeypatch):
        """Ten per cent equity at market value is real and not rare. The
        floor sits far below it on purpose."""
        r = _valued(monkeypatch, market_cap=1_000e6, debt=9_000e6)
        assert "market_data_unavailable" not in r.suitability.codes

    def test_the_floor_is_far_below_any_real_balance_sheet(self):
        assert MIN_EQUITY_WEIGHT == pytest.approx(0.01)


class TestTheRateItself:
    """The refusal is what a reader meets. This is the second line, for
    the speculative and hypothetical paths, which derive assumptions
    without going through `assess_suitability`."""

    def test_wacc_derivation_refuses_rather_than_weighting_debt_alone(
            self, monkeypatch):
        monkeypatch.setattr(Asm, "fetch_risk_free_rate",
                            lambda tenor="year10": (0.0507, "pinned"))
        fin = _fin()
        fin.profile["marketCap"] = 0
        fin.profile["price"] = 0.0
        for row in fin.balance:
            row["longTermDebt"] = 1_000e6
            row["shortTermDebt"] = 0.0

        wacc, detail, components = Asm._derive_wacc(fin, 0.21, lambda *a, **k: a[1])
        assert wacc is None, (
            "it used to return the after-tax cost of debt, with the cost "
            "of equity computed and discarded")
        assert "equity" in detail
        # A refusal carries no WACC build-up, so the source has to be in
        # the message or it is invisible exactly when it is needed.
        assert "(no price)" in detail, (
            "the message has to name which input was missing: a refusal "
            "carries no WACC build-up to hang the diagnostic on")
        # The pieces are still reported, so a diagnostic can show what was
        # known at the point it gave up.
        assert components["cost_of_equity"] > 0


# --- Which source produced the equity value ---------------------------

def _shaped(market_cap, price, shares):
    fin = _fin()
    fin.profile["marketCap"] = market_cap
    fin.profile["price"] = price
    for row in fin.income:
        row["weightedAverageShsOutDil"] = shares
    return fin


class TestWhereTheEquityValueCameFrom:
    """Production ran for days on an equity value of zero with no way to
    tell from outside which half had failed. The source is returned so
    the response can say."""

    def test_the_market_cap_is_preferred(self):
        value, source = equity_value_of(_shaped(1_000e6, 10.0, 50e6))
        assert value == pytest.approx(1_000e6)
        assert source == "marketCap"

    def test_price_times_shares_when_the_market_cap_is_absent(self):
        """The crumb-free profile carries no market cap at all, so this is
        the path production actually runs."""
        value, source = equity_value_of(_shaped(None, 10.0, 50e6))
        assert value == pytest.approx(500e6)
        assert source == "price x shares"

    def test_it_says_so_when_there_is_no_price(self):
        value, source = equity_value_of(_shaped(None, 0.0, 50e6))
        assert value == 0
        assert source == "no price"

    def test_it_says_so_when_there_is_no_share_count(self):
        fin = _shaped(None, 10.0, 0.0)
        for row in fin.income:
            row["weightedAverageShsOut"] = 0.0
        value, source = equity_value_of(fin)
        assert value == 0
        assert source.startswith("no share count")

    def test_the_failure_says_which_sources_it_looked_at(self):
        """Saying only that it failed cost two deploys. The resolver falls
        through four sources and the base year resolves a count from the
        same object moments earlier, so "none of them" needs evidence."""
        fin = _shaped(None, 10.0, 0.0)
        for row in fin.income:
            row["weightedAverageShsOut"] = 0.0
        _, source = equity_value_of(fin)
        for flag in ("rows=", "diluted=False", "basic=False",
                     "outstanding=False", "ttm="):
            assert flag in source, f"{flag!r} missing from {source!r}"

    def test_the_failure_carries_flags_not_figures(self):
        fin = _shaped(None, 10.0, 0.0)
        for row in fin.income:
            row["weightedAverageShsOut"] = 0.0
        _, source = equity_value_of(fin)
        assert "10.0" not in source, "the price leaked into the diagnostic"

    def test_no_price_is_reported_as_such_whatever_the_shares_say(self):
        """With no price the share count cannot help, so it is not
        consulted and not blamed."""
        value, source = equity_value_of(_shaped(None, 0.0, 0.0))
        assert value == 0
        assert source == "no price"

    def test_IT_FALLS_BACK_THE_WAY_THE_PER_SHARE_FIGURE_DOES(self):
        """The bug that took the site down.

        Production's income statements carry no DILUTED share count. The
        model's own resolver falls through to the basic count and carries
        on, so every per-share figure was computed - while this function
        read the diluted field alone, saw nothing, and refused the
        company. Two share counts, one of which did not exist.
        """
        fin = _shaped(None, 10.0, 0.0)          # no diluted count at all
        for row in fin.income:
            row["weightedAverageShsOut"] = 50e6  # basic, which it has
        value, source = equity_value_of(fin)
        assert source == "price x shares"
        assert value == pytest.approx(500e6)

    def test_it_also_takes_the_quote_s_count_when_the_statements_have_none(
            self):
        fin = _shaped(None, 10.0, 0.0)
        for row in fin.income:
            row["weightedAverageShsOut"] = 0.0
        fin.profile["sharesOutstanding"] = 50e6
        value, source = equity_value_of(fin)
        assert source == "price x shares"
        assert value == pytest.approx(500e6)

    def test_the_share_count_is_the_one_the_per_share_figure_uses(self):
        """Through the model's own resolver, not a second reading of the
        statements. Multiplying the price by one share count and dividing
        by another is a valuation of nothing in particular - and reading
        only the diluted field is exactly how that happened."""
        fin = _shaped(None, 10.0, 50e6)
        fin.profile["sharesOutstanding"] = 999e6
        value, _ = equity_value_of(fin)
        assert value == pytest.approx(500e6), (
            "diluted is preferred over the quote's count, as it is for "
            "the per-share figure")


class TestTheDiagnostic:
    """Booleans and labels only - no secrets, and no number that is not
    already published beside it."""

    def _components(self, monkeypatch, fin):
        monkeypatch.setattr(Asm, "fetch_risk_free_rate",
                            lambda tenor="year10": (0.0507, "pinned"))
        _, _, components = Asm._derive_wacc(fin, 0.21, lambda *a, **k: a[1])
        return components

    def test_it_names_the_source_that_ran(self, monkeypatch):
        c = self._components(monkeypatch, _shaped(None, 10.0, 50e6))
        assert c["equity_value_source"] == "price x shares"
        assert c["profile_market_cap_present"] is False
        assert c["profile_price_present"] is True
        assert c["share_count_present"] is True

    def test_it_reports_a_failure_without_guessing_at_the_cause(
            self, monkeypatch):
        c = self._components(monkeypatch, _shaped(None, 0.0, 50e6))
        assert c["equity_value_source"] == "no price"
        assert c["profile_price_present"] is False
        assert c["share_count_present"] is True

    def test_it_carries_no_values_only_whether_they_were_there(
            self, monkeypatch):
        c = self._components(monkeypatch, _shaped(None, 10.0, 50e6))
        for key in ("profile_market_cap_present", "profile_price_present",
                    "share_count_present"):
            assert isinstance(c[key], bool), f"{key} leaked a value"


# --- The share count, when the latest statement has none --------------

class TestTheShareCountLooksPastTheLatestRow:
    """WHAT TOOK THE SITE DOWN.

    `_resolve_shares` read `fin.income[0]` and stopped. Yahoo served
    production an income statement whose LATEST row carried no share
    count while the three behind it did, so the resolver raised, the
    equity value came out zero, and - before the guard existed - the
    weights collapsed to all-debt and every figure on the site was
    discounted at the cost of debt instead of WACC.

    Reproduced by stripping the counts from row 0 and leaving the rest,
    which gave production's diagnostic flags character for character.
    """

    def _fin_rows(self, rows):
        """rows: list of (diluted, basic) per income row, newest first."""
        fin = _fin()
        base = dict(fin.income[0])
        fin.income.clear()
        for i, (diluted, basic) in enumerate(rows):
            row = dict(base)
            row["fiscalYear"] = str(2026 - i)
            row.pop("weightedAverageShsOutDil", None)
            row.pop("weightedAverageShsOut", None)
            if diluted:
                row["weightedAverageShsOutDil"] = diluted
            if basic:
                row["weightedAverageShsOut"] = basic
            fin.income.append(row)
        fin.profile["sharesOutstanding"] = None
        fin.profile["marketCap"] = None
        return fin

    def test_it_uses_an_earlier_year_when_the_latest_has_none(self):
        import market_data as MD
        fin = self._fin_rows([(None, None), (15_004.7e6, 14_900e6)])
        shares, source = MD._resolve_shares(fin, 100.0)
        assert shares == pytest.approx(15_004.7)
        assert "FY2025" in source, source
        assert "the latest statement reported none" in source

    def test_the_latest_year_is_not_labelled_with_a_year(self):
        """Saying "FY2026" on the normal case would be noise."""
        import market_data as MD
        fin = self._fin_rows([(15_004.7e6, None)])
        shares, source = MD._resolve_shares(fin, 100.0)
        assert "FY" not in source
        assert source == "income statement: Diluted Average Shares"

    def test_diluted_anywhere_beats_basic_in_the_latest_row(self):
        """Diluted is the conservative denominator. A year older and
        diluted is still the better measurement than this year's basic."""
        import market_data as MD
        fin = self._fin_rows([(None, 14_661e6), (15_004.7e6, None)])
        shares, _ = MD._resolve_shares(fin, 100.0)
        assert shares == pytest.approx(15_004.7)

    def test_basic_from_an_earlier_year_when_no_row_has_diluted(self):
        import market_data as MD
        fin = self._fin_rows([(None, None), (None, 14_661e6)])
        shares, source = MD._resolve_shares(fin, 100.0)
        assert shares == pytest.approx(14_661)
        assert "Basic" in source and "FY2025" in source

    def test_it_still_refuses_when_no_row_has_either(self):
        """The fallback is wider, not infinite."""
        import market_data as MD
        from market_data import DataUnavailableError
        fin = self._fin_rows([(None, None), (None, None)])
        with pytest.raises(DataUnavailableError):
            MD._resolve_shares(fin, 100.0)

    def test_the_equity_value_survives_a_missing_latest_count(self):
        """End of the chain: this is the refusal that took the site down."""
        fin = self._fin_rows([(None, None), (15_004.7e6, None)])
        fin.profile["price"] = 100.0
        value, source = equity_value_of(fin)
        assert source == "price x shares"
        assert value == pytest.approx(100.0 * 15_004.7e6)


# --- The trailing count the base year already uses --------------------

class _FakeTTM:
    def __init__(self, diluted=None, ordinary=None):
        self.values = {}
        if diluted:
            self.values["shares_diluted"] = diluted
        if ordinary:
            self.values["shares_ordinary"] = ordinary
        self.as_of = {"shares_diluted": "2026-06-30"}
        self.period_end = "2026-06-30"


class TestTheTrailingShareCount:
    """THE ACTUAL CAUSE OF THE OUTAGE.

    `_ttm_base_year_from` reads `shares_diluted` off the trailing base
    before it ever calls `_resolve_shares`. Production's ANNUAL statements
    carry no share count in any row, so the base year found a count and
    divided by it quite happily, while every other reader of the resolver
    found nothing. That is how the equity value came out zero while the
    valuation had a perfectly good denominator - and why looking past row
    0 of the annual statements did not fix it.
    """

    def _fin_no_annual_counts(self, ttm):
        fin = _fin()
        for row in fin.income:
            row.pop("weightedAverageShsOutDil", None)
            row.pop("weightedAverageShsOut", None)
        fin.profile["sharesOutstanding"] = None
        fin.profile["marketCap"] = None
        fin.profile["price"] = 100.0
        fin.ttm = ttm
        return fin

    def test_it_is_used_when_the_annual_statements_have_none(self):
        import market_data as MD
        fin = self._fin_no_annual_counts(_FakeTTM(diluted=14_778.629e6))
        shares, source = MD._resolve_shares(fin, 100.0)
        assert shares == pytest.approx(14_778.629)
        assert "trailing diluted average shares" in source
        assert "2026-06-30" in source

    def test_the_quarterly_count_is_the_next_resort(self):
        import market_data as MD
        fin = self._fin_no_annual_counts(_FakeTTM(ordinary=14_000e6))
        shares, source = MD._resolve_shares(fin, 100.0)
        assert shares == pytest.approx(14_000)
        assert "point-in-time" in source

    def test_THE_ANNUAL_COUNT_STILL_WINS_WHERE_IT_EXISTS(self):
        """Deliberately after the annual statements. A valuation built on
        annual figures must be divided by the annual count; putting the
        trailing one first would silently change the denominator for every
        company whose statements are complete."""
        import market_data as MD
        fin = self._fin_no_annual_counts(_FakeTTM(diluted=14_778.629e6))
        fin.income[0]["weightedAverageShsOutDil"] = 15_004.7e6
        shares, source = MD._resolve_shares(fin, 100.0)
        assert shares == pytest.approx(15_004.7)
        assert "income statement" in source

    def test_the_equity_value_comes_back(self):
        """End of the chain, and the end of the outage."""
        fin = self._fin_no_annual_counts(_FakeTTM(diluted=14_778.629e6))
        value, source = equity_value_of(fin)
        assert source == "price x shares"
        assert value == pytest.approx(100.0 * 14_778.629e6)

    def test_it_still_refuses_with_no_count_anywhere(self):
        import market_data as MD
        from market_data import DataUnavailableError
        fin = self._fin_no_annual_counts(_FakeTTM())
        with pytest.raises(DataUnavailableError):
            MD._resolve_shares(fin, 100.0)


class TestTheWaccSentenceStatesItsResult:
    """The row shows the blend; the sentence used to show only the parts.

    A reader met "equity costs 9.59%" under a row reading 9.52% and had two
    figures and no stated relationship between them. The sentence now ends
    on the blend, and it has to be the same number the row carries or the
    confusion is worse than before.
    """

    def _derive(self, monkeypatch):
        monkeypatch.setattr(Asm, "fetch_risk_free_rate",
                            lambda tenor="year10": (0.0507, "pinned"))
        return Asm._derive_wacc(_shaped(1_000e6, 10.0, 50e6), 0.21,
                                lambda *a, **k: a[1])

    def test_the_sentence_ends_on_the_figure_the_row_shows(self, monkeypatch):
        wacc, detail, _ = self._derive(monkeypatch)
        assert wacc is not None
        # `record("wacc", wacc_value, ...)` passes this straight through
        # with no clamp, so the row's value is this one.
        assert detail.rstrip().endswith(f"giving {wacc:.2%}."), detail

    def test_the_parts_in_the_sentence_blend_to_the_result_in_it(
            self, monkeypatch):
        """Internally consistent, which is the check a reader can make."""
        _, detail, _ = self._derive(monkeypatch)
        found = [float(x) / 100 for x in re.findall(r"([\d.]+)%", detail)]
        # equity cost, risk-free, premium, debt before tax, debt after tax,
        # weight equity, weight debt, the blend.
        assert len(found) == 8, found
        re_, _rf, _erp, _rd, rd_after, we, wd, stated = found
        assert we * re_ + wd * rd_after == pytest.approx(stated, abs=5e-5), (
            "the weights and costs it states do not produce the figure it "
            "states")

    def test_a_refusal_claims_no_blend(self, monkeypatch):
        """No WACC, no sentence about one."""
        monkeypatch.setattr(Asm, "fetch_risk_free_rate",
                            lambda tenor="year10": (0.0507, "pinned"))
        wacc, detail, _ = Asm._derive_wacc(_shaped(None, None, 50e6), 0.21,
                                           lambda *a, **k: a[1])
        assert wacc is None
        assert "giving" not in detail, detail
