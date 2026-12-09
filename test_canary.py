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

import pytest

from tools.canary import RELATIVE_MIN_PEERS, RELATIVE_TICKER, check_relative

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
