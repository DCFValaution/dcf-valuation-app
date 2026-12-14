"""
FastAPI web layer for the DCF valuation service.

This module is a thin wrapper. It performs no valuation arithmetic and makes
no modelling decisions - it calls analysis.value_company() and serialises the
ValuationReport it gets back. Every number in a response originates in the
engine or the derivation layer.

OUTCOME -> STATUS MAPPING
-------------------------
    200  a valuation was produced; `method` says which model ("dcf" or "ddm")
    404  ticker is malformed, unknown, or has no usable statements
    422  a valuation was refused: the company fails the suitability guard
    400  the caller supplied an unknown or non-numeric assumption override
    429  this client exceeded the request limit, or Yahoo is throttling us
    502  any other upstream failure (network, malformed data)

The two 429s are distinguishable by `code`: "rate_limited" is ours,
"upstream_rate_limited" is Yahoo's.

SPECULATIVE ESTIMATES - OPT-IN ONLY
-----------------------------------
GET /valuation/{ticker}/speculative and POST /valuation/speculative produce a
path-to-profitability estimate for a company the standard valuation refuses
as loss-making. They are the ONLY way to get one: /valuation never returns a
speculative figure, and its override schema does not accept speculative
assumption names. A speculative response carries method "speculative",
is_valuation false, and a disclaimer that must be displayed before the figure,
which is named speculative_value_per_share - never intrinsic_value_per_share.

    200  a speculative estimate was produced
    422  code "speculative_not_applicable": not offered for this company, because
         a standard valuation applies or it was refused for other reasons
    422  code "not_suitable", method "speculative": even a path to
         profitability does not apply (no revenue, shrinking, and so on)

RELATIVE VALUATION - A SECOND OPINION, ON ITS OWN ENDPOINTS
-----------------------------------------------------------
GET /valuation/{ticker}/relative and POST /valuation/relative return the
company's intrinsic valuation summary unchanged, beside a separate
relative_valuation block: how the market prices similar companies right now,
from peer-group multiples. The block is marked method "relative", basis
"market" and is_intrinsic_valuation false, and names every peer. /valuation
never includes it.

    200  a relative figure was produced beside the intrinsic value
    422  code "relative_not_applicable": the intrinsic valuation refused the
         company, so there is nothing for a second opinion to sit beside
    422  code "not_suitable", method "relative": too few comparable peers, or
         no multiple that can be applied; the intrinsic summary is included

Every error body carries a machine-readable `code` alongside the human
message, so clients never have to parse prose - including for 422, which
FastAPI also uses for its own request-validation errors (those carry
code "validation_error", the suitability refusal carries "not_suitable").

CREDENTIALS
-----------
There are none. Market data comes from Yahoo Finance, which needs no key, so
there is no secret to leak, misconfigure, or rotate.
"""

import os
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Annotated, Any, Literal, Union

from fastapi import (Depends, FastAPI, HTTPException, Path, Query, Request,
                     Response, status)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import price_source
from analysis import (GLOBAL_LEVERS, RELATIVE_FRAMING, SPECULATIVE_HEADLINE,
                      DDMReport, RelativeNotApplicable, RelativeReport,
                      SpeculativeNotApplicable, SpeculativeReport, ValuationReport,
                      fx_conversion_clause, honesty_note,
                      relative_comparison, relative_note,
                      hypothetical_available, hypothetical_disclaimer,
                      hypothetical_framing_for, hypothetical_placeholders_for,
                      speculative_disclaimer, speculative_estimate_available,
                      value_company, value_company_relatively,
                      value_company_hypothetically, value_company_speculatively)
from dcf import growth_path
from assumptions import (DAMODARAN_ERP_AS_OF, erp_is_stale,
                         risk_free_as_of_text, risk_free_is_stale)
from analysis import (SEVERITY_CAUTION, SEVERITY_INFO, SEVERITY_SERIOUS,
                      _METHOD_KINDS as METHOD_KINDS, severity_of)
from relative import MAX_PEERS
from hypothetical import (CAPEX_PCT_BOUNDS, HYPOTHETICAL_HEADLINE,
                          NEUTRAL_REVENUE_GROWTH,
                          NEUTRAL_TARGET_MARGIN, NEUTRAL_YEARS_TO_TARGET,
                          REVENUE_GROWTH_BOUNDS, TARGET_MARGIN_BOUNDS,
                          YEARS_TO_TARGET_BOUNDS, HypotheticalRefused,
                          UserAssumptions)
from speculative_assumptions import DISCOUNT_INPUT_NAMES, SPECULATIVE_ASSUMPTION_NAMES
from ddm_assumptions import COST_OF_EQUITY_INPUT_NAMES, DDM_ASSUMPTION_NAMES
from ddm_excel_export import ddm_filename_for, ddm_workbook_bytes
from relative_excel_export import (relative_filename_for,
                                   relative_workbook_bytes)
from speculative_excel_export import (hypothetical_filename_for,
                                      hypothetical_workbook_bytes,
                                      speculative_filename_for,
                                      speculative_workbook_bytes)
import watchlist as watchlist_cache
from excel_export import filename_for, workbook_bytes
import logging

import app_check
import entitlement
import gate as gating
import identity
import usage as usage_store
from market_data import (DataUnavailableError, MarketDataError, RateLimitedError,
                         TickerNotFoundError, UnsupportedListingError,
                         data_source_name, reporting_currency_source,
                         requires_api_key, search_companies)
# Read for one boolean on /health. public_data imports nothing of its own at
# module level, so this does not touch the cold-start path.
from public_data import public_data_contact

# Mirrors the names derive_assumptions() accepts. Listing them explicitly gives
# /docs a usable schema; derive_assumptions still validates independently, so a
# drift between the two surfaces as a 400 rather than a wrong answer.
ASSUMPTION_OVERRIDES = (
    "revenue_growth", "operating_margin", "tax_rate", "da_pct", "capex_pct",
    "capex_terminal_pct",
    "nwc_pct", "wacc", "terminal_growth", "projection_years",
    "fade_enabled", "fade_start_year", "fade_pattern",
)
WACC_INPUT_OVERRIDES = ("risk_free_rate", "equity_risk_premium", "beta", "cost_of_debt")
ALL_OVERRIDES = ASSUMPTION_OVERRIDES + WACC_INPUT_OVERRIDES

# The dividend discount model's own overridable names. terminal_growth and the
# CAPM inputs are shared with the DCF; the rest apply to the DDM alone.
DDM_OVERRIDES = DDM_ASSUMPTION_NAMES
COST_OF_EQUITY_INPUT_OVERRIDES = COST_OF_EQUITY_INPUT_NAMES

# Used as the literal, because Starlette renamed HTTP_422_UNPROCESSABLE_ENTITY
# to HTTP_422_UNPROCESSABLE_CONTENT and referencing either by name ties this
# module to a particular Starlette version.
HTTP_422_NOT_SUITABLE = 422


app = FastAPI(
    title="DCF Valuation API",
    version="1.0.0",
    description=(
        "Discounted cash flow valuations for listed companies, with every "
        "assumption derived from the company's own filings and labelled with "
        "its provenance.\n\n"
        "**Values returned are the output of adjustable assumptions, not "
        "measurements.** Every successful response carries a `note` field "
        "saying so, and a sensitivity table showing how far the figure moves "
        "across a plausible range of inputs.\n\n"
        "Companies for which a growth-perpetuity DCF is inappropriate - "
        "loss-making businesses, banks and insurers - are refused with HTTP "
        "422 rather than given a misleading number."
    ),
)


# ---------------------------------------------------------------------------
# Cross-origin access
#
# The Android app is not a browser and is unaffected by any of this. The web
# (PWA) build is: a browser refuses a response from a different origin unless
# the server says that origin may read it.
#
# WHAT IS ALLOWED, AND WHY IT IS A LIST AND NOT "*":
#
#   * the origins the web build is served from - for now the local addresses
#     used while developing and testing on a phone over the LAN;
#   * nothing else. "*" would let any page on the internet call this API with
#     the caller's own rate-limit budget, and would have to be abandoned the
#     moment anything here needed a credential.
#
# TO BE TIGHTENED AT DEPLOY TIME: when the web build has a real home, set
# ALLOWED_ORIGINS in the Render environment to exactly that origin (comma
# separated for more than one) and the localhost entries stop being used in
# production. The environment variable replaces this default entirely.
# ---------------------------------------------------------------------------

DEFAULT_ALLOWED_ORIGINS = (
    "http://localhost:8080",
    "http://127.0.0.1:8080",
    "http://localhost:5000",
    "http://127.0.0.1:5000",
)

ALLOWED_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.environ.get(
        "ALLOWED_ORIGINS", ",".join(DEFAULT_ALLOWED_ORIGINS)).split(",")
    if origin.strip()
]

# A phone on the same wifi loads the web build from the host's LAN address,
# which changes from network to network. This matches those private addresses
# rather than hard-coding one, and only for plain http on a development port.
LAN_ORIGIN_PATTERN = (
    r"^http://("
    r"localhost|127\.0\.0\.1|"
    r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
    r"192\.168\.\d{1,3}\.\d{1,3}|"
    r"172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
    r")(:\d+)?$"
)

# ---------------------------------------------------------------------------
# What the browser is allowed to send, and to read
# ---------------------------------------------------------------------------
#
# These two lists are the whole of CORS that matters here, and both have a
# failure mode that looks like something else entirely.
#
# A browser will not SEND a header it has not been given permission for. It
# asks first, in a preflight, and a refused preflight means the real request
# never happens - the page sees a network error, not a 4xx, so it reports
# whatever it says when the server is unreachable. Adding a signed header to
# the client is therefore a CHANGE TO THIS LIST as much as a change to the
# client, and forgetting that broke every valuation on the web build.
#
# A browser will not let the page READ a response header it has not been
# given permission for either, on a request that otherwise succeeded. The
# allowance headers are the ones the counter and the gate are built from, so
# leaving them out is a feature that silently reads nothing.
#
# `test_cors.py` derives both lists from the source that produces them - the
# Dart client for the first, `gate.Allowance.headers` for the second - rather
# than restating them, because a list here falling out of step with code
# somewhere else is the exact bug this is paying for.

ALLOWED_REQUEST_HEADERS = [
    "Content-Type",
    # Who is asking. Added when valuations started being counted per account.
    "Authorization",
    # The App Check attestation, sent whether or not enforcement is on.
    "X-Firebase-AppCheck",
]

EXPOSED_RESPONSE_HEADERS = [
    # The Excel export arrives as a download; the browser can only read the
    # filename the API chose if this is exposed to it.
    "Content-Disposition",
    # The allowance, as `gate.Allowance.headers` writes it.
    "X-Plan",
    "X-Valuations-Window",
    "X-Valuations-Limit",
    "X-Valuations-Remaining",
    "X-Valuations-Degraded",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=LAN_ORIGIN_PATTERN,
    # Still false, and still correct: `allow_credentials` governs cookies and
    # TLS client certificates. An Authorization header the app sets itself is
    # an ordinary request header and is not affected by it.
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=ALLOWED_REQUEST_HEADERS,
    expose_headers=EXPOSED_RESPONSE_HEADERS,
    max_age=600,
)

# ---------------------------------------------------------------------------
# Rate limiting
#
# A single free Render instance serving a public app: one client looping a
# request can exhaust the instance and, worse, burn the shared Yahoo quota
# that every other user depends on. This caps each client to a sustainable
# rate and says so plainly when it trips.
#
# IN-MEMORY AND PER-PROCESS, BY DESIGN. The counters live in this process's
# memory, so **they reset on every restart or redeploy**, and a second
# instance would count separately. That is the right trade for one free
# instance - no Redis, no dependency, nothing to provision - but it is not a
# quota anyone should rely on for billing or abuse prevention.
# ---------------------------------------------------------------------------

RATE_LIMIT_REQUESTS = 30
RATE_LIMIT_WINDOW_SECONDS = 60

# Search is counted in its own bucket, and more generously. It fires as the
# user types, so sharing the valuation budget would let someone looking up two
# company names lock themselves out of valuing the one they found - the search
# would be spending the budget meant for the thing it exists to lead to.
#
# It is cheaper to serve, too: each query is one crumb-free call, cached for an
# hour, where a valuation is several statement fetches. The app debounces and
# caches on its side as well, so a person typing at a normal pace comes
# nowhere near this; it exists to stop a runaway client, not to ration people.
SEARCH_PATH = "/search"
SEARCH_RATE_LIMIT_REQUESTS = 60

# Paths that must never be throttled. /health is the app's wake-up ping and
# Render's own health check: throttling it would let a burst of user traffic
# convince Render the service is down and restart it mid-request.
_RATE_LIMIT_EXEMPT = ("/health", "/docs", "/redoc", "/openapi.json")

# The one logger in this file. Used by the free-allowance code below, which
# has two failure modes that must be visible without being fatal: a counter
# that cannot be read, and a verifier that cannot run.
log = logging.getLogger(__name__)

_rate_lock = threading.Lock()
_rate_history: dict[str, deque[float]] = defaultdict(deque)


def reset_rate_limits() -> None:
    """
    Forget every recorded request.

    Exists for tests: the history is process-global, so without this one test
    making a few dozen requests would throttle whichever test ran next and
    the failure would look like anything but a rate limit.
    """
    with _rate_lock:
        _rate_history.clear()


def _client_key(request: Request) -> str:
    """
    Identify the caller.

    Render terminates TLS at its proxy, so `request.client.host` is the
    proxy's address and would put every user in one bucket. The real client
    is the first entry of X-Forwarded-For.

    That header is client-supplied and therefore spoofable, which would let a
    determined caller evade this limit. Acceptable here: the aim is to stop
    accidental hammering and casual abuse from taking the instance down, not
    to be a security control.
    """
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _rate_limited(key: str, now: float, limit: int = RATE_LIMIT_REQUESTS) -> bool:
    """Record a request for *key*, returning True if it exceeds *limit*."""
    cutoff = now - RATE_LIMIT_WINDOW_SECONDS
    with _rate_lock:
        history = _rate_history[key]
        while history and history[0] <= cutoff:
            history.popleft()

        if len(history) >= limit:
            return True

        history.append(now)

        # Stop the dict growing without bound as addresses come and go. Only
        # runs when the map is already large, so the usual path stays cheap.
        if len(_rate_history) > 2048:
            for stale in [k for k, v in _rate_history.items() if not v]:
                del _rate_history[stale]

        return False


# The interactive docs are the one place this service serves a page rather
# than JSON, and Swagger UI loads its script and stylesheet from a CDN.
_DOCS_PATHS = ("/docs", "/redoc")

# Everything else returns JSON or a spreadsheet, so it needs no origin of any
# kind. "default-src 'none'" is the strongest policy there is, and it costs
# nothing here because there is nothing to permit.
_API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
_DOCS_CSP = (
    "default-src 'none'; "
    "script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
    "style-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
    "img-src 'self' https://fastapi.tiangolo.com data:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'"
)


@app.middleware("http")
async def _security_headers_middleware(request: Request, call_next):
    """Headers that cost nothing and close off whole classes of attack.

    None of these defend against a flaw in this service; they stop a browser
    being talked into misusing a correct response. An API that returns JSON
    has no legitimate reason to be framed, sniffed as another content type,
    or to leak the URL a user came from to an upstream host.
    """
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    # Nothing here uses a camera, a microphone or a location, so decline them
    # rather than relying on never asking.
    response.headers.setdefault(
        "Permissions-Policy", "geolocation=(), camera=(), microphone=()")
    is_docs = request.url.path.startswith(_DOCS_PATHS)
    response.headers.setdefault(
        "Content-Security-Policy", _DOCS_CSP if is_docs else _API_CSP)
    return response


