"""`GET /allowance`: the count, read without spending it.

WHY THIS ROUTE EXISTS
---------------------
The allowance reached the app only on the headers of a metered response,
and the only metered response is a valuation. So the first number a
reader could ever see was the one AFTER their first valuation: the
welcome screen promised three free valuations and the pill's first
appearance said two. A relaunch showed nothing at all until they spent
another one.

THE PROPERTY THAT MATTERS
-------------------------
It must not spend anything. A read that costs a valuation is worse than
no read, because it turns the thing that displays the allowance into a
thing that consumes it - and it would do so on every launch, silently,
to every reader.

Run with:  python -m pytest test_allowance_route.py -v
"""

import pytest
from fastapi.testclient import TestClient

import api
import entitlement
import gate as gating
from api import app


class _EmptyUsage:
    """A usage document with nothing counted against it."""

    def used(self, window, *, key=None):
        return 0


class _Signed:
    """A verified caller, so the route takes its metered branch.

    `provider` is what picks the plan. Anonymous is the metered one here:
    the free plan's daily limit comes from the environment and is unset in
    a test run, which makes it unlimited and so never consults a counter.
    """

    def __init__(self, uid, provider=entitlement.PROVIDER_ANONYMOUS):
        self.uid = uid
        self.email = None
        self.email_verified = False
        self.provider = provider


@pytest.fixture(autouse=True)
def _clean():
    api.reset_rate_limits()
    gating.reset()
    yield
    gating.reset()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


class TestItReadsWithoutSpending:
    def test_an_anonymous_caller_is_told_the_whole_allowance(self, client):
        r = client.get("/allowance")

        assert r.status_code == 200
        assert r.headers["X-Valuations-Remaining"] == str(
            entitlement.DEFAULT_ANON_LIMIT)

    def test_reading_it_twice_does_not_change_it(self, client):
        """The whole point. The app calls this on every launch and every
        return to the Value tab; if it counted, it would eat the
        allowance it exists to display."""
        first = client.get("/allowance").headers["X-Valuations-Remaining"]
        for _ in range(5):
            again = client.get("/allowance").headers["X-Valuations-Remaining"]
            assert again == first

    def test_IT_NEVER_CALLS_THE_COUNTER(self, client, monkeypatch):
        """The property, tested against a counter that would notice.

        The first version of this test asserted that reading twice gave
        the same number - and passed with the route deliberately wired
        into the counting middleware, because the test environment has
        no Firebase project and so no counter to call. It proved the
        absence of a counter, not the innocence of the route.
        """
        calls = []

        class WatchingStore:
            project = "test-project"

            def read(self, uid, **kw):
                calls.append(("read", uid))
                return _EmptyUsage()

            def count(self, uid, ticker, **kw):
                calls.append(("count", uid, ticker))
                return True, None

        monkeypatch.setattr(api, "_usage", lambda: WatchingStore())
        monkeypatch.setattr(api.identity, "identify",
                            lambda header: _Signed("uid-1"))

        r = client.get("/allowance")

        assert r.status_code == 200
        assert not [c for c in calls if c[0] == "count"],             f"/allowance spent an allowance it was asked to report: {calls}"
        assert [c for c in calls if c[0] == "read"],             "fixture sanity: it should have CONSULTED the counter"


class TestItAgreesWithTheGate:
    def test_the_headers_are_the_same_ones_a_valuation_sends(self, client):
        """One client reads both. If these two ever carried different
        header names the pill would work on one path and not the other,
        which is the shape of the CORS bug."""
        read = client.get("/allowance")
        sample = gating.Allowance(
            plan=entitlement.PLAN_ANONYMOUS,
            limit=entitlement.DEFAULT_ANON_LIMIT,
            window="lifetime",
            remaining=entitlement.DEFAULT_ANON_LIMIT,
        )
        for name in sample.headers():
            assert name in read.headers, f"{name} missing from /allowance"

    def test_the_body_says_what_the_headers_say(self, client):
        r = client.get("/allowance")
        body = r.json()

        assert body["plan"] == r.headers["X-Plan"]
        assert body["window"] == r.headers["X-Valuations-Window"]
        assert str(body["remaining"]) == r.headers["X-Valuations-Remaining"]


class TestItReportsRatherThanRefuses:
    def test_zero_left_is_a_200_and_not_a_403(self, client, monkeypatch):
        """A read that refuses cannot report the one state the pill most
        needs to show. The refusal belongs to the valuation."""
        monkeypatch.setattr(entitlement, "DEFAULT_ANON_LIMIT", 0)

        r = client.get("/allowance")

        assert r.status_code == 200
        assert r.headers["X-Valuations-Remaining"] == "0"


class TestItIsCheap:
    def test_it_touches_no_upstream_service(self, client, monkeypatch):
        """Called on every launch, so it must not wake Yahoo, read a
        cache or hit the disk - the same promise /health makes."""
        import market_data

        def forbidden(*a, **k):  # pragma: no cover - the point is not to run
            raise AssertionError('/allowance fetched company data')

        monkeypatch.setattr(market_data, "fetch_financials", forbidden)
        assert client.get("/allowance").status_code == 200
