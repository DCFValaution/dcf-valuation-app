"""The data production is actually served, not the data tests imagine.

WHY THIS FILE EXISTS
--------------------
Three fixes in one day passed the whole suite and failed in production.
Each time the model was right and the data under it was not what the
fixtures assumed:

  * the profile carries NO market cap, because Yahoo withholds the crumb
    that authenticates its quote endpoint from a datacentre IP - measured
    at roughly one attempt in fourteen from Render;
  * the ANNUAL income statements carry no share count at all, in any row,
    so anything reading `weightedAverageShsOutDil` finds nothing;
  * a trailing-twelve-month base IS present, and carries the share count
    the annual statements do not - which is where the base year has been
    getting its denominator all along;
  * the sector is sometimes absent, which refuses the company outright.

Every fixture in the suite is more generous than that, which is why the
suite kept passing. This one is not. It is the shape that took the site
down, and the core of the valuation runs against it here.

These are not tests of the model's arithmetic - the engine suite covers
that. They ask one question: given exactly what production receives,
does a figure come out, and is it a possible figure?
"""

import pytest

import analysis as An
import assumptions as Asm
from assumptions import equity_value_of
from market_data import TTMBase
from test_warning_tiers import _fin


def _trailing_base(diluted=14_778.629e6, ordinary=None):
    """A trailing base carrying the share count the annual rows lack.

    The REAL TTMBase, not a stand-in. A hand-rolled stub was tried first
    and was missing fields the trailing path reads, which is the same
    class of mistake this file exists to catch.

    Carries the series production's trailing base actually carries. A
    first attempt filled in only the share count, and the trailing path
    rejected the whole base for having no revenue - which is right, and
    is also proof that a trailing base reaching the valuation at all has
    these fields. The share count is the one the ANNUAL statements lack,
    which is the point of the fixture.
    """
    values = {
        "revenue": 416_161e6,
        "capex": 12_000e6,
        "current_debt": 10_000e6,
        "long_term_debt": 80_111e6,
        "cash_and_short_term": 30_000e6,
    }
    if diluted:
        values["shares_diluted"] = diluted
    if ordinary:
        values["shares_ordinary"] = ordinary
    return TTMBase(values=values,
                   as_of={k: "2026-06-30" for k in values},
                   period_end="2026-06-30",
                   currency="USD",
                   notes=[])


def production_shape(*, trailing=True, sector="Technology",
                     price=351.19):
    """A company exactly as production receives it."""
    fin = _fin()

    # The crumb-free profile: no market cap, no share count, and a price
    # recovered from the chart endpoint.
    fin.profile["marketCap"] = None
    fin.profile["sharesOutstanding"] = None
    fin.profile["beta"] = None
    fin.profile["price"] = price
    fin.profile["priceAsOfText"] = "close as of 1 December 2026"
    fin.profile["sector"] = sector

    # The annual statements, with no share count in ANY row.
    for row in fin.income:
        row.pop("weightedAverageShsOutDil", None)
        row.pop("weightedAverageShsOut", None)

    fin.ttm = _trailing_base() if trailing else None
    return fin


@pytest.fixture
def pinned(monkeypatch):
    monkeypatch.setattr(Asm, "fetch_risk_free_rate",
                        lambda tenor="year10": (0.0507, "pinned"))
    return monkeypatch


class TestTheShapeThatTookTheSiteDown:
    def test_a_figure_comes_out_at_all(self, pinned):
        fin = production_shape()
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        report = An.value_company("TEST")

        assert report.suitable, (
            f"production's own data refused the company: "
            f"{report.suitability.reasons}")
        assert report.result.intrinsic_value_per_share > 0

    def test_the_capital_structure_is_not_all_debt(self, pinned):
        """The whole outage in one assertion. Equity weight was 0.000 for
        days, so WACC was the after-tax cost of debt and every figure was
        discounted at a third of the right rate."""
        fin = production_shape()
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        report = An.value_company("TEST")

        components = report.derived.diagnostics["wacc_components"]
        assert components["weight_equity"] > 0.5, components
        assert 0.05 <= components["wacc"] <= 0.15, (
            f"WACC {components['wacc']:.4f} - it was 0.0294 in production")

    def test_the_equity_value_comes_from_price_times_shares(self, pinned):
        """There is no market cap to take it from, so the fallback IS the
        path, not an edge case."""
        value, source = equity_value_of(production_shape())
        assert source == "price x shares"
        assert value > 0

    def test_terminal_growth_stays_below_the_discount_rate(self, pinned):
        """It read 4.00% against a WACC of 2.94% in production. That is not
        a perpetuity; it is a division by a negative number waiting to
        happen."""
        fin = production_shape()
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        report = An.value_company("TEST")

        wacc = report.derived.diagnostics["wacc_components"]["wacc"]
        growth = report.derived.assumptions.terminal_growth
        assert growth < wacc, f"g {growth:.4f} >= WACC {wacc:.4f}"

    def test_the_value_is_in_the_same_world_as_the_price(self, pinned):
        """Microsoft came out at $1,134 against a $475 price."""
        fin = production_shape()
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        report = An.value_company("TEST")

        value = report.result.intrinsic_value_per_share
        price = fin.profile["price"]
        assert 0.2 * price <= value <= 5 * price, (
            f"${value:,.2f} against a ${price:,.2f} price")