@app.middleware("http")
async def _rate_limit_middleware(request: Request, call_next):
    if request.url.path in _RATE_LIMIT_EXEMPT:
        return await call_next(request)

    # A CORS preflight is the browser asking permission, not a valuation. It
    # costs nothing upstream, and a 429 on one fails in the browser as an
    # opaque CORS error rather than the message above.
    if request.method == "OPTIONS":
        return await call_next(request)

    client = _client_key(request)
    if request.url.path == SEARCH_PATH:
        key, limit = f"search:{client}", SEARCH_RATE_LIMIT_REQUESTS
    else:
        key, limit = client, RATE_LIMIT_REQUESTS

    if _rate_limited(key, time.monotonic(), limit):
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={
                "code": "rate_limited",
                "message": (
                    f"Too many requests — please slow down. This service "
                    f"allows about {limit} requests a minute "
                    f"per user. Wait a moment and try again."
                ),
            },
            # Tells a well-behaved client exactly how long to wait, instead of
            # leaving it to guess or retry straight into the same wall.
            headers={"Retry-After": str(RATE_LIMIT_WINDOW_SECONDS)},
        )

    return await call_next(request)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

# Shared with the app's typed-entry guard; the two must not drift apart, or
# a value the app accepts comes back a 422.
REVENUE_GROWTH_OUTER = (-0.99, 10.0)


class Overrides(BaseModel):
    """
    Assumption overrides. Any field left null keeps the derived or default
    value. Rates are decimals: 0.09 means 9%, not 9.
    """
    model_config = {"extra": "forbid"}

    # The outer guard, matching the app's typed-entry range exactly. Wider
    # than anything a slider can reach, because a typed value is deliberate
    # and a shrinking company is real. The bounds are where the model stops
    # producing a meaningful number, not where the number stops being
    # plausible: below -100% the revenue multiplier turns negative and the
    # forecast alternates sign year to year, so -0.99 is the last value
    # inside the wall. The ceiling is a readability limit rather than an
    # arithmetic one - the maths survives past 1e15 - and is set where the
    # per-share figure is still something a person can read.
    revenue_growth: float | None = Field(
        None, ge=REVENUE_GROWTH_OUTER[0], le=REVENUE_GROWTH_OUTER[1],
        description="Annual revenue growth, e.g. 0.06. Accepted well beyond "
                    "the plausible range: values outside it are computed and "
                    "flagged, not refused.")
    operating_margin: float | None = Field(None, description="EBIT as a share of revenue")
    tax_rate: float | None = Field(None, description="Effective tax rate on EBIT")
    da_pct: float | None = Field(None, description="D&A as a share of revenue")
    capex_pct: float | None = Field(
        None,
        description="Capex as a share of revenue in the FIRST projected year - "
                    "what the company spends now. Glides to capex_terminal_pct "
                    "across the forecast.")
    capex_terminal_pct: float | None = Field(
        None,
        description="Capex as a share of revenue in the FINAL projected year, "
                    "and the level the perpetuity assumes. Derived as the "
                    "3-year mean.")
    nwc_pct: float | None = Field(None, description="Change in NWC as a share of revenue growth")
    wacc: float | None = Field(None, description="Discount rate; overrides the CAPM build-up")
    terminal_growth: float | None = Field(None, description="Perpetual growth rate; must be below WACC")
    # Ten is the FLOOR, not just the default. A shorter forecast only
    # moves value into the perpetuity, which is the part nobody can
    # check, so it is refused at the edge rather than passed to the
    # engine to raise about.
    projection_years: int | None = Field(
        None, ge=10, le=20,
        description="Forecast horizon; 10 to 20 years, lengthen only")
    fade_enabled: bool | None = Field(
        None, description="Glide revenue growth down to the terminal rate instead of holding it flat")
    fade_start_year: int | None = Field(
        None, ge=1, le=20, description="Last year at the full starting rate before the glide begins")
    fade_pattern: Literal["linear", "exponential"] | None = Field(
        None, description="Equal percentage-point steps, or equal-proportion decay")

    # --- The three-phase growth path ---------------------------------------
    year_one_growth: float | None = Field(
        None, ge=REVENUE_GROWTH_OUTER[0], le=REVENUE_GROWTH_OUTER[1],
        description="Growth in the FIRST forecast year. Derived from the "
                    "latest financial year's own growth, which is a different "
                    "claim from the multi-year trend and is capped harder.")
    years_two_to_five_growth: float | None = Field(
        None, ge=REVENUE_GROWTH_OUTER[0], le=REVENUE_GROWTH_OUTER[1],
        description="Growth held through years two to five. Derived from the "
                    "3-year trend. From year six it declines to the terminal "
                    "rate, reaching it exactly at the final forecast year.")
    reinvestment_method: Literal["capex_path", "sales_to_capital"] | None =         Field(
            None,
            description="How the forecast pays for growth. The capital "
                        "spending path makes investment a share of REVENUE; "
                        "sales-to-capital makes it a share of the GROWTH it "
                        "buys, which is Damodaran's approach and what the "
                        "terminal rule here already does. The first is the "
                        "default because the second divides by invested "
                        "capital from the balance sheet, which buybacks make "
                        "unreliable.")
    growth_decline_pattern: Literal["linear", "exponential"] | None = Field(
        None,
        description="The shape of the decline over years six to ten. Linear "
                    "takes equal percentage-point steps; exponential drops "
                    "faster early and flattens near the terminal rate. "
                    "Exponential is a ratio, so where either end is not "
                    "positive the straight line is used and the diagnostics "
                    "say so.")

    # --- Tax, margin and the terminal return --------------------------------
    marginal_tax_rate: float | None = Field(
        None, ge=0.0, le=0.60,
        description="The rate the effective rate converges to by the final "
                    "forecast year. An effective rate is what was paid, and "
                    "the reasons it sits below the statutory rate expire.")
    target_operating_margin: float | None = Field(
        None, ge=-1.0, le=1.0,
        description="Optional. Nothing is derived: the margin from the "
                    "filings is held unless a target and a year are both "
                    "supplied, because that margin is the one figure in the "
                    "model that came from the company.")
    margin_convergence_year: int | None = Field(
        None, ge=1, le=20,
        description="The year the target margin is reached. Required with "
                    "target_operating_margin; ignored without it.")
    terminal_roic: float | None = Field(
        None, ge=0.0, le=1.0,
        description="Return on new capital in perpetuity, which sets how much "
                    "of its profit the company must reinvest to grow at the "
                    "terminal rate (g / ROIC). Derived as halfway from what "
                    "the company earns now to its cost of capital, floored at "
                    "that cost and capped.")
    da_terminal_pct: float | None = Field(
        None, ge=0.0, le=1.0,
        description="Depreciation as a share of revenue in the final forecast "
                    "year. Derived as the industry's own cover of the "
                    "investment that produces it; the gap between the two is "
                    "net investment.")

    risk_free_rate: float | None = Field(None, description="Overrides the live Treasury yield")
    equity_risk_premium: float | None = Field(None, description="Excess return demanded over risk-free")
    beta: float | None = Field(None, description="Overrides the company's reported beta")
    cost_of_debt: float | None = Field(None, description="Pre-tax cost of debt")

    # Dividend discount model only. Sent for a company valued with a DCF, or
    # a DCF-only name sent for a DDM company, each returns a 400 naming the
    # method that name belongs to.
    dividend_growth: float | None = Field(
        None, description="DDM only: annual dividend growth during stage one")
    high_growth_years: int | None = Field(
        None, ge=0, le=30, description="DDM only: length of stage one, in years")
    cost_of_equity: float | None = Field(
        None, description="DDM only: discount rate; overrides the CAPM build-up")

    def as_dict(self) -> dict[str, float]:
        return {k: v for k, v in self.model_dump().items() if v is not None}


class ValuationRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=12, examples=["AAPL"])
    overrides: Overrides = Field(default_factory=Overrides)


class WarningOut(BaseModel):
    """A warning and how loudly to say it.

    The severity is decided in the model and only rendered by the client,
    so the two cannot drift into disagreeing about what matters. `warnings`
    remains a plain list of strings beside this for anything reading the
    older shape.
    """
    text: str = Field(..., description="The full sentence")
    severity: str = Field(
        ..., description="info | caution | serious")
    kind: str = Field(
        "", description="Machine-readable cause, e.g. terminal_value_over_100")
    headline: str = Field(
        "", description="The short form, for placing under the figure")
    detail: dict[str, Any] = Field(
        default_factory=dict,
        description="Figures behind the warning, where it has any")


class AssumptionOut(BaseModel):
    name: str
    value: float
    source: str = Field(..., description="derived | derived (clamped) | default | override")
    detail: str
    is_percent: bool = Field(..., description="True if value should render as a percentage")
    # Present only where the range depends on the company rather than on the
    # kind of quantity. Terminal growth is the case: its ceiling is this
    # company's own risk-free rate, held below this company's own WACC. A
    # client that receives these must prefer them to its own bounds.
    min_value: float | None = Field(
        None, description="Lowest value this assumption may be set to, if company-specific")
    max_value: float | None = Field(
        None, description="Highest value this assumption may be set to, if company-specific")
    # Only the equity risk premium carries these. It is the one input taken
    # from a figure someone else publishes monthly, so it is the one that
    # can quietly go out of date while everything around it stays live.
    as_of: str | None = Field(
        None, description="When this input was published, where it comes from "
                          "a dated external source")
    is_stale: bool = Field(
        False, description="True when a dated input is old enough to need "
                           "refreshing")
    # THE LIMIT, SO A CLIENT CAN NAME IT.
    #
    # "derived (clamped)" is an internal discriminator - three places in
    # analysis.py branch on that exact string - and it is also what the app
    # printed at the reader, beside a terminal return on capital it had
    # silently held to 25%. "Clamped" is the word for what the code did; it
    # is not an answer to "clamped to what?". The figure was already
    # recorded; it was simply never sent.
    limit: float | None = Field(
        None, description="The bound a clamped value was held to")
    # BOTH, because the bound alone does not say which way it bit.
    #
    # `Provenance.why` is "range" whether the clamp caught a value from
    # above or from below, so a label built from it called Apple's net
    # working capital "capped at -10%" - a figure that had been raised
    # there from -28.7%. The raw figure settles it: below the bound and
    # the value was held up, above it and the value was held down.
    raw: float | None = Field(
        None, description="The figure the company's own history gave, "
                          "before the bound was applied")


class SensitivityOut(BaseModel):
    waccs: list[float]
    growth_rates: list[float]
    grid: list[list[float | None]] = Field(
        ...,
        description="[wacc_row][growth_col]; null where the combination has "
                    "no meaning - growth at or above the discount rate, or "
                    "inside the three-point band the perpetuity needs"
    )
    centre_wacc: float
    centre_terminal_growth: float
    centre_row: int
    centre_col: int
    one_sided: bool = Field(
        False,
        description="True where the axes run one way from the company's own "
                    "case - growth downward, discount rate upward - because "
                    "its terminal growth already sits at the ceiling of WACC "
                    "less three points and there is no room above it. The "
                    "centre is then the grid's corner, not its middle."
    )


class ProjectionYearOut(BaseModel):
    period: int
    revenue: float
    revenue_growth: float = Field(
        ...,
        description="The growth rate actually applied in this year. Equal in "
                    "every year unless the growth fade is on, in which case "
                    "this is the fade made visible.",
    )
    ebit: float
    nopat: float
    da: float
    capex: float
    capex_pct: float = Field(
        0.0,
        description="The share of revenue this year's capex was. Equal in "
                    "every year only where the start and the anchor agree; "
                    "otherwise this is the capex fade made visible.",
    )
    delta_nwc: float
    ufcf: float
    discount_factor: float
    pv_ufcf: float


class BaseYearOut(BaseModel):
    revenue: float
    total_debt: float
    cash: float
    shares: float
    current_price: float | None = Field(None, description="Null when the price source would not give us one. Every other figure here is unaffected: the price is not an input to the valuation, only to the comparison with it.")
    fiscal_year: str

    # What the base year actually is, as a reader should see it: "TTM as of
    # 2026-09-30" where the trailing figures were usable, "FY2025" where the
    # latest annual statements were used instead. `fiscal_year` stays beside
    # it and stays the fiscal year, because the derived ratios - margin, tax,
    # D&A, capex - are still medians over the annual statements, and prose
    # elsewhere refers to them by it.
    base_label: str = Field(
        "", description='Base period as displayed, e.g. "TTM as of 2026-09-30"')
    base_period: str = Field(
        "annual", description='Either "ttm" or "annual"')
    period_end: str = Field(
        "", description="Period end the base figures are drawn from")
    base_capex: float | None = Field(
        None, description="$mm actually spent in the base period, where reported")
    shares_crosscheck: dict | None = Field(
        None,
        description=(
            "The share count in use beside the diluted weighted average "
            "the company's own filings report, with the gap between them. "
            "SHADOW ONLY: nothing divides by the EDGAR figure. Served "
            "because the two were found 33% apart for one listing and "
            "nothing noticed, and because the fallback that produces our "
            "figure only runs when the quote endpoint gave nothing - so "
            "at the moment it matters there is no second figure to compare "
            "against. Null where EDGAR did not answer, which includes "
            "every instance with no SEC contact address configured."
        ),
    )
    operating_income_crosscheck: dict | None = Field(
        None,
        description=(
            "The newest annual operating income the forecast margin is "
            "built from, beside the figure the company's own filing tags "
            "for the same period, with the gap between them. SHADOW ONLY: "
            "nothing forecasts, margins or values from the EDGAR figure. "
            "Served because the two differ by 7.7% for Coca-Cola and 25% "
            "for AbbVie on the same revenue, where the aggregator "
            "normalises a restructuring charge out and the filing leaves "
            "it in - and because which of the two belongs in a valuation "
            "is a question with no single answer, so it is measured rather "
            "than decided. `edgar` is null with a `why` where the filer "
            "tags no operating income (Exxon, BP, Realty Income), stopped "
            "tagging it years ago (Johnson & Johnson, last 2014), or EDGAR "
            "was not asked."
        ),
    )
    base_notes: list[str] = Field(
        default_factory=list,
        description="Any field that fell back, and why")
    # The on-device preview engine rebuilds the equity bridge to follow a
    # slider drag, so it needs every term of it. Without this the preview
    # would differ from the confirmed figure by the minority interest per
    # share on every company that has any, and the screen would announce a
    # correction after each drag.
    minority_interest: float = 0.0


class ValuationOut(BaseModel):
    pv_ufcf_sum: float
    terminal_value: float
    pv_terminal_value: float
    enterprise_value: float
    equity_value: float
    tv_pct_of_ev: float


class CompanyOut(BaseModel):
    ticker: str
    company_name: str
    sector: str
    exchange: str
    # The date the share price closed on, and that date written out. Every
    # response carries this block, so putting the price's date here puts it
    # beside the price wherever the price appears.
    #
    # It is here rather than optional-and-often-absent because a price with
    # no date is the thing to avoid: prices are cached until the next market
    # close, so the figure on screen is frequently a previous session's and
    # nothing else on screen would say so.
    price_as_of: str | None = Field(
        None, description="ISO date the share price closed on, if known")
    price_as_of_text: str = Field(
        "close date unavailable",
        description='Ready to display beside the price, e.g. "close as of '
                    '20 November 2026"')


