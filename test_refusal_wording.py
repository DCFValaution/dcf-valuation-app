"""The words a reader meets when the model refuses, or nearly does.

WHAT CAME BEFORE
----------------
Two sentences, both written in the model's vocabulary rather than the
reader's:

    Terminal value would be 6525% of the whole company. The 10 years
    that were actually forecast come to -$17.6bn, and everything else is
    a single perpetuity beyond them.

    Terminal value is 138% of enterprise value. The explicit forecast
    contributes -$167.4bn and the perpetuity $610.1bn, so the part of
    the model you can check is not what produced the answer.

Three problems, and the tests below are one per problem.

"Terminal value" and "perpetuity" name parts of a model to somebody who
has just been told there is no answer; nothing on the screen defines
them and there is no figure to go and check them against.

A percentage over a hundred makes the reader do the division. 6525%
reads as a typo rather than as a quantity - which is the opposite of
what a refusal needs to do.

And neither said WHY the share was so large. It is large because the
forecast years are worth less than nothing, and that in turn is about
investment outrunning cash - NOT about losing money. Tesla is
profitable. A sentence implying otherwise would be false about the
company, which is worse than being obscure about the model.

WHAT CANNOT HAPPEN, AND WHY THERE IS NO SECOND VARIANT
------------------------------------------------------
Enterprise value is the forecast plus everything after it, so

    after / (forecast + after) > 100%   if and only if   forecast < 0

A share above one IS the statement that the forecast years are negative.
There is no such thing as a company above 150% whose forecast is
positive, so the refusal has exactly two cases - enterprise value at or
below zero, which is a different refusal, and this one.
"""

import pytest

import analysis as A
from analysis import _times_over
from test_warning_tiers import _fin


# --- How the size is said ---------------------------------------------

class TestTheScaleInWords:
    @pytest.mark.parametrize("ratio,expected", [
        (1.10, "a little more than"),
        (1.38, "about one and a half times"),      # Amazon, today
        (1.80, "nearly twice"),
        (2.00, "about twice"),
        (2.60, "about three times"),
        (9.40, "about nine times"),
        (10.2, "about 10 times"),
        (62.0, "about 60 times"),                  # Tesla, today
        (97.0, "about 95 times"),
        (138.0, "about 140 times"),
        (504.0, "more than 500 times"),
    ])
    def test_it_rounds_to_something_a_reader_can_hold(self, ratio, expected):
        assert _times_over(ratio) == expected

    def test_it_never_prints_a_percentage(self):
        for ratio in (1.1, 1.8, 3.3, 65.25, 650.0):
            assert "%" not in _times_over(ratio)

    def test_the_rounding_is_coarse_on_purpose(self):
        """Two shares a reader could not tell apart must not be given two
        different sentences: the ratio sits on ten years of stacked
        assumptions and does not carry that precision."""
        assert _times_over(64.0) == _times_over(66.0)
        assert _times_over(1.30) == _times_over(1.45)


# --- The refusal -------------------------------------------------------

def _refusal_for(tv_share, pv_ufcf, monkeypatch, enterprise_value=500_000.0):
    """Refuse a company whose share is exactly `tv_share`.

    Forced rather than found: no real company sits between 150% and 300%
    - a forecast negative enough to get there usually trips the
    negative-cash-flow rule first - so the band has to be constructed to
    be tested at all.
    """
    import assumptions as Asm
    from market_data import base_year_from

    monkeypatch.setattr(Asm, "fetch_risk_free_rate",
                        lambda tenor="year10": (0.0507, "pinned"))
    fin = _fin()
    base, _ = base_year_from(fin)
    derived = Asm.derive_assumptions(fin)

    real_run = A.run_dcf

    def fake_run(b, a, **kwargs):
        result = real_run(b, a, **kwargs)
        object.__setattr__(result, "tv_pct_of_ev", tv_share)
        object.__setattr__(result, "pv_ufcf_sum", pv_ufcf)
        object.__setattr__(result, "enterprise_value", enterprise_value)
        return result

    monkeypatch.setattr(A, "run_dcf", fake_run)
    s = A.assess_suitability(fin, derived, base)
    return s


