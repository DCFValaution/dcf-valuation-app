"""Where peer candidates come from, now that it is not a watch list.

WHAT WAS WRONG
--------------
Production refused a relative figure for Microsoft, Apple and Coca-Cola,
and `peer_selection.excluded` said why: every single co-watched candidate
was in another industry. MSFT (Software - Infrastructure) was offered
AAPL, AMZN, GOOG, META and NVDA; KO (Beverages - Non-Alcoholic) was
offered PG, JNJ, DIS, VZ and JPM. Nothing was missing from the data - no
absent sector, no absent market cap - the pool was simply the wrong set.
Yahoo's "people also watch" is behavioural, so for a mega-cap it returns
other mega-caps, and intersecting that with an exact industry match is
very close to intersecting two disjoint sets.

The module comment in `analysis.py` had predicted this outcome and named
these very companies. What it did not know was that the constituent list
it wanted was already in the repository.
"""

import analysis
from analysis import MAX_PEER_PROBES, _sic_pool
from company_sic_data import COMPANY_SIC
from relative import MIN_PEERS


class TestThePool:

    def test_microsoft_gets_a_software_group_from_its_own_classification(self):
        pool, kind, name = _sic_pool("MSFT", [])
        assert kind == "exact"
        assert name == "Software (System & Application)"
        # The group the old rule could not reach: these are the companies
        # Microsoft is actually compared with.
        for peer in ("ORCL", "ADBE", "CRM", "NOW", "SAP", "INTU"):
            assert peer in pool, peer
        # And not the ones it was offered.
        for not_peer in ("AAPL", "AMZN", "NVDA"):
            assert not_peer not in pool, not_peer

    def test_co_watching_orders_the_pool_without_choosing_it(self):
        """The behavioural signal survives as a tie-break, and only that.

        It is still real evidence that a reader holds two companies side by
        side. It is not evidence that they are in the same industry, which
        is what it was being used for.
        """
        plain, _, _ = _sic_pool("MSFT", [])
        ranked, _, _ = _sic_pool("MSFT", ["ORCL", "AAPL"])

        assert ranked[0] == "ORCL", "a co-watched peer is tried first"
        # AAPL is co-watched and NOT in the pool, so it does not appear.
        assert "AAPL" not in ranked
        # Same companies either way: order changed, membership did not.
        assert sorted(ranked) == sorted(plain)

    def test_a_short_exact_group_widens_once_and_says_so(self):
        """Apple shares its exact code with two companies, not three."""
        exact = [t for t, c in COMPANY_SIC.items()
                 if c == COMPANY_SIC["AAPL"] and t != "AAPL"]
        assert len(exact) < MIN_PEERS, "the premise of this test"

        pool, kind, name = _sic_pool("AAPL", [])
        assert kind == "group"
        assert len(pool) > len(exact)
        # The name is every industry in the group, because the group is
        # genuinely broader than Apple's own classification and a single
        # label would be a claim about companies that are not in it.
        assert name == "Computers/Peripherals and Telecom. Equipment"
        assert "DELL" in pool and "CSCO" in pool

    def test_a_company_outside_the_universe_has_no_pool(self):
        """And must not fall through to a behavioural one.

        `None` here routes to the old co-watched path, which is the floor
        for companies the SEC file has never heard of. What it must not do
        is return a pool built from co-watching, which is the bug.
        """
        assert "RIVN" not in COMPANY_SIC, "the premise of this test"
        pool, kind, _ = _sic_pool("RIVN", ["TSLA", "F", "GM"])
        assert kind == "none"
        assert pool == []

    def test_a_company_is_never_its_own_peer(self):
        for ticker in ("MSFT", "AAPL", "KO", "JPM"):
            pool, _, _ = _sic_pool(ticker, [ticker])
            assert ticker not in pool, ticker

    def test_the_pool_is_deterministic(self):
        """Twice in a row has to mean the same group.

        Only MAX_AUTO_PEERS of the pool are compared and only
        MAX_PEER_PROBES are looked at, so an unstable order would mean a
        reader refreshing the page got a different peer group and a
        different figure, with nothing on screen having changed.
        """
        once, _, _ = _sic_pool("MSFT", ["ORCL"])
        twice, _, _ = _sic_pool("MSFT", ["ORCL"])
        assert once == twice


class TestTheReach:
    """How much of the universe this actually serves, measured not claimed."""

    @staticmethod
    def _counts():
        exact = group = 0
        for ticker in COMPANY_SIC:
            pool, kind, _ = _sic_pool(ticker, [])
            if kind == "exact":
                exact += 1
            elif kind == "group" and len(pool) >= MIN_PEERS:
                group += 1
        return exact, group, len(COMPANY_SIC)

    def test_widening_is_worth_its_complexity(self):
        """A second band has to earn the note it costs.

        If widening added almost nothing it would be a sentence shown to
        readers for no gain. It takes the universe from about half to about
        two thirds, and it is the only reason Apple has a group at all.
        """
        exact, group, total = self._counts()
        assert exact / total > 0.5
        assert (exact + group) / total > 0.65
        assert group > 50, "widening reaches a real number of companies"

    def test_the_probe_cap_is_above_the_group_size(self):
        """Otherwise the size band could never be satisfied.

        MAX_AUTO_PEERS peers have to be found from MAX_PEER_PROBES
        attempts, and the band rejects most of a mega-cap's group, so a
        cap at the group size would guarantee a short group.
        """
        from relative import MAX_AUTO_PEERS
        assert MAX_PEER_PROBES > MAX_AUTO_PEERS

    def test_amazon_still_has_no_group_and_that_is_correct(self):
        """The SEC classifies the registrant, so Amazon is a mail-order house.

        Recorded as a test rather than a comment because it is the clearest
        limit of this whole approach: no rearrangement of SIC codes gives
        Amazon a peer group, and the honest end is "add your own peers".
        """
        pool, kind, _ = _sic_pool("AMZN", [])
        assert len(pool) < MIN_PEERS
        assert COMPANY_SIC["AMZN"] == "5961"