class MarketSnapshotOut(BaseModel):
    """What the market pays for the company today.

    Reference figures beside the valuation, never part of it. Display them
    under a heading of their own: a price/earnings ratio is what buyers are
    currently willing to pay, and the intrinsic value is what this model
    thinks the business is worth. A reader who takes the first for a second
    opinion from the model has been misled by the layout.

    Every monetary field is in `currency`, which is the currency the
    valuation itself is expressed in. Any field may be null, and null means
    render a dash - never a zero, and never a negative multiple.
    """
    currency: str = Field(..., description="Trading currency of every monetary field here")
    market_cap: float | None = Field(None, description="Quoted, or price x diluted shares")
    pe_ratio: float | None = Field(
        None, description="Null for a loss-maker: a negative multiple reads as a bargain")
    pb_ratio: float | None = Field(None, description="Null where book equity is not positive")
    dividend_yield: float | None = Field(
        None, description="Fraction. Null for a non-payer, which is not the same as zero")
    revenue_ttm: float | None = None
    net_margin: float | None = Field(
        None, description="Fraction, and legitimately negative for a loss-maker")
    eps: float | None = Field(
        None,
        description="Legitimately negative for a loss-maker, and shown as such: "
                    "a loss per share is a true figure, unlike the price/earnings "
                    "ratio built from it. Null only where earnings are unreported.")
    current_ratio: float | None = Field(
        None,
        description="Current assets over current liabilities. Null for banks, "
                    "insurers and anyone else without a classified balance "
                    "sheet, where the division is arithmetic without meaning.")
    calculated: list[str] = Field(
        default_factory=list,
        description="Field names here that were worked out from the filings "
                    "and today's price rather than read off a quote, so the "
                    "card can say so. Empty when the provider supplied its "
                    "own market capitalisation and earnings per share.")


class CapitalReturnsOut(BaseModel):
    """Return on invested capital, beside the cost of that capital.

    A diagnostic, not an input: nothing here feeds the valuation, and it is
    absent entirely wherever it would not mean anything.
    """
    roic: float = Field(..., description="Median return on invested capital over the ratio window")
    wacc: float = Field(..., description="The cost of capital it is being compared with")
    spread: float = Field(..., description="roic - wacc, as a fraction")
    verdict: Literal["above", "about", "below"] = Field(
        ...,
        description="Whether the business earns above, about, or below its cost "
                    "of capital. 'about' covers a spread within 2 percentage "
                    "points either way, which book figures cannot resolve.",
    )
    reads_as: str = Field(..., description="The plain-language read, ready to display")
    detail: str = Field(..., description="How the figure was arrived at")


class ReferenceOut(BaseModel):
    """Figures a reader needs beside a slider but does not set.

    The terminal-return control is unreadable without them: 20% means
    nothing until you know the company earns 32% on its capital now and
    that its cost of capital is 9%.
    """
    current_roic: float | None = Field(
        None,
        description="Operating profit after tax over invested capital, from "
                    "the filings. Null where the books do not support it - "
                    "negative invested capital after years of buybacks, or no "
                    "operating profit - because a made-up figure would be "
                    "worse than the absence.")
    wacc: float = Field(..., description="The discount rate in use.")
    terminal_net_investment: float | None = Field(
        None,
        description="What the perpetuity reinvests, as a share of revenue. "
                    "Where the last forecast year invests less than this the "
                    "two charge different amounts for the same thing; the gap "
                    "is recorded rather than closed - see PARKED.md.")
    growth_decline_pattern: str = Field(
        "linear", description="The shape actually used for years six to ten.")
    growth_decline_fell_back: bool = Field(
        False,
        description="True when an exponential decline was asked for and the "
                    "straight line used instead, because a ratio between two "
                    "rates needs both of them positive.")


class ValuationResponse(BaseModel):
    method: Literal["dcf"] = Field(
        "dcf", description="Which method produced the value: discounted cash flow")
    company: CompanyOut
    suitable: bool = True
    intrinsic_value_per_share: float
    current_price: float | None = Field(None, description="Null when the price source would not give us one. Every other figure here is unaffected: the price is not an input to the valuation, only to the comparison with it.")
    upside_downside: float | None = Field(
        None, description="Fraction, e.g. -0.674 for -67.4%. Null with no price.")
    note: str = Field(..., description="Why this figure is not a measurement. Display it.")
    fx_clause: str | None = Field(
        None,
        description=(
            "The exchange-rate sentence at the end of `note`, for a company "
            "whose statements were converted. Sent separately because the app "
            "rebuilds the rest of the note locally as a slider moves and "
            "nothing in this part recomputes; it appends this verbatim. Null "
            "for a company that reports in its trading currency."
        ),
    )
    reporting_currency: str | None = Field(
        None,
        description=(
            "The currency the company's statements are in, as a three-letter "
            "code. Null where no source named one."
        ),
    )
    reporting_currency_source: str | None = Field(
        None,
        description=(
            "WHICH source named it. Served because a source that has "
            "silently stopped answering, with a working fallback behind it, "
            "returns the right answer and tells nobody - which is how four "
            "separate faults went unnoticed in December 2026, one of them "
            "for four days. Null where no source named a currency."
        ),
    )
    base_year: BaseYearOut
    valuation: ValuationOut
    assumptions: list[AssumptionOut]
    global_levers: list[AssumptionOut] = Field(
        ..., description="The judgement-call inputs users will most want to adjust"
    )
    wacc_build_up: dict[str, Any]
    wacc_inputs: list[AssumptionOut] = Field(
        ...,
        description="Where each WACC input came from - notably whether beta "
                    "was computed from price history, quoted by the market "
                    "data provider, or defaulted.",
    )
    sensitivity: SensitivityOut
    projection: list[ProjectionYearOut]
    capital_returns: CapitalReturnsOut | None = Field(
        None,
        description="Return on invested capital beside WACC, where it is "
                    "meaningful. Absent for companies the DCF refuses.",
    )
    snapshot: MarketSnapshotOut | None = Field(
        None,
        description="Current market multiples, for reference beside the figure. "
                    "Absent where nothing could be computed.")
    growth_cost_note: str | None = Field(
        None,
        description="Set only for the rare company whose valuation FALLS as the "
                    "revenue growth assumption rises, because each extra dollar of "
                    "revenue costs more to support than it earns. Display it beside "
                    "the growth assumption: without it, a user who raises growth and "
                    "watches the figure drop has every reason to think the app is "
                    "broken. Null for every other company - it is an explanation of "
                    "one company's economics, not a general caveat.")
    growth_path: list[float] = Field(
        default_factory=list,
        description="The growth rate used in each forecast year, in order. "
                    "Sent so a reader sees the whole path rather than "
                    "inferring it from three inputs and a shape.")
    reference: ReferenceOut | None = Field(
        None,
        description="Figures a reader needs beside a slider but does not set.")
    warnings: list[str]
    warning_items: list[WarningOut] = Field(
        default_factory=list,
        description="The same caveats plus the base-year notes, each with the "
                    "severity the model assigned. Clients should render from "
                    "this; `warnings` is the older flat shape.")
    method_fit_warnings: list[str] = Field(
        default_factory=list,
        description="Doubts about whether this valuation method fits the company at "
                    "all - not caveats about an assumption. Display beside the figure, "
                    "before anything else: a reader who sees only the number and its "
                    "upside or downside must see these too. Never repeated in "
                    "`warnings`.")


class NotSuitableResponse(BaseModel):
    code: str = "not_suitable"
    method: str = Field(
        "dcf", description="The last method assessed: 'dcf', or 'ddm' for a "
                           "financial company the dividend discount model "
                           "also could not value")
    company: CompanyOut
    suitable: bool = False
    intrinsic_value_per_share: None = Field(
        None, description="Always null. No figure is produced for these companies."
    )
    message: str
    reasons: list[str]
    assumptions: list[AssumptionOut]
    speculative_estimate_available: bool = Field(
        False,
        description="True when an opt-in speculative estimate can be asked for at "
                    "/valuation/{ticker}/speculative - the company was refused only for losing "
                    "money. Never an endorsement of that estimate, only that one is available.")
    hypothetical_available: bool = Field(
        False,
        description="True when a hypothetical built from the CALLER'S OWN assumptions can be "
                    "asked for at /valuation/{ticker}/hypothetical, because this refusal has no "
                    "step after it. A company refused for losing money is offered the "
                    "speculative estimate first and this stays false; a company refused for "
                    "outspending its profits has no such tier, and before this its screen "
                    "ended the conversation. Never an endorsement: what comes back is not a "
                    "valuation and is not derived from the company's data.")
    hypothetical_placeholders: dict[str, float] | None = Field(
        None,
        description="The starting values for that screen. On a loss-making refusal they are "
                    "deliberately neutral - no growth, no profit - so nothing flattering is "
                    "pre-filled on the caller's behalf. On a refusal for outspending profits "
                    "they are the company's OWN current growth and margin, because that "
                    "question starts from what the company actually does. "
                    "`hypothetical_framing` says which, and a client must label them "
                    "accordingly.")
    hypothetical_framing: str | None = Field(
        None,
        description="Which question that screen asks: 'path_to_profit' for a loss-maker, or "
                    "'what_would_have_to_be_true' for a profitable company that outspends "
                    "its profits. The two need different wording throughout, and a client "
                    "that shows the loss-maker's framing for the second is saying something "
                    "untrue about the company.")


class AnnualDividendOut(BaseModel):
    year: int
    dividend_per_share: float


class SpecialDividendOut(BaseModel):
    date: str
    amount: float


class VariableDividendOut(BaseModel):
    date: str
    amount_paid: float = Field(..., description="As reported, which may include a regular payment")
    variable_portion: float = Field(..., description="The part counted as variable dividend")


class DividendBaseOut(BaseModel):
    current_annual_dividend: float = Field(
        ..., description="D0: the indicated annual dividend per share")
    detail: str
    last_regular_payment: float
    last_regular_payment_date: str
    payments_per_year: int
    trailing_twelve_months: float = Field(
        ..., description="Dividends the model counts (regular, plus any recurring "
                         "variable dividend) paid in the last 365 days, for reference")
    dividend_yield: float = Field(..., description="current_annual_dividend / current_price")
    payout_ratio: float | None = Field(
        None, description="Median dividends paid / net income to common, recent years")
    return_on_equity: float | None = Field(
        None, description="Median net income to common / average common equity")
    sustainable_growth: float | None = Field(
        None, description="ROE x (1 - payout): the dividend growth retained earnings can fund")
    annual_history: list[AnnualDividendOut] = Field(
        ..., description="Regular dividend per share by complete calendar year")
    special_dividends_excluded: list[SpecialDividendOut] = Field(
        ..., description="One-off specials that do not recur annually; not counted")
    regular_annual_dividend: float | None = Field(
        None, description="Indicated regular rate: last regular payment x frequency")
    variable_annual_dividend: float | None = Field(
        None, description="Multi-year average of a recurring variable dividend, when "
                          "there is one; included in current_annual_dividend")
    variable_average_years: int | None = None
    variable_dividends_included: list[VariableDividendOut] = Field(
        default_factory=list,
        description="The recurring variable payments averaged into the dividend")


class DividendYearOut(BaseModel):
    period: int
    dividend: float
    discount_factor: float
    pv_dividend: float


class DDMValuationOut(BaseModel):
    pv_dividends_sum: float
    terminal_value: float
    pv_terminal_value: float
    tv_pct_of_value: float


class DDMSensitivityOut(BaseModel):
    costs_of_equity: list[float]
    growth_rates: list[float]
    grid: list[list[float | None]] = Field(
        ...,
        description=(
            "[cost_of_equity_row][growth_col]; null where terminal growth "
            "comes within three points of the cost of equity, which is "
            "where the perpetuity stops meaning anything rather than where "
            "it stops being finite. A tenth of a point of headroom gives a "
            "terminal value seventy times the dividend, and one such cell "
            "takes the table's range with it."
        ),
    )
    centre_cost_of_equity: float
    centre_terminal_growth: float
    centre_row: int
    centre_col: int
    one_sided: bool = Field(
        False,
        description=(
            "True where the axes had to run one way to stay computable: "
            "terminal growth DOWN from the company's own rate and the cost "
            "of equity UP, with the company's own case in the top-right "
            "corner rather than the middle. Two of the fourteen companies "
            "that reach this model have a symmetric grid that would cross "
            "the band."
        ),
    )


class DDMValuationResponse(BaseModel):
    method: Literal["ddm"] = Field(
        "ddm", description="Which method produced the value: dividend discount model")
    company: CompanyOut
    suitable: bool = True
    intrinsic_value_per_share: float
    current_price: float | None = Field(None, description="Null when the price source would not give us one. Every other figure here is unaffected: the price is not an input to the valuation, only to the comparison with it.")
    upside_downside: float | None = Field(
        None, description="Fraction, e.g. -0.12 for -12%. Null with no price.")
    snapshot: MarketSnapshotOut | None = Field(
        None,
        description="Current market multiples, for reference beside the figure. "
                    "A dividend payer's multiples are no less worth seeing.")
    note: str = Field(..., description="Why this figure is not a measurement. Display it.")
    why_not_dcf: str = Field(..., description="Why a DCF was not used for this company")
    dividend_base: DividendBaseOut
    valuation: DDMValuationOut
    assumptions: list[AssumptionOut]
    global_levers: list[AssumptionOut] = Field(
        ..., description="The judgement-call inputs users will most want to adjust"
    )
    cost_of_equity_build_up: dict[str, Any]
    cost_of_equity_inputs: list[AssumptionOut] = Field(
        ..., description="Where each CAPM input came from"
    )
    sensitivity: DDMSensitivityOut | None = Field(
        None,
        description=(
            "Null where the company's own cost of equity and terminal "
            "growth are themselves within three points of each other, so "
            "there is no cell the perpetuity can speak for and no corner "
            "to anchor a turned grid on. Reachable only by override: every "
            "company that reaches this model unaided has at least four "
            "points of headroom."
        ),
    )
    projection: list[DividendYearOut]
    warnings: list[str]
    warning_items: list[WarningOut] = Field(
        default_factory=list,
        description="The same caveats, each with the severity the "
                    "model assigned.")


# A successful valuation from either method, told apart by `method`. A client
# reads `method` first and parses the rest accordingly.
ValuationResult = Annotated[
    Union[ValuationResponse, DDMValuationResponse],
    Field(discriminator="method"),
]


class SpeculativeOverrides(BaseModel):
    """
    Assumptions behind a speculative estimate. Any field left null keeps its
    derived or default value. Rates are decimals: 0.10 means 10%.
    """
    model_config = {"extra": "forbid"}

    years_to_profitability: int | None = Field(
        None, ge=1, le=15, description="Years until the target operating margin is reached")
    target_operating_margin: float | None = Field(
        None, description="Operating margin reached at profitability, e.g. 0.10")
    speculative_revenue_growth: float | None = Field(
        None, description="Annual revenue growth until profitability")
    post_profitability_growth: float | None = Field(
        None, description="Revenue growth in the DCF forecast after profitability")
    mature_capex_pct: float | None = Field(
        None, description="Capex (and depreciation) as a share of revenue once mature")
    mature_nwc_pct: float | None = Field(
        None, description="Working-capital investment as a share of revenue growth once mature")
    tax_rate: float | None = Field(None, description="Tax rate on future profits")
    wacc: float | None = Field(None, description="Discount rate; overrides the build-up and its floor")
    terminal_growth: float | None = Field(None, description="Perpetual growth; must be below WACC")
    projection_years: int | None = Field(
        None, ge=10, le=20,
        description="Years of DCF forecast after profitability; 10 to 20, "
                    "lengthen only")

    risk_free_rate: float | None = Field(None, description="Overrides the live Treasury yield")
    equity_risk_premium: float | None = Field(None, description="Excess return demanded over risk-free")
    beta: float | None = Field(None, description="Overrides the company's computed beta")
    cost_of_debt: float | None = Field(None, description="Pre-tax cost of debt")

    def as_dict(self) -> dict[str, float]:
        return {k: v for k, v in self.model_dump().items() if v is not None}


class SpeculativeRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=12, examples=["RIVN"])
    overrides: SpeculativeOverrides = Field(default_factory=SpeculativeOverrides)


class RevenueHistoryOut(BaseModel):
    fiscal_year: str
    revenue: float = Field(..., description="$mm")
    operating_margin: float | None
    gross_margin: float | None


class SpeculativeStartOut(BaseModel):
    fiscal_year: str
    revenue: float = Field(..., description="$mm, latest fiscal year")
    operating_margin: float | None
    gross_margin: float | None
    latest_revenue_growth: float | None
    revenue_cagr: float | None
    cash: float = Field(..., description="$mm, cash and investments")
    total_debt: float = Field(..., description="$mm")
    shares: float = Field(..., description="millions, diluted")
    history: list[RevenueHistoryOut]


