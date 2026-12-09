"""What happens to a company far larger than its own industry.

WHY THE BAND NEEDED A SECOND PASS
---------------------------------
With the SIC pool in place, eight of fourteen measured subjects produced a
relative figure - and the six refusals read the same way every time. For
Microsoft, the correct group of eleven software companies yielded ONE
usable peer; every other rejection said "it is less than 1/10 the size of
MSFT". Apple's group yielded none, for the same reason. The band was not
protecting those readers from a bad comparison; it was guaranteeing them
no comparison at all, for exactly the companies most people look up.

So the band relaxes one step - a fiftieth of the subject's size rather
than a tenth - and says it has. The order matters as much as the
relaxation, and these tests pin it: SIZE GIVES WAY BEFORE INDUSTRY DOES.
A smaller peer is in the same business. A company from the surrounding
industry group is the right size and the wrong business, and a multiple is
a statement about how the market prices a KIND of earnings.

Run with:  python -m pytest test_band_relaxation.py -v
"""

import pytest

import analysis
from analysis import value_company_relatively
from relative import MIN_PEERS, RELAXED_SIZE_BAND, SIZE_BAND
from test_relative_api import PROFITABLE, _stubbed, figs  # noqa: F401

# The subject is worth 100,000: price 100 on 1,000 shares.
SUBJECT_CAP = 100_000.0

# Ratios chosen against both bands, so each peer can only be reached by the
# pass meant to reach it.
#   BIG  1.0     inside the ordinary band
#   MID  0.05    outside the ordinary band, inside the relaxed one
#   DUST 0.0001  outside both: no relaxation this app offers reaches it
SIZES = {"BIG": 100.0, "MID": 5.0, "DUST": 0.01}

PEERS = {
    f"{kind}{suffix}": figs(f"{kind}{suffix}", f"{kind} {suffix} Inc.",
                            price=price, revenue=10_000 * price,
                            ebitda=3_000 * price, net_income=2_000 * price)
    for kind, price in SIZES.items() for suffix in "ABCD"
}


@pytest.fixture(autouse=True)
def _pool(monkeypatch, _stubbed):
    """Figures for the synthetic peers, and no co-watching in the way.

    Takes `_stubbed` as an argument so it runs AFTER it: both are autouse,
    and the shared fixture sets the same two functions.
    """
    import company_sic_data
    from test_relative_api import FIGURES

    def figures(ticker):
        if ticker in PEERS:
            return PEERS[ticker]
        return FIGURES[ticker]

    monkeypatch.setattr(analysis, "fetch_market_figures", figures)
    monkeypatch.setattr(analysis, "fetch_also_watched", lambda t: [])

    def pool(**codes):
        """Give the subject and its peers SEC codes, and nothing else one.

        `_sic_pool` reads `company_sic_data.COMPANY_SIC` at call time, so
        replacing it replaces the universe for one test.
        """
        monkeypatch.setattr(company_sic_data, "COMPANY_SIC",
                            {PROFITABLE: codes.pop("subject"), **codes})

    return pool


def _band_sanity():
    """The premise of every test here, asserted rather than assumed."""
    assert SIZE_BAND == (0.1, 10.0)
    assert RELAXED_SIZE_BAND[0] < 0.05 < SIZE_BAND[0]
    assert 0.0001 < RELAXED_SIZE_BAND[0]


def test_the_bands_are_the_ones_these_tests_assume():
    _band_sanity()


