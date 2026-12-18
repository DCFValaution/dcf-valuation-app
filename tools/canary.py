"""Value two companies on production and check the answers are sane.

WHY THIS EXISTS
---------------
On 2 December 2026 production had been serving inflated valuations for
several days and nothing had noticed. The profile feed stopped carrying
a market cap, the annual statements stopped carrying a share count, the
equity value came out zero, the capital-structure weights collapsed to
0% equity against 100% debt, and WACC became the after-tax cost of debt:
2.94% for Apple against a cost of equity of 9.66%. Ten years of cash
flow discounted at a third of the right rate. Microsoft came out at
$1,134 against a $475 price.

Every signal was there. All of it was in numbers nobody reads.

So this reads them. It is not a test of the model - the suite does that,
and did, and passed throughout - it is a test of the model against the
data production is actually served, which is the thing that changed.

WHAT IT DELIBERATELY DOES NOT DO
--------------------------------
No secrets, no token, no account. It calls the same public endpoint any
reader calls and checks the published figures. If it ever needs a
credential, something has gone wrong with its design rather than with
production.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import date

import os
sys.path.insert(0, os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))

import assumptions as A

DEFAULT_BASE = "https://dcf-valuation-api.onrender.com"

# Two is enough. Both are large, liquid, profitable and valued by the
# standard path, so anything that refuses them is either a real outage or
# a change worth looking at by hand.
TICKERS = ("AAPL", "MSFT")

# Render's free instance sleeps, and waking it has been measured at 19.4
# seconds. A cold start is not an alarm, so the timeout is long and one
# retry is allowed before anything is reported.
TIMEOUT_SECONDS = 120
RETRIES = 1

# --- The bands --------------------------------------------------------
#
# Wide on purpose. This is not a view about what these companies are
# worth - that is the model's job and it is allowed to disagree with the
# market. Each band is set where the only plausible explanation for
# crossing it is broken input data.

MIN_EQUITY_WEIGHT = 0.50     # was 0.000 throughout the outage
WACC_BAND = (0.05, 0.15)     # was 0.0294
VALUE_VS_PRICE = (0.2, 5.0)  # Microsoft was 2.4x its price
TERMINAL_GROWTH_MARGIN = 0.03

# The cap is `WACC - 3pp` and companies sit exactly on it - Coca-Cola did
# on the day this was written, at 3.78% against a WACC of 6.78%. A strict
# comparison would report that as a failure every day, so the assertion
# allows a basis point of arithmetic slack.
GROWTH_TOLERANCE = 0.0001


class Failure(Exception):
    """One assertion, phrased for somebody reading an issue at 7am."""


def fetch(base: str, ticker: str) -> dict:
    url = f"{base}/valuation/{ticker}"
    last: Exception | None = None
    for attempt in range(RETRIES + 1):
        try:
            with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            # A refusal is a 422 with a body worth reading, not a
            # transport failure.
            if e.code == 422:
                return json.loads(e.read().decode("utf-8"))
            last = e
        except Exception as e:                      # noqa: BLE001
            last = e
        if attempt < RETRIES:
            print(f"  {ticker}: {last!r} - retrying once")
    raise Failure(f"{ticker}: could not be valued at all ({last!r})")


def check(ticker: str, body: dict) -> list[str]:
    """Every problem with this response, not just the first."""
    problems: list[str] = []

    def bad(text: str) -> None:
        problems.append(f"{ticker}: {text}")

    # ANY REFUSAL, WITH WHAT IT SAID. This used to test for
    # `upstream_error` and for `reasons`, and nothing else, so a 422
    # carrying neither fell through to "not suitable, with no reason
    # given" - and that is the whole of what issue #2 reported on 8
    # December while the body on the wire read "The data provider did not
    # say which currency AAPL reports in". A canary that drops the reason
    # it was handed turns a named cause into a day of guessing.
    code = body.get("code")
    message = str(body.get("message") or "").strip()
    reason = (body.get("reasons") or [None])[0]
    if code or not body.get("suitable"):
        said = " | ".join(str(p) for p in (code, message, reason) if p)
        bad(f"refused - {said[:300]}" if said else
            "not suitable, and the response carried no code, message or reason")
        return problems

    wacc = body.get("wacc_build_up") or {}
    weight_equity = wacc.get("weight_equity")
    rate = wacc.get("wacc")
    source = wacc.get("equity_value_source")
    price = body.get("current_price")
    value = body.get("intrinsic_value_per_share")
    growth = next((i["value"] for i in (body.get("global_levers") or [])
                   if i["name"] == "terminal_growth"), None)
    rf = next((i for i in (body.get("wacc_inputs") or [])
               if i["name"] == "risk_free_rate"), {})

    if weight_equity is None or weight_equity < MIN_EQUITY_WEIGHT:
        bad(f"equity weight {weight_equity!r} - the capital structure is "
            f"wrong, which is how WACC became the cost of debt in December")
    if rate is None or not WACC_BAND[0] <= rate <= WACC_BAND[1]:
        bad(f"WACC {rate!r} is outside {WACC_BAND[0]:.0%}-{WACC_BAND[1]:.0%}")
    if source is None or str(source).startswith("no "):
        bad(f"equity value source is {source!r}")
    if growth is None or rate is None:
        bad("terminal growth or WACC missing, so their gap cannot be checked")
    elif growth > rate - TERMINAL_GROWTH_MARGIN + GROWTH_TOLERANCE:
        bad(f"terminal growth {growth:.2%} is not at least "
            f"{TERMINAL_GROWTH_MARGIN:.0%} below WACC {rate:.2%}")
    if "Treasury" not in str(rf.get("detail") or ""):
        bad(f"risk-free rate came from {str(rf.get('detail'))[:80]!r} rather "
            f"than the Treasury curve")
    if not price or not value:
        bad(f"value {value!r} against price {price!r}")
    elif not VALUE_VS_PRICE[0] * price <= value <= VALUE_VS_PRICE[1] * price:
        bad(f"value ${value:,.2f} against a ${price:,.2f} price is outside "
            f"{VALUE_VS_PRICE[0]:g}x-{VALUE_VS_PRICE[1]:g}x")

    return problems


# The relative lens needs at least this many peers to produce a figure,
# and MSFT is the case that found the bug: on production every one of its
# co-watched candidates was rejected for being in another industry, so the
# lens refused for the largest, most-compared software company there is.
# A pool drawn from the SEC's own classification fixes it, and this is
# what stops it regressing quietly.
#
# MSFT ONLY, and deliberately not AAPL. Apple shares its exact SIC code
# with two companies, so its group is the widened one, and every member of
# it is more than ten times smaller - the size band leaves it short and
# that is the correct answer, not a regression. Asserting a peer count for
# Apple would be asserting a bug.
RELATIVE_TICKER = "MSFT"
RELATIVE_MIN_PEERS = 3


def fetch_relative(base: str, ticker: str) -> dict:
    url = f"{base}/valuation/{ticker}/relative"
    last: Exception | None = None
    for attempt in range(RETRIES + 1):
        try:
            with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 422:
                return json.loads(e.read().decode("utf-8"))
            last = e
        except Exception as e:                      # noqa: BLE001
            last = e
        if attempt < RETRIES:
            print(f"  {ticker} relative: {last!r} - retrying once")
    raise Failure(f"{ticker}: the relative lens could not be reached "
                  f"({last!r})")


def _relative_block(body: dict, key: str) -> dict:
    """One block of a /relative response, from whichever shape it is in.

    THERE ARE TWO SHAPES AND EVERY READER HAS TO KNOW IT.

    A 200 nests its blocks under `relative_valuation`. A 422 refusal
    carries them at the top level, flat, next to `code` and `reasons`.

    This is the third correction to the same mistake and the first one
    that is not a single reader. `_relative_selection` read the top level
    only, and reported a six-company Microsoft group as "only 0 peer(s),
    need 3 - nothing was even considered". It was changed to read the
    nested place only, and said exactly that about exactly that group the
    moment the lens refused. Both places were then read - for the peer
    selection alone, while check_currency and main's own print went on
    reading the top level only, so the currency check reported "production
    published no reporting currency" for a response carrying
    `reporting_currency: "USD"` nested one level down, within an hour of
    the peer fix going out.

    Fixing readers one at a time is what made that happen three times.
    There is one reader now.
    """
    nested = (body.get("relative_valuation") or {}).get(key)
    return nested or body.get(key) or {}


def _relative_selection(body: dict) -> dict:
    """The peer selection, in whichever shape the response came back."""
    return _relative_block(body, "peer_selection")


def check_relative(ticker: str, body: dict) -> list[str]:
    """Whether the lens found a group, and said sensible things about it."""
    problems: list[str] = []

    def bad(text: str) -> None:
        problems.append(f"{ticker} relative: {text}")

    code = body.get("code")
    if code == "upstream_error":
        bad(f"upstream error - {str(body.get('message'))[:160]}")
        return problems

    # ANY OTHER REFUSAL, WITH WHAT IT SAID.
    #
    # This fell straight through to the peer count, which is how a lens
    # that refused Microsoft for having only one usable multiple was
    # reported as a lens that found no peers. The peer check below still
    # runs - a refusal and a broken group are different faults and both
    # are worth knowing about - but the refusal is named first, in its own
    # words.
    if code:
        said = " | ".join(str(part) for part in (
            code, str(body.get("message") or "").strip(),
            (body.get("reasons") or [None])[0]) if part)
        bad(f"refused - {said[:300]}" if said else
            "refused, and the response carried no code, message or reason")

    selection = _relative_selection(body)
    peers = selection.get("peers") or []
    if len(peers) < RELATIVE_MIN_PEERS:
        excluded = selection.get("excluded") or []
        # The reasons are the whole diagnosis: "another industry" for every
        # candidate is the bug this check exists for, while "ten times
        # smaller" or "figures could not be fetched" is the lens working.
        sample = "; ".join(
            f"{e.get('ticker')}: {str(e.get('reason'))[:70]}"
            for e in excluded[:4]) or "nothing was even considered"
        bad(f"only {len(peers)} peer(s), need {RELATIVE_MIN_PEERS} - "
            f"excluded: {sample}")
        return problems

    # A group of peers that produced no comparison at all means the group
    # was found and then nothing could be computed from it, which is a
    # different failure and worth separating.
    rv = body.get("relative_valuation") or {}
    if body.get("code") != "not_suitable" and not rv:
        bad(f"{len(peers)} peers but no relative_valuation block")

    return problems


# --- Did production establish a reporting currency? --------------------
#
# The 8 December outage was neither a model failure nor a band breach. The
# single field the reporting-currency lookup asked for - annualTotalRevenue
# - was retired by Yahoo, the endpoint went on answering HTTP 200 with a
# meta block and no rows, and production refused every company in the
# index. None of the assertions above could see it: they test the figures
# inside a valuation, and there was no valuation to test.
#
# It is invisible locally, too, which is most of why it went unnoticed.
# From a residential IP the crumb-authenticated profile answers first and
# this fallback is never reached. On a datacentre IP it is the only source
# there is - so production is the place where the question has an answer
# worth having, and /relative already publishes what it worked out.
#
# ASKED OF PRODUCTION, NOT OF YAHOO, and that is deliberate. A plain
# urllib call to the provider cannot tell a retired field from a request
# Yahoo declines to serve: both come back HTTP 200 with no rows, and this
# file may not import the Chrome-shaped session the app uses to get served
# at all. The first draft of this check did call Yahoo, and failed on a
# machine where the app's own lookup returns USD.
CURRENCY_EXPECTED = "USD"


def check_currency(ticker: str, body: dict) -> list[str]:
    """Whether production could name the currency the statements are in."""
    figures = _relative_block(body, "company_figures")
    reporting = str(figures.get("reporting_currency") or "").strip().upper()
    if not reporting:
        return [f"{ticker}: production published no reporting currency. "
                f"Every source for it except the fundamentals-timeseries "
                f"endpoint needs a crumb, which a datacentre IP does not "
                f"get, so this is that endpoint failing - see the December "
                f"2026 entry in PARKED.md"]
    if reporting != CURRENCY_EXPECTED:
        return [f"{ticker}: reporting currency is {reporting!r}, not "
                f"{CURRENCY_EXPECTED} - either the company changed how it "
                f"reports or the wrong registrant was fetched"]
    return []


# ---------------------------------------------------------------------------
# What no single company's disclosure can tell you


def _lost_the_trailing_base(body: dict) -> bool:
    return (body.get("base_year") or {}).get("base_period") != "ttm"


# An optional input, and how to see from a /valuation body that a company
# is going without it. Each of these is already disclosed per company, in
# a sentence written for whoever is reading that company.
UNIVERSAL_SIGNALS = (
    ("the trailing twelve-month base", _lost_the_trailing_base),
)

# Below this many companies, "all of them" is not a finding.
MIN_FOR_UNIVERSAL = 2


# Which sources may legitimately have named the reporting currency. An
# answer from neither is the case this exists to catch.
CURRENCY_SOURCES = ("EDGAR: the units on the filing's own figures",
                    "the data provider's currencyCode",
                    "the data provider's financialCurrency field")

# The source EDGAR names, for the companies it can speak for.
EDGAR_CURRENCY_SOURCE = "EDGAR: the units on the filing's own figures"

# Companies the canary expects EDGAR to have named the currency for.
#
# Not every ticker, deliberately. A foreign private issuer files its facts
# under a taxonomy the currency lookup does not ask for, so EDGAR says
# nothing for it and the provider stands alone - which is correct and must
# not be a failure. These are US domestic filers whose currency EDGAR was
# measured answering on 14 December 2026.
EDGAR_CURRENCY_EXPECTED = TICKERS


def sec_contact_configured(base: str) -> bool:
    """Whether the instance says it has an SEC contact address.

    Read rather than assumed, because the answer decides whether the
    currency check above is a check or a skip, and guessing it wrong makes
    the canary either blind or permanently red.
    """
    try:
        with urllib.request.urlopen(f"{base}/health",
                                    timeout=TIMEOUT_SECONDS) as r:
            return bool(json.loads(
                r.read().decode("utf-8")).get("sec_contact_configured"))
    except Exception:                               # noqa: BLE001
        return False


def check_currency_is_edgars(ticker: str, body: dict,
                             configured: bool) -> list[str]:
    """
    A hard check, now that EDGAR is asked first rather than last.

    It was soft for as long as the order was aspirational: EDGAR was only
    consulted where the provider had said nothing, so on any instance
    whose quote endpoint worked the answer came from the provider every
    time and a hard check would have failed a healthy instance.

    It is hard now because the order is real. It is still skipped where
    the instance has no contact address, which is not the old softness
    coming back: EDGAR is genuinely not asked there, so the provider
    answering is correct rather than a fault, and failing on it would turn
    a local run red for a reason nobody running it can act on. The skip is
    PRINTED, because a check that quietly passes when it did not run is
    worth less than no check.

    Only for companies EDGAR can speak for; see EDGAR_CURRENCY_EXPECTED.
    """
    if ticker not in EDGAR_CURRENCY_EXPECTED:
        return []
    if not configured:
        return []
    source = body.get("reporting_currency_source")
    if source == EDGAR_CURRENCY_SOURCE:
        return []
    return [f"{ticker}: the reporting currency came from {source!r} rather "
            f"than from EDGAR. EDGAR is asked first for every company now, "
            f"so either it stopped answering for a US domestic filer or "
            f"the order was quietly reversed again."]


def check_currency_source(ticker: str, body: dict) -> list[str]:
    """
    Report a reporting currency that no known source will own.

    A source that has quietly stopped answering, with a working fallback
    behind it, returns the right answer and tells nobody. Four faults in
    December 2026 had that shape and one of them ran for four days. So the
    answer is not the thing checked here - the provenance is.
    """
    code = body.get("reporting_currency")
    source = body.get("reporting_currency_source")
    if not code:
        return [f"{ticker}: no source named a reporting currency"]
    if source not in CURRENCY_SOURCES:
        return [f"{ticker}: reporting currency {code!r} came from "
                f"{source!r}, which is not a source this canary knows. "
                "Either a source was added without updating this, or "
                "nothing recorded where the figure came from."]
    return []


def report_share_crosscheck(ticker: str, body: dict) -> str:
    """One line on the share count beside the filings' own, for the log.

    NOT a check. Phase 2 is a shadow: nothing divides by EDGAR's figure, so
    a divergence here is something to look at rather than something to fail
    on, and failing on it would mean the canary went red on every honest
    buyback. It is printed so that the moment a contact address is set, the
    divergence is on the record instead of being discovered by a user.
    """
    got = (body.get("base_year") or {}).get("shares_crosscheck")
    if not got:
        return "shares=unchecked"
    gap = got.get("divergence")
    if gap is None:
        return "shares=unchecked"
    return ("shares=%.1fM vs EDGAR %.1fM (%+.2f%%%s)" % (
        got.get("used_millions") or 0.0, got.get("edgar_millions") or 0.0,
        gap * 100.0, "" if got.get("agrees") else ", DIVERGES"))


def report_operating_income_crosscheck(ticker: str, body: dict) -> str:
    """One line on the operating income beside the filing's own, for the log.

    NOT a check, for a stronger reason than the share count's. A share
    count has one right answer and the two sources either agree about it or
    one of them is wrong. Operating income does not: a restructuring charge
    genuinely belongs in some valuations and not others, so a divergence
    here is two conventions rather than a fault, and failing on it would
    mean failing on Coca-Cola for having had a bad year.

    What it is for is noticing a CHANGE. The gaps below are stable
    properties of each company's accounting; one that moves, or appears
    where there was none, is the aggregator having changed what it
    normalises - which is the thing that went unnoticed for four days in
    December when a provider field was retired.

    The reason is printed, not swallowed, where there is no comparison. A
    bare "unchecked" reads as agreement to anyone skimming the log, and
    four of the companies here tag no operating income at all.
    """
    got = (body.get("base_year") or {}).get("operating_income_crosscheck")
    if not got:
        return "opinc=unchecked"
    if got.get("edgar") is None:
        why = (got.get("why") or "no reason given")
        # The long form of "stopped tagging it in 2014" is a sentence; the
        # log wants a word.
        if "does not tag" in why:
            return "opinc=untagged"
        if "no annual operating income" in why:
            return "opinc=nomatch"
        return "opinc=unchecked"
    gap = got.get("divergence")
    if gap is None:
        return "opinc=unchecked"
    return ("opinc=%.2fB vs filed %.2fB (%+.1f%%%s)" % (
        (got.get("used") or 0.0) / 1e9, (got.get("edgar") or 0.0) / 1e9,
        gap * 100.0, "" if got.get("agrees") else ", DIVERGES"))


def check_universal_degradation(bodies: dict) -> list[str]:
    """
    Report an optional input that EVERY company has lost at once.

    WHY THIS EXISTS
    ---------------
    On 8 December 2026 a retired provider field took the trailing base away
    from every company on earth. The app said so, per company, in the
    sentence it is supposed to:

        This valuation uses the last full financial year rather than the
        latest twelve months, because the data source reported no trailing
        revenue figure.

    That is honest and it was not enough. Nothing added the sentences up,
    so nobody could see that it was true of all of them rather than of the
    odd awkward filer, and this canary passed throughout - the figures
    stayed inside its value-against-price band, and the band was never the
    question. It was found four days later, by accident, while someone
    asked why one ticker had changed.

    One company going without an optional input is a company. Every company
    going without the same one, on the same morning, is an outage, and no
    per-company disclosure can say so. That is the whole of this check.
    """
    if len(bodies) < MIN_FOR_UNIVERSAL:
        return []

    problems = []
    for label, is_degraded in UNIVERSAL_SIGNALS:
        without = sorted(t for t, body in bodies.items() if is_degraded(body))
        if len(without) == len(bodies):
            problems.append(
                f"every company checked is going without {label} "
                f"({', '.join(without)}). One company without it is a "
                "company; all of them is the data source having changed "
                "under us."
            )
    return problems


def check_sep_is_current() -> list[str]:
    """Whether the Fed projections behind the growth ceiling are the latest.

    A CHECK RATHER THAN A TEST, deliberately. The alternative was a test
    asserting the date has not passed, which would turn a calendar event
    into a red build on a morning when nobody changed any code. This runs
    when someone asks it to, after a push, next to the other things that
    are true of production today.

    It passes with a countdown while the figure is the current one, and
    fails once the grace after the next SEP has run out - at which point
    the app is already telling readers the figure is behind, so a canary
    that stayed quiet would be the one disagreeing with production.

    Read from this checkout, not from the server: the constants are
    compiled into whatever was last deployed, and the thing worth knowing
    is whether the source they came from has moved on.
    """
    today = date.today()
    source = A.long_run_growth_source(today)
    print(f"  long-run growth ceiling: {A.LONG_RUN_NOMINAL_GROWTH:.1%} "
          f"from the {A.LONG_RUN_GROWTH_AS_OF:%b %Y} SEP")
    if not A.sep_is_stale(today):
        days = (A.SEP_NEXT_DUE - today).days
        when = (f"in {days} days" if days > 0
                else f"{-days} days ago, inside the "
                     f"{A.SEP_GRACE_DAYS}-day grace")
        print(f"  next SEP due {A.SEP_NEXT_DUE} ({when}) -> ok")
        return []
    print(f"  next SEP was due {A.SEP_NEXT_DUE} -> FAILED")
    return [f"the growth ceiling is behind the Fed: {source}. "
            f"Update LONG_RUN_NOMINAL_GROWTH, LONG_RUN_GROWTH_AS_OF and "
            f"SEP_NEXT_DUE in assumptions.py from the new projections."]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=DEFAULT_BASE)
    args = parser.parse_args()

    print(f"canary against {args.base}")
    sec_configured = sec_contact_configured(args.base)
    print("  SEC contact address: "
          + ("configured" if sec_configured
             else "NOT configured - the EDGAR currency check is SKIPPED, "
                  "not passed"))
    problems: list[str] = []
    bodies: dict[str, dict] = {}
    for ticker in TICKERS:
        try:
            body = fetch(args.base, ticker)
        except Failure as e:
            problems.append(str(e))
            continue
        bodies[ticker] = body
        found = check(ticker, body)
        found += check_currency_source(ticker, body)
        found += check_currency_is_edgars(ticker, body, sec_configured)
        wacc = body.get("wacc_build_up") or {}
        print(f"  {ticker}: value={body.get('intrinsic_value_per_share')} "
              f"price={body.get('current_price')} "
              f"w_eq={wacc.get('weight_equity')} wacc={wacc.get('wacc')} "
              f"equity_source={wacc.get('equity_value_source')!r} "
              f"currency={body.get('reporting_currency')!r} from "
              f"{(body.get('reporting_currency_source') or '?').split(':')[0]!r} "
              f"{report_share_crosscheck(ticker, body)} "
              f"{report_operating_income_crosscheck(ticker, body)} "
              f"-> {'ok' if not found else 'FAILED'}")
        problems.extend(found)

    try:
        relative = fetch_relative(args.base, RELATIVE_TICKER)
    except Failure as e:
        problems.append(str(e))
    else:
        found = check_relative(RELATIVE_TICKER, relative)
        selection = _relative_selection(relative)
        peers = [p.get("ticker") for p in (selection.get("peers") or [])]
        note = selection.get("note")
        print(f"  {RELATIVE_TICKER} relative: peers={len(peers)} "
              f"{peers} mode={selection.get('mode')!r}"
              + (f" note={note!r}" if note else "")
              + f" -> {'ok' if not found else 'FAILED'}")
        problems.extend(found)

        currency = check_currency(RELATIVE_TICKER, relative)
        figures = _relative_block(relative, "company_figures")
        print(f"  {RELATIVE_TICKER} reporting currency: "
              f"{figures.get('reporting_currency')!r} "
              f"-> {'ok' if not currency else 'FAILED'}")
        problems.extend(currency)

    problems.extend(check_sep_is_current())

    universal = check_universal_degradation(bodies)
    for label, _ in UNIVERSAL_SIGNALS:
        print(f"  all {len(bodies)} companies have {label}: "
              f"{'no' if universal else 'yes'}"
              f" -> {'FAILED' if universal else 'ok'}")
    problems.extend(universal)

    if not problems:
        print("\nall checks passed")
        return 0

    print("\nFAILED:")
    for problem in problems:
        print(f"  - {problem}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