class PathYearOut(BaseModel):
    period: int
    revenue: float
    operating_margin: float
    ebit: float
    ufcf: float
    discount_factor: float
    pv_ufcf: float


class SpeculativeValuationOut(BaseModel):
    pv_path_sum: float = Field(..., description="PV of cash flows until profitability; usually negative")
    cumulative_cash_burn: float = Field(..., description="$mm of negative cash flow on the path")
    revenue_at_profitability: float
    value_at_profitability: float = Field(..., description="DCF enterprise value at the profitability year")
    pv_value_at_profitability: float
    enterprise_value: float
    equity_value: float
    share_from_after_profitability: float | None = Field(
        None, description="Share of the estimate from after profitability; above 1 when the path subtracts value")


class SpeculativeSensitivityOut(BaseModel):
    target_operating_margins: list[float]
    years_to_profitability: list[int]
    grid: list[list[float | None]] = Field(
        ..., description="[margin_row][years_col]; null where the margin is not a profit")
    centre_row: int
    centre_col: int


class SpeculativeValuationResponse(BaseModel):
    method: Literal["speculative"] = Field(
        "speculative", description="A speculative path-to-profitability estimate")
    is_valuation: Literal[False] = Field(False, description="Always false. This is not a valuation.")
    disclaimer_headline: str
    disclaimer: str = Field(
        ..., description="Must be displayed prominently, before the figure. Not optional.")
    company: CompanyOut
    speculative_value_per_share: float = Field(
        ..., description="Deliberately not named intrinsic_value_per_share: it is not one")
    current_price: float
    estimate_vs_price: float
    why_standard_valuation_refused: list[str]
    starting_point: SpeculativeStartOut
    path_to_profitability: list[PathYearOut]
    valuation: SpeculativeValuationOut
    assumptions: list[AssumptionOut]
    wacc_inputs: list[AssumptionOut]
    sensitivity: SpeculativeSensitivityOut
    warnings: list[str]


class SpeculativeNotSuitableResponse(NotSuitableResponse):
    """
    A speculative refusal, which alone can carry the last opt-in.

    A separate model so no other refusal grows a field: only this screen can
    offer a hypothetical, because only here has a speculative estimate already
    been refused.
    """
    hypothetical_available: bool = Field(
        False,
        description="True when a hypothetical built from the CALLER'S OWN assumptions can be "
                    "asked for at /valuation/{ticker}/hypothetical. The company was refused a "
                    "speculative estimate for the shape of its trajectory - shrinking revenue, "
                    "say - which is a judgement the caller can replace with their own. Never "
                    "an endorsement: what comes back is not a valuation and not derived from "
                    "the company's data.")
    hypothetical_placeholders: dict[str, float] | None = Field(
        None,
        description="Deliberately neutral starting values for that screen - no growth, no "
                    "profit. Not a suggestion, and not derived from the company: they exist "
                    "so nothing flattering is pre-filled on the caller's behalf.")


class RealityContrastOut(BaseModel):
    """One assumed driver beside what the company actually did."""
    name: str
    label: str
    assumed: float
    actual: float | None = Field(
        None, description="The company's own figure, null when it is not available")
    statement: str = Field(
        ..., description="Must be displayed beside the input it refers to. This is the "
                         "contradiction made visible, and the reason the screen exists.")
    contradicts: bool = Field(
        ..., description="True when the assumption is more favourable than what happened")


class HypotheticalAssumptionsOut(BaseModel):
    """The four drivers, exactly as the caller supplied them."""
    revenue_growth: float
    target_operating_margin: float
    years_to_target: int
    capex_pct: float = Field(
        0.0,
        description="Capital investment as a share of revenue once the target margin is "
                    "reached; investment glides there from what the company spends today, "
                    "over the same years as the margin. Where the caller did not supply "
                    "one this is the company's OWN current rate, never a convention.")


class HypotheticalResponse(BaseModel):
    """
    Arithmetic on the caller's own assumptions. Not a valuation of any kind.

    Deliberately shares no field name with a valuation response: the figure is
    hypothetical_value_per_share, there is no upside or downside against the
    market price, and `method` is "hypothetical" so no client can mistake it
    for a DCF, a DDM or even a speculative estimate.
    """
    method: Literal["hypothetical"] = Field(
        "hypothetical", description="Arithmetic on the caller's assumptions")
    is_valuation: Literal[False] = Field(False, description="Always false.")
    derived_from_company_data: Literal[False] = Field(
        False,
        description="Always false. The three drivers came from the caller; only the discount "
                    "rate, tax and reinvestment ratios come from the company's figures.")
    framing: str = Field(
        ...,
        description="Which question this answers: 'path_to_profit' for a loss-maker, whose "
                    "own figures point away from the profit being assumed, or "
                    "'what_would_have_to_be_true' for a profitable company that outspends "
                    "its profits, which starts from the company's own figures. A client "
                    "must take its wording from this, not from the first route alone.")
    disclaimer_headline: str
    disclaimer: str = Field(
        ..., description="The strongest disclaimer this API produces. Must be displayed in "
                         "full, before the figure. Not optional, not collapsible.")
    company: CompanyOut
    hypothetical_value_per_share: float = Field(
        ...,
        description="What the caller's assumptions imply. Never call this an intrinsic value, "
                    "a speculative estimate, or a valuation.")
    current_price: float = Field(
        ..., description="For context only. No upside or downside is computed against it, "
                         "deliberately: a percentage would read as a signal.")
    your_assumptions: HypotheticalAssumptionsOut
    reality: list[RealityContrastOut]
    why_standard_valuation_refused: list[str]
    why_speculative_estimate_refused: list[str]
    starting_point: SpeculativeStartOut
    path: list[PathYearOut]
    valuation: SpeculativeValuationOut
    assumptions: list[AssumptionOut]
    wacc_inputs: list[AssumptionOut]
    sensitivity: SpeculativeSensitivityOut
    warnings: list[str]


class RelativeRequest(BaseModel):
    """A relative valuation with the peer group edited or replaced."""
    model_config = {"extra": "forbid"}

    ticker: str = Field(..., min_length=1, max_length=12, examples=["JPM"])
    peers: list[str] | None = Field(
        None, max_length=MAX_PEERS,
        description="Replace the automatic peer group entirely with these tickers")
    add_peers: list[str] = Field(
        default_factory=list, max_length=MAX_PEERS,
        description="Add these tickers to the automatic selection")
    remove_peers: list[str] = Field(
        default_factory=list, max_length=MAX_PEERS,
        description="Remove these tickers from the selection")


class PeerOut(BaseModel):
    ticker: str
    name: str | None
    industry: str | None
    provenance: str = Field(..., description="selected | chosen by you | added by you")
    detail: str


class ExcludedPeerOut(BaseModel):
    ticker: str
    name: str | None
    reason: str


class PeerSelectionOut(BaseModel):
    mode: str = Field(..., description="automatic | your list | automatic, edited by you")
    rule: str
    note: str | None = Field(
        None,
        description="A qualification on the group, to show above the "
                    "comparison: set when fewer than three companies share "
                    "this one's exact SEC classification and the group had "
                    "to be widened to the surrounding one. Null when the "
                    "group is the company's own classification.")
    peers: list[PeerOut]
    excluded: list[ExcludedPeerOut]


class PeerMultipleOut(BaseModel):
    ticker: str
    value: float | None
    excluded_reason: str | None


class MultipleOut(BaseModel):
    name: str
    label: str
    applicable: bool
    company_value: float | None
    company_reason: str | None = Field(None, description="Why the multiple is not meaningful for the company")
    peer_median: float | None
    peer_count: int
    premium_to_median: float | None = Field(None, description="Company multiple / peer median - 1")
    implied_value_per_share: float | None
    reason: str | None = Field(None, description="Why the multiple was not applied")
    peers: list[PeerMultipleOut]


class MarketFiguresOut(BaseModel):
    as_of: str | None
    trading_currency: str | None
    reporting_currency: str | None
    price: float | None
    market_cap: float | None
    enterprise_value: float | None
    revenue: float | None
    ebitda: float | None
    net_income: float | None
    total_debt: float | None
    cash: float | None
    shares: float | None
    common_equity: float | None


class IntrinsicSummaryOut(BaseModel):
    method: Literal["dcf", "ddm"]
    intrinsic_value_per_share: float
    current_price: float | None = None
    upside_downside: float | None = None
    note: str
    full_valuation: str = Field(..., description="Where the complete intrinsic valuation lives")


class WatchlistRowOut(BaseModel):
    """One line of a watchlist.

    Every field after `ticker` is optional, because a row exists for a
    company that was refused a valuation and for one whose data could not
    be fetched. Dropping either would make the watchlist disagree with the
    valuation screen, which says out loud that no figure is shown and why.
    """

    ticker: str
    name: str | None = None
    method: str | None = None

    intrinsic_value_per_share: float | None = None
    current_price: float | None = None
    upside_downside: float | None = None

    valued_for: str | None = Field(
        None, description="The trading day the intrinsic value was computed "
                          "for. The price beside it is current; the value is "
                          "shared across callers until the next close.")
    price_as_of: str | None = None

    refused: bool = False
    refusal_code: str | None = None
    headline: str | None = Field(
        None, description="Why a refused company has no figure, in one line")

    error: str | None = Field(
        None, description="Set when this row could not be built at all. "
                          "Transient, unlike a refusal.")
    cached: bool = Field(
        False, description="True when the intrinsic value came from the "
                           "day's shared computation rather than a new one")


class WatchlistResponse(BaseModel):
    rows: list[WatchlistRowOut]
    max_tickers: int = Field(
        ..., description="Tickers beyond this many are ignored, not refused")


class RelativeValueOut(BaseModel):
    central: float = Field(..., description="Median of the values implied by the multiples applied")
    low: float
    high: float
    multiples_applied: list[str]


class RelativeComparisonOut(BaseModel):
    intrinsic_method: str
    intrinsic_value_per_share: float
    relative_value_per_share: float
    gap: float | None = Field(None, description="Relative / intrinsic - 1")
    statement: str


class RelativeBlockOut(BaseModel):
    method: Literal["relative"] = Field("relative", description="Peer-group multiples")
    basis: Literal["market"] = Field("market", description="How the market prices peers, not cash flows")
    is_intrinsic_valuation: Literal[False] = Field(
        False, description="Always false. This is a market-based second opinion.")
    framing: str
    note: str = Field(..., description="Display it with the figure.")
    peer_selection: PeerSelectionOut
    company_figures: MarketFiguresOut
    multiples: list[MultipleOut]
    relative_value_per_share: RelativeValueOut
    current_price: float
    relative_value_vs_price: float
    comparison_with_intrinsic: RelativeComparisonOut
    warnings: list[str]


class RelativeValuationResponse(BaseModel):
    company: CompanyOut
    intrinsic_valuation: IntrinsicSummaryOut
    relative_valuation: RelativeBlockOut


class RelativeNotSuitableResponse(BaseModel):
    code: str = "not_suitable"
    method: str = "relative"
    company: CompanyOut
    message: str
    reasons: list[str]
    peer_selection: PeerSelectionOut
    intrinsic_valuation: IntrinsicSummaryOut
    company_figures: MarketFiguresOut | None = Field(
        None, description="Present when the comparison got far enough to compute figures")
    multiples: list[MultipleOut] = Field(
        default_factory=list,
        description="The comparison as far as it could be taken, as information only. Implied "
                    "values are withheld: too few multiples applied to stand behind one.")


class ErrorResponse(BaseModel):
    code: str
    message: str


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------

PERCENT_NAMES = {
    "revenue_growth", "operating_margin", "tax_rate", "da_pct", "capex_pct",
    "capex_terminal_pct",
    "nwc_pct", "wacc", "terminal_growth", "risk_free_rate",
    "equity_risk_premium", "cost_of_debt", "dividend_growth", "cost_of_equity",
    "target_operating_margin", "speculative_revenue_growth",
    "post_profitability_growth", "mature_capex_pct", "mature_nwc_pct",
}


def _capital_returns_out(cr) -> "CapitalReturnsOut | None":
    """None stays None: a company without a meaningful return on capital gets
    no field at all, rather than a zero a reader would take for a measurement."""
    if cr is None:
        return None
    return CapitalReturnsOut(
        roic=cr.roic,
        wacc=cr.wacc,
        spread=cr.spread,
        verdict=cr.verdict,
        reads_as=cr.sentence,
        detail=cr.detail,
    )


def _warning_items(report) -> list[WarningOut]:
    """Every caveat, in one list, ordered loudest first.

    Three sources that used to be rendered in three different places and
    at three different volumes decided by position: doubts about method
    fit, the warnings proper, and the base-year notes that were not shown
    at all.
    """
    items: list[WarningOut] = []

    for text in getattr(report.suitability, "method_fit", []) or []:
        items.append(WarningOut(
            text=str(text), severity=SEVERITY_SERIOUS, kind="method_fit",
            headline=str(text)))

    for w in report.suitability.warnings:
        items.append(WarningOut(
            text=str(w), severity=severity_of(w),
            kind=getattr(w, "kind", ""),
            headline=getattr(w, "headline", "") or str(w),
            detail=getattr(w, "detail", {}) or {}))

    # Shown for the first time. "Treated as nil" is a claim the model made
    # on the reader's behalf, and it was only ever visible in the API.
    for note in ((getattr(report, "meta", None) or {}).get("base_notes") or []):
        items.append(WarningOut(
            text=str(note), severity=SEVERITY_INFO, kind="base_year",
            headline=str(note)))

    order = {SEVERITY_SERIOUS: 0, SEVERITY_CAUTION: 1, SEVERITY_INFO: 2}
    # Imported rather than retyped. This set was a second copy of
    # analysis._METHOD_KINDS, and a kind added to one and not the other
    # sorts correctly in the model and wrongly on the wire.
    items.sort(key=lambda i: (order.get(i.severity, 1),
                              0 if i.kind in METHOD_KINDS else 1))
    return items


def _as_of(name: str, prov) -> str | None:
    """The date a configured figure belongs to, where it has one.

    Two inputs are not derived from the company: the equity risk premium is
    published monthly by someone else, and the risk-free rate falls back to
    a stored observation when neither live source answers. Both go out of
    date on their own, so both say when they were true.
    """
    if name == "equity_risk_premium":
        return f"{DAMODARAN_ERP_AS_OF:%B %Y}"
    if name == "risk_free_rate" and prov.source == "default":
        return risk_free_as_of_text()
    return None


def _is_stale(name: str, prov) -> bool:
    if prov.source == "override":
        return False
    if name == "equity_risk_premium":
        return erp_is_stale()
    if name == "risk_free_rate" and prov.source == "default":
        return risk_free_is_stale()
    return False


def _assumption_list(store: dict) -> list[AssumptionOut]:
    return [
        AssumptionOut(name=name, value=prov.value, source=prov.source,
                      detail=prov.detail, is_percent=name in PERCENT_NAMES,
                      min_value=prov.allowed_min, max_value=prov.allowed_max,
                      as_of=_as_of(name, prov),
                      is_stale=_is_stale(name, prov),
                      limit=prov.limit, raw=prov.raw)
        for name, prov in store.items()
    ]


def _company_out(report) -> CompanyOut:
    """The company block, for every kind of report.

    Shared by the DCF, the dividend model, the relative view, the
    speculative estimate and the hypothetical, and only the first of those
    carries a `meta` - so the price's date is taken from meta where there is
    one and from the price cache otherwise. The cache is read, never filled:
    a serialiser must not make a network request, and every path through
    here fetched the price moments earlier anyway.
    """
    meta = getattr(report, "meta", None) or {}
    as_of = meta.get("price_as_of")
    as_of_text = meta.get("price_as_of_text")
    if not as_of_text:
        cached = price_source.cached_close(report.ticker)
        if cached is not None:
            as_of, as_of_text = cached.as_of_iso, cached.as_of_text
    return CompanyOut(ticker=report.ticker, company_name=report.company_name,
                      sector=report.sector, exchange=report.exchange,
                      price_as_of=as_of,
                      price_as_of_text=str(as_of_text
                                           or "close date unavailable"))


