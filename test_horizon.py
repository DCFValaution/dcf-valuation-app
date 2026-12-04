"""The forecast horizon, which a reader can now lengthen but not shorten.

WHY ONLY ONE DIRECTION
----------------------
A shorter forecast moves value into the perpetuity, which is the one part
of the model nobody can check - and it is the direction somebody reaches
for when they do not like the answer. Measured on production data:

    Amazon   $54.99 at five years, $35.38 at ten
    Apple   $190.25 at ten,       $224.84 at twenty

Nothing about shortening the forecast makes Amazon's larger figure more
true. Lengthening does the opposite: Apple's terminal share falls from
54.8% to 32.8%, so more of the answer comes from years that are forecast
rather than assumed. That is a reader taking on more of the model, which
is why it is offered and the other direction is refused.

ON THE SPECULATIVE PATH it is the forecast AFTER profitability, and how
much it matters depends entirely on the company: Rivian moved 1.9% across
the whole range because its cash burn dominates, while Snowflake ran
$40.09 to $98.98 and NIO $7.04 to $11.92.
"""

import pytest

import analysis as An
import assumptions as Asm
from assumptions import DEFAULT_PROJECTION_YEARS, MAX_PROJECTION_YEARS
from test_warning_tiers import _fin


@pytest.fixture
def pinned(monkeypatch):
    monkeypatch.setattr(Asm, "fetch_risk_free_rate",
                        lambda tenor="year10": (0.0507, "pinned"))
    monkeypatch.setattr(An, "fetch_financials", lambda t, **k: _fin())
    return monkeypatch


class TestTheRange:
    def test_ten_is_the_floor_and_twenty_the_ceiling(self):
        assert DEFAULT_PROJECTION_YEARS == 10
        assert MAX_PROJECTION_YEARS == 20

    @pytest.mark.parametrize("years", [10, 12, 15, 20])
    def test_lengthening_is_allowed(self, years, pinned):
        report = An.value_company("TEST",
                                  overrides={"projection_years": years})
        assert report.derived.assumptions.projection_years == years

    @pytest.mark.parametrize("years", [1, 5, 9])
    def test_shortening_is_refused(self, years, pinned):
        with pytest.raises(ValueError) as caught:
            An.value_company("TEST", overrides={"projection_years": years})
        assert "at least 10" in str(caught.value)

    def test_past_the_ceiling_is_refused(self, pinned):
        with pytest.raises(ValueError) as caught:
            An.value_company("TEST", overrides={"projection_years": 25})
        assert "at most 20" in str(caught.value)

    def test_the_refusal_counts_years_rather_than_percent(self, pinned):
        """It used to say "must be at least 1000.0000%; got 500.0000%",
        because every ranged assumption was a rate until this one. A
        caller cannot act on that."""
        with pytest.raises(ValueError) as caught:
            An.value_company("TEST", overrides={"projection_years": 5})
        text = str(caught.value)
        assert "%" not in text, text
        assert "must be at least 10; got 5" in text

    def test_a_rate_still_reads_as_a_rate(self, pinned):
        """The fix must not turn every range error into a bare number."""
        with pytest.raises(ValueError) as caught:
            An.value_company("TEST", overrides={"terminal_growth": 0.9})
        assert "%" in str(caught.value)


class TestTheNote:
    def test_nothing_is_said_at_the_default(self, pinned):
        """A note on every valuation is noise, and noise is how the notes
        that matter stop being read."""
        report = An.value_company("TEST")
        kinds = {getattr(w, "kind", "") for w in report.suitability.warnings}
        assert "horizon_lengthened" not in kinds

    def test_it_says_which_way_the_figure_moves(self, pinned):
        """Reporting the setting alone leaves the reader to guess whether
        they have just flattered the company."""
        report = An.value_company("TEST",
                                  overrides={"projection_years": 15})
        note = next(w for w in report.suitability.warnings
                    if getattr(w, "kind", "") == "horizon_lengthened")

        assert "15-year forecast instead of the usual 10" in str(note)
        assert "usually raises the figure" in str(note)
        assert "before the long-run assumption takes over" in str(note)
        assert note.detail["projection_years"] == 15

    def test_the_speculative_note_says_where_the_years_go(self):
        """After profitability, not from today - the path to profitability
        has its own horizon and its own slider."""
        from analysis import horizon_warning

        note = horizon_warning(20, speculative=True)
        assert "after profitability" in str(note)
        assert "20-year forecast" in str(note)

    def test_the_standard_note_does_not(self):
        from analysis import horizon_warning

        assert "after profitability" not in str(horizon_warning(20))