class TestRelaxingTheBand:

    def test_a_group_the_ordinary_band_empties_is_reached_by_the_relaxed_one(
            self, _pool):
        """Microsoft's case, in miniature: the right industry, all smaller."""
        _pool(subject="7372", MIDA="7372", MIDB="7372", MIDC="7372")

        report = value_company_relatively(PROFITABLE)

        assert len(report.peers) >= MIN_PEERS
        assert sorted(p.ticker for p in report.peers) == ["MIDA", "MIDB", "MIDC"]

    def test_relaxing_the_band_says_so_in_the_reader_s_own_words(self, _pool):
        _pool(subject="7372", MIDA="7372", MIDB="7372", MIDC="7372")

        note = value_company_relatively(PROFITABLE).selection_note

        assert note is not None, "a weakened comparison must be declared"
        assert "much smaller" in note
        assert "Profitable" in note, "named, not called 'the company'"
        assert "Corp." not in note, \
            "and named the way a sentence would: 'Profitable', not the " \
            "registered name"
        assert "broader group" not in note, \
            "the industry was not widened here and must not be claimed"

    def test_an_ordinary_group_is_not_declared_as_anything(self, _pool):
        """The note is for a weakened comparison, so it must stay rare."""
        _pool(subject="7372", BIGA="7372", BIGB="7372", BIGC="7372")

        report = value_company_relatively(PROFITABLE)

        assert sorted(p.ticker for p in report.peers) == ["BIGA", "BIGB", "BIGC"]
        assert report.selection_note is None

    def test_the_relaxed_band_is_not_applied_to_a_group_that_did_not_need_it(
            self, _pool):
        """A peer inside the ordinary band keeps the ordinary band.

        Otherwise the first pass would be pointless: every group would
        quietly be assembled at a fiftieth of the subject's size, and the
        note would be the only thing distinguishing them.
        """
        _pool(subject="7372", BIGA="7372", BIGB="7372", BIGC="7372",
              MIDA="7372")

        report = value_company_relatively(PROFITABLE)

        assert "MIDA" not in [p.ticker for p in report.peers]
        assert any(e.ticker == "MIDA" and "1/10" in e.reason
                   for e in report.excluded), \
            "and the reason still quotes the band that was used"


class TestTheOrder:

    def test_size_gives_way_before_the_industry_does(self, _pool):
        """THE ONE DECISION IN THIS WHOLE CHANGE.

        Both relaxations are available and both would reach three peers.
        The right answer is the smaller companies in the subject's own
        industry, not the right-sized companies from the industry next
        door.
        """
        _pool(subject="7372", MIDA="7372", MIDB="7372", MIDC="7372",
              BIGA="7379", BIGB="7379", BIGC="7379")

        report = value_company_relatively(PROFITABLE)

        assert sorted(p.ticker for p in report.peers) == ["MIDA", "MIDB", "MIDC"], \
            "the wider group was preferred over the subject's own industry"
        assert "broader group" not in (report.selection_note or "")

    def test_widening_the_industry_is_declared_too_when_both_give_way(
            self, _pool):
        """Exact group unreachable at either band, wider group only relaxed."""
        _pool(subject="7372", DUSTA="7372", DUSTB="7372", DUSTC="7372",
              MIDA="7379", MIDB="7379", MIDC="7379")

        report = value_company_relatively(PROFITABLE)
        note = report.selection_note

        assert sorted(p.ticker for p in report.peers) == ["MIDA", "MIDB", "MIDC"]
        assert "broader group" in note
        assert "much smaller" in note, "both were weakened, so both are said"

    def test_a_refusal_is_still_a_refusal_when_nothing_reaches(self, _pool):
        """No pass finds three, so the honest end is no figure at all.

        The relaxation exists to rescue a comparison that was being
        refused for the wrong reason. It must not manufacture one where
        the companies genuinely cannot be set side by side.
        """
        _pool(subject="7372", DUSTA="7372", DUSTB="7372", DUSTC="7372")

        report = value_company_relatively(PROFITABLE)

        assert len(report.peers) < MIN_PEERS
        assert not report.suitable, \
            "a figure was produced from fewer than MIN_PEERS peers"
        assert report.excluded, "and the reader is told who was tried"

    def test_a_weakening_that_bought_nothing_is_not_claimed(self, _pool):
        """All four passes find the same number, so ties go to the narrowest.

        The code still has to pick a pass when none reaches MIN_PEERS,
        because that choice decides the band the exclusion reasons are
        written under and whether a note appears. A weakening that found
        no more companies than the ordinary attempt bought nothing, and
        reporting it would tell the reader "compared with companies much
        smaller than Profitable Corp." above a comparison that does not
        exist, with reasons quoting a limit that rejected nobody.

        A pass that finds MORE is a different matter and is reported: see
        the test above, where widening reached the group it names.
        """
        _pool(subject="7372", DUSTA="7372", DUSTB="7372", DUSTC="7372",
              DUSTD="7379")   # a wider group, equally out of reach

        report = value_company_relatively(PROFITABLE)

        assert report.selection_note is None
        assert all("1/50" not in e.reason for e in report.excluded),             [e.reason for e in report.excluded]
        assert any("1/10" in e.reason for e in report.excluded),             "the ordinary band is the one that was applied"