def _serialise(report: ValuationReport) -> ValuationResponse:
    r = report.result
    combined = {**report.derived.provenance, **report.derived.wacc_inputs}
    levers = {name: combined[name] for name in GLOBAL_LEVERS if name in combined}

    # The engine decides where the centre is: the middle of a symmetric
    # grid, the corner of a one-sided one. Assuming the middle here is how
    # a one-sided grid would end up highlighting the wrong cell.
    centre_row = r.sensitivity_centre_row
    centre_col = r.sensitivity_centre_col

    return ValuationResponse(
        company=_company_out(report),
        intrinsic_value_per_share=r.intrinsic_value_per_share,
        current_price=r.current_price,
        upside_downside=r.upside_downside,
        note=honesty_note(report),
        fx_clause=fx_conversion_clause(report),
        reporting_currency=(report.meta or {}).get("reporting_currency") or None,
        reporting_currency_source=reporting_currency_source(report.ticker),
        base_year=BaseYearOut(
            revenue=report.base.revenue,
            total_debt=report.base.total_debt,
            cash=report.base.cash,
            shares=report.base.shares,
            current_price=report.base.current_price,
            fiscal_year=report.fiscal_year,
            base_label=str(report.meta.get("base_label")
                           or f"FY{report.fiscal_year}"),
            base_period=str(report.meta.get("base_period") or "annual"),
            period_end=str(report.meta.get("period_end") or ""),
            base_capex=report.meta.get("base_capex"),
            base_notes=list(report.meta.get("base_notes") or []),
            shares_crosscheck=report.meta.get("shares_crosscheck"),
            operating_income_crosscheck=report.meta.get(
                "operating_income_crosscheck"),
            minority_interest=report.base.minority_interest,
        ),
        valuation=ValuationOut(
            pv_ufcf_sum=r.pv_ufcf_sum,
            terminal_value=r.terminal_value,
            pv_terminal_value=r.pv_terminal_value,
            enterprise_value=r.enterprise_value,
            equity_value=r.equity_value,
            tv_pct_of_ev=r.tv_pct_of_ev,
        ),
        assumptions=_assumption_list(report.derived.provenance),
        global_levers=_assumption_list(levers),
        capital_returns=_capital_returns_out(report.capital_returns),
        snapshot=_snapshot_out(report.snapshot),
        growth_cost_note=report.growth_cost_note,
        wacc_build_up=report.derived.diagnostics.get("wacc_components", {}),
        wacc_inputs=_assumption_list(report.derived.wacc_inputs),
        sensitivity=SensitivityOut(
            waccs=r.sensitivity_waccs,
            growth_rates=r.sensitivity_gs,
            grid=r.sensitivity,
            # Taken from the grid axes rather than from the assumptions, so
            # that waccs[centre_row] == centre_wacc holds exactly and a client
            # can locate the centre cell by comparison. The engine rounds its
            # axes, so the assumption's full-precision value could differ in
            # the last bits. The exact figure used is still available as the
            # `wacc` entry in `assumptions`.
            centre_wacc=r.sensitivity_waccs[centre_row],
            centre_terminal_growth=r.sensitivity_gs[centre_col],
            centre_row=centre_row,
            centre_col=centre_col,
            one_sided=r.sensitivity_one_sided,
        ),
        projection=[
            ProjectionYearOut(
                period=y.period, revenue=y.revenue,
                revenue_growth=y.revenue_growth,
                ebit=y.ebit, nopat=y.nopat,
                da=y.da, capex=y.capex, capex_pct=y.capex_pct,
                delta_nwc=y.delta_nwc, ufcf=y.ufcf,
                discount_factor=y.discount_factor, pv_ufcf=y.pv_ufcf,
            )
            for y in r.years
        ],
        growth_path=list(growth_path(report.derived.assumptions)),
        reference=ReferenceOut(
            current_roic=report.derived.diagnostics.get("current_roic"),
            wacc=report.derived.assumptions.wacc,
            terminal_net_investment=report.derived.diagnostics.get(
                "terminal_net_investment"),
            growth_decline_pattern=str(report.derived.diagnostics.get(
                "growth_decline_pattern", "linear")),
            growth_decline_fell_back=bool(report.derived.diagnostics.get(
                "growth_decline_fell_back", False)),
        ),
        warnings=report.suitability.warnings,
        warning_items=_warning_items(report),
        method_fit_warnings=report.suitability.method_fit,
    )


def _serialise_ddm(report: DDMReport) -> DDMValuationResponse:
    r = report.result
    d = report.dividends
    diagnostics = report.derived.diagnostics
    combined = {**report.derived.provenance, **report.derived.capm_inputs}
    levers = {name: combined[name] for name in GLOBAL_LEVERS if name in combined}
    # The grid is empty where the company's own case is itself inside the
    # band the perpetuity cannot speak for - reachable only by override.
    # A table of neighbours around a figure that cannot be computed is
    # worse than no table, and the app already draws none.
    has_grid = bool(r.sensitivity_costs_of_equity) and r.sensitivity_centre_row >= 0

    return DDMValuationResponse(
        snapshot=_snapshot_out(report.snapshot),
        company=_company_out(report),
        intrinsic_value_per_share=r.intrinsic_value_per_share,
        current_price=r.current_price,
        upside_downside=r.upside_downside,
        note=honesty_note(report),
        why_not_dcf=report.why_not_dcf,
        dividend_base=DividendBaseOut(
            current_annual_dividend=report.inputs.current_dividend,
            detail=diagnostics.get("current_dividend_detail", ""),
            last_regular_payment=d.last_regular_amount,
            last_regular_payment_date=d.last_regular_date.isoformat(),
            payments_per_year=d.payments_per_year,
            trailing_twelve_months=d.trailing_twelve_months,
            dividend_yield=report.inputs.current_dividend / r.current_price,
            payout_ratio=diagnostics.get("payout_ratio"),
            return_on_equity=diagnostics.get("return_on_equity"),
            sustainable_growth=diagnostics.get("sustainable_growth"),
            annual_history=[AnnualDividendOut(year=y, dividend_per_share=v)
                            for y, v in d.annual_history],
            special_dividends_excluded=[SpecialDividendOut(date=paid.isoformat(), amount=amount)
                                        for paid, amount in d.specials],
            regular_annual_dividend=d.regular_dividend,
            variable_annual_dividend=d.variable_annual_dividend,
            variable_average_years=d.variable_average_years,
            variable_dividends_included=[
                VariableDividendOut(date=paid.isoformat(), amount_paid=gross, variable_portion=net)
                for paid, gross, net in d.variable_dividends],
        ),
        valuation=DDMValuationOut(
            pv_dividends_sum=r.pv_dividends_sum,
            terminal_value=r.terminal_value,
            pv_terminal_value=r.pv_terminal_value,
            tv_pct_of_value=r.tv_pct_of_value,
        ),
        assumptions=_assumption_list(report.derived.provenance),
        global_levers=_assumption_list(levers),
        cost_of_equity_build_up=diagnostics.get("capm", {}),
        cost_of_equity_inputs=_assumption_list(report.derived.capm_inputs),
        sensitivity=(DDMSensitivityOut(
            costs_of_equity=r.sensitivity_costs_of_equity,
            growth_rates=r.sensitivity_gs,
            grid=r.sensitivity,
            centre_cost_of_equity=r.sensitivity_costs_of_equity[
                r.sensitivity_centre_row],
            centre_terminal_growth=r.sensitivity_gs[r.sensitivity_centre_col],
            centre_row=r.sensitivity_centre_row,
            centre_col=r.sensitivity_centre_col,
            one_sided=r.sensitivity_one_sided,
        ) if has_grid else None),
        projection=[
            DividendYearOut(period=y.period, dividend=y.dividend,
                            discount_factor=y.discount_factor, pv_dividend=y.pv_dividend)
            for y in r.years
        ],
        warnings=report.suitability.warnings,
        warning_items=_warning_items(report),
    )


def _not_suitable_body(report: "ValuationReport | DDMReport") -> dict:
    if isinstance(report, DDMReport):
        # Both methods were assessed, so both explanations are given: why a
        # DCF was never used, then why the dividend discount model could not
        # stand in for it.
        payload = NotSuitableResponse(
            method="ddm",
            company=_company_out(report),
            message=(
                f"No valuation method applies to {report.company_name.rstrip('.')}. "
                "As a financial company it was assessed with a dividend discount "
                "model instead of a discounted cash flow, and that model does not "
                "apply either. No intrinsic value is reported, deliberately: "
                "either model would produce a figure with no economic meaning."
            ),
            reasons=[report.why_not_dcf, *report.suitability.reasons],
            assumptions=_assumption_list(report.derived.provenance),
        )
        return payload.model_dump()

    payload = NotSuitableResponse(
        company=_company_out(report),
        message=(
            f"A standard discounted cash flow valuation isn't suitable for "
            f"{report.company_name.rstrip('.')}. No intrinsic value is reported, "
            "deliberately: the model would produce a figure with no economic meaning."
        ),
        reasons=report.suitability.reasons,
        assumptions=_assumption_list(report.derived.provenance),
        speculative_estimate_available=speculative_estimate_available(report),
        hypothetical_available=bool(getattr(report, "offer_hypothetical",
                                            False)),
        hypothetical_placeholders=(
            hypothetical_placeholders_for(report)
            if getattr(report, "offer_hypothetical", False) else None
        ),
        hypothetical_framing=(
            hypothetical_framing_for(report.suitability.codes)
            if getattr(report, "offer_hypothetical", False) else None
        ),
    )
    return payload.model_dump()


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------

class ApiError(HTTPException):
    def __init__(self, status_code: int, code: str, message: str, **extra: Any):
        super().__init__(status_code=status_code,
                         detail={"code": code, "message": message, **extra})


# ---------------------------------------------------------------------------
# The free allowance
# ---------------------------------------------------------------------------
#
# Three valuations per installation while signed out, unlimited once signed
# in. The decision lives in gate.py, the counter in usage.py and the plan in
# entitlement.py; this is the part that knows about HTTP.
#
# TWO STEPS, NOT ONE, AND THE WORK IN BETWEEN
#
#   `_valuation_gate`      a dependency, before the handler: may they?
#   `_metering_middleware` after the response: count it, if it worked
#
# Separate because a valuation that fails upstream - Yahoo throttling us, a
# company EDGAR has nothing for - must not spend one of three. Only a 200
# counts.
#
# WHY THE COUNT IS IN HEADERS AND THE REFUSAL IS IN THE BODY
#
# The remaining count is metadata about the request rather than part of the
# valuation, and putting it in the body would mean adding a field to six
# response models that have nothing to do with it. A refusal has no body of
# its own to intrude on, so it carries the full structured reason.

_usage_lock = threading.Lock()
_usage_singleton: "usage_store.UsageStore | None" = None


def _usage() -> "usage_store.UsageStore | None":
    """The counter, or None when this deploy has no Firebase project set."""
    global _usage_singleton
    project = identity.project_id()
    if not project or usage_store.disabled():
        return None
    with _usage_lock:
        if _usage_singleton is None or _usage_singleton.project != project:
            _usage_singleton = usage_store.UsageStore(project)
        return _usage_singleton


#: identity.py's categories, translated into this endpoint's vocabulary.
#: "unavailable" there means the project id is unset OR Google's key
#: endpoint could not be reached; the first is ruled out before this map
#: is consulted, so what is left is the certificates.
_IDENTITY_REASONS = {
    "no_token": "no_token",
    "unavailable": "certs_unavailable",
    "rejected": "token_invalid",
}

#: The last reason a valuation went uncounted, as a category. Never a
#: token, a uid, or an exception message: /health is public.
_last_degraded: "str | None" = None


def _note_degraded(reason: str) -> None:
    global _last_degraded
    _last_degraded = reason


def reset_metering() -> None:
    """Forget the per-address counts and the Firestore client. For tests."""
    global _usage_singleton, _last_degraded
    gating.reset()
    _last_degraded = None
    with _usage_lock:
        _usage_singleton = None


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    scheme, _, token = header.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() \
        else None


async def _ticker_of(request: Request) -> str | None:
    """Which company this request values.

    In the path for the GET routes and in the body for the POST ones.
    Reading the body here is safe: `await request.json()` caches it on the
    request, and the handler's own parsing reads the same cached copy.
    """
    from_path = request.path_params.get("ticker")
    if from_path:
        return str(from_path)
    if request.method != "POST":
        return None
    try:
        body = await request.json()
    except Exception:
        return None
    value = body.get("ticker") if isinstance(body, dict) else None
    return str(value) if value else None


async def _read_allowance(request: Request):
    """Who is asking, and how much of their allowance is left.

    READ ONLY. Nothing here counts a valuation, records an address or
    writes a marker; it consults. Both the gate and `GET /allowance` go
    through it, which is the point: a second copy of this would be a
    second answer to "how many have I got left", and the two would
    disagree on the day one of them was changed.

    Returns (entitlement, address, used, degraded, current usage doc).
    """
    who = identity.identify(request.headers.get("authorization"))
    attestation = app_check.attest(request.headers.get(app_check.HEADER))

    if app_check.enforced() and attestation is None:
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "app_check_required",
            "This request did not come from a verified copy of the app. "
            "Updating the app from the store usually fixes it.")

    allowed = entitlement.resolve(who)
    address = _client_key(request)

    used, degraded = 0, False
    store = _usage()
    current = None
    if allowed.metered:
        if store is None or not allowed.uid:
            # No counter to consult: either this deploy has no Firebase
            # project configured, or the caller could not be verified.
            # Degraded rather than refused - the per-address cap still
            # applies, so this is not an open door.
            #
            # WHICH of those it is matters enormously and is invisible
            # from outside, because the caller gets a perfectly good
            # valuation that simply was not counted. So say which, by
            # category, for /health to report.
            _note_degraded(
                "no_project_id" if identity.project_id() is None
                else "counter_disabled" if usage_store.disabled()
                else _IDENTITY_REASONS.get(
                    identity.last_failure(), "token_invalid"))
            degraded = True
        else:
            try:
                current = store.read(
                    allowed.uid, id_token=_bearer(request),
                    app_check_token=request.headers.get(app_check.HEADER))
                used = current.used(
                    allowed.window,
                    key=entitlement.window_key(allowed.window))
            except usage_store.UsageUnavailable as exc:
                log.warning("usage: %s", exc)
                _note_degraded("firestore_error")
                degraded = True

    return allowed, address, used, degraded, current


async def _valuation_gate(request: Request) -> None:
    """Refuse a caller who is out of free valuations. Otherwise say nothing.

    Attached to every /valuation route, including the Excel ones: exporting
    a company already valued today is free because its marker exists, and
    exporting one that was never valued is a valuation by any honest
    reading.
    """
    ticker = await _ticker_of(request)
    if not ticker:
        return

    allowed, address, used, degraded, current = await _read_allowance(request)
    allowance, refusal = gating.check(
        allowed, used=used, address=address, degraded=degraded)

    if refusal is not None:
        raise ApiError(status.HTTP_403_FORBIDDEN, **refusal.as_dict())

    # Handed to the middleware, which counts it if the valuation works.
    request.state.meter = {
        "ticker": ticker,
        "uid": allowed.uid,
        "plan": allowed.plan,
        "metered": allowed.metered,
        "anonymous": allowed.plan == entitlement.PLAN_ANONYMOUS,
        "id_token": _bearer(request),
        "app_check": request.headers.get(app_check.HEADER),
        "address": address,
        "allowance": allowance,
        "current": current,
        "degraded": degraded,
    }