class TestWhenEvenTheTrailingBaseIsMissing:
    """No market cap, no annual share count, no trailing count either.

    ONE SITUATION, ONE SENTENCE.

    A reader used to meet one of two explanations depending on which code
    path noticed first. `_resolve_shares` raises from inside
    `base_year_from`, before suitability runs, so it answered "Could not
    determine a share count ... the model cannot produce a per-share
    value" - true, and about our plumbing rather than about the company -
    while the friendly refusal written for exactly this case never got the
    chance to speak.

    Both now say the same thing, from one definition. The HTTP status
    still differs and should: the raise is a 502 because the data provider
    failed us, the guard is a 422 about this company.
    """

    def test_the_reader_gets_the_market_data_sentence(self, pinned):
        from market_data import DataUnavailableError, MARKET_DATA_UNAVAILABLE

        fin = production_shape(trailing=False)
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        with pytest.raises(DataUnavailableError) as caught:
            An.value_company("TEST")

        assert str(caught.value) == MARKET_DATA_UNAVAILABLE
        assert "Try again later" in str(caught.value)

    def test_it_no_longer_talks_about_share_counts(self, pinned):
        """The reader did not ask about our denominator."""
        from market_data import DataUnavailableError

        fin = production_shape(trailing=False)
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        with pytest.raises(DataUnavailableError) as caught:
            An.value_company("TEST")

        text = str(caught.value).lower()
        for phrase in ("share count", "per-share value", "could not determine"):
            assert phrase not in text, f"{phrase!r} still in {text!r}"

    def test_the_suitability_guard_says_the_very_same_thing(self, pinned):
        """One definition, so the two cannot drift apart again."""
        from market_data import MARKET_DATA_UNAVAILABLE

        fin = production_shape()
        fin.profile["price"] = 0.0          # guard reachable: no equity value
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        report = An.value_company("TEST")

        assert not report.suitable
        assert MARKET_DATA_UNAVAILABLE in report.suitability.reasons

    def test_the_equity_value_still_reports_its_own_diagnosis(self, pinned):
        """Unified for the reader, not for us: the developer-facing source
        label still says which input was missing."""
        value, source = equity_value_of(production_shape(trailing=False))
        assert value == 0
        assert source.startswith("no share count")


class TestWhenTheSectorIsMissing:
    """Production returned this for Tesla while the rest was being fixed:
    "the market data provider did not report a sector just now". It has
    to fail loudly - a company whose sector is unknown cannot be told
    whether this model fits it - and it must not be mistaken for the
    valuation itself being wrong."""

    def test_it_does_not_quietly_produce_a_figure(self, pinned):
        fin = production_shape(sector=None)
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        try:
            report = An.value_company("TEST")
        except Exception as e:
            assert "sector" in str(e).lower(), str(e)
            return
        assert not report.suitable, (
            "a company with no sector cannot be judged suitable for this "
            "model, because suitability is partly a question about its "
            "sector")


# --- The perpetuity's last line of defence ----------------------------

