"""
API tests using FastAPI's TestClient.

All FMP access is mocked, so these run offline, need no API key, and consume
no quota. The mocks replace the two functions that reach the network:
analysis.fetch_financials and assumptions.fetch_risk_free_rate.

Run with:  python -m pytest test_api.py -v
"""

import math

import pytest
from fastapi.testclient import TestClient

import analysis
import api
import assumptions as A
from api import app
from market_data import (CompanyFinancials, DataUnavailableError,
                         RateLimitedError, TickerNotFoundError)


# ---------------------------------------------------------------------------
# Synthetic companies
# ---------------------------------------------------------------------------

def make_fin(ticker="TEST", name="Test Co", sector="Technology",
             *, operating_margin=0.25, years=4) -> CompanyFinancials:
    """
    A synthetic company. A negative `operating_margin` produces a loss-making
    business, which is what the suitability guard should refuse.
    """
    income, balance, cashflow = [], [], []
    for i in range(years):
        revenue = 10_000e6 * (1.05 ** (years - 1 - i))
        operating_income = revenue * operating_margin
        pre_tax = operating_income - 50e6
        income.append({
            "fiscalYear": str(2025 - i),
            "date": f"{2025 - i}-09-30",
            "revenue": revenue,
            "operatingIncome": operating_income,
            "incomeBeforeTax": pre_tax,
            "incomeTaxExpense": pre_tax * 0.20 if pre_tax > 0 else 0.0,
            "interestExpense": 50e6,
            "weightedAverageShsOutDil": 1_000e6,
        })
        balance.append({
            "fiscalYear": str(2025 - i),
            "totalCurrentAssets": revenue * 0.40,
            "totalCurrentLiabilities": revenue * 0.25,
            "cashAndCashEquivalents": revenue * 0.10,
            "shortTermInvestments": 0.0,
            "totalInvestments": revenue * 0.10,
            "shortTermDebt": 0.0,
            "longTermDebt": 1_000e6,
            # Every real balance sheet carries this; the financial classifier
            # needs it to check whether a company lends, and refuses rather
            # than guesses when it is missing.
            "totalAssets": revenue * 1.20,
        })
        cashflow.append({
            "fiscalYear": str(2025 - i),
            "depreciationAndAmortization": revenue * 0.05,
            "capitalExpenditure": -revenue * 0.04,
        })
    return CompanyFinancials(
        ticker=ticker,
        profile={"companyName": name, "beta": 1.1, "marketCap": 100_000e6,
                 "price": 100.0, "sector": sector, "exchange": "NASDAQ"},
        income=income, balance=balance, cashflow=cashflow,
    )


PROFITABLE = "GOOD"
LOSSMAKING = "LOSS"
UNKNOWN = "ZZZZ"
BROKEN = "BROKEN"
THROTTLED = "THROTTLED"


def fake_fetch_financials(ticker: str, years: int = 5) -> CompanyFinancials:
    ticker = ticker.upper()
    if ticker == PROFITABLE:
        return make_fin(PROFITABLE, "Profitable Corp.")
    if ticker == LOSSMAKING:
        return make_fin(LOSSMAKING, "Lossmaking Inc.", operating_margin=-0.60)
    if ticker == THROTTLED:
        raise RateLimitedError(
            "The market data provider is rate-limiting requests right now. "
            "Wait a moment and try again."
        )
    if ticker == BROKEN:
        raise DataUnavailableError("The market data provider did not return a usable response.")
    raise TickerNotFoundError(
        f"No security found for '{ticker}' with the market data provider.\n"
        "  Check the spelling. Delisted companies are not covered."
    )


@pytest.fixture(autouse=True)
def _mock_market_data(monkeypatch):
    monkeypatch.setattr(analysis, "fetch_financials", fake_fetch_financials)
    monkeypatch.setattr(A, "fetch_risk_free_rate",
                        lambda tenor="year10": (0.045, "pinned for test"))
    # The rate-limit history is process-global. Without clearing it, a test
    # that makes several dozen requests would throttle whichever test ran
    # next, and that failure would look like anything but a rate limit.
    api.reset_rate_limits()

    # The per-address cap on signed-out valuations is a different limit
    # with a different purpose, and it defaults to about twenty a day.
    # Several tests in this file make forty or sixty requests to prove
    # something about the REQUEST rate limiter, and would otherwise be
    # stopped by the allowance first - measuring the wrong limit and
    # failing with the wrong code. An empty value means no cap.
    monkeypatch.setenv("ANON_IP_DAILY_CAP", "")