class TestItActuallyChangesTheModel:
    def test_a_longer_forecast_has_more_forecast_years(self, pinned):
        short = An.value_company("TEST", overrides={"projection_years": 10})
        long = An.value_company("TEST", overrides={"projection_years": 20})
        assert len(long.result.years) == 20
        assert len(long.result.years) > len(short.result.years)

    def test_a_longer_forecast_leaves_less_to_the_perpetuity(self, pinned):
        """The whole argument for allowing it in this direction."""
        short = An.value_company("TEST", overrides={"projection_years": 10})
        long = An.value_company("TEST", overrides={"projection_years": 20})
        assert long.result.tv_pct_of_ev < short.result.tv_pct_of_ev

    def test_the_refusals_still_run_at_the_chosen_horizon(self, pinned):
        """Lengthening must not become a way out of a refusal. The guards
        are evaluated against the model as configured, not against the
        default."""
        report = An.value_company("TEST", overrides={"projection_years": 20})
        assert report.suitability is not None
        # The company in the fixture is suitable; what matters is that the
        # assessment ran on the 20-year model rather than a cached 10.
        assert report.derived.assumptions.projection_years == 20
        assert report.result is None or len(report.result.years) == 20


# --- Through the API, which is what the app actually sees -------------

class TestTheWholeForecastFollowsTheHorizon:
    """Asked after a screenshot showed "Yr1 ... Yr10" beside a sentence
    promising the terminal rate "exactly at year 15". The engine was
    right and the harness's canned list was wrong - but nothing asserted
    it, so the question had to be answered by hand."""

    def _post(self, client, years):
        return client.post("/valuation", json={
            "ticker": "TEST", "overrides": {"projection_years": years}})

    @pytest.fixture
    def client(self, monkeypatch):
        from fastapi.testclient import TestClient
        import api
        import market_data as MD
        monkeypatch.setattr(Asm, "fetch_risk_free_rate",
                            lambda tenor="year10": (0.0507, "pinned"))
        monkeypatch.setattr(MD, "fetch_financials", lambda t, **k: _fin())
        monkeypatch.setattr(An, "fetch_financials", lambda t, **k: _fin())
        return TestClient(api.app)

    @pytest.mark.parametrize("years", [10, 15, 20])
    def test_every_forecast_year_is_listed(self, client, years):
        body = self._post(client, years).json()
        assert len(body["growth_path"]) == years, (
            f"{years}-year forecast listed {len(body['growth_path'])} rates")
        assert len(body["projection"]) == years

    def test_the_decline_is_spread_over_the_whole_horizon(self, client):
        """Not ten rates with five more held flat on the end."""
        ten = client.post("/valuation", json={
            "ticker": "TEST", "overrides": {"projection_years": 10}}).json()
        fifteen = self._post(client, 15).json()

        assert ten["growth_path"][-1] == pytest.approx(
            fifteen["growth_path"][-1], abs=1e-9), (
                "both end at the terminal rate")
        # The year the two share: at 15 years the glide is gentler, so the
        # rate at year 10 is still above where the 10-year path ended.
        assert fifteen["growth_path"][9] > ten["growth_path"][9]

    def test_the_note_reaches_the_figure_not_just_the_panel(self, client):
        """It has to be among the notes under the valuation, so it is
        visible with the Advanced panel shut and when a saved valuation
        reopens at a non-default horizon."""
        body = self._post(client, 15).json()
        kinds = [i.get("kind") for i in (body.get("warning_items") or [])]
        assert "horizon_lengthened" in kinds, kinds

    def test_nothing_is_said_at_ten(self, client):
        body = self._post(client, 10).json()
        kinds = [i.get("kind") for i in (body.get("warning_items") or [])]
        assert "horizon_lengthened" not in kinds

    @pytest.mark.parametrize("years", [1, 5, 9, 21, 50])
    def test_outside_the_range_is_refused_at_the_edge(self, client, years):
        """A clean 422 from the request model rather than a 400 raised out
        of the engine three layers in."""
        assert self._post(client, years).status_code == 422