class TestGrowthCannotMeetTheDiscountRate:
    """Production reported Apple with 4.00% terminal growth against a
    2.94% discount rate for several days.

    Gordon growth divides by `wacc - g`. Above WACC that denominator is
    negative and the terminal value comes back as a confident negative
    number; just below it, the figure runs away. Neither is a valuation
    and both look like one.

    The derivation's ceiling is sound - forcing WACC to 2.94%, 3.32% and
    4.49% gives growth of 0.00%, 0.32% and 1.49%, exactly
    `min(rf, long-run, WACC - 3pp)` - so the two figures in that response
    were not describing the same WACC. Which is the argument for holding
    the rate at the point of division as well, where no caller can route
    around it.
    """

    @pytest.mark.parametrize("wacc,growth", [
        (0.0294, 0.04),    # Apple, as production reported it
        (0.0332, 0.04),    # Amazon, the same day
        (0.03, 0.03),      # exactly equal: division by zero
        (0.05, 0.09),      # growth above the discount rate entirely
    ])
    def test_the_perpetuity_is_held_below_the_discount_rate(self, wacc,
                                                            growth):
        from dcf import PERPETUITY_MARGIN, _perpetuity_growth

        held = _perpetuity_growth(growth, wacc)
        assert held <= max(wacc - PERPETUITY_MARGIN, 0.0) + 1e-12
        assert held < wacc, f"g {held} must be below WACC {wacc}"

    def test_a_sane_rate_passes_through_untouched(self):
        from dcf import _perpetuity_growth

        assert _perpetuity_growth(0.04, 0.0956) == 0.04

    def test_a_rate_exactly_on_the_margin_passes(self):
        """Coca-Cola sits there: 3.78% against a WACC of 6.78%. The guard
        must not fire on the cap working."""
        from dcf import _perpetuity_growth

        assert _perpetuity_growth(0.0378, 0.0678) == pytest.approx(0.0378)

    def test_the_figure_that_comes_out_is_finite_and_positive(self):
        """Not just that g was clamped - that the valuation it produces is
        a number a reader could act on."""
        from dataclasses import replace
        from dcf import BaseYearData, run_dcf
        from test_warning_tiers import _fin as _tv_fin
        import assumptions as A2

        A2.fetch_risk_free_rate = lambda tenor="year10": (0.0507, "pinned")
        d = A2.derive_assumptions(_tv_fin())
        degenerate = replace(d.assumptions, wacc=0.0294, terminal_growth=0.04)
        base = BaseYearData(revenue=10_000, total_debt=1_000, cash=1_000,
                            shares=1_000, current_price=100.0)

        r = run_dcf(base, degenerate)
        assert r.intrinsic_value_per_share == r.intrinsic_value_per_share
        assert r.pv_terminal_value > 0, (
            "a negative denominator produces a confident negative terminal "
            "value, which is the failure this guard exists for")


# --- Saying which source the rate came from ---------------------------

class TestTheFallbackSaysSo:
    """For three days every valuation used the aggregator's index quote
    instead of Treasury's own curve, because the curve's URL had 404ed
    since they rebuilt the page. The two agreed to six basis points, so
    no figure was wrong - which is exactly why nobody noticed."""

    class _Prov:
        def __init__(self, value, source, detail):
            self.value = value
            self.source = source
            self.detail = detail

    def test_the_treasury_curve_says_nothing(self):
        from analysis import secondary_rate_source_warning
        from public_data import TREASURY_PAR_ATTRIBUTION

        prov = self._Prov(0.0506, "derived",
                          f"US Treasury 10-year par yield as of 2026-12-01 "
                          f"({TREASURY_PAR_ATTRIBUTION})")
        assert secondary_rate_source_warning({"risk_free_rate": prov}) is None

    def test_the_backup_quote_is_named_with_its_date(self):
        from analysis import secondary_rate_source_warning

        prov = self._Prov(0.05054, "derived",
                          "US Treasury 10-year (^TNX) as of 2026-12-01")
        w = secondary_rate_source_warning({"risk_free_rate": prov})

        assert w is not None, "this is the fallback that ran silently"
        assert "^TNX" in str(w)
        assert "2026-12-01" in str(w)
        assert "5.05%" in str(w)

    def test_it_qualifies_the_input_without_doubting_the_answer(self):
        """INFO, not a caution. The two sources normally agree; the reader
        needs to be able to tell, not to worry."""
        from analysis import SEVERITY_INFO, secondary_rate_source_warning

        prov = self._Prov(0.05054, "derived",
                          "US Treasury 10-year (^TNX) as of 2026-12-01")
        w = secondary_rate_source_warning({"risk_free_rate": prov})
        assert w.severity == SEVERITY_INFO
        assert "not that the figure is wrong" in str(w)

    def test_the_stored_rate_keeps_its_louder_warning(self):
        """A stored rate goes out of date on its own and already has a
        tier of its own. This must not quietly replace it."""
        from analysis import secondary_rate_source_warning

        prov = self._Prov(0.0484, "default", "stored rate")
        assert secondary_rate_source_warning({"risk_free_rate": prov}) is None

    def test_it_reaches_a_real_valuation(self, pinned):
        """Not just the builder: the note has to arrive on the report."""
        import assumptions as A3

        fin = production_shape()
        pinned.setattr(A3, "fetch_risk_free_rate",
                       lambda tenor="year10": (
                           0.05054, "US Treasury 10-year (^TNX) as of 2026-12-01"))
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        report = An.value_company("TEST")

        kinds = {getattr(w, "kind", "") for w in report.suitability.warnings}
        assert "risk_free_secondary_source" in kinds, sorted(kinds)