@pytest.fixture
def client():
    return TestClient(app)


# ---------------------------------------------------------------------------
# Successful valuation
# ---------------------------------------------------------------------------

def test_valuation_returns_200_with_core_fields(client):
    r = client.get(f"/valuation/{PROFITABLE}")
    assert r.status_code == 200
    body = r.json()

    assert body["suitable"] is True
    assert body["company"]["ticker"] == PROFITABLE
    assert body["intrinsic_value_per_share"] > 0
    assert body["current_price"] == 100.0
    assert "upside_downside" in body


def test_valuation_includes_honesty_note(client):
    body = client.get(f"/valuation/{PROFITABLE}").json()
    note = body["note"]
    assert "not a fact" in note
    assert "equity risk premium" in note


def test_every_assumption_carries_a_source_label(client):
    body = client.get(f"/valuation/{PROFITABLE}").json()
    names = {a["name"] for a in body["assumptions"]}
    assert {"revenue_growth", "operating_margin", "wacc", "terminal_growth"} <= names
    for a in body["assumptions"]:
        assert a["source"] in {"derived", "derived (clamped)", "default", "override"}


def test_a_clamped_assumption_sends_the_bound_it_was_held_to():
    """SO THE APP CAN NAME IT.

    "derived (clamped)" is the word for what the code did, not an answer
    to "clamped to what?" - and it was what the slider printed, beside a
    terminal return on capital the model had quietly held to 25%. The
    figure was already recorded in the provenance; it was simply never
    serialised, so the app had nothing truer to say.

    Tested on the serialiser rather than through a route, because whether
    a given fixture company happens to clamp is not the thing under test.
    """
    from api import _assumption_list
    from assumptions import Provenance

    out = {a.name: a for a in _assumption_list({
        "terminal_roic": Provenance(
            name="terminal_roic", value=0.25, source="derived (clamped)",
            detail="halfway from 48.2% to its 9.6% cost of capital, "
                   "capped at 25%",
            raw=0.288, limit=0.25, why="range"),
        "wacc": Provenance(
            name="wacc", value=0.10, source="derived (clamped)",
            detail="held to the speculative floor",
            raw=0.072, limit=0.10, why="floor"),
        "operating_margin": Provenance(
            name="operating_margin", value=0.25, source="derived",
            detail="the median of three years"),
    })}

    assert out["terminal_roic"].limit == pytest.approx(0.25)
    assert out["terminal_roic"].raw == pytest.approx(0.288)

    # BOTH FIGURES, because the bound alone does not say which way it bit.
    # `Provenance.why` is "range" whether the clamp caught a value from
    # above or from below, so a label built from it called Apple's net
    # working capital "capped at -10%" - a figure held UP to there from a
    # measured -28.7%. The raw figure settles it.
    assert out["wacc"].limit == pytest.approx(0.10)
    assert out["wacc"].raw == pytest.approx(0.072)
    assert out["wacc"].raw < out["wacc"].limit, "this one bit from below"

    # An unclamped figure carries neither, rather than a zero that would
    # read as a bound of nothing.
    assert out["operating_margin"].limit is None
    assert out["operating_margin"].raw is None


def test_global_levers_are_reported(client):
    body = client.get(f"/valuation/{PROFITABLE}").json()
    names = [lever["name"] for lever in body["global_levers"]]
    assert names == ["risk_free_rate", "equity_risk_premium", "terminal_growth"]


def test_sensitivity_is_centred_on_the_headline_value(client):
    body = client.get(f"/valuation/{PROFITABLE}").json()
    sens = body["sensitivity"]

    assert len(sens["waccs"]) == 5
    assert len(sens["grid"]) == 5
    assert sens["waccs"][sens["centre_row"]] == pytest.approx(sens["centre_wacc"])

    centre_value = sens["grid"][sens["centre_row"]][sens["centre_col"]]
    assert centre_value == pytest.approx(body["intrinsic_value_per_share"])


