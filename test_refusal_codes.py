"""A refusal without a code is a refusal nothing can act on.

WHAT THIS EXISTS FOR
--------------------
Lucid came back from the speculative path refused, with two perfectly
good sentences explaining why, and `suitability.codes` empty. Anything
branching on codes - the watchlist row, the hypothetical offer, the API's
own framing - saw a company refused for no stated reason.

It was not a Lucid problem. `assess_speculative_suitability` had no codes
at all, so EVERY speculative refusal was like that, and
`assess_ddm_suitability` was the same: a bank refused for having no
dividend history arrived as prose with nothing to branch on. Only the
standard DCF path had them, because that is the path they were written
for.

So this does not test the three paths one by one. It asserts the
invariant across all of them, and across every refusal they can produce,
so a path added later cannot quietly reintroduce it.
"""

import pytest

import analysis as An
import assumptions as Asm
from test_warning_tiers import _fin


@pytest.fixture
def pinned(monkeypatch):
    monkeypatch.setattr(Asm, "fetch_risk_free_rate",
                        lambda tenor="year10": (0.0507, "pinned"))
    return monkeypatch


def _break(fin, how):
    """Make a company that a given path has to refuse."""
    if how == "short_history":
        del fin.income[1:]
        del fin.balance[1:]
    elif how == "no_revenue":
        for row in fin.income:
            row["revenue"] = 0.0
    elif how == "operating_loss":
        for row in fin.income:
            row["operatingIncome"] = -1_000e6
            row["ebit"] = -1_000e6
    elif how == "no_market_data":
        fin.profile["marketCap"] = None
        fin.profile["price"] = 0.0
    return fin


BREAKAGES = ["short_history", "no_revenue", "operating_loss",
             "no_market_data"]


class TestEveryRefusalCarriesACode:
    @pytest.mark.parametrize("how", BREAKAGES)
    def test_the_standard_path(self, how, pinned):
        fin = _break(_fin(), how)
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        try:
            report = An.value_company("TEST")
        except Exception:
            # Some breakages fail earlier than suitability; those are not
            # refusals and are not this test's business.
            pytest.skip(f"{how} fails before suitability")
        if report.suitable:
            pytest.skip(f"{how} did not refuse")

        assert report.suitability.reasons, "fixture sanity"
        assert report.suitability.codes, (
            f"refused with {len(report.suitability.reasons)} reason(s) and "
            f"no code: {report.suitability.reasons[0][:80]!r}")

    @pytest.mark.parametrize("how", BREAKAGES)
    def test_the_speculative_path(self, how, pinned):
        fin = _break(_fin(), how)
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        try:
            report = An.value_company_speculatively("TEST")
        except Exception:
            pytest.skip(f"{how} fails before suitability")
        if report.suitable:
            pytest.skip(f"{how} did not refuse")

        assert report.suitability.reasons, "fixture sanity"
        assert report.suitability.codes, (
            f"refused with {len(report.suitability.reasons)} reason(s) and "
            f"no code: {report.suitability.reasons[0][:80]!r}")

    def test_a_code_for_every_reason_not_just_one_between_them(self, pinned):
        """A single code on a refusal with four reasons says less than it
        appears to. They are collected in step, so the counts match."""
        fin = _fin()
        for row in fin.income:
            row["revenue"] = 1.0           # tiny, and loss-making
            row["operatingIncome"] = -500e6
            row["ebit"] = -500e6
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        try:
            report = An.value_company_speculatively("TEST")
        except Exception:
            pytest.skip("fails before suitability")
        if report.suitable:
            pytest.skip("not refused")

        assert len(report.suitability.codes) == \
            len(report.suitability.reasons), (
                f"{len(report.suitability.reasons)} reasons, "
                f"{len(report.suitability.codes)} codes: "
                f"{report.suitability.codes}")


class TestTheInvariantIsStructural:
    """Checked on the functions rather than through a company, so a path
    nobody thought to break here is still covered."""

    @pytest.mark.parametrize("name", [
        "assess_suitability",
        "assess_speculative_suitability",
        "assess_ddm_suitability",
    ])
    def test_the_assessor_returns_codes_at_all(self, name):
        import inspect

        source = inspect.getsource(getattr(An, name))
        assert "codes=codes" in source, (
            f"{name} builds its Suitability without codes, so every "
            f"refusal it makes is prose nothing can branch on")
        # EXACTLY as many, not nearly as many. An off-by-one tolerance
        # here let a branch lose its code without anything noticing: the
        # gross-margin refusal was deleted from the pairing and every test
        # still passed, because no fixture happened to reach it.
        assert source.count("codes.append(") == source.count(
            "reasons.append("), (
                f"{name} has {source.count('reasons.append(')} reasons and "
                f"{source.count('codes.append(')} codes; one of them "
                f"refuses without saying what it is")


class TestTheBranchesNoFixtureHappensToReach:
    """The structural test counts; these name the ones that went wrong.

    Lucid is refused on its gross margin, and that is the branch whose
    code went missing without a single test failing.
    """

    def test_a_negative_gross_margin_says_so_in_a_code(self, pinned):
        fin = _fin()
        for row in fin.income:
            row["costOfRevenue"] = float(row.get("revenue") or 0) * 2
            row["grossProfit"] = -float(row.get("revenue") or 0)
        pinned.setattr(An, "fetch_financials", lambda t, **k: fin)
        try:
            report = An.value_company_speculatively("TEST")
        except Exception:
            pytest.skip("fails before suitability")
        if report.suitable:
            pytest.skip("not refused on gross margin")

        assert "negative_gross_margin" in report.suitability.codes, (
            f"refused on gross margin with codes {report.suitability.codes}")