def _dominance_reason(s):
    assert "terminal_value_dominates" in s.codes, s.codes
    return next(r for r in s.reasons if "beyond the" in r)

BANNED = ("terminal value", "perpetuity")


class TestTheRefusal:
    def test_it_says_how_many_times(self, monkeypatch):
        s = _refusal_for(62.0, -17_600.0, monkeypatch)
        assert "about 60 times what the whole company is worth" in \
            _dominance_reason(s)

    def test_it_says_why_the_share_is_that_large(self, monkeypatch):
        reason = _dominance_reason(_refusal_for(62.0, -17_600.0, monkeypatch))
        assert "add up to less than nothing" in reason
        assert "the investment it is assumed to make outweighs the cash " \
               "it brings in" in reason

    def test_it_does_not_call_a_profitable_company_loss_making(
            self, monkeypatch):
        """The reason the forecast is negative is investment, not losses.
        Tesla is profitable and the sentence must not imply otherwise."""
        reason = _dominance_reason(_refusal_for(62.0, -17_600.0, monkeypatch))
        for words in ("spending more than it earns", "loss", "unprofitable"):
            assert words not in reason.lower()

    @pytest.mark.parametrize("share", [1.6, 2.4, 9.0, 62.0, 650.0])
    def test_it_uses_none_of_the_model_s_own_vocabulary(self, share,
                                                        monkeypatch):
        reason = _dominance_reason(_refusal_for(share, -5_000.0, monkeypatch))
        for word in BANNED:
            assert word not in reason.lower(), f"{share}x still says {word!r}"

    @pytest.mark.parametrize("share", [1.6, 2.4, 62.0, 650.0])
    def test_the_exact_percentage_stays_out_of_the_prose(self, share,
                                                         monkeypatch):
        reason = _dominance_reason(_refusal_for(share, -5_000.0, monkeypatch))
        assert "%" not in reason

    def test_it_names_the_forecast_length_the_model_actually_used(
            self, monkeypatch):
        reason = _dominance_reason(_refusal_for(62.0, -17_600.0, monkeypatch))
        assert "10-year forecast" in reason


# --- The band below it, which is valued and flagged --------------------

def _over_100_warning(tv_share, pv_ufcf, monkeypatch):
    s = _refusal_for(tv_share, pv_ufcf, monkeypatch)
    assert s.suitable, "below 150% the company is still valued"
    return next(w for w in s.warnings
                if getattr(w, "kind", "") == "terminal_value_over_100")


class TestTheSeriousWarning:
    def test_it_speaks_the_same_way_as_the_refusal(self, monkeypatch):
        """A reader crossing from one band to the other should not have to
        learn a second vocabulary on the way."""
        w = _over_100_warning(1.376, -167_405.0, monkeypatch)
        assert "about one and a half times what the whole company is worth" \
            in w
        assert "the investment it is assumed to make outweighs the cash " \
               "it brings in" in w
        for word in BANNED:
            assert word not in w.lower()

    def test_the_exact_share_is_still_there_for_a_detail_view(
            self, monkeypatch):
        """Taken out of the sentence, not thrown away."""
        w = _over_100_warning(1.376, -167_405.0, monkeypatch)
        assert "%" not in w
        assert w.detail["tv_pct"] == pytest.approx(1.376)
        assert w.detail["pv_explicit"] == pytest.approx(-167_405.0)

    def test_its_headline_drops_the_jargon_too(self, monkeypatch):
        w = _over_100_warning(1.376, -167_405.0, monkeypatch)
        assert "less than nothing" in w.headline
        for word in BANNED:
            assert word not in w.headline.lower()