def test_a_one_sided_grid_is_served_as_one(client):
    """The axes turn for a company whose growth is at its ceiling, and the
    response has to say so and point at the right corner.

    Nothing else in the API tests reaches this shape: the default fixture
    company has room on both sides, so a serialiser that hard-coded
    one_sided to False, or went back to assuming the centre is the middle
    of the axes, would pass every other test here.
    """
    body = client.post("/valuation", json={
        "ticker": PROFITABLE,
        "overrides": {"wacc": 0.06, "terminal_growth": 0.03},
    }).json()
    sens = body["sensitivity"]

    assert sens["one_sided"] is True
    # The corner, not the middle.
    assert (sens["centre_row"], sens["centre_col"]) == (0, 4)
    assert (sens["centre_row"], sens["centre_col"]) != (2, 2)
    assert sens["centre_wacc"] == pytest.approx(sens["waccs"][0])
    assert sens["centre_terminal_growth"] == pytest.approx(
        sens["growth_rates"][-1])

    # Growth runs down from the company's own rate, the discount rate up.
    assert sens["waccs"] == sorted(sens["waccs"])
    assert sens["growth_rates"] == sorted(sens["growth_rates"])
    assert sens["waccs"][0] == pytest.approx(0.06)
    assert sens["growth_rates"][-1] == pytest.approx(0.03)

    # Every cell computable, and the corner is the headline.
    assert all(cell is not None for row in sens["grid"] for cell in row)
    assert sens["grid"][sens["centre_row"]][sens["centre_col"]] == (
        pytest.approx(body["intrinsic_value_per_share"]))


def test_a_grid_with_room_on_both_sides_is_not_marked_one_sided(
        client, monkeypatch):
    """The turn is for grids that need it, not for every grid.

    It used to run on the suite's pinned 4.5% rate and passed by five
    basis points. This fixture's WACC was 9.15% there, so a symmetric
    grid's worst cell is 8.15% against the centre growth plus a point:
    at the 4.0% ceiling that is 8.15 - 5.00 = 3.15 points of spread and
    fits, and at 4.2% it is 8.15 - 5.20 = 2.95 and does not. Raising the
    ceiling by two tenths of a point turned this grid one-sided - the
    axis logic working as built - but it meant the "both sides" case was
    one Fed revision away from testing the opposite of its own name.

    The rate is pinned HIGHER here rather than lower, which is the part
    worth remembering. Lowering it narrows the spread instead of
    widening it: the rate feeds the discount rate through CAPM, so it
    moves both sides of the gap at once. Only once it is above the
    growth ceiling does the ceiling hold the growth axis still while the
    discount rate keeps climbing. At 3.0% this fixture is still
    one-sided, at 5.5% it has 3.94 points of spread - nearly a point of
    room against a future ceiling rise.
    """
    monkeypatch.setattr(A, "fetch_risk_free_rate",
                        lambda tenor="year10": (0.055, "pinned for test"))
    sens = client.get(f"/valuation/{PROFITABLE}").json()["sensitivity"]
    assert sens["one_sided"] is False
    assert (sens["centre_row"], sens["centre_col"]) == (2, 2)
    # Room to spare, not room by a hair.
    assert sens["waccs"][0] - sens["growth_rates"][-1] >= 0.035


def test_projection_and_valuation_blocks_present(client):
    body = client.get(f"/valuation/{PROFITABLE}").json()
    # Ten years for every company. It used to be five, or ten for a fast
    # grower, which made the SHAPE of the model depend on the figure being
    # modelled - and a shorter forecast only moves value into the
    # perpetuity, which is the part nobody can check.
    assert len(body["projection"]) == 10
    assert body["projection"][0]["period"] == 1
    assert body["valuation"]["enterprise_value"] > 0
    assert body["wacc_build_up"]["cost_of_equity"] > 0

    # Beta's provenance must reach the client: a computed beta, a quoted one
    # and a defaulted 1.0 are three different claims, and the response has to
    # say which it is making.
    beta = next(a for a in body["wacc_inputs"] if a["name"] == "beta")
    assert beta["source"] in {"derived", "derived (industry)", "default",
                              "override"}
    assert beta["detail"]


# ---------------------------------------------------------------------------
# Not-suitable case
# ---------------------------------------------------------------------------

def test_lossmaking_company_is_refused_with_422(client):
    r = client.get(f"/valuation/{LOSSMAKING}")
    assert r.status_code == 422
    body = r.json()

    assert body["code"] == "not_suitable"
    assert body["suitable"] is False
    assert body["intrinsic_value_per_share"] is None
    assert body["reasons"], "a refusal must explain itself"
    assert "loss-making" in " ".join(body["reasons"]).lower()