@app.middleware("http")
async def _metering_middleware(request: Request, call_next):
    response = await call_next(request)

    meter = getattr(request.state, "meter", None)
    if not meter:
        return response

    allowance = meter["allowance"]

    if response.status_code == 200:
        if meter["anonymous"]:
            gating.record_anonymous_ip(meter["address"])

        store = _usage()
        if meter["metered"] and store is not None and meter["uid"] \
                and not meter["degraded"]:
            try:
                counted, after = store.count(
                    meter["uid"], meter["ticker"],
                    id_token=meter["id_token"],
                    app_check_token=meter["app_check"],
                    current=meter["current"])
                if counted:
                    allowance.remaining = max(
                        0, (allowance.remaining or 0) - 1)
            except usage_store.UsageUnavailable as exc:
                # The valuation has already been produced. Losing the
                # count is the cheaper failure.
                log.warning("usage: not counted (%s)", exc)
                allowance.degraded = True

    for name, value in allowance.headers().items():
        response.headers[name] = value
    return response


@app.exception_handler(RequestValidationError)
async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Give FastAPI's own 422s a `code`, so they are distinguishable from a
    suitability refusal, which shares the status."""
    return JSONResponse(
        status_code=HTTP_422_NOT_SUITABLE,
        content={"code": "validation_error", "message": "Request parameters were invalid.",
                 "errors": exc.errors()},
    )


@app.exception_handler(HTTPException)
async def _http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail
    if isinstance(detail, dict):
        return JSONResponse(status_code=exc.status_code, content=detail)
    return JSONResponse(status_code=exc.status_code,
                        content={"code": "error", "message": str(detail)})


def _snapshot_out(snapshot) -> "MarketSnapshotOut | None":
    """Carry the snapshot through, or nothing at all.

    Null fields stay null. The client renders a dash for each, which is the
    only honest thing to show where a figure does not exist.
    """
    if snapshot is None:
        return None
    return MarketSnapshotOut(
        currency=snapshot.currency,
        market_cap=snapshot.market_cap,
        pe_ratio=snapshot.pe_ratio,
        pb_ratio=snapshot.pb_ratio,
        dividend_yield=snapshot.dividend_yield,
        revenue_ttm=snapshot.revenue_ttm,
        net_margin=snapshot.net_margin,
        eps=snapshot.eps,
        current_ratio=snapshot.current_ratio,
        calculated=list(getattr(snapshot, "calculated", ()) or ()),
    )


def _run_valuation(ticker: str, overrides: dict, valuer=None) -> Any:
    """Call the analysis layer and translate its failure modes into API errors.

    `valuer` defaults to value_company for every standard endpoint, looked up
    when called rather than bound when this module loads - so the module-level
    value_company stays the one function every standard request goes through.
    Only the speculative endpoints pass value_company_speculatively.
    """
    valuer = valuer or value_company
    try:
        return valuer(ticker, overrides=overrides or None)

    except TickerNotFoundError as e:
        raise ApiError(status.HTTP_404_NOT_FOUND, "ticker_not_found", str(e)) from e

    except RateLimitedError as e:
        raise ApiError(status.HTTP_429_TOO_MANY_REQUESTS, "upstream_rate_limited",
                       str(e)) from e

    except UnsupportedListingError as e:
        # A permanent property of the listing, not a transient fault: the
        # statements and the quote are in different currencies. 422 rather
        # than 502 because retrying will never help.
        raise ApiError(HTTP_422_NOT_SUITABLE, "unsupported_listing", str(e)) from e

    except RelativeNotApplicable as e:
        raise ApiError(HTTP_422_NOT_SUITABLE, "relative_not_applicable", str(e),
                       method="relative", reasons=e.reasons,
                       standard_valuation=f"/valuation/{ticker.strip().upper()}") from e

    except SpeculativeNotApplicable as e:
        raise ApiError(HTTP_422_NOT_SUITABLE, "speculative_not_applicable", str(e),
                       method="speculative", reasons=e.reasons,
                       standard_valuation=f"/valuation/{ticker.strip().upper()}") from e

    except ValueError as e:
        # derive_assumptions rejects unknown override names.
        raise ApiError(status.HTTP_400_BAD_REQUEST, "invalid_override", str(e)) from e

    except (DataUnavailableError, MarketDataError) as e:
        # Yahoo reachable but unusable, or any other upstream failure. Nothing
        # here returns 402: that was the old FMP data source's paid-plan gate,
        # and Yahoo has no paid tier to be gated behind.
        raise ApiError(status.HTTP_502_BAD_GATEWAY, "upstream_error", str(e)) from e


def _respond(report: "ValuationReport | DDMReport") -> Any:
    if not report.suitable:
        return JSONResponse(status_code=HTTP_422_NOT_SUITABLE,
                            content=_not_suitable_body(report))
    if isinstance(report, DDMReport):
        return _serialise_ddm(report)
    return _serialise(report)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

COMMON_RESPONSES: dict = {
    404: {"model": ErrorResponse, "description": "Ticker unknown, malformed, or without statements"},
    422: {"model": NotSuitableResponse,
          "description": "No valuation method applies: a DCF isn't suitable, "
                         "or for a financial company the dividend discount model isn't either"},
    400: {"model": ErrorResponse, "description": "Unknown or invalid assumption override"},
    502: {"model": ErrorResponse, "description": "Upstream data provider failure"},
}


# The commit this process is running, resolved once at import.
#
# Render sets RENDER_GIT_COMMIT on every deploy, which is the authority in
# production. Locally there is no such variable, so git is asked - once,
# here, and never again, because /health must not touch the disk.
#
# It exists because a release whose behaviour is deliberately unchanged
# cannot be verified from outside. Version 1.0.35 fixed the growth window
# to three years, which is a no-op on the live data source by design, and
# there was no way to confirm from the outside that Render was running it.
# "The tests passed and I pushed" is not the same claim as "the deployed
# service contains the change".
_BUILD_VAR = "RENDER_GIT_COMMIT"


def _build_commit() -> str:
    configured = (os.environ.get(_BUILD_VAR) or "").strip()
    if configured:
        return configured[:40]
    try:
        import subprocess

        found = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            capture_output=True, text=True, timeout=5)
        if found.returncode == 0:
            return found.stdout.strip()[:40]
    except Exception:
        pass
    return "unknown"


BUILD_COMMIT = _build_commit()


@app.get("/allowance", tags=["meta"],
         summary="What this caller may do, without spending any of it")
async def allowance(request: Request, response: Response) -> dict:
    """The free allowance, read and not spent.

    WHY THIS EXISTS
    ---------------
    The count reached the app only on the headers of a metered response -
    which is a valuation - so the first number a reader could ever see
    was the one AFTER their first valuation. "Three free valuations" was
    stated in the welcome copy and then first shown as two, and a
    relaunch showed nothing at all until they spent another.

    READ ONLY, and that is the whole contract. It goes through the same
    `_read_allowance` the gate uses, so the number here is the number the
    gate will act on; it does not set `request.state.meter`, so the
    metering middleware never sees it and cannot count it; it records no
    address and writes no marker. Calling it a hundred times costs a
    reader nothing.

    It does NOT refuse. A caller with nothing left gets a cheerful 200
    saying zero - the refusal belongs to the thing being refused, and a
    read that 403s would make the pill unable to report the one state it
    most needs to.
    """
    allowed, _address, used, degraded, _current = await _read_allowance(request)
    entitled = gating.Allowance(
        plan=allowed.plan,
        limit=allowed.valuations,
        window=allowed.window,
        remaining=allowed.remaining(used),
        uid=allowed.uid,
        degraded=degraded,
    )
    for name, value in entitled.headers().items():
        response.headers[name] = value
    # The headers are the contract - the same ones every metered response
    # carries, read by the same client code. The body is for a human with
    # curl, and for the test that proves the two agree.
    return {
        "plan": entitled.plan,
        "window": entitled.window,
        "limit": entitled.limit,
        "remaining": entitled.remaining,
        "degraded": entitled.degraded,
    }


@app.get("/health", tags=["meta"], summary="Liveness and configuration check")
def health() -> dict:
    """
    Liveness, which data source is in use, and which build is running.

    Deliberately touches nothing: no Yahoo call, no cache read, no disk. The
    app pings this on launch to wake a sleeping free-tier instance, so it
    has to return the moment the process is up - and it must not fail when
    Yahoo is down, or Render would judge a perfectly healthy service
    unhealthy and restart it. **Keep it that way**: anything added here is
    paid for on every cold start, by a user staring at a spinner.

    `commit` is resolved once at import, not here, for exactly that reason.
    It is the thing that makes a deploy checkable: a release whose behaviour
    is unchanged on purpose cannot otherwise be told from the one before it.

    The old `fmp_key_configured` flag is gone: the backend reads Yahoo
    Finance, which needs no credentials, so there is no key to report on.

    WHY THE `accounts` BLOCK IS HERE
    --------------------------------
    Because a missing variable is invisible from outside, and twice now
    that has cost a deploy cycle to find. The free allowance degrades
    rather than breaks when it cannot attribute a caller - valuations
    keep working, the pill just never appears - so a misconfigured
    instance looks healthy from every angle except the one nobody checks.

    BOOLEANS ONLY. Never the project id, never the number, never a token.
    This endpoint is public, and "is it set" is all anybody needs to
    debug it; the values themselves would be an invitation.

    Still touches nothing: these read process environment, already in
    memory, so the cold-start cost is unchanged.
    """
    return {
        "status": "ok",
        "data_source": data_source_name(),
        "requires_api_key": requires_api_key(),
        "commit": BUILD_COMMIT,
        "accounts": {
            # Without this, every caller is unattributable and every
            # valuation comes back degraded and uncounted.
            "firebase_project_configured": identity.project_id() is not None,
            "app_check_number_configured":
                app_check.project_number() is not None,
            "app_check_enforced": app_check.enforced(),
            "usage_counter_disabled": usage_store.disabled(),
            # Why the last valuation went uncounted, if one did. A
            # category only - never a token, a uid or an error message.
            "last_degraded_reason": _last_degraded,
        },
        # The SEC refuses an automated client that does not declare a
        # contact address, so EDGAR returns nothing at all without this.
        # It is set by hand in the dashboard and is not in render.yaml,
        # which makes its absence exactly the kind of invisible
        # misconfiguration the accounts block above exists for.
        #
        # A BOOLEAN, like everything else here: the address itself is a
        # real person's and does not belong on a public endpoint. And no
        # request is made to find out - whether the SEC answers is a
        # different question from whether we are configured to ask, and
        # this endpoint is on the cold-start path.
        "sec_contact_configured": bool(public_data_contact()),
    }


class SearchResultOut(BaseModel):
    ticker: str = Field(..., examples=["AAPL"])
    name: str = Field(..., examples=["Apple Inc."])
    exchange: str = Field(..., description="Human-readable exchange", examples=["NASDAQ"])
    type: str = Field(..., description="Human-readable listing type", examples=["Equity"])


class SearchResponse(BaseModel):
    query: str
    results: list[SearchResultOut] = Field(
        ..., description="Best matches first. Empty when nothing valuable matches - "
                         "which is an answer, unlike a 429 or 502.")


@app.get(
    SEARCH_PATH,
    tags=["search"],
    summary="Find companies by ticker or name, for search-as-you-type",
    response_model=SearchResponse,
    responses={
        429: {"model": ErrorResponse,
              "description": "Too many searches from this client (`rate_limited`), or Yahoo "
                             "is throttling (`upstream_rate_limited`)"},
        502: {"model": ErrorResponse, "description": "Yahoo could not be searched just now"},
    },
)
def search(
    q: str = Query(..., min_length=1, max_length=50,
                   description="A ticker, a company name, or a near miss of either",
                   examples=["bank of am"]),
) -> SearchResponse:
    """
    Companies matching *q*, restricted to listings this API can value: common
    stock on the main US exchanges. Funds, futures, options, crypto, foreign and
    OTC listings, and preferred shares are left out, so nothing offered here is
    certain to be turned away - though a listed company can still be refused on
    its own merits, as a loss-maker is.

    Tolerant of near misses: `APPL` finds Apple, `microsft` Microsoft, and
    `BRK.B` finds `BRK-B`. At most eight results.
    """
    try:
        found = search_companies(q)
    except RateLimitedError as e:
        raise ApiError(status.HTTP_429_TOO_MANY_REQUESTS, "upstream_rate_limited", str(e)) from e
    except MarketDataError as e:
        # Includes a 404 from Yahoo's own search: that is the search endpoint
        # misbehaving, not a statement that the company does not exist.
        raise ApiError(status.HTTP_502_BAD_GATEWAY, "upstream_error",
                       "Company search is unavailable just now. You can still enter "
                       "a ticker directly.") from e

    return SearchResponse(
        query=q,
        results=[SearchResultOut(ticker=r.ticker, name=r.name,
                                 exchange=r.exchange, type=r.type) for r in found])


# The shared secret that opens the diagnostics endpoint, read from the
# environment so it never lives in the repository.
#
# UNSET MEANS DISABLED, not open. An operator who has not set this gets a 404
# from /diagnostics rather than an endpoint that quietly serves upstream
# internals to anyone who finds it. Failing closed is the only safe default:
# a missing variable is far more likely to be an oversight than a decision to
# publish, and the cost of being wrong in the other direction is a public
# probe of our data source.
DIAGNOSTICS_TOKEN = os.environ.get("DIAGNOSTICS_TOKEN", "").strip()


def _require_diagnostics_token(request: Request) -> None:
    """Let the request through only with the right token.

    Compared with compare_digest rather than ==, so the comparison cannot be
    timed to recover the token a character at a time.

    The token travels in a header rather than the query string: a URL ends up
    in server logs, browser history and Referer headers, and a secret that
    reaches any of those is no longer one.
    """
    if not DIAGNOSTICS_TOKEN:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "diagnostics_disabled",
            "Diagnostics are not enabled on this instance.")

    supplied = request.headers.get("x-diagnostics-token", "")
    if not secrets.compare_digest(supplied, DIAGNOSTICS_TOKEN):
        raise ApiError(
            status.HTTP_401_UNAUTHORIZED, "diagnostics_unauthorised",
            "A valid X-Diagnostics-Token header is required.")


@app.get("/diagnostics/upstream", tags=["meta"],
         summary="What Yahoo Finance actually returns to this server")
def upstream_diagnostics(request: Request, ticker: str = "AAPL") -> dict:
    """
    Report Yahoo's raw response to *this* machine.

    Exists because "is Yahoo blocking the server?" cannot be answered from a
    laptop - the whole question is what happens from the deployed IP. Returns
    the symbol-probe verdict and whether a profile actually came back, so a
    block is distinguishable from a genuinely unknown ticker without reading
    server logs.

    Behind a token. The original note here said it disclosed nothing
    sensitive, and in the narrow sense that was true - there are no
    credentials to leak. But it does report the shape of our upstream
    plumbing, including the status codes and response fragments Yahoo
    returns to this IP, and it will fetch any symbol a caller names. That is
    a free probe of someone else's service wearing our address, and it is
    worth more to an attacker than it is to the public.
    """
    _require_diagnostics_token(request)

    from market_data import fetch_financials, probe_symbol

    verdict, detail = probe_symbol(ticker)

    profile_ok, profile_detail = False, ""
    try:
        financials = fetch_financials(ticker)
        profile_ok = True
        profile_detail = (f"{financials.profile.get('companyName')}, "
                          f"{len(financials.income)} year(s) of statements")
    except Exception as e:
        profile_detail = f"{type(e).__name__}: {e}"

    from market_data import endpoint_report

    return {
        "ticker": ticker.upper(),
        "symbol_probe": {"verdict": verdict, "detail": detail},
        "endpoints": endpoint_report(ticker),
        "full_fetch": {"succeeded": profile_ok, "detail": profile_detail},
        "interpretation": {
            "found+succeeded": "Yahoo is serving this server normally.",
            "found+failed": "Yahoo knows the symbol but withheld the data - throttling.",
            "blocked": "Yahoo is refusing this server's requests outright.",
            "absent": "Yahoo answered normally: the symbol genuinely does not exist.",
        }.get(verdict if verdict != "found"
              else f"found+{'succeeded' if profile_ok else 'failed'}",
              "Yahoo could not be reached."),
    }


@app.get("/assumptions", tags=["meta"], summary="Overridable assumption names")
def overridable_assumptions() -> dict:
    """The names accepted in `overrides`, for building sliders against."""
    return {
        "assumptions": list(ASSUMPTION_OVERRIDES),
        "wacc_inputs": list(WACC_INPUT_OVERRIDES),
        "ddm_assumptions": list(DDM_OVERRIDES),
        "cost_of_equity_inputs": list(COST_OF_EQUITY_INPUT_OVERRIDES),
        # Accepted only by the opt-in speculative endpoints.
        "speculative_assumptions": list(SPECULATIVE_ASSUMPTION_NAMES),
        "speculative_discount_inputs": list(DISCOUNT_INPUT_NAMES),
        "global_levers": list(GLOBAL_LEVERS),
        "note": "All rates are decimals: 0.09 means 9%. Which set applies "
                "depends on the `method` a valuation returns.",
    }


@app.get(
    "/valuation/{ticker}",
    dependencies=[Depends(_valuation_gate)],
    tags=["valuation"],
    summary="Value a company using assumptions derived from its own filings",
    response_model=ValuationResult,
    responses=COMMON_RESPONSES,
)
def get_valuation(
    ticker: str = Path(..., min_length=1, max_length=12, examples=["AAPL"]),
) -> Any:
    """
    Value *ticker* with no overrides - every assumption derived or defaulted.

    Try `AAPL` for a normal valuation and `RIVN` for the suitability refusal.
    """
    report = _run_valuation(ticker, {})
    return _respond(report)


@app.get(
    "/watchlist",
    tags=["valuation"],
    summary="Value several companies at once, sharing the day's computation",
    response_model=WatchlistResponse,
    responses={
        400: {"model": ErrorResponse, "description": "No tickers given"},
    },
)
def get_watchlist(
    tickers: str = Query(
        ..., min_length=1, max_length=400,
        description="Comma-separated, e.g. NVDA,KO,AMZN. Case and spacing "
                    "are forgiven; duplicates are dropped; order is kept.",
        examples=["NVDA,KO,AMZN"]),
) -> Any:
    """Each company's derived valuation and its current price.

    The expensive half of a row - the discounted cash flow - is computed
    once per ticker per trading day and shared with every caller, because a
    DCF is built from filings that change quarterly and is not a tape. The
    price beside it is never cached beyond the market's own clock. The
    upside is recomputed from the pair, so a row is internally consistent
    even though its two figures came from different moments.

    No overrides: this is the derived model for every company. A saved
    valuation with its own assumptions is a different request.
    """
    wanted = watchlist_cache.normalise(tickers.split(","))
    if not wanted:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "no_tickers",
                       "Give at least one ticker, comma separated.")
    rows = watchlist_cache.rows_for(wanted, valuer=value_company)
    return WatchlistResponse(
        rows=[WatchlistRowOut(**vars(row)) for row in rows],
        max_tickers=watchlist_cache.MAX_TICKERS,
    )


XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

EXCEL_RESPONSES: dict = {
    200: {
        "content": {XLSX_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}},
        "description": "An .xlsx DCF model built from live Excel formulas",
    },
    **COMMON_RESPONSES,
}


def _xlsx(payload: bytes, filename: str) -> Response:
    """Send *payload* as a downloadable workbook."""
    return Response(
        content=payload,
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": 'attachment; filename="' + filename + '"',
            "Content-Length": str(len(payload)),
        },
    )


def _excel_response(report: ValuationReport) -> Any:
    """Serialise *report* as a downloadable workbook, or the refusal response.

    The suitability check happens before any workbook is built: handing back a
    spreadsheet for a company the guard refused would produce precisely the
    artefact the guard exists to prevent, and a file outlives the API response
    that carried it.
    """
    if not report.suitable:
        return JSONResponse(status_code=HTTP_422_NOT_SUITABLE,
                            content=_not_suitable_body(report))

    if isinstance(report, DDMReport):
        # Valued on its dividends, so it gets the dividend model's own
        # workbook rather than a DCF one. The two are built by separate
        # modules: they share conventions, not a row of layout.
        ddm_payload = ddm_workbook_bytes(report)
        return Response(
            content=ddm_payload,
            media_type=XLSX_MEDIA_TYPE,
            headers={
                "Content-Disposition":
                    'attachment; filename="' + ddm_filename_for(report) + '"',
                "Content-Length": str(len(ddm_payload)),
            },
        )

    payload = workbook_bytes(report)
    return Response(
        content=payload,
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{filename_for(report)}"',
            "Content-Length": str(len(payload)),
        },
    )


@app.get(
    "/valuation/{ticker}/excel",
    dependencies=[Depends(_valuation_gate)],
    tags=["excel"],
    summary="Download an .xlsx DCF model for a company",
    response_class=Response,
    responses=EXCEL_RESPONSES,
)
def get_valuation_excel(
    ticker: str = Path(..., min_length=1, max_length=12, examples=["AAPL"]),
) -> Any:
    """
    Build a downloadable DCF workbook for *ticker*.

    The file mirrors the structure of the reference model: assumptions, the
    revenue projection, the UFCF build, discounting, a Gordon-growth terminal
    value, the equity bridge, and a sensitivity grid. Only the assumption and
    base-year cells hold literal numbers - everything else is a live formula,
    so editing an assumption recalculates the whole model in Excel.

    Companies the suitability guard refuses return 422 rather than a workbook.
    """
    report = _run_valuation(ticker, {})
    return _excel_response(report)


@app.post(
    "/valuation/excel",
    dependencies=[Depends(_valuation_gate)],
    tags=["excel"],
    summary="Download an .xlsx DCF model with adjusted assumptions",
    response_class=Response,
    responses=EXCEL_RESPONSES,
)
def post_valuation_excel(request: ValuationRequest) -> Any:
    """As above, but with the supplied assumption overrides baked into the
    workbook's editable input cells."""
    report = _run_valuation(request.ticker, request.overrides.as_dict())
    return _excel_response(report)