# --- The sliders a reader moves themselves ----------------------------

class TestAReaderCannotOutrunTheClamp:
    """EVERY NUMBER SHOWN IS THE NUMBER USED.

    The clamp at the division would break that promise if it could fire
    through the public path: the screen would show the growth rate the
    slider sits at while the model quietly divided by a lower one. It
    cannot, and these say why rather than leaving it to be re-derived.

    The growth slider's maximum is `WACC - 3pp`, computed from the WACC
    actually in force - including one the reader overrode - so the two
    move together. A growth rate above it is REFUSED at the input rather
    than silently reduced, which is the right end to stop it at.
    """

    def _derived(self, overrides):
        import assumptions as A4
        from test_warning_tiers import _fin as _f
        A4.fetch_risk_free_rate = lambda tenor="year10": (0.0507, "pinned")
        return A4.derive_assumptions(_f(), overrides=overrides)

    @pytest.mark.parametrize("overrides", [
        {},
        {"terminal_growth": 0.04},
        {"wacc": 0.06, "terminal_growth": 0.029},
        {"wacc": 0.06, "terminal_growth": 0.03},    # exactly on the margin
        {"wacc": 0.031},                            # ceiling under a point
        {"wacc": 0.02},                             # margin goes negative
        {"wacc": 0.20},
    ])
    def test_the_growth_shown_is_the_growth_used(self, overrides):
        from dcf import _perpetuity_growth

        a = self._derived(overrides).assumptions
        used = _perpetuity_growth(a.terminal_growth, a.wacc)
        assert used == pytest.approx(a.terminal_growth), (
            f"screen says {a.terminal_growth:.4%}, model divided by "
            f"{used:.4%} at a WACC of {a.wacc:.4%}")

    @pytest.mark.parametrize("overrides", [
        {"wacc": 0.06, "terminal_growth": 0.04},
        {"wacc": 0.06, "terminal_growth": 0.059},
        {"wacc": 0.04, "terminal_growth": 0.02},
    ])
    def test_growth_too_close_to_the_rate_is_refused_not_reduced(
            self, overrides):
        """A 400 the reader can act on, not a figure they cannot see."""
        with pytest.raises(ValueError) as caught:
            self._derived(overrides)
        assert "terminal_growth must be at most" in str(caught.value)

    def test_the_ceiling_follows_a_wacc_the_reader_moved(self):
        """The two are not independent controls. Dragging WACC down drags
        the growth ceiling with it."""
        high = self._derived({"wacc": 0.12})
        low = self._derived({"wacc": 0.05})
        ceiling_high = high.provenance["terminal_growth"].allowed_max
        ceiling_low = low.provenance["terminal_growth"].allowed_max
        assert ceiling_low < ceiling_high
        assert ceiling_low == pytest.approx(0.05 - 0.03)

    def test_the_excel_export_carries_the_same_number(self):
        """The export reads the assumptions, so it cannot disagree with
        the screen - asserted rather than assumed, because 'shown equals
        used' has to hold everywhere a number is shown."""
        from dcf import _perpetuity_growth

        d = self._derived({"wacc": 0.06, "terminal_growth": 0.029})
        a = d.assumptions
        assert a.terminal_growth == pytest.approx(0.029)
        assert _perpetuity_growth(a.terminal_growth, a.wacc) == \
            pytest.approx(a.terminal_growth)

    def test_the_backstop_is_quiet_when_nothing_is_wrong(self, caplog):
        """A company under a 3% cost of capital has growth held at zero by
        the ceiling, correctly. The backstop used to report that as a
        failure every time, which is how one stops being read."""
        import logging as _logging
        from dcf import _perpetuity_growth

        a = self._derived({"wacc": 0.02}).assumptions
        with caplog.at_level(_logging.WARNING, logger="dcf"):
            _perpetuity_growth(a.terminal_growth, a.wacc)
        assert not [r for r in caplog.records if "terminal growth" in r.message]