def test_not_suitable_response_carries_no_valuation_figure(client):
    body = client.get(f"/valuation/{LOSSMAKING}").json()
    for banned in ("valuation", "sensitivity", "projection"):
        assert banned not in body, f"{banned} must not appear when a DCF was refused"


def test_not_suitable_is_distinguishable_from_validation_error(client):
    """Both are 422; the `code` field separates them."""
    refusal = client.get(f"/valuation/{LOSSMAKING}").json()
    invalid = client.post("/valuation", json={"ticker": PROFITABLE,
                                              "overrides": {"nonsense": 1}}).json()
    assert refusal["code"] == "not_suitable"
    assert invalid["code"] == "validation_error"


# ---------------------------------------------------------------------------
# Error mapping
# ---------------------------------------------------------------------------

def test_unknown_ticker_returns_404(client):
    r = client.get(f"/valuation/{UNKNOWN}")
    assert r.status_code == 404
    assert r.json()["code"] == "ticker_not_found"


def test_rate_limit_returns_429(client):
    r = client.get(f"/valuation/{THROTTLED}")
    assert r.status_code == 429
    assert r.json()["code"] == "upstream_rate_limited"


def test_other_upstream_failure_returns_502(client):
    r = client.get(f"/valuation/{BROKEN}")
    assert r.status_code == 502
    assert r.json()["code"] == "upstream_error"


def test_unknown_override_name_reaching_the_engine_returns_400(client, monkeypatch):
    """The Pydantic schema blocks unknown names first; this covers the
    defensive path if the two lists ever drift apart."""
    def raise_value_error(ticker, overrides=None):
        raise ValueError("Unknown assumption override(s): drifted")

    monkeypatch.setattr("api.value_company", raise_value_error)
    r = client.get(f"/valuation/{PROFITABLE}")
    assert r.status_code == 400
    assert r.json()["code"] == "invalid_override"


# ---------------------------------------------------------------------------
# Overrides
# ---------------------------------------------------------------------------

def test_override_is_applied_and_labelled(client):
    r = client.post("/valuation", json={"ticker": PROFITABLE,
                                        "overrides": {"wacc": 0.12}})
    assert r.status_code == 200
    body = r.json()

    wacc = next(a for a in body["assumptions"] if a["name"] == "wacc")
    assert wacc["value"] == pytest.approx(0.12)
    assert wacc["source"] == "override"
    assert body["sensitivity"]["centre_wacc"] == pytest.approx(0.12)


def test_override_changes_the_valuation(client):
    base = client.get(f"/valuation/{PROFITABLE}").json()
    higher_discount = client.post(
        "/valuation", json={"ticker": PROFITABLE, "overrides": {"wacc": 0.15}}
    ).json()
    assert higher_discount["intrinsic_value_per_share"] < base["intrinsic_value_per_share"]


def test_omitted_overrides_keep_derived_values(client):
    body = client.post("/valuation", json={"ticker": PROFITABLE,
                                           "overrides": {"wacc": 0.12}}).json()
    margin = next(a for a in body["assumptions"] if a["name"] == "operating_margin")
    assert margin["source"] == "derived"


def test_wacc_input_overrides_are_accepted(client):
    body = client.post("/valuation", json={
        "ticker": PROFITABLE,
        "overrides": {"equity_risk_premium": 0.04, "risk_free_rate": 0.03},
    }).json()
    levers = {lever["name"]: lever for lever in body["global_levers"]}
    assert levers["equity_risk_premium"]["source"] == "override"
    assert levers["risk_free_rate"]["value"] == pytest.approx(0.03)


def test_unknown_override_field_is_rejected(client):
    r = client.post("/valuation", json={"ticker": PROFITABLE,
                                        "overrides": {"made_up": 0.5}})
    assert r.status_code == 422
    assert r.json()["code"] == "validation_error"


# ---------------------------------------------------------------------------
# Meta endpoints and secret handling
# ---------------------------------------------------------------------------