@app.post(
    "/valuation",
    dependencies=[Depends(_valuation_gate)],
    tags=["valuation"],
    summary="Value a company with adjusted assumptions",
    response_model=ValuationResult,
    responses=COMMON_RESPONSES,
)
def post_valuation(request: ValuationRequest) -> Any:
    """
    Value a company, overriding any assumptions supplied.

    Intended for the app's sliders: send only the assumptions the user has
    moved. Everything omitted keeps its derived or default value, and the
    `source` label on each returned assumption reflects which is which.
    """
    report = _run_valuation(request.ticker, request.overrides.as_dict())
    return _respond(report)


# ---------------------------------------------------------------------------
# Speculative estimates - opt-in only
# ---------------------------------------------------------------------------

def _serialise_speculative(report: SpeculativeReport) -> SpeculativeValuationResponse:
    r = report.result
    d = report.derived.diagnostics
    inputs = report.derived.inputs
    centre = len(r.sensitivity_margins) // 2

    return SpeculativeValuationResponse(
        disclaimer_headline=SPECULATIVE_HEADLINE,
        disclaimer=speculative_disclaimer(report),
        company=_company_out(report),
        speculative_value_per_share=r.value_per_share,
        current_price=r.current_price,
        estimate_vs_price=r.estimate_vs_price,
        why_standard_valuation_refused=report.why_standard_refused,
        starting_point=SpeculativeStartOut(
            fiscal_year=d["fiscal_year"],
            revenue=inputs.revenue,
            operating_margin=d["operating_margin"],
            gross_margin=d["gross_margin"],
            latest_revenue_growth=d["latest_revenue_growth"],
            revenue_cagr=d["revenue_cagr"],
            cash=inputs.cash,
            total_debt=inputs.total_debt,
            shares=inputs.shares,
            history=[RevenueHistoryOut(fiscal_year=year, revenue=revenue / 1e6,
                                       operating_margin=om, gross_margin=gm)
                     for year, revenue, om, gm in d["revenue_history"]],
        ),
        path_to_profitability=[
            PathYearOut(period=y.period, revenue=y.revenue, operating_margin=y.operating_margin,
                        ebit=y.ebit, ufcf=y.ufcf, discount_factor=y.discount_factor,
                        pv_ufcf=y.pv_ufcf)
            for y in r.path
        ],
        valuation=SpeculativeValuationOut(
            pv_path_sum=r.pv_path_sum,
            cumulative_cash_burn=r.cumulative_cash_burn,
            revenue_at_profitability=r.revenue_at_profitability,
            value_at_profitability=r.value_at_profitability,
            pv_value_at_profitability=r.pv_value_at_profitability,
            enterprise_value=r.enterprise_value,
            equity_value=r.equity_value,
            share_from_after_profitability=r.share_from_after_profitability,
        ),
        assumptions=_assumption_list(report.derived.provenance),
        wacc_inputs=_assumption_list(report.derived.wacc_inputs),
        sensitivity=SpeculativeSensitivityOut(
            target_operating_margins=r.sensitivity_margins,
            years_to_profitability=r.sensitivity_years,
            grid=r.sensitivity,
            centre_row=centre,
            centre_col=centre,
        ),
        warnings=report.suitability.warnings,
    )


def _respond_speculative(report: SpeculativeReport) -> Any:
    if not report.suitable:
        # Both refusals are given: why the standard valuation declined, and
        # why even a speculative path to profitability could not stand in.
        body = SpeculativeNotSuitableResponse(
            method="speculative",
            hypothetical_available=hypothetical_available(report),
            hypothetical_placeholders=(
                {
                    "revenue_growth": NEUTRAL_REVENUE_GROWTH,
                    "target_operating_margin": NEUTRAL_TARGET_MARGIN,
                    "years_to_target": float(NEUTRAL_YEARS_TO_TARGET),
                    # Growth and margin start neutral on this route, because
                    # the turnaround is the reader's to assume. Investment
                    # does not: there is no neutral rate of capital
                    # spending, and a constant here would be the engine's
                    # old 5% substitution wearing a different hat. It starts
                    # at what the company actually spends.
                    "capex_pct": report.derived.diagnostics.get(
                        "current_capex_pct", 0.0),
                }
                if hypothetical_available(report) else None
            ),
            company=_company_out(report),
            message=(
                f"No speculative estimate is produced for {report.company_name.rstrip('.')}. "
                "It was refused a standard valuation because it loses money, and even a "
                "projected path to profitability does not apply to it. No figure is "
                "reported, deliberately."
            ),
            reasons=[*report.why_standard_refused, *report.suitability.reasons],
            assumptions=_assumption_list(report.derived.provenance),
        )
        return JSONResponse(status_code=HTTP_422_NOT_SUITABLE, content=body.model_dump())
    return _serialise_speculative(report)


SPECULATIVE_RESPONSES: dict = {
    404: {"model": ErrorResponse, "description": "Ticker unknown, malformed, or without statements"},
    400: {"model": ErrorResponse, "description": "Unknown or invalid assumption override"},
    422: {"model": NotSuitableResponse,
          "description": "No estimate: not offered for this company (code "
                         "speculative_not_applicable), or even a path to profitability "
                         "does not apply (code not_suitable)"},
    502: {"model": ErrorResponse, "description": "Upstream data provider failure"},
}


@app.get(
    "/valuation/{ticker}/speculative",
    dependencies=[Depends(_valuation_gate)],
    tags=["speculative (opt-in)"],
    summary="OPT-IN: a speculative path-to-profitability estimate for a loss-making "
            "company. NOT a valuation.",
    response_model=SpeculativeValuationResponse,
    responses=SPECULATIVE_RESPONSES,
)
def get_speculative_estimate(
    ticker: str = Path(..., min_length=1, max_length=12, examples=["RIVN"]),
) -> Any:
    """
    Speculatively estimate a loss-making company that /valuation refuses.

    **This is not a valuation.** It assumes the company grows revenue, reaches
    a target operating margin after a number of years, survives and funds its
    losses until then, and then performs like a mature business - none of
    which has happened. The response's `disclaimer` must be shown before the
    figure. Offered only for companies refused as loss-making; any company a
    standard valuation applies to is refused here.
    """
    report = _run_valuation(ticker, {}, valuer=value_company_speculatively)
    return _respond_speculative(report)


@app.post(
    "/valuation/speculative",
    dependencies=[Depends(_valuation_gate)],
    tags=["speculative (opt-in)"],
    summary="OPT-IN: a speculative estimate with adjusted assumptions. NOT a valuation.",
    response_model=SpeculativeValuationResponse,
    responses=SPECULATIVE_RESPONSES,
)
def post_speculative_estimate(request: SpeculativeRequest) -> Any:
    """As above, with any speculative assumption overridden."""
    report = _run_valuation(request.ticker, request.overrides.as_dict(),
                            valuer=value_company_speculatively)
    return _respond_speculative(report)


# ---------------------------------------------------------------------------
# Relative valuation - a market-based second opinion, beside the intrinsic value
# ---------------------------------------------------------------------------

def _intrinsic_summary(report: "ValuationReport | DDMReport") -> IntrinsicSummaryOut:
    r = report.result
    return IntrinsicSummaryOut(
        method=report.method,
        intrinsic_value_per_share=r.intrinsic_value_per_share,
        current_price=r.current_price,
        upside_downside=r.upside_downside,
        note=honesty_note(report),
        full_valuation=f"/valuation/{report.ticker}",
    )


def _peer_selection_out(report: RelativeReport) -> PeerSelectionOut:
    return PeerSelectionOut(
        mode=report.selection_mode,
        rule=report.selection_rule,
        note=getattr(report, "selection_note", None),
        peers=[PeerOut(ticker=p.ticker, name=p.name, industry=p.industry,
                       provenance=p.provenance, detail=p.detail) for p in report.peers],
        excluded=[ExcludedPeerOut(ticker=e.ticker, name=e.name, reason=e.reason)
                  for e in report.excluded],
    )


def _figures_out(figures) -> MarketFiguresOut:
    return MarketFiguresOut(
        as_of=figures.as_of, trading_currency=figures.trading_currency,
        reporting_currency=figures.reporting_currency, price=figures.price,
        market_cap=figures.market_cap, enterprise_value=figures.enterprise_value,
        revenue=figures.revenue, ebitda=figures.ebitda, net_income=figures.net_income,
        total_debt=figures.total_debt, cash=figures.cash, shares=figures.shares,
        common_equity=figures.common_equity)


def _multiples_out(result, show_implied: bool = True) -> list[MultipleOut]:
    """
    The comparison, multiple by multiple.

    With `show_implied` false the per-multiple implied values are withheld.
    That is the case where too few multiples applied to stand behind a figure,
    and repeating one inside the table would be the same fragile number in a
    different place.
    """
    return [
        MultipleOut(
            name=m.name, label=m.label, applicable=m.applicable,
            company_value=m.company_value, company_reason=m.company_reason,
            peer_median=m.peer_median, peer_count=m.peer_count,
            premium_to_median=m.premium_to_median,
            implied_value_per_share=m.implied_value_per_share if show_implied else None,
            reason=m.reason,
            peers=[PeerMultipleOut(ticker=p.ticker, value=p.value,
                                   excluded_reason=p.excluded_reason) for p in m.peers])
        for m in result.multiples
    ]


def _serialise_relative(report: RelativeReport) -> RelativeValuationResponse:
    r = report.result
    figures = report.company_figures
    return RelativeValuationResponse(
        company=_company_out(report),
        intrinsic_valuation=_intrinsic_summary(report.intrinsic),
        relative_valuation=RelativeBlockOut(
            framing=RELATIVE_FRAMING,
            note=relative_note(report),
            peer_selection=_peer_selection_out(report),
            company_figures=_figures_out(figures),
            multiples=_multiples_out(r),
            relative_value_per_share=RelativeValueOut(
                central=r.central_value_per_share, low=r.low_value_per_share,
                high=r.high_value_per_share,
                multiples_applied=[m.label for m in r.multiples if m.applicable]),
            current_price=r.current_price,
            relative_value_vs_price=r.central_vs_price,
            comparison_with_intrinsic=RelativeComparisonOut(**relative_comparison(report)),
            warnings=report.suitability.warnings,
        ),
    )


def _respond_relative(report: RelativeReport) -> Any:
    if not report.suitable:
        measured = report.measured
        # Unstripped: the name sits mid-sentence, before a colon.
        message = (f"No relative valuation is produced for {report.company_name}: a comparison "
                   "with peers could not be made meaningfully, so no market-based figure is "
                   "offered. The intrinsic valuation is unaffected and included here.")
        if measured is not None:
            message += (" The multiples that could be computed are included as information, "
                        "without a value drawn from them.")
        body = RelativeNotSuitableResponse(
            company=_company_out(report),
            message=message,
            reasons=report.suitability.reasons,
            peer_selection=_peer_selection_out(report),
            intrinsic_valuation=_intrinsic_summary(report.intrinsic),
            company_figures=_figures_out(report.company_figures) if measured else None,
            multiples=_multiples_out(measured, show_implied=False) if measured else [],
        )
        return JSONResponse(status_code=HTTP_422_NOT_SUITABLE, content=body.model_dump())
    return _serialise_relative(report)


RELATIVE_RESPONSES: dict = {
    404: {"model": ErrorResponse, "description": "Ticker unknown, malformed, or without statements"},
    400: {"model": ErrorResponse, "description": "Malformed or oversized peer list"},
    422: {"model": RelativeNotSuitableResponse,
          "description": "No relative figure: nothing to sit beside (code "
                         "relative_not_applicable), or peers and multiples cannot support "
                         "one (code not_suitable)"},
    429: {"model": ErrorResponse, "description": "The data source is throttling; peers could not be fetched"},
    502: {"model": ErrorResponse, "description": "Upstream data provider failure"},
}


def _serialise_hypothetical(report: Any) -> HypotheticalResponse:
    r, d = report.result, report.derived.diagnostics
    inputs = report.derived.inputs
    centre = len(r.sensitivity_margins) // 2

    return HypotheticalResponse(
        framing=report.framing,
        disclaimer_headline=HYPOTHETICAL_HEADLINE,
        disclaimer=hypothetical_disclaimer(report),
        company=_company_out(report),
        hypothetical_value_per_share=r.value_per_share,
        current_price=r.current_price,
        your_assumptions=HypotheticalAssumptionsOut(
            revenue_growth=report.user.revenue_growth,
            target_operating_margin=report.user.target_operating_margin,
            years_to_target=report.user.years_to_target,
            # The rate actually used, which is the company's own where the
            # caller supplied none - so a client reading this back always
            # sees a real figure rather than a null it has to interpret.
            capex_pct=report.capex_pct,
        ),
        reality=[RealityContrastOut(name=c.name, label=c.label, assumed=c.assumed,
                                    actual=c.actual, statement=c.statement,
                                    contradicts=c.contradicts)
                 for c in report.reality],
        why_standard_valuation_refused=report.why_standard_refused,
        why_speculative_estimate_refused=report.why_speculative_refused,
        starting_point=SpeculativeStartOut(
            fiscal_year=d["fiscal_year"],
            revenue=inputs.revenue,
            operating_margin=d["operating_margin"],
            gross_margin=d["gross_margin"],
            latest_revenue_growth=d["latest_revenue_growth"],
            revenue_cagr=d["revenue_cagr"],
            cash=inputs.cash,
            total_debt=inputs.total_debt,
            shares=inputs.shares,
            history=[RevenueHistoryOut(fiscal_year=year, revenue=revenue / 1e6,
                                       operating_margin=om, gross_margin=gm)
                     for year, revenue, om, gm in d["revenue_history"]],
        ),
        path=[PathYearOut(period=y.period, revenue=y.revenue,
                          operating_margin=y.operating_margin, ebit=y.ebit, ufcf=y.ufcf,
                          discount_factor=y.discount_factor, pv_ufcf=y.pv_ufcf)
              for y in r.path],
        valuation=SpeculativeValuationOut(
            pv_path_sum=r.pv_path_sum,
            cumulative_cash_burn=r.cumulative_cash_burn,
            revenue_at_profitability=r.revenue_at_profitability,
            value_at_profitability=r.value_at_profitability,
            pv_value_at_profitability=r.pv_value_at_profitability,
            enterprise_value=r.enterprise_value,
            equity_value=r.equity_value,
            share_from_after_profitability=r.share_from_after_profitability,
        ),
        assumptions=_assumption_list(report.derived.provenance),
        wacc_inputs=_assumption_list(report.derived.wacc_inputs),
        sensitivity=SpeculativeSensitivityOut(
            target_operating_margins=r.sensitivity_margins,
            years_to_profitability=r.sensitivity_years,
            grid=r.sensitivity,
            centre_row=centre,
            centre_col=centre,
        ),
        warnings=report.warnings,
    )


@app.get(
    "/valuation/{ticker}/hypothetical",
    dependencies=[Depends(_valuation_gate)],
    tags=["speculative (opt-in)"],
    summary="OPT-IN: arithmetic on the CALLER'S OWN assumptions for a company even a "
            "speculative estimate refuses. NOT a valuation.",
    response_model=HypotheticalResponse,
    responses={
        404: {"model": ErrorResponse,
              "description": "Ticker unknown, malformed, or without statements"},
        422: {"model": ErrorResponse,
              "description": "code 'hypothetical_not_applicable' (the company is not one this "
                             "is offered for), 'hypothetical_incomplete' (no profit assumed "
                             "yet), or 'hypothetical_out_of_bounds'"},
        429: {"model": ErrorResponse, "description": "Rate limited"},
        502: {"model": ErrorResponse, "description": "Upstream data provider unavailable"},
    },
)
def get_hypothetical(
    ticker: Annotated[str, Path(min_length=1, max_length=12, examples=["INTC"])],
    revenue_growth: Annotated[float, Query(
        ge=REVENUE_GROWTH_BOUNDS[0], le=REVENUE_GROWTH_BOUNDS[1],
        description="Assumed annual revenue growth, as a fraction. REQUIRED: nothing is "
                    "defaulted, because the assumption must be the caller's own.")],
    target_operating_margin: Annotated[float, Query(
        ge=TARGET_MARGIN_BOUNDS[0], le=TARGET_MARGIN_BOUNDS[1],
        description="Assumed operating margin once mature, as a fraction. REQUIRED.")],
    years_to_target: Annotated[int, Query(
        ge=YEARS_TO_TARGET_BOUNDS[0], le=YEARS_TO_TARGET_BOUNDS[1],
        description="Years to reach that margin. REQUIRED.")],
    capex_pct: Annotated[float | None, Query(
        ge=CAPEX_PCT_BOUNDS[0], le=CAPEX_PCT_BOUNDS[1],
        description="Assumed capital investment as a share of revenue once mature. "
                    "Optional, and omitting it means the company's OWN current rate - "
                    "its figure, not a convention. It is not REQUIRED like the others "
                    "because there is an honest answer when the caller says nothing, "
                    "which is not true of growth or margin.")] = None,
) -> Any:
    """
    The last opt-in, for a company whose own figures support no projection.

    Every driver here is supplied by the caller and none is derived, so the
    response is arithmetic on their beliefs rather than a reading of the
    company. It carries the company's actual figures beside each assumption so
    the contradiction is visible, and the strongest disclaimer in the API.
    """
    try:
        report = _run_valuation(
            ticker, {},
            valuer=lambda t, overrides: value_company_hypothetically(
                t, UserAssumptions(revenue_growth=revenue_growth,
                                   target_operating_margin=target_operating_margin,
                                   years_to_target=years_to_target,
                                   capex_pct=capex_pct)))
    except HypotheticalRefused as e:
        raise ApiError(HTTP_422_NOT_SUITABLE, e.code, str(e),
                       method="hypothetical", reasons=e.reasons) from e
    return _serialise_hypothetical(report)


@app.get(
    "/valuation/{ticker}/speculative/excel",
    dependencies=[Depends(_valuation_gate)],
    tags=["speculative (opt-in)"],
    summary="OPT-IN: the speculative estimate as a workbook. NOT a valuation.",
    responses={200: {"content": {XLSX_MEDIA_TYPE: {"schema": {"type": "string",
                                                              "format": "binary"}}},
                     "description": "An .xlsx path-to-profitability projection"}},
)
def get_speculative_excel(
    ticker: str = Path(..., min_length=1, max_length=12, examples=["RIVN"]),
) -> Any:
    """
    The speculative estimate as a spreadsheet.

    The file carries the refusal with it: a banner across the top saying it is
    not a valuation, the figure labelled a speculative estimate rather than
    intrinsic value, no upside against the market price, and the disclaimer
    written out in full. A download outlives the screen that explained it.
    """
    report = _run_valuation(ticker, {}, valuer=value_company_speculatively)
    if report.result is None:
        # Declined exactly as the screen declines, with both refusals given:
        # the generic body would describe a valuation that was never attempted.
        return _respond_speculative(report)
    return _xlsx(speculative_workbook_bytes(report), speculative_filename_for(report))


@app.get(
    "/valuation/{ticker}/hypothetical/excel",
    dependencies=[Depends(_valuation_gate)],
    tags=["speculative (opt-in)"],
    summary="OPT-IN: the user-built hypothetical as a workbook. NOT a valuation.",
    responses={200: {"content": {XLSX_MEDIA_TYPE: {"schema": {"type": "string",
                                                              "format": "binary"}}},
                     "description": "An .xlsx projection on the caller's own assumptions"}},
)
def get_hypothetical_excel(
    ticker: Annotated[str, Path(min_length=1, max_length=12, examples=["INTC"])],
    revenue_growth: Annotated[float, Query(
        ge=REVENUE_GROWTH_BOUNDS[0], le=REVENUE_GROWTH_BOUNDS[1],
        description="Assumed annual revenue growth, as a fraction. REQUIRED.")],
    target_operating_margin: Annotated[float, Query(
        ge=TARGET_MARGIN_BOUNDS[0], le=TARGET_MARGIN_BOUNDS[1],
        description="Assumed operating margin once mature, as a fraction. REQUIRED.")],
    years_to_target: Annotated[int, Query(
        ge=YEARS_TO_TARGET_BOUNDS[0], le=YEARS_TO_TARGET_BOUNDS[1],
        description="Years to reach that margin. REQUIRED.")],
    capex_pct: Annotated[float | None, Query(
        ge=CAPEX_PCT_BOUNDS[0], le=CAPEX_PCT_BOUNDS[1],
        description="Assumed capital investment as a share of revenue once mature. "
                    "Optional, and omitting it means the company's OWN current rate - "
                    "its figure, not a convention. It is not REQUIRED like the others "
                    "because there is an honest answer when the caller says nothing, "
                    "which is not true of growth or margin.")] = None,
) -> Any:
    """
    The user-built hypothetical as a spreadsheet.

    Carries the strongest framing of any file this API produces: the banner
    says the assumptions came from the caller, and the sheet sets each one
    beside what the company actually reports, marking the ones its own
    filings contradict.
    """
    try:
        report = _run_valuation(
            ticker, {},
            valuer=lambda t, overrides: value_company_hypothetically(
                t, UserAssumptions(revenue_growth=revenue_growth,
                                   target_operating_margin=target_operating_margin,
                                   years_to_target=years_to_target,
                                   capex_pct=capex_pct)))
    except HypotheticalRefused as e:
        raise ApiError(HTTP_422_NOT_SUITABLE, e.code, str(e),
                       method="hypothetical", reasons=e.reasons) from e
    return _xlsx(hypothetical_workbook_bytes(report),
                 hypothetical_filename_for(report))


@app.get(
    "/valuation/{ticker}/relative/excel",
    dependencies=[Depends(_valuation_gate)],
    tags=["relative (market-based)"],
    summary="The relative peer comparison as a workbook",
    responses={200: {"content": {XLSX_MEDIA_TYPE: {"schema": {"type": "string",
                                                              "format": "binary"}}},
                     "description": "An .xlsx peer-multiples comparison"}},
)
def get_relative_excel(
    ticker: str = Path(..., min_length=1, max_length=12, examples=["JPM"]),
) -> Any:
    """
    The relative view as a spreadsheet: a comparison table, not a model.

    Declines where the screen declines. A relative view that could not be
    computed has no figure to export, and a sheet laid out like a valuation
    with the number missing invites the reader to supply one.
    """
    report = _run_valuation(ticker, {},
                            valuer=lambda t, overrides=None: value_company_relatively(t))
    return _relative_workbook_response(report)


@app.post(
    "/valuation/relative/excel",
    dependencies=[Depends(_valuation_gate)],
    tags=["relative (market-based)"],
    summary="The relative comparison as a workbook, with the peer group edited",
    responses={200: {"content": {XLSX_MEDIA_TYPE: {"schema": {"type": "string",
                                                              "format": "binary"}}},
                     "description": "An .xlsx peer-multiples comparison"}},
)
def post_relative_excel(request: RelativeRequest) -> Any:
    """
    The same workbook, built from the peer group the user is actually looking at.

    A comparison is only as good as who it compares against, and the peer
    group is the one thing the screen lets you change. Without this the
    workbook was always built from the automatic selection, so a company whose
    automatic peers are too few to compare - Seagate finds two - refused the
    export even while a perfectly good figure, computed from peers the user
    added, was on the screen it was exporting.
    """
    report = _run_valuation(
        request.ticker, {},
        valuer=lambda t, overrides=None: value_company_relatively(
            t, peers=request.peers, add_peers=request.add_peers,
            remove_peers=request.remove_peers))
    return _relative_workbook_response(report)


def _relative_workbook_response(report) -> Any:
    """Shared by both: the workbook, or the view's own refusal.

    A relative view that could not be computed has no figure to export, and a
    sheet laid out like a valuation with the number missing invites the reader
    to supply one. The relative refusal names the peers it did find and why
    the rest were excluded; the generic one assumes a report with derived
    assumptions, which a relative report has not got.
    """
    if report.result is None:
        return _respond_relative(report)
    return _xlsx(relative_workbook_bytes(report), relative_filename_for(report))


@app.get(
    "/valuation/{ticker}/relative",
    dependencies=[Depends(_valuation_gate)],
    tags=["relative (market-based)"],
    summary="How the market prices similar companies right now: a relative second opinion "
            "from peer multiples, beside the intrinsic value",
    response_model=RelativeValuationResponse,
    responses=RELATIVE_RESPONSES,
)
def get_relative_valuation(
    ticker: str = Path(..., min_length=1, max_length=12, examples=["JPM"]),
) -> Any:
    """
    A relative, market-based view beside the company's intrinsic valuation.

    Peers are selected automatically - companies in the same industry that
    Yahoo Finance users also watch alongside this one - and every peer is named,
    as is every candidate excluded and why. **It is not an intrinsic valuation**:
    it inherits whatever mispricing the market applies to the whole group.
    """
    report = _run_valuation(ticker, {},
                            valuer=lambda t, overrides=None: value_company_relatively(t))
    return _respond_relative(report)


@app.post(
    "/valuation/relative",
    dependencies=[Depends(_valuation_gate)],
    tags=["relative (market-based)"],
    summary="A relative second opinion with the peer group replaced or edited",
    response_model=RelativeValuationResponse,
    responses=RELATIVE_RESPONSES,
)
def post_relative_valuation(request: RelativeRequest) -> Any:
    """As above, with `peers` replacing the automatic group, or `add_peers` and
    `remove_peers` editing it. Peer selection is the most subjective input here."""
    report = _run_valuation(
        request.ticker, {},
        valuer=lambda t, overrides=None: value_company_relatively(
            t, peers=request.peers, add_peers=request.add_peers,
            remove_peers=request.remove_peers))
    return _respond_relative(report)