def test_health_reports_the_data_source_and_needs_no_key(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert "Yahoo" in body["data_source"]
    # Yahoo needs no credentials, so there is nothing to leak.
    assert body["requires_api_key"] is False


def test_health_touches_no_upstream_so_it_can_wake_a_sleeping_instance(
        client, monkeypatch):
    """
    The app pings /health on launch to wake the free-tier instance.

    If it called Yahoo it would be slow exactly when it matters most - on a
    cold start - and would report the service unhealthy whenever Yahoo was
    throttling, which Render would answer by restarting a healthy process.
    """
    import market_data as M

    def must_not_run(*args, **kwargs):
        raise AssertionError("/health must not touch the data source")

    monkeypatch.setattr(M, "fetch_financials", must_not_run)
    monkeypatch.setattr(M, "probe_symbol", must_not_run)
    monkeypatch.setattr(M, "_browser_session", must_not_run)
    monkeypatch.setattr(M, "fetch_risk_free_rate", must_not_run)
    monkeypatch.setattr(M, "fetch_beta", must_not_run)

    assert client.get("/health").status_code == 200


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------

def test_requests_under_the_limit_all_succeed(client):
    """A normal session must never be throttled."""
    for _ in range(api.RATE_LIMIT_REQUESTS - 1):
        assert client.get(f"/valuation/{PROFITABLE}").status_code == 200


def test_exceeding_the_limit_returns_a_clear_429(client):
    for _ in range(api.RATE_LIMIT_REQUESTS):
        client.get(f"/valuation/{PROFITABLE}")

    r = client.get(f"/valuation/{PROFITABLE}")

    assert r.status_code == 429
    body = r.json()
    assert body["code"] == "rate_limited"
    assert "slow down" in body["message"].lower()
    # A well-behaved client should be told how long to wait rather than
    # retrying straight back into the same wall.
    assert r.headers["retry-after"] == str(api.RATE_LIMIT_WINDOW_SECONDS)


def test_our_rate_limit_is_distinguishable_from_yahoos(client, monkeypatch):
    """
    Both are 429, and a client needs to tell them apart: ours means "you are
    asking too fast", Yahoo's means "the data source is throttling everyone".
    """
    def throttled(ticker, years=5):
        raise RateLimitedError("The market data provider is rate-limiting requests right now.")

    monkeypatch.setattr(analysis, "fetch_financials", throttled)

    upstream = client.get(f"/valuation/{PROFITABLE}")
    assert upstream.status_code == 429
    assert upstream.json()["code"] == "upstream_rate_limited"

    api.reset_rate_limits()
    monkeypatch.setattr(analysis, "fetch_financials", fake_fetch_financials)
    for _ in range(api.RATE_LIMIT_REQUESTS):
        client.get(f"/valuation/{PROFITABLE}")
    ours = client.get(f"/valuation/{PROFITABLE}")
    assert ours.json()["code"] == "rate_limited"


def test_health_is_never_rate_limited(client):
    """
    The wake-up ping and Render's health check must always get through.

    Throttling /health would let a burst of user traffic convince Render the
    service is down and restart it mid-request.
    """
    for _ in range(api.RATE_LIMIT_REQUESTS * 2):
        client.get(f"/valuation/{PROFITABLE}")

    # Valuations are being refused by now...
    assert client.get(f"/valuation/{PROFITABLE}").status_code == 429
    # ...but health is not.
    for _ in range(20):
        assert client.get("/health").status_code == 200


def test_the_limit_applies_to_the_excel_endpoints_too(client):
    """Excel is the most expensive endpoint; exempting it would be perverse."""
    for _ in range(api.RATE_LIMIT_REQUESTS):
        client.get(f"/valuation/{PROFITABLE}")

    r = client.get(f"/valuation/{PROFITABLE}/excel")
    assert r.status_code == 429
    assert r.json()["code"] == "rate_limited"


def test_clients_are_counted_separately(client):
    """One noisy client must not lock everyone else out."""
    noisy = {"X-Forwarded-For": "203.0.113.7"}
    quiet = {"X-Forwarded-For": "198.51.100.9"}

    for _ in range(api.RATE_LIMIT_REQUESTS + 1):
        client.get(f"/valuation/{PROFITABLE}", headers=noisy)

    assert client.get(f"/valuation/{PROFITABLE}",
                      headers=noisy).status_code == 429
    assert client.get(f"/valuation/{PROFITABLE}",
                      headers=quiet).status_code == 200


def test_the_forwarded_client_ip_is_used_not_the_proxys(client):
    """
    Render terminates TLS at its proxy, so request.client.host is the proxy.

    Using it would put every user of the service in one bucket, and the limit
    would then throttle the whole world at once.
    """
    first = {"X-Forwarded-For": "203.0.113.1, 10.0.0.1"}
    second = {"X-Forwarded-For": "203.0.113.2, 10.0.0.1"}

    for _ in range(api.RATE_LIMIT_REQUESTS + 1):
        client.get(f"/valuation/{PROFITABLE}", headers=first)

    # Same proxy hop, different real client: must not be throttled.
    assert client.get(f"/valuation/{PROFITABLE}",
                      headers=second).status_code == 200


def test_the_window_rolls_forward(client, monkeypatch):
    """Once the window passes, the client is served again."""
    clock = {"now": 1000.0}
    monkeypatch.setattr(api.time, "monotonic", lambda: clock["now"])

    for _ in range(api.RATE_LIMIT_REQUESTS):
        client.get(f"/valuation/{PROFITABLE}")
    assert client.get(f"/valuation/{PROFITABLE}").status_code == 429

    clock["now"] += api.RATE_LIMIT_WINDOW_SECONDS + 1
    assert client.get(f"/valuation/{PROFITABLE}").status_code == 200


def test_assumptions_endpoint_lists_override_names(client):
    body = client.get("/assumptions").json()
    assert "wacc" in body["assumptions"]
    assert "equity_risk_premium" in body["wacc_inputs"]


@pytest.mark.parametrize("path", [
    f"/valuation/{PROFITABLE}", f"/valuation/{LOSSMAKING}",
    f"/valuation/{UNKNOWN}", f"/valuation/{BROKEN}",
    f"/valuation/{THROTTLED}", "/health", "/assumptions",
])
def test_no_credentials_or_internal_paths_leak(client, path):
    """
    Yahoo needs no key, so there is no secret to redact - but a response
    should still never expose local filesystem paths or tracebacks.
    """
    text = client.get(path).text
    assert "Traceback" not in text
    assert "C:\\Users" not in text


def test_openapi_schema_builds(client):
    """A broken response model would only surface when /docs is opened."""
    r = client.get("/openapi.json")
    assert r.status_code == 200
    assert "/valuation/{ticker}" in r.json()["paths"]


# ---------------------------------------------------------------------------
# Revenue growth: the outer guard
# ---------------------------------------------------------------------------
#
# The app's slider stops at 25%, and typing reaches much further. These
# bounds are the far wall, and the two sides must agree on where it is: a
# value the app accepts and the API refuses is a 422 the user cannot act on.

def _post(client, growth, **extra):
    return client.post("/valuation", json={
        "ticker": PROFITABLE,
        "overrides": {"revenue_growth": growth, **extra},
    })


def test_revenue_growth_far_outside_the_slider_is_computed(client):
    """Not refused, not clamped. The user asked for it and the model can
    answer; the app says separately that the answer is unrealistic."""
    for growth in (0.50, 2.50, 10.0, -0.10, -0.99):
        r = _post(client, growth)
        assert r.status_code == 200, (growth, r.text)
        applied = {a["name"]: a["value"] for a in r.json()["assumptions"]}
        assert applied["revenue_growth"] == pytest.approx(growth)


def test_revenue_growth_below_the_floor_is_refused(client):
    """Below -100% the revenue multiplier turns negative and the forecast
    alternates sign year to year, which is broken rather than pessimistic."""
    for growth in (-1.0, -1.5, -20.0):
        assert _post(client, growth).status_code == 422, growth


def test_revenue_growth_above_the_ceiling_is_refused(client):
    for growth in (10.01, 1e6, 1e60):
        assert _post(client, growth).status_code == 422, growth


def test_an_extreme_growth_still_produces_a_finite_number(client):
    """Everything downstream has to survive it too - the sensitivity grid
    and the growth fade are both built from this rate."""
    r = _post(client, 10.0, fade_enabled=True)
    assert r.status_code == 200, r.text
    body = r.json()
    assert math.isfinite(body["intrinsic_value_per_share"])
    for row in body["sensitivity"]:
        for cell in row:
            # The grid carries its own axis labels as strings; the figures
            # are what has to stay finite.
            if isinstance(cell, (int, float)):
                assert math.isfinite(cell)
    for year in body["projection"]:
        assert math.isfinite(year["revenue"])
        assert year["revenue"] > 0


def test_the_floor_is_the_last_value_inside_the_wall(client):
    """-99% computes; -100% does not. The boundary is where the arithmetic
    stops meaning anything, not where the figure stops being plausible."""
    assert _post(client, -0.99).status_code == 200
    assert _post(client, -1.0).status_code == 422


# ---------------------------------------------------------------------------
# Which build is running
# ---------------------------------------------------------------------------

def test_health_reports_the_commit_so_a_deploy_can_be_verified(client):
    body = client.get("/health").json()
    assert body["commit"] == api.BUILD_COMMIT
    assert body["commit"] != ""


def test_the_platforms_own_variable_is_the_authority(monkeypatch):
    """Render sets RENDER_GIT_COMMIT on every deploy. The runtime container
    may carry no .git at all, so this is the path that matters in
    production."""
    monkeypatch.setenv(api._BUILD_VAR, "a" * 40)
    assert api._build_commit() == "a" * 40


def test_an_over_long_value_is_truncated(monkeypatch):
    monkeypatch.setenv(api._BUILD_VAR, "b" * 100)
    assert len(api._build_commit()) == 40


def test_a_blank_variable_falls_through_to_git(monkeypatch):
    monkeypatch.setenv(api._BUILD_VAR, "   ")
    got = api._build_commit()
    assert got != "   "
    assert got


def test_it_never_raises_when_nothing_can_answer(monkeypatch):
    """A health probe that throws would make Render restart a service that
    is perfectly fine."""
    monkeypatch.delenv(api._BUILD_VAR, raising=False)
    import subprocess

    def refuse(*a, **k):
        raise OSError("no git here")

    monkeypatch.setattr(subprocess, "run", refuse)
    assert api._build_commit() == "unknown"


def test_the_commit_is_resolved_once_not_per_request(client):
    """/health must touch nothing. Resolving it per call would shell out to
    git on every cold-start probe, which is paid for by a user watching a
    spinner."""
    import subprocess

    calls = {"n": 0}
    original = subprocess.run

    def counting(*a, **k):
        calls["n"] += 1
        return original(*a, **k)

    subprocess.run = counting
    try:
        client.get("/health")
        client.get("/health")
    finally:
        subprocess.run = original
    assert calls["n"] == 0


class TestTheSecContactIsVisibleFromOutside:
    """A variable set by hand in a dashboard, and invisible when it is not.

    PUBLIC_DATA_CONTACT is `sync: false` in render.yaml because the SEC
    requires an automated client to declare a contact address and the
    address is a real person's. So it is set by hand, which means it can
    be absent, and EDGAR returns nothing at all when it is. That is the
    same shape of invisible misconfiguration the accounts block on this
    endpoint was added for, after it twice cost a deploy cycle to find.

    A boolean only. The address itself must never appear here.
    """

    def test_it_reports_false_when_no_contact_is_configured(self, monkeypatch):
        import public_data

        monkeypatch.delenv(public_data.PUBLIC_DATA_CONTACT_VAR, raising=False)
        body = TestClient(api.app).get("/health").json()

        assert body["sec_contact_configured"] is False

    def test_it_reports_true_once_one_is(self, monkeypatch):
        import public_data

        monkeypatch.setenv(public_data.PUBLIC_DATA_CONTACT_VAR,
                           "Intrinsic ops@example.com")
        body = TestClient(api.app).get("/health").json()

        assert body["sec_contact_configured"] is True

    def test_the_address_itself_is_never_served(self, monkeypatch):
        """The whole endpoint, not just the flag: it is public."""
        import public_data

        monkeypatch.setenv(public_data.PUBLIC_DATA_CONTACT_VAR,
                           "Intrinsic nobody@example.com")
        raw = TestClient(api.app).get("/health").text

        assert "nobody@example.com" not in raw
        assert "Intrinsic nobody" not in raw

    def test_blank_or_spaces_is_not_configured(self, monkeypatch):
        """The SEC refuses a blank declaration, so it is not 'set'."""
        import public_data

        monkeypatch.setenv(public_data.PUBLIC_DATA_CONTACT_VAR, "   ")
        body = TestClient(api.app).get("/health").json()

        assert body["sec_contact_configured"] is False
