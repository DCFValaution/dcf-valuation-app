"""
Derives DCF assumptions from a company's own historical financials.

The DCF engine (dcf.py) is deliberately dumb: it applies whatever assumptions
it is handed. Handing every company Apple's 32% operating margin produces
confident nonsense for companies that look nothing like Apple. This module
reads each company's actual recent history and derives a starting point from
it.

WHAT IS DERIVED vs DEFAULTED
----------------------------
Derived from the company's own filings:
    revenue_growth      revenue CAGR over a fixed three-year window
    operating_margin    median operatingIncome / revenue
    tax_rate            median incomeTaxExpense / incomeBeforeTax
    da_pct              median D&A / revenue
    capex_pct           median |capitalExpenditure| / revenue
    nwc_pct             aggregate change in NWC / change in revenue

    wacc                CAPM cost of equity and actual cost of debt, weighted
                        by the company's capital structure (see _derive_wacc)

Global defaults (not company-specific):
    terminal_growth     long-run nominal growth; no company grows faster than
                        the economy forever
    projection_years    modelling convention

MEDIAN, NOT MEAN
----------------
Ratios use the median of recent years rather than the average, because single
years are routinely distorted by one-offs. Apple's FY2024 effective tax rate
was 24.1% because of a one-time EU State Aid charge, against ~15% in adjacent
years; the mean would carry that distortion into every projected year, the
median discards it.

CAGR FOR GROWTH
---------------
Growth uses endpoint-to-endpoint CAGR rather than the latest year, which
would let a single strong or weak year set the trajectory for the entire
projection.

Over a FIXED three-year window, FY-3 to the latest fiscal year, and not over
however much history happened to arrive. That distinction turned out to
matter more than the choice of CAGR itself: the window used to be "as many
years as the source gave", so the same company got a different growth
assumption depending on how much history its data source returned. Moving
the statements to SEC EDGAR, which files five years where the aggregator
returns four, changed Exxon's growth from -6.7% to +4.68% and Coinbase's
from +31% to -2.2% - because the extra year was 2021, Exxon's post-COVID
trough and Coinbase's crypto-boom peak. Neither number was wrong; the
window was.

A company with less history than that uses what it has and the provenance
says how much, because three years of a two-year-old listing do not exist
and inventing them would be worse than measuring what is there.

CLAMPING
--------
Derived values are clamped to defensible ranges. Short histories and one-off
years can produce ratios that are arithmetically correct but useless as
forward assumptions (a company that tripled revenue off a tiny base does not
sustain 200% growth for five years). Every clamp is recorded in the
provenance, so a clamped value is never silently passed off as observed.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import median

from dcf import FADE_EXPONENTIAL, FADE_LINEAR, Assumptions
from industry_betas import (MAX_DEBT_TO_EQUITY, as_of_text, industry_for,
                            relevered_beta)
from industry_betas import industry_capex_for
from reinvestment import depreciation_cover
from market_data import (CompanyFinancials, fetch_risk_free_rate, num,
                         reported, total_debt_of)

# --- Global defaults ------------------------------------------------------
DEFAULT_WACC = 0.085             # only used when WACC derivation fails

# The least equity a real listed company can be financed by, at market
# value, before the figure is better explained by a missing market cap
# than by leverage.
#
# THIS IS A DATA GUARD, NOT A VIEW ABOUT LEVERAGE.
#
# Production served valuations for several days with `equity_value` of
# exactly zero: the market cap was absent from the profile feed and the
# price-times-shares fallback was absent with it. Nothing refused. The
# weights came out 0% equity and 100% debt, so WACC collapsed to the
# after-tax cost of debt - 2.94% for Apple against a cost of equity of
# 9.66% - and every figure built on it was inflated accordingly.
# Microsoft came out at $1,134 against a $475 price.
#
# One per cent is deliberately far below anything a real balance sheet
# reaches. The most levered listed companies sit nearer 10%, and a
# company genuinely at 1% would be in distress loud enough for the other
# guards. The point is to catch an absent number, not to judge a
# borrower.
MIN_EQUITY_WEIGHT = 0.01
# NOT long-run nominal GDP growth, whatever this comment used to say - the
# Fed's own longer-run projections put that at about 4.0% (see
# LONG_RUN_NOMINAL_GROWTH below). This is a conservative stand-in growth
# rate used in five unrelated places: the DCF's revenue-growth fallback
# when history is too thin to measure, the DCF's terminal ceiling when no
# risk-free rate can be had, the dividend model's growth fallback and its
# terminal growth, and the speculative model's growth floor and terminal
# growth. Those are different questions with different right answers, and
# they share a number only by history. Changing it moves all five.
DEFAULT_TERMINAL_GROWTH = 0.025
DEFAULT_PROJECTION_YEARS = 10
# The longest forecast on offer. Twenty is where the backend already
# stopped; what changes is that ten is now the FLOOR rather than the only
# value.
MAX_PROJECTION_YEARS = 20

# Assumptions measured in years rather than as a rate, so a range error
# about them reads as a count.
_COUNTED_IN_YEARS = frozenset({"projection_years", "years_to_profitability",
                               "margin_convergence_year"})

# How far below the discount rate the derived terminal growth is held.
#
# The Gordon perpetuity divides by (WACC - g), so the two converging sends
# the terminal value towards infinity. A margin is therefore not a matter of
# taste: without one, a low-WACC company whose risk-free rate sits close to
# its cost of capital would produce an enormous figure from a rounding
# distance.
#
# 1.5 points rather than something smaller because the sensitivity grid
# moves g by up to a full point above the model's own figure. A margin of
# one point or less would put the grid's top row at or past WACC, and a
# table whose own cells are undefined is a poor way to show how sensitive a
# figure is. At 1.5 the grid's highest growth still clears WACC by half a
# point.
# Long-run US nominal growth: real GDP plus inflation, both taken from the
# FOMC's own longer-run medians rather than estimated here.
#
#   Change in real GDP, longer run   2.2%   (central tendency 2.0-2.2%)
#   PCE inflation, longer run        2.0%   (central tendency 2.0%)
#
# Summary of Economic Projections, 9 December 2026, table 1:
# federalreserve.gov/monetarypolicy/fomcprojtabl20261209.htm
#
# Real GDP rose from 2.0% in the September projections; PCE inflation is
# unchanged. The decomposition is repeated to the reader in
# long_run_growth_source() below, and a test parses the two percentages
# back out of that sentence and checks they sum to this constant - change
# one without the other and the app states a false arithmetic.
#
# It matters because a company cannot outgrow its economy forever - at a
# growth rate above this one it eventually becomes the economy - and with
# the ten-year Treasury at 5.07%, the old ceiling of "the risk-free rate"
# was above it for every company. The same projections put the longer-run
# federal funds rate at 3.4%, so today's ten-year is above where the Fed
# expects even the policy rate to settle.
#
# Configured, not fetched, for the reason the equity risk premium is: a
# valuation that changes because someone else's page changed is not
# reproducible.
LONG_RUN_NOMINAL_GROWTH = 0.042
LONG_RUN_GROWTH_AS_OF = date(2026, 12, 9)

# When the next SEP is published, and therefore when this figure stops
# being the most current one available.
#
# THIS REPLACED A HUNDRED-DAY THRESHOLD, which was a proxy for "a newer
# set exists" and was wrong wherever the calendar disagreed with it. The
# FOMC publishes its meeting dates, so the proxy was never needed:
#
#   Sep 2026 -> Dec 2026:   84 days
#   Dec 2026 -> Mar 2027:   98 days
#   Jun 2027 -> Sep 2027:   98 days
#   Sep 2027 -> Nov 2027:   63 days
#   Nov 2027 -> ~Mar 2028: 119-126 days
#
# The Committee moved the fourth 2027 projection meeting to November and
# scheduled no December meeting, so under the old rule the November 2027
# figure would have been called stale in late February 2028 - about three
# weeks before any newer one existed, telling readers to distrust the most
# current figure there was. Naming the date is both simpler and correct.
#
# Released at 2pm on the second day of the 16-17 March 2027 meeting.
# FOMC dates are tentative until the Committee confirms them, so this is
# re-checked after the January 2027 meeting (see PARKED.md).
SEP_NEXT_DUE = date(2027, 3, 17)

# How long after the next SEP appears before readers are told this figure
# is behind. Time enough to notice and update without warning anyone on
# the afternoon of the release.
SEP_GRACE_DAYS = 7

# How far terminal growth is held below the discount rate.
#
# Raised from 1.5%, which held the line but not much more: the Gordon
# denominator is (WACC - g), so at a 1.6-point spread - Exxon's, Johnson &
# Johnson's - a half-point error in either input moves the terminal value
# by about a fifth, and the terminal value was already nine tenths of the
# answer.
#
# Three points is a modelling judgement rather than a published standard,
# and is described as one wherever it appears. It is wide enough that an
# ordinary error in WACC does not dominate the result, and narrow enough
# that it only binds for companies whose cost of capital is genuinely close
# to the economy's growth rate.
TERMINAL_GROWTH_SAFETY_MARGIN = 0.030

# How far outside its stated range a supplied value may fall before it is
# refused. One basis point: wide enough to absorb a client that rounds the
# range it was given to two decimal places before echoing a value back,
# narrow enough that nothing economically meaningful passes through it.
_RANGE_TOLERANCE = 1e-4


def count(n: int, noun: str, plural: str | None = None) -> str:
    """`n` of `noun`, pluralised, for a sentence a person reads.

    These strings reach the screen now, not only the workbook and the
    API, and "1 year(s)" is the mark of a string that was written for a
    log. The parenthesised form was never correct for a reader; it was
    correct for a developer who did not want to write this function.
    """
    if plural is None:
        plural = noun + "s"
    return f"{n} {noun if n == 1 else plural}"


def terminal_growth_ceiling(risk_free_rate: float, wacc: float) -> float:
    """The highest long-run growth this company can be given, and why.

    Three limits, whichever binds first:

      the risk-free rate       the rate environment, as before
      long-run nominal growth  no company outgrows its economy forever
      WACC less the margin     the perpetuity has to mean something

    The second binds most often today, because a 5.07% ten-year is above
    the 4.2% the Fed projects for long-run nominal growth. The
    third binds for companies whose cost of capital is close to that growth
    rate - a low-beta staple, a utility - where the first two would leave a
    denominator too thin to carry nine tenths of the valuation.
    """
    return min(risk_free_rate, LONG_RUN_NOMINAL_GROWTH,
               wacc - TERMINAL_GROWTH_SAFETY_MARGIN)


def derived_terminal_growth(risk_free_rate: float, wacc: float) -> float:
    """Kept as the old name for the ceiling."""
    return terminal_growth_ceiling(risk_free_rate, wacc)


def _today_for_sep() -> date:
    return _today()


def sep_age_days(today: date | None = None) -> int:
    """Days since the projections the growth ceiling is taken from."""
    return ((today or _today()) - LONG_RUN_GROWTH_AS_OF).days


def sep_is_stale(today: date | None = None) -> bool:
    """Whether a newer SEP has been published and not yet picked up.

    Asked against the FOMC's published calendar rather than an elapsed
    number of days. The question is not "is this old" - a figure three
    months old is the current one for most of a quarter - but "has the
    Committee published a newer one". Only the calendar answers that.
    """
    return (today or _today()) > SEP_NEXT_DUE + timedelta(days=SEP_GRACE_DAYS)


def long_run_growth_source(today: date | None = None) -> str:
    """Where the figure came from, and whether it is due a refresh.

    The two percentages here are the halves of LONG_RUN_NOMINAL_GROWTH
    and a test checks that they still sum to it. Stating a decomposition
    that does not add up is worse than stating none: a reader who checks
    the arithmetic and finds it wrong has no way to tell which of the
    three numbers to believe.
    """
    text = (f"long-run US nominal growth (the Fed's long-run projections, "
            f"{LONG_RUN_GROWTH_AS_OF:%b %Y}: 2.2% real GDP + 2.0% PCE "
            f"inflation)")
    if sep_is_stale(today):
        # The day is interpolated rather than formatted: %-d strips the
        # leading zero on Linux, where this runs in production, and
        # raises ValueError on Windows, where the suite runs.
        text += (f" — a newer set was published on {SEP_NEXT_DUE.day} "
                 f"{SEP_NEXT_DUE:%B %Y} and this figure is "
                 f"{sep_age_days(today)} days old")
    return text

# The growth fade is opt-in and off by default, so a valuation nobody has
# touched is the flat projection it has always been.
DEFAULT_FADE_ENABLED = False
DEFAULT_FADE_START_YEAR = 3
DEFAULT_FADE_PATTERN = "linear"
FALLBACK_TAX_RATE = 0.21         # US federal statutory, when no taxed year exists

# When the reported provisions stop describing a rate and start describing
# one-off events. Both must hold together: a low rate on a steady series is
# a real tax position - Simon Property pays 0.85%, Frontline 1.5%, Realty
# Income 7.1%, every one of them within three points year to year - while a
# low rate on a series that swings by a full turn of revenue is an average
# of unrelated accidents. Qualcomm is the case: -44.8%, +56.2%, +2.2%,
# median 2.2%. The gap between the widest steady series (2.4 points) and
# the narrowest lumpy one (89.5 points) is wide enough that the exact
# thresholds are not load-bearing.
TAX_IMPLAUSIBLY_LOW = 0.05
TAX_VOLATILE_SPREAD = 0.25

# The same test the other way up. A median above half of pre-tax income is
# usually a real rate - BP pays 81.9% on the UK Energy Profits Levy and
# Norway's 78% petroleum rate - but it is equally the shape a year of
# impairments leaves behind, and nothing distinguishes the two from the
# ratio alone. The published rate does: it strips unusual items, so where
# the two disagree by a wide margin the reported figure is carrying
# something that is not tax policy. Ordinary disagreement between the two
# runs under five points across the companies measured (Exxon 4.7, 3M 3.6,
# Rio Tinto 1.9); BP's is 57.
TAX_IMPLAUSIBLY_HIGH = 0.50
TAX_NORMALIZED_DISAGREEMENT = 0.15

# --- WACC inputs ----------------------------------------------------------
# The risk-free rate is fetched live from the Treasury curve; this static
# value is only the fallback when both that and the aggregator's quote are
# unavailable.
#
# It carries a date, like the equity risk premium and the long-run growth
# figure, because the previous version did not and drifted ninety basis
# points below the curve without anything noticing. That was found by
# accident: a BABA valuation came out at $223.00 instead of $189.31 - 17.8%
# higher - because a rate lookup failed and this constant answered in its
# place, and nothing in the output distinguished the two runs.
#
# Set to the last published ten-year par yield rather than to a long-run
# average on purpose. A fallback that is a round number invites being left
# alone; one that is a dated observation reads as something that expires.
FALLBACK_RISK_FREE_RATE = 0.0515
FALLBACK_RISK_FREE_AS_OF = date(2026, 11, 13)

# Treasury publishes the curve every business day, so a stored rate is
# always "not the latest". That is not what this threshold is for. It marks
# the point at which the stored rate is old enough to be materially wrong:
# the ten-year moves of the order of ten to twenty basis points a month, so
# a month puts it within ordinary noise of the curve and a quarter does not.
RISK_FREE_STALE_AFTER_DAYS = 30

RISK_FREE_TENOR = "year10"  # matched to a ~perpetual horizon, not a short bill

# Equity risk premium: the excess return demanded over the risk-free rate.
# Held as a global default because credible ERP estimates come from academic
# and practitioner surveys (Damodaran, Fernandez et al.), not from company
# filings. Mainstream estimates for developed markets cluster around 4.5-6%.
# Damodaran's implied equity risk premium: what the S&P 500's own price
# and expected cash flows imply investors are demanding, rather than what
# they demanded on average since 1928. Published monthly at
# pages.stern.nyu.edu/~adamodar, and the headline measure of the five he
# gives - trailing twelve month, with adjusted payout.
#
# Configured rather than fetched. A valuation that silently changes because
# someone else's web page changed is not reproducible, and a scrape that
# fails at the wrong moment would leave the model with no premium at all.
# The cost is that this goes stale, which is why the date travels with it
# and the app says so.
#
# It replaces a hard-coded 5.5%, which was a reasonable long-run average and
# 1.09 points above what the market is actually pricing.
DAMODARAN_IMPLIED_ERP = 0.0441
DAMODARAN_ERP_AS_OF = date(2026, 11, 1)

# He republishes at the start of each month, so a figure more than two
# months old means an update was missed rather than merely not yet due.
ERP_STALE_AFTER_DAYS = 60

DEFAULT_EQUITY_RISK_PREMIUM = DAMODARAN_IMPLIED_ERP


def _today() -> date:
    """Indirection so a test can age the premium without waiting."""
    return date.today()


def erp_age_days(today: date | None = None) -> int:
    """Days since the configured premium was published."""
    return ((today or _today()) - DAMODARAN_ERP_AS_OF).days


def erp_is_stale(today: date | None = None) -> bool:
    return erp_age_days(today) > ERP_STALE_AFTER_DAYS


def erp_detail(today: date | None = None) -> str:
    """The provenance line, which says how old the figure is when it matters."""
    text = (f"Damodaran's implied equity risk premium, "
            f"{DAMODARAN_ERP_AS_OF:%B %Y}")
    if erp_is_stale(today):
        text += (f" — published {erp_age_days(today)} days ago and due "
                 "an update; check pages.stern.nyu.edu/~adamodar")
    return text


def risk_free_age_days(today: date | None = None) -> int:
    """Days since the stored fallback rate was the published curve."""
    return ((today or _today()) - FALLBACK_RISK_FREE_AS_OF).days


def risk_free_is_stale(today: date | None = None) -> bool:
    return risk_free_age_days(today) > RISK_FREE_STALE_AFTER_DAYS


def risk_free_as_of_text() -> str:
    """The fallback's date, written the way a sentence wants it.

    Built by hand because the obvious format code is not portable: "%-d"
    strips the leading zero on Linux, where this is deployed, and is a
    ValueError on Windows, where it is developed.
    """
    return (f"{FALLBACK_RISK_FREE_AS_OF.day} "
            f"{FALLBACK_RISK_FREE_AS_OF:%B %Y}")


def fallback_risk_free_detail(today: date | None = None) -> str:
    """The provenance line for a valuation built on the stored rate."""
    text = ("live Treasury curve and market quote both unavailable; used the "
            f"stored {FALLBACK_RISK_FREE_RATE:.2%} rate from "
            f"{risk_free_as_of_text()}")
    if risk_free_is_stale(today):
        text += (f" — {risk_free_age_days(today)} days old and no longer a "
                 "reliable stand-in for the curve")
    return text

DEFAULT_BETA = 1.0          # market beta; now only Blume's shrink target

# A note on what is NOT done here, because it was done and then undone.
#
# 1.0.32 weighted a company's own beta by the t-statistic of its own
# regression - the slope over its standard error - on the grounds that a
# slope the data cannot tell apart from zero is not evidence. That reasoning
# is wrong, and the arithmetic says why.
#
# The t-statistic tests the beta against ZERO, which is not the question. The
# question is whether the company's own figure beats the industry's, and a
# measurement can answer that while failing the other. Johnson & Johnson
# measured 0.183 with a standard error of 0.15: a t-statistic of 1.25, so it
# cannot rule out zero - but it rules out the 0.96 industry beta by more than
# five standard errors. Discarding it for the industry figure threw away the
# more precise of the two estimates.
#
# Worse, the test is correlated with the thing it tests. t = beta / se, and
# standard errors across large companies cluster in one narrow band, so t is
# very nearly proportional to beta: a LOW beta is mechanically harder to
# measure "significantly" than a high one. Of the ten largest US
# pharmaceutical companies, the only two clearing |t| = 2.5 were the two
# with the highest raw betas. A significance-weighted rule therefore pushes
# every defensive company upward, which is not a correction but a bias.
#
# So the industry beta is a fallback and not a weight: it stands in when
# there is no usable measurement at all, and never competes with one. The
# precision figures are still computed and reported - see
# `market_data.BetaRegression` - because they belong in the record and
# because the replacement worth building uses them properly. PARKED.md has
# that: cap-weighted industry betas from Damodaran's own membership lists,
# combined with the company's own by relative precision rather than by a
# significance test against the wrong null.

# Blume's adjustment: betas revert toward the market over time, so a beta
# measured on five years of history overstates how far from 1.0 the company
# will be over the decades a terminal value spans. Two thirds measured, one
# third market, which is the form Bloomberg and most practitioners use.
#
# It cuts both ways and that is the point: it pulls NVIDIA's 2.34 down and
# Coca-Cola's 0.24 up, because neither extreme persists. A company at the
# market beta is left exactly where it is - 0.67 x 1.0 + 0.33 = 1.0 - so
# the fallback needs no special case.
BLUME_WEIGHT = 0.67
BLUME_MARKET_WEIGHT = 0.33


def blume_adjusted(raw: float) -> float:
    """Pull a measured beta toward the market, as betas themselves do."""
    return BLUME_WEIGHT * raw + BLUME_MARKET_WEIGHT * DEFAULT_BETA
DEFAULT_DEBT_SPREAD = 0.02  # over risk-free, when interest expense is unusable

# Sanity bands. Outside these, an input is treated as bad data rather than as
# a surprising-but-real fact, and a documented fallback is substituted.
SANE_BETA = (0.10, 4.00)
SANE_COST_OF_DEBT = (0.005, 0.25)
SANE_WACC = (0.04, 0.20)

# --- Clamps: (floor, ceiling) --------------------------------------------
# Raised from 0.15, and the ceiling now caps the STARTING rate of a glide
# rather than a rate held flat for the whole forecast. The two are different
# assumptions wearing one number.
#
# At 15% held flat, half the companies with any growth hit the ceiling - six
# of twelve - and each was modelled as growing 15% for five years and then
# 4% forever. An eleven-point cliff, with 69% to 88% of the value in the
# terminal figure on the far side of it. Palantir growing 33% and Nvidia
# 100% got the same 15% as Microsoft's 16%.
#
# 25% rather than higher because Nvidia is the constraint: its three-year
# CAGR is 100%, and at a 35% start it values a $126 share at $259. A model
# whose whole purpose is sobriety should not make that claim on a growth
# rate nobody expects to persist. At 25% it lands at $183, and Coinbase -
# the other hypergrower with a real business - lands within 3% of its price.
CLAMP_REVENUE_GROWTH = (0.00, 0.25)

# Above this starting rate a company gets the fade and a ten-year forecast,
# so the deceleration has somewhere to happen. Below it, five years flat,
# which is what has always shipped and is right for a company whose growth
# is already near its terminal rate.
#
# Ten years rather than five because a 25% grower decelerating to 4% over
# five years falls 4.2 points a year, which is a crash and not a fade, and
# it still leaves a cliff. Over ten it is 2.1 points a year. The cost is
# that more value sits in years six to ten, which are the least knowable -
# but they are discounted hardest, and the alternative puts that value in
# the terminal figure, which is less knowable still.
# Retired with the three-phase growth path: the horizon no longer depends on
# how fast a company is growing, so there is nothing to threshold.
FAST_GROWTH_THRESHOLD = 0.15
FAST_GROWTH_YEARS = 10

# The latest year's own growth is capped harder than the trend, because a
# single twelve months can be extraordinary in a way a three-year rate
# cannot. 40% rather than 50%: of the fourteen companies measured only
# Nvidia and Palantir reach it, and 50% moved them 7% and 3% while changing
# nothing else - a stronger claim buying no extra explanation.
YEAR_ONE_GROWTH_CAP = 0.40

# The US marginal corporate rate, which an effective rate converges to.
MARGINAL_TAX_RATE = 0.25

# The most a company is assumed to earn on new capital in perpetuity.
# Above this is a claim that a competitive advantage never erodes.
TERMINAL_ROIC_CAP = 0.25
CLAMP_OPERATING_MARGIN = (-1.00, 0.60)
# Raised from 0.35, which was below what real companies pay. Chevron's
# three-year median is 35.5%, Shell's 39.8%, and BP's is 81.9% - two years
# at about 82% on the UK Energy Profits Levy and Norway's 78% petroleum
# rate. A ceiling that cuts off genuine figures is not a safety rail, it is
# a quiet error, and clamping a tax rate DOWN inflates the valuation. The
# wall is at 100%, where the figure stops being a rate a company can pay
# out of its pre-tax income.
CLAMP_TAX_RATE = (0.00, 1.00)
CLAMP_DA_PCT = (0.00, 0.30)
# Raised from 0.40, which was below what real companies spend. Intel's
# three-year median is 45.1% and was being reported as 40.0%; Oracle's
# trailing intensity is 105% of revenue. A ceiling that cuts off genuine
# figures is not a safety rail, it is a quiet error - and an override already
# bypasses it, so it was constraining the model and not the user.
CLAMP_CAPEX_PCT = (0.00, 1.00)
# Working capital as a share of revenue.
#
# Recalibrated when the derivation changed from a two-endpoint delta to a
# median level, because the two are not the same quantity and the old bounds
# were not a rail for this one - they were the answer. Measured across 44
# large listed companies, the median level runs from -32.7% (Salesforce, paid
# in advance) to +100.3% (Deere, whose receivables are its business), with a
# median of -5.6%. Sixteen of the forty-four sat below the old -10% floor, so
# more than a third of companies would have had their coefficient set by the
# clamp rather than by their filings - five of them pinned to exactly -0.100.
#
# These bounds clear every one of those except Deere, which is a captive
# finance balance sheet a growth-perpetuity DCF describes poorly whatever
# this number says.
CLAMP_NWC_PCT = (-0.40, 0.60)

RATIO_WINDOW = 3  # years of history used for median ratios
# --- The operating margin rule -------------------------------------------
#
# Three steps, in order, over MARGIN_WINDOW years of history:
#
#   1. monotone across the window -> the LATEST year. A margin that has
#      moved one way for four years has reached a level, not spiked to one.
#   2. otherwise, the latest inside the previous years' own range -> the
#      LATEST. Nothing unusual happened in it.
#   3. otherwise -> the MEDIAN of the window. One year broke the pattern,
#      and a median is the figure a single extreme year cannot move.
#
# A three-year median shipped before this and dragged improving companies
# back to their past: Palantir's margin went -8.5% -> 5.4% -> 10.8% ->
# 31.6% and the median handed the forecast 8.1%.
#
# A three-year MEAN was considered and is the worst of the candidates, not
# the safest. One extreme year drags it anywhere: 3M's four-year mean
# operating margin is 0.6% against a current 19.2%, because a PFAS and
# earplug charge put -43.6% two years back, and valuing 3M on the mean
# gives MINUS $25.62 a share.
#
# The window is four years rather than three because a one-off is almost
# never in the latest year - 3M's, Merck's and Pfizer's all sit two years
# back - and three years is too few to tell a pattern from its exception.
MARGIN_WINDOW = 4

# A move of more than this across the window is steep enough that the
# reader should be told the forecast assumes the latest level holds. It is
# not a reason to use a different figure: a company that has improved for
# four years is more likely to hold its gain than to hand it back. It is a
# reason to say so.
MARGIN_TREND_DISCLOSE = 0.10

# How far outside the previous years' own range the latest year may sit and
# still be treated as inside it.
#
# Step 2 had a hard edge, and the step down from it is a cliff. 3M's window
# is 19.2% / 19.6% / -43.6% / 7.3%: the latest year sits inside the prior
# range, so the rule takes 19.2% and the PFAS charge never reaches the
# forecast - which is the whole point of the rule. Improve that latest year
# by half a point, to just above the prior maximum of 19.6%, and it falls
# through to a median that still contains -43.6% and the forecast margin
# drops to 13.5%. A better year, a worse forecast, on a half-point move.
#
# AbbVie is the live case rather than the hypothetical one: its latest year
# is 0.4pp above its prior maximum, so it takes the median today, and a
# slightly WORSE year would raise its forecast by 3.6pp.
#
# The band says what the hard edge was trying to say. A latest year a point
# or two outside the range it has been running in has not broken a pattern;
# it has carried on. Measured over 61 large caps it moves 8 of them, by
# 0.2pp to 4.2pp, and removes the cliff for every one of the four companies
# the edge was swinging.
MARGIN_RANGE_TOLERANCE = 0.02

# How wide a gap the median may straddle before the reader is told it has.
#
# A median over an even window is the mean of the two middle values, so it
# steps over exactly one extreme year on each side. One charge year in four
# is stepped over, which is what the rule promises. TWO are not: the second
# lands in the middle pair, and the median comes back between a charge year
# and a normal one, below every ordinary year in the window.
#
# That cannot be fixed with four years of history - two of four is fifty per
# cent contamination, which is the breakdown point of any location estimator
# - and the aggregator supplies exactly four. So it is disclosed instead:
# where the two middle values are further apart than this, the median has
# landed in a gap between two groups rather than among similar years, and
# the reader is told so.
MARGIN_SPLIT_DISCLOSE = 0.03


# Years spanned by the revenue growth CAGR: FY-3 to the latest fiscal year,
# which is four observations and three periods of growth.
#
# Fixed rather than "the whole window", so the assumption does not move when
# a data source returns a different amount of history. Three to match
# RATIO_WINDOW: the margin, tax rate, capex and D&A ratios are all medians
# over three years, and a growth rate measured over a different span from
# the margins it is multiplied by is a harder thing to reason about than one
# measured over the same span.
GROWTH_WINDOW_YEARS = 3


@dataclass
class Provenance:
    """How one assumption got its value."""
    name: str
    value: float
    # "derived" | "derived (clamped)" | "derived (industry)" | "default"
    # | "published" | "override"
    source: str
    detail: str

    # For a clamped value, the facts behind it in structured form: the figure
    # the company's own history gave, the limit it was held to, and - where a
    # value can be limited for more than one reason - which. `detail` stays the
    # precise technical record (it is what the workbook carries); these let a
    # plain-language warning be written from the numbers rather than by
    # parsing that string.
    raw: float | None = None
    limit: float | None = None
    why: str | None = None

    # The range this assumption may be moved through, where that depends on
    # the company rather than on the kind of quantity.
    #
    # Most sliders have bounds that are a property of the thing being
    # measured - an operating margin is a percentage of revenue whatever the
    # company - and those live with the control. Terminal growth does not:
    # its ceiling is this company's own risk-free rate held below this
    # company's own WACC, so it has to travel with the value.
    #
    # None means "the control's own bounds apply", which is every other
    # assumption.
    allowed_min: float | None = None
    allowed_max: float | None = None

    @property
    def is_derived(self) -> bool:
        return self.source.startswith("derived")


@dataclass
class DerivedAssumptions:
    assumptions: Assumptions
    provenance: dict[str, Provenance] = field(default_factory=dict)
    # CAPM/WACC inputs are recorded separately: they feed the `wacc` assumption
    # rather than being engine assumptions in their own right, but they are
    # overridable and their provenance matters just as much.
    wacc_inputs: dict[str, Provenance] = field(default_factory=dict)
    diagnostics: dict = field(default_factory=dict)

    def derived_names(self) -> list[str]:
        return [k for k, p in self.provenance.items() if p.is_derived]

    def defaulted_names(self) -> list[str]:
        return [k for k, p in self.provenance.items() if p.source == "default"]

    def overridden_names(self) -> list[str]:
        return [k for k, p in self.provenance.items() if p.source == "override"]


def _clamp(value: float, bounds: tuple[float, float]) -> tuple[float, bool]:
    low, high = bounds
    clamped = max(low, min(high, value))
    return clamped, clamped != value


def _net_working_capital(balance_row: dict) -> float | None:
    """
    Non-cash, non-debt working capital.

    Cash and short-term investments are excluded because they are counted in
    the equity bridge, and short-term debt is excluded because it is financing,
    not operations. Including either would double-count.

    The two structural terms have to be there. Banks and insurers do not
    classify their balance sheets into current and non-current at all, and
    reading those absences as zero produces a working capital of minus the
    cash pile - a number with no meaning that the model would then project
    forward. So this returns None rather than inventing one.

    The three deductions are different: a company with no short-term
    investments and no short-term debt reports neither, and nil is the
    correct reading of that silence.
    """
    current_assets = reported(balance_row, "totalCurrentAssets")
    current_liabilities = reported(balance_row, "totalCurrentLiabilities")
    if current_assets is None or current_liabilities is None:
        return None

    cash = num(balance_row, "cashAndCashEquivalents")
    short_investments = num(balance_row, "shortTermInvestments")
    short_debt = num(balance_row, "shortTermDebt")

    operating_assets = current_assets - cash - short_investments
    operating_liabilities = current_liabilities - short_debt
    return operating_assets - operating_liabilities


# A span of years takes an en dash, not a hyphen: "FY2024-FY2026".
EN_DASH = "–"


def _cost_of_debt_history(fin: CompanyFinancials) -> list[tuple[str, float]]:
    """
    Implied cost of debt for each year with usable data.

    Interest expense is divided by AVERAGE debt across the year where the prior
    year's balance sheet is available, since interest accrues on the balance
    through the period rather than on the closing figure.

    Years where FMP reports zero interest expense against non-zero debt are
    skipped rather than treated as a 0% cost of debt. That combination is a
    reporting gap, not a fact: Apple's FY2024 and FY2025 both come back as
    zero interest expense against ~$100bn of debt, while FY2023 correctly
    shows $3.9bn. Taking the zeros at face value would drag the cost of debt
    to nil and understate WACC.
    """
    rates: list[tuple[str, float]] = []
    for i, income_row in enumerate(fin.income):
        if i >= len(fin.balance):
            break
        interest = abs(num(income_row, "interestExpense"))
        if interest <= 0:
            continue

        debt_now = total_debt_of(fin.balance[i])
        debt_prior = total_debt_of(fin.balance[i + 1]) if i + 1 < len(fin.balance) else 0.0
        debt = (debt_now + debt_prior) / 2 if debt_prior > 0 else debt_now
        if debt <= 0:
            continue

        rates.append((str(income_row.get("fiscalYear", "?")), interest / debt))
    return rates



def _cost_of_debt_detail(fin: CompanyFinancials,
                         history: list[tuple[str, float]]) -> str:
    """Which years the rate came from, and why the newer ones are absent.

    WHY THIS IS NOT JUST A LIST OF YEARS
    ------------------------------------
    Apple in December 2026 produced "median interest expense / average debt
    (FY2023)". Every word true, and the whole line misleading: it reads as
    an app three years behind its filings. It is not. FY2024, FY2025 and
    FY2026 are all on file; the provider reports ZERO interest expense for
    each of them against $80-107bn of debt, which is a reporting gap rather
    than a company that borrows for nothing, so
    [_cost_of_debt_history] skips them.

    A reader who sees one old year is owed the reason. Silence here is what
    turns a careful exclusion into something that looks like neglect.

    AND THE REASON NAMES THE RIGHT PARTY
    ------------------------------------
    The first wording was "FY2024 to FY2026 report no interest expense",
    which blames APPLE for a gap in OUR DATA. Apple's own 10-K reports
    interest expense for every one of those years; the feed we read it
    from (yfinance, per /health) does not carry it. A company that
    reports no interest expense against $100bn of debt would be a
    remarkable fact about that company, and stating it is a worse
    failure than the vague line this replaced -
    it is confident and wrong rather than merely incomplete.

    So: "our data source has no interest expense for FY2024-FY2026". The
    subject of the sentence is us.
    """
    used = [y for y, _ in history]
    years_used = ", ".join(f"FY{y}" for y in used)
    base = f"median interest expense / average debt ({years_used}"

    # Only years NEWER than the newest one used are worth explaining: older
    # gaps are ordinary history running out, which no one misreads.
    newest_used = max(used)
    skipped = [str(row.get("fiscalYear", "?")) for row in fin.income
               if str(row.get("fiscalYear", "?")) > newest_used]
    if not skipped:
        return base + ")"

    skipped.sort()
    # An en dash for a span of years, which is what it is for.
    span = (f"FY{skipped[0]}" if len(skipped) == 1
            else f"FY{skipped[0]}{EN_DASH}FY{skipped[-1]}")
    return (f"{base}; our data source has no interest expense "
            f"for {span})")


def margin_from_history(series: list[float]) -> tuple[float, str, str]:
    """(margin, rule, why) from *series*, newest first.

    See the note on MARGIN_WINDOW for the three steps and what each is for.
    """
    latest = series[0]
    if len(series) < 3:
        return (latest, "latest",
                f"the latest year's {latest:.1%}; only {len(series)} "
                f"year{'s' if len(series) > 1 else ''} of history")

    prior = series[1:]
    middle = median(series)
    improving = all(a >= b for a, b in zip(series, series[1:]))
    declining = all(a <= b for a, b in zip(series, series[1:]))

    if improving or declining:
        return (latest, "latest",
                f"the latest year's {latest:.1%}; the margin has moved one "
                f"way for {len(series)} years "
                f"({'improving' if improving else 'declining'}) rather than "
                f"spiking, so the level reached is used")
    low, high = min(prior), max(prior)
    if low <= latest <= high:
        return (latest, "latest",
                f"the latest year's {latest:.1%}, which sits inside the "
                f"previous years' own range ({low:.1%} to {high:.1%})")
    if low - MARGIN_RANGE_TOLERANCE <= latest <= high + MARGIN_RANGE_TOLERANCE:
        # POINTS, spelled out. "within 2%" reads as two per cent OF the
        # range's edge, which is about a third of what this allows, and the
        # sentence is read by someone being told why their company's
        # forecast margin is the number it is.
        points = MARGIN_RANGE_TOLERANCE * 100
        return (latest, "latest",
                f"the latest year's {latest:.1%}, which is within "
                f"{points:.0f} percentage points of the previous years' own "
                f"range ({low:.1%} to {high:.1%}) - close enough to be the "
                f"same level rather than a break from it")

    why = (f"the {len(series)}-year median {middle:.1%}; the latest year's "
           f"{latest:.1%} broke a pattern that was otherwise "
           f"{low:.1%} to {high:.1%}")
    split = _margin_split(series)
    if split is not None:
        lower, upper, count = split
        why += (f". {count} of the {len(series)} years are unusually low "
                f"({lower:.1%} and below, against {upper:.1%} and above), so "
                f"this figure sits between a charge year and a normal one "
                f"rather than stepping over the charge")
    return (middle, "median", why)


def _margin_split(series: list[float]) -> tuple[float, float, int] | None:
    """(top of the low group, bottom of the rest, how many are low).

    None unless the median has landed in a gap. The median of an even
    window is the mean of the two middle values; where those two are far
    apart it is not describing a level the company has run at, it is
    averaging across a step between two of them. See MARGIN_SPLIT_DISCLOSE.
    """
    if len(series) % 2:
        # An odd window has a true middle value, so the median IS one of the
        # years rather than an average across the gap between two of them.
        # It steps over one extreme on each side exactly as intended and
        # there is nothing to disclose. Reported for a three-year window,
        # the sentence would describe arithmetic that never happened.
        return None
    ordered = sorted(series)
    middle = len(ordered) // 2
    lower, upper = ordered[middle - 1], ordered[middle]
    if upper - lower <= MARGIN_SPLIT_DISCLOSE:
        return None
    # The LOW side: how many years are at or below the top of the depressed
    # group, which is the direction the median was dragged.
    #
    # No test distinguishes this from counting the high side, and none can.
    # The split is taken at the middle of an even window, so each side holds
    # exactly half; ties across the boundary would unbalance it but also
    # make the gap zero, and then this never runs. Counting the high side is
    # therefore an equivalent mutant rather than an untested branch, and a
    # test written to "cover" it could only assert 2 == 2. It is written
    # this way round because the sentence it feeds is about the low years.
    return (lower, upper, sum(1 for x in ordered if x <= lower))


def margin_trend_span(series: list[float]) -> float | None:
    """How far the margin moved across the window, if it moved one way.

    None where it did not, because a company that went up and then down has
    no trend for a reader to be warned about.
    """
    if len(series) < 3:
        return None
    improving = all(a >= b for a, b in zip(series, series[1:]))
    declining = all(a <= b for a, b in zip(series, series[1:]))
    if not (improving or declining):
        return None
    return series[0] - series[-1]

# What a dollar of new revenue may be assumed to cost in capital. The ratio
# divides by a book figure that buybacks can drive toward nothing, so it is
# bounded at both ends rather than trusted.
SALES_TO_CAPITAL_CLAMP = (0.30, 5.00)


def _invested_capital(fin: CompanyFinancials) -> float | None:
    """Equity plus debt less cash: what the business has to work with."""
    if not fin.balance:
        return None
    balance = fin.balance[0]
    return (num(balance, "commonStockEquity")
            + num(balance, "shortTermDebt") + num(balance, "longTermDebt")
            - num(balance, "cashAndCashEquivalents")
            - num(balance, "shortTermInvestments"))


def _current_roic(fin: CompanyFinancials, tax_rate: float) -> float | None:
    """What the company earns on its capital now, on ONE definition.

    This is `roic.py`'s figure - the same one shown beside the valuation -
    and it is deliberately no longer a second derivation of the same idea.

    It used to be operating profit after tax over equity plus debt less
    cash, from the latest year alone. That is the FINANCING basis, which
    `roic.py` rejects by name and on measurement: buybacks shrink book
    equity and so flatter the return, and a single year lets one bad year
    decide a perpetual assumption. Apple read 96.8% on the financing basis
    against 69.4% on the assets basis; 3M read 33.6% against 16.0%.

    That mattered because the two were on screen together - this figure
    beside the terminal-return slider, `roic.py`'s in the box above it -
    both labelled return on capital, disagreeing by tens of points. They
    now agree because there is only one of them.

    None where no year has usable invested capital, because a made-up
    figure would be worse than the absence; the caller then falls back to
    the cost of capital, which says growth creates no value.

    `roic` is imported inside the function because `roic` imports
    RATIO_WINDOW from this module. The cycle is real, and the local import
    is what keeps it from biting.
    """
    import roic as _roic

    rates = []
    window = min(RATIO_WINDOW, len(fin.income), len(fin.balance))
    for i in range(window):
        capital = _roic.invested_capital(fin.balance[i])
        if capital <= 0:
            continue
        rates.append(_roic.nopat(fin.income[i], tax_rate) / capital)
    return median(rates) if rates else None


def capital_values(fin: CompanyFinancials) -> tuple[float, float]:
    """(market value of equity, book value of debt) for *fin*.

    Equity at MARKET value and debt at book, the asymmetry the WACC weights
    use: a market capitalisation is observable and is what equity investors
    have at stake, whereas the market value of corporate debt rarely is and
    book value is close to par for an investment-grade issuer.

    Equity at BOOK value was tried as a stand-in when no price is available
    and rejected on measurement - see PARKED.md. It was further from the
    truth than the generic discount rate it was meant to improve on.

    Extracted so the WACC weights and the leverage an industry beta is
    relevered on cannot be computed two different ways.
    """
    equity_value, _ = equity_value_of(fin)
    debt_value = total_debt_of(fin.balance[0]) if fin.balance else 0.0
    return equity_value, debt_value


def equity_value_of(fin: CompanyFinancials) -> tuple[float, str]:
    """Market value of equity, and WHICH source produced it.

    The source is returned rather than inferred because production spent
    several days with an equity value of zero and no way to tell from
    outside which of the two paths had failed. `marketCap` is absent on
    the crumb-free profile - Yahoo withholds the crumb that authenticates
    its quote endpoint from a datacentre IP - so the fallback is what
    production runs on, and nothing reported whether it had worked.

    The share count is the diluted average from the income statement,
    which is the same figure the per-share arithmetic uses. Reading it
    anywhere else would let the price be divided by one share count and
    multiplied by another.
    """
    market_cap = num(fin.profile, "marketCap")
    if market_cap > 0:
        return market_cap, "marketCap"

    price = num(fin.profile, "price")
    if price <= 0:
        return 0.0, "no price"

    # THE SAME SHARE COUNT THE PER-SHARE FIGURE IS DIVIDED BY.
    #
    # This read `weightedAverageShsOutDil` straight off the income
    # statement, and a comment claimed it was the figure the per-share
    # arithmetic uses. It was not. `_resolve_shares` falls back through
    # basic shares, the quote's point-in-time count, and finally market
    # cap over price - and production's statements carry no DILUTED count
    # at all. So the model happily divided by a share count it had found,
    # while this function saw none, reported "no share count", and refused
    # every company on the site.
    #
    # One resolver, so the two cannot disagree again.
    from market_data import _resolve_shares
    try:
        shares_mm, _ = _resolve_shares(fin, price)
    except Exception:
        shares_mm = 0.0
    if shares_mm > 0:
        return price * shares_mm * 1e6, "price x shares"

    # WHICH OF THE FOUR SOURCES WERE THERE, as flags rather than values.
    #
    # "no share count" was already a surprise: the resolver falls through
    # four sources and the base year resolves a count from the same object
    # moments earlier. Saying only that it failed has now cost two
    # deploys, so this says what it saw. Counts and booleans - nothing
    # here is a figure that is not already on the screen.
    income = fin.income[0] if fin.income else {}
    found = [
        f"rows={len(fin.income or [])}",
        f"diluted={num(income, 'weightedAverageShsOutDil') > 0}",
        f"basic={num(income, 'weightedAverageShsOut') > 0}",
        f"outstanding={bool(fin.profile.get('sharesOutstanding'))}",
        f"ttm={bool(getattr(fin, 'ttm', None))}",
    ]
    return 0.0, "no share count (" + " ".join(found) + ")"


def _market_debt_to_equity(fin: CompanyFinancials) -> float:
    equity_value, debt_value = capital_values(fin)
    return debt_value / equity_value if equity_value > 0 else 0.0


def _industry_beta(fin: CompanyFinancials) -> tuple[float, str]:
    """The industry beta for *fin*, relevered, and how it was arrived at.

    Used where the company's own regression cannot be trusted. An industry
    average is an average of betas and so is already pulled toward the
    market; putting Blume's adjustment on top of it would shrink a figure
    that has been shrunk, so it is not applied here.
    """
    industry, sic, mapped = industry_for(fin.ticker)
    leverage = _market_debt_to_equity(fin)
    beta = relevered_beta(industry, leverage)

    if mapped:
        where = (f"the {industry.name} industry beta "
                 f"({industry.unlevered_beta:.2f} unlevered, across "
                 f"{industry.firms:,} companies) relevered on "
                 f"{fin.company_name}'s own capital structure")
    else:
        # No SIC code on file, or a code with no industry. Saying which is
        # better than implying an industry was identified.
        why = ("its SIC code is not one this model maps to an industry"
               if sic else "the SEC has no SIC code on file for it")
        where = (f"the whole-market beta ({industry.unlevered_beta:.2f} "
                 f"unlevered, across {industry.firms:,} companies) "
                 f"relevered on {fin.company_name}'s own capital "
                 f"structure, because {why}")

    detail = f"{where}; Damodaran industry data, {as_of_text()}"
    if leverage > MAX_DEBT_TO_EQUITY:
        detail += (f" — leverage of {leverage:.1f}x capped at "
                   f"{MAX_DEBT_TO_EQUITY:.0f}x for the relevering")
    return beta, detail


def _capm_inputs(fin: CompanyFinancials, record_input) -> tuple[float, float, float]:
    """
    Risk-free rate, equity risk premium and beta, each recorded with provenance.

    Shared by the DCF's WACC build-up and the dividend discount model's cost
    of equity, so the two methods can never disagree about what the market
    demands of the same company.
    """
    # --- Risk-free rate: live Treasury curve, static fallback --------------
    live = fetch_risk_free_rate(RISK_FREE_TENOR)
    if live is not None:
        rf = record_input("risk_free_rate", live[0], "derived", live[1])
    else:
        rf = record_input("risk_free_rate", FALLBACK_RISK_FREE_RATE,
                          "default", fallback_risk_free_detail())

    # "published" rather than "default": it is a figure someone computed
    # and dated, not a number this model picked for want of one.
    erp = record_input("equity_risk_premium", DAMODARAN_IMPLIED_ERP,
                       "published", erp_detail())

    # --- Beta --------------------------------------------------------------
    #
    # One gate, and it is the one that was always here: is this a number a
    # company can have? SANE_BETA's band is what "usable" means, and a beta
    # inside it is the company's own measurement, Blume-adjusted as before.
    #
    # What changed is only the fallback. A beta outside the band, or no beta
    # at all, used to become a flat 1.0 - a figure that said nothing about
    # the company. It now becomes the company's own industry, relevered on
    # the company's own borrowing: an estimate with reasons behind it. It is
    # a replacement for a missing measurement and never an argument against
    # one; see the note above DEFAULT_BETA for why it is not weighted
    # against the regression's precision.
    raw_beta = num(fin.profile, "beta")
    usable = SANE_BETA[0] <= raw_beta <= SANE_BETA[1]
    # A company with no beta at all needs no separate test: an absent one
    # reads as 0.0, which the band already rejects. The distinction still
    # matters for the MESSAGE, though - "we could not compute one" and "we
    # computed one and it was not a beta" send a reader to different places
    # - so it is drawn below rather than here. Mutation testing found this:
    # a test for the redundant condition could not fail.
    reported = fin.profile.get("beta")
    has_beta = (isinstance(reported, (int, float))
                and reported == reported          # not NaN
                and reported != 0)

    if usable:
        # Either quoted by Yahoo or computed from price history when the
        # quote endpoint was unavailable; the profile records which, so the
        # report can say rather than imply.
        source = fin.profile.get("betaSource") or "quoted by the market data provider"
        # Both numbers, because the adjustment is a judgement and a reader
        # who disagrees with it should be able to see what it did.
        beta = record_input(
            "beta", blume_adjusted(raw_beta), "derived",
            f"Blume-adjusted from raw {raw_beta:.3g}; {source}")
        return rf, erp, beta

    value, where = _industry_beta(fin)
    # "measured", not "reported". The figure rejected here is almost always
    # one this model computed itself - a regression of the company's own
    # five years of monthly returns against the S&P 500 - and calling it
    # "reported" blamed the data provider for our own arithmetic.
    if not has_beta:
        why = (fin.profile.get("betaSource")
               or "could not be computed from price history")
    else:
        why = f"measured {raw_beta:g}, outside plausible range"

    # "derived (industry)" rather than plain "derived", on the same pattern
    # as "derived (clamped)": this figure comes from the company's industry
    # rather than from its own share price, and a reader is entitled to know
    # which. The suffix keeps `is_derived` true, so nothing downstream
    # mistakes it for a figure picked for want of one.
    beta = record_input("beta", value, "derived (industry)",
                        f"{why}, so {where}")

    return rf, erp, beta


def _derive_wacc(fin: CompanyFinancials, tax_rate: float,
                 record_input) -> tuple[float | None, str, dict]:
    """
    WACC = We*Re + Wd*Rd*(1-t), with Re from CAPM.

        Re = risk-free rate + beta * equity risk premium
        Rd = interest expense / average debt   (the company's actual rate)
        We, Wd = market value of equity and book debt, as shares of the total

    Equity is weighted at MARKET value and debt at BOOK value. That asymmetry
    is deliberate and conventional: a company's market cap is observable and is
    what equity investors have at stake, whereas the market value of corporate
    debt is rarely observable and book value is a close proxy for
    investment-grade issuers near par.

    Returns (wacc, detail, components). A wacc of None means derivation failed
    and the caller should fall back to DEFAULT_WACC.
    """
    components: dict = {}

    rf, erp, beta = _capm_inputs(fin, record_input)

    cost_of_equity = rf + beta * erp

    # --- Cost of debt ------------------------------------------------------
    history = _cost_of_debt_history(fin)
    components["cost_of_debt_by_year"] = history

    if history:
        candidate = median([rate for _, rate in history])
        if SANE_COST_OF_DEBT[0] <= candidate <= SANE_COST_OF_DEBT[1]:
            cost_of_debt = record_input("cost_of_debt", candidate, "derived",
                                        _cost_of_debt_detail(fin, history))
        else:
            cost_of_debt = record_input(
                "cost_of_debt", rf + DEFAULT_DEBT_SPREAD, "default",
                f"implied rate {candidate:.1%} outside plausible range; used risk-free + "
                f"{DEFAULT_DEBT_SPREAD:.0%} spread")
    else:
        cost_of_debt = record_input(
            "cost_of_debt", rf + DEFAULT_DEBT_SPREAD, "default",
            f"our data source has no usable interest expense in any "
            f"year; used risk-free + {DEFAULT_DEBT_SPREAD:.0%} spread")

    # THE MARGINAL RATE, NOT THE EFFECTIVE ONE, and the two disagree on
    # screen often enough that the reason belongs here.
    #
    # Interest is deducted against the NEXT pound of taxable income, so the
    # shield is worth the rate that pound is taxed at. An effective rate is
    # low for reasons - credits, where profits are booked, timing - that do
    # not make a marginal deduction worth less. Damodaran and Koller both
    # say marginal; this used the effective rate, which understated the
    # shield for exactly the companies whose effective rate is furthest
    # below statutory.
    #
    # It also squared badly with the rest of the model: the cash flows are
    # taxed at an effective rate CONVERGING to this same marginal rate by
    # the final forecast year, so discounting them with a shield priced at
    # today's effective rate was two different answers to one question.
    #
    # Measured over AAPL, MSFT, KO, IBM, VZ and F, the largest move in WACC
    # is KO's 0.026pp. The companies with a low effective rate have almost
    # no debt, and the leveraged ones already sit near the marginal rate.
    # The change is right rather than consequential, which is the best kind
    # to make.
    after_tax_cost_of_debt = cost_of_debt * (1 - MARGINAL_TAX_RATE)

    # --- Capital structure weights -----------------------------------------
    equity_value, equity_source = equity_value_of(fin)
    debt_value = total_debt_of(fin.balance[0]) if fin.balance else 0.0
    capital = equity_value + debt_value

    # WHICH PATH RAN, carried into the response's wacc build-up.
    #
    # No secrets and no values that are not already published beside them:
    # a label naming the source, and two booleans saying whether the two
    # inputs the fallback needs were there at all. Production served a
    # zero equity value for days and there was no way to tell from outside
    # whether the market cap was missing, the price was, or the share
    # count - and therefore no way to fix it without guessing.
    components.update({
        "equity_value_source": equity_source,
        "profile_market_cap_present": num(fin.profile, "marketCap") > 0,
        "profile_price_present": num(fin.profile, "price") > 0,
        "share_count_present": bool(
            fin.income and num(fin.income[0], "weightedAverageShsOutDil") > 0),
    })

    components.update({
        "risk_free_rate": rf,
        "equity_risk_premium": erp,
        "beta": beta,
        "cost_of_equity": cost_of_equity,
        "cost_of_debt": cost_of_debt,
        "after_tax_cost_of_debt": after_tax_cost_of_debt,
        # The rate the SHIELD is priced at, which is the marginal one. Named
        # so the panel can say "at 25% tax" and have that agree with the
        # "Tax rate, long run" slider a reader can see further down.
        "tax_rate": MARGINAL_TAX_RATE,
        # What the company actually paid, kept because the workbook and the
        # diagnostics both report it and it is a different fact.
        "effective_tax_rate": tax_rate,
        "equity_value": equity_value,
        "debt_value": debt_value,
    })

    if capital <= 0:
        return None, "market value of equity and debt could not be established", components

    # NO EQUITY VALUE MEANS NO WEIGHTS, NOT A DEBT-ONLY WACC.
    #
    # The test above only caught equity and debt BOTH being absent. With
    # debt alone the sum stayed positive, the weights came out 0% equity
    # against 100% debt, and WACC silently became the after-tax cost of
    # debt - a third of the right rate, with the cost of equity computed
    # and then discarded. See MIN_EQUITY_WEIGHT.
    #
    # `assess_suitability` refuses this outright, which is the behaviour a
    # reader meets. This is here as well because the speculative and
    # hypothetical paths derive assumptions without going through it, and
    # a rate this wrong should not survive anywhere.
    if equity_value <= 0 or equity_value / capital < MIN_EQUITY_WEIGHT:
        # The source is named IN THE MESSAGE, not only in `components`.
        #
        # A refusal carries no WACC build-up - there is no result to hang
        # one on - so the diagnostic added beside the weights is invisible
        # at exactly the moment it is needed. This string is published in
        # the refusal's assumption sourcing, which is the one surface that
        # survives.
        return (None,
                f"market value of equity could not be established "
                f"({equity_source}), so the capital structure weights are "
                f"unknown",
                components)

    weight_equity = equity_value / capital
    weight_debt = debt_value / capital
    components["weight_equity"] = weight_equity
    components["weight_debt"] = weight_debt

    wacc = weight_equity * cost_of_equity + weight_debt * after_tax_cost_of_debt
    components["wacc"] = wacc

    if not (SANE_WACC[0] <= wacc <= SANE_WACC[1]):
        return None, f"computed WACC of {wacc:.1%} is outside the plausible range", components

    detail = (f"Equity costs {cost_of_equity:.2%}, from the risk-free rate of "
              f"{rf:.2%} plus a beta of {beta:.3g} × the equity risk premium "
              f"of {erp:.2%}. Debt costs {cost_of_debt:.2%} before tax and "
              f"{after_tax_cost_of_debt:.2%} after it. The company is funded "
              f"{weight_equity:.1%} by equity and {weight_debt:.1%} by debt, "
              f"so those two costs are blended in that proportion, giving "
              f"{wacc:.2%}.")
    return wacc, detail, components


def _ratio_series(rows: list[dict], denominator_rows: list[dict],
                  numerator: str, absolute: bool = False
                  ) -> tuple[list[float], int]:
    """Each year's `numerator` over revenue, newest first, with a count of
    the years dropped because the numerator was not reported.

    A year with no figure is not a year of zero. It is dropped, and the
    count comes back so the caller can say how many of the years it claims
    to have measured it actually measured.
    """
    out, skipped = [], 0
    for row, den_row in zip(rows, denominator_rows):
        den = num(den_row, "revenue")
        if den <= 0:
            continue
        value = reported(row, numerator)
        if value is None:
            skipped += 1
            continue
        out.append(abs(value) / den if absolute else value / den)
    return out, skipped


def _ttm_capex_ratio(fin: CompanyFinancials) -> float | None:
    """Trailing capex as a share of trailing revenue, or None.

    A ratio of two figures reported in the same currency, so it needs no
    conversion: the scalar cancels. Reading it off the raw trailing values is
    therefore both simpler and safer than converting first.
    """
    ttm = getattr(fin, "ttm", None)
    if ttm is None:
        return None
    capex = ttm.values.get("capex")
    revenue = ttm.values.get("revenue")
    if capex is None or not revenue or revenue <= 0:
        return None
    return abs(float(capex)) / float(revenue)


def derive_assumptions(fin: CompanyFinancials,
                       overrides: dict | None = None) -> DerivedAssumptions:
    """
    Build a starting assumption set for *fin* from its own history.

    `overrides` maps any Assumptions field name to a user-supplied value, which
    wins over both derived and default values and is recorded as such. These
    are starting points meant to be adjusted, not answers.
    """
    overrides = dict(overrides or {})
    income = fin.income
    balance = fin.balance
    cashflow = fin.cashflow

    provenance: dict[str, Provenance] = {}
    wacc_inputs: dict[str, Provenance] = {}
    diagnostics: dict = {}

    def _record_into(store: dict, name: str, value: float, source: str, detail: str,
                     **clamp) -> float:
        if name in overrides:
            supplied = float(overrides[name])
            # The allowed range describes the control, not the value, so it
            # survives the override: a slider the user has moved still needs
            # to know how far it may travel.
            low = clamp.get("allowed_min")
            high = clamp.get("allowed_max")
            # ...and where there is a range, it is a limit, not a label. This
            # used to be reported and then ignored: the API would answer a
            # request for a terminal growth above the company's own ceiling
            # with a number, while the same response carried the range that
            # number broke. Only terminal growth carries a range today, and
            # for it the ceiling is the whole point of the control - above
            # the risk-free rate, or within 1.5 points of WACC, the Gordon
            # perpetuity stops meaning anything and starts dividing by a gap
            # that is about to go negative. A caller that asks for that has
            # asked for a number no one should act on, so it is refused
            # rather than served.
            # Years are not a percentage. Every ranged assumption was a
            # rate until the forecast horizon became adjustable, and the
            # message formatted them all as one: asking for a five-year
            # forecast was refused with "must be at least 1000.0000%; got
            # 500.0000%", which tells a caller nothing about what to send
            # instead.
            def _as_text(number: float) -> str:
                return (f"{int(round(number))}" if name in _COUNTED_IN_YEARS
                        else f"{number:.4%}")

            if low is not None and supplied < low - _RANGE_TOLERANCE:
                raise ValueError(
                    f"{name} must be at least {_as_text(low)}; "
                    f"got {_as_text(supplied)}")
            if high is not None and supplied > high + _RANGE_TOLERANCE:
                raise ValueError(
                    f"{name} must be at most {_as_text(high)} for this "
                    f"company; got {_as_text(supplied)}")
            store[name] = Provenance(
                name, supplied, "override",
                f"supplied by caller (would have been {value:.4g} from {source})",
                allowed_min=low, allowed_max=high)
            return supplied
        store[name] = Provenance(name, value, source, detail, **clamp)
        return value

    def record(name: str, value: float, source: str, detail: str, **clamp) -> float:
        return _record_into(provenance, name, value, source, detail, **clamp)

    def record_input(name: str, value: float, source: str, detail: str) -> float:
        return _record_into(wacc_inputs, name, value, source, detail)

    def derive(name: str, value: float | None, bounds: tuple[float, float],
               detail: str, fallback: float, fallback_detail: str) -> float:
        """Record a derived value, clamping it and noting if the clamp bit."""
        if value is None:
            return record(name, fallback, "default", fallback_detail)
        clamped, was_clamped = _clamp(value, bounds)
        if was_clamped:
            return record(name, clamped, "derived (clamped)",
                          f"{detail}; the measured {value:.1%} is outside "
                          f"the {bounds[0]:.0%} to {bounds[1]:.0%} this model "
                          f"will assume, so it was held at {clamped:.1%}",
                          raw=value, limit=clamped, why="range")
        return record(name, clamped, "derived", detail)

    # --- Revenue history ---------------------------------------------------
    revenues = [num(r, "revenue") for r in income]
    years = [r.get("fiscalYear", "?") for r in income]
    diagnostics["revenue_by_year"] = list(zip(years, revenues))
    # The latest year's own growth, which is what year one of the forecast
    # uses. Separate from the measured trend on purpose: what a company just
    # did and what it has been doing are two different claims, and a single
    # rate said the same thing about both.
    diagnostics["latest_revenue_growth"] = (
        revenues[0] / revenues[1] - 1
        if len(revenues) >= 2 and revenues[1] > 0 and revenues[0] > 0
        else None)

    # --- Revenue growth: endpoint CAGR over a FIXED window -----------------
    #
    # The window is GROWTH_WINDOW_YEARS and not len(revenues), so the figure
    # does not change when a source returns an extra year of history. See
    # the note on GROWTH_WINDOW_YEARS.
    growth_value, growth_detail = None, ""
    series = revenues[:GROWTH_WINDOW_YEARS + 1]
    if len(series) >= 2:
        newest, oldest = series[0], series[-1]
        periods = len(series) - 1
        if oldest > 0 and newest > 0:
            cagr = (newest / oldest) ** (1 / periods) - 1
            growth_value = cagr
            growth_detail = (f"{periods}-year revenue CAGR, "
                             f"FY{years[periods]}-FY{years[0]} "
                             f"({oldest / 1e9:,.1f}bn -> {newest / 1e9:,.1f}bn)")
            if periods < GROWTH_WINDOW_YEARS:
                # Said rather than implied. A two-year CAGR is a weaker
                # measurement than a three-year one and the reader is
                # entitled to know which they have.
                growth_detail += (
                    f"; only {len(series)} years of revenue history, so the "
                    f"usual {GROWTH_WINDOW_YEARS}-year window could not be "
                    "used")
    revenue_growth = derive(
        "revenue_growth", growth_value, CLAMP_REVENUE_GROWTH, growth_detail,
        DEFAULT_TERMINAL_GROWTH, "insufficient revenue history; fell back to terminal growth",
    )

    # --- Ratio medians over the recent window ------------------------------
    window = income[:RATIO_WINDOW]
    cf_window = cashflow[:RATIO_WINDOW]

    def median_ratio(rows: list[dict], numerator: str, denominator_rows: list[dict],
                     denominator: str = "revenue", absolute: bool = False
                     ) -> tuple[float | None, int, int]:
        """(median, years measured, years skipped for want of a figure).

        A year whose numerator was never reported is dropped rather than
        scored as zero - the distinction that cost Amazon 70% of its value
        through the tax rate, and that would cost more than twice that
        through capital spending.
        """
        ratios, skipped = [], 0
        for row, den_row in zip(rows, denominator_rows):
            den = num(den_row, denominator)
            if den <= 0:
                continue
            value = reported(row, numerator)
            if value is None:
                skipped += 1
                continue
            ratios.append(abs(value) / den if absolute else value / den)
        return (median(ratios) if ratios else None), len(ratios), skipped

    def measured(detail: str, years: int, skipped: int) -> str:
        """The detail line, with the years it could not measure named."""
        if skipped:
            return (f"{detail}; our data source has no figure "
                    f"for {skipped} more")
        return detail

    # Operating margin, over its OWN window - wider than RATIO_WINDOW,
    # because a one-off charge is almost never in the latest year and three
    # years is too few to tell a pattern from its exception.
    margin_history = [
        (reported(row, "operatingIncome") or 0.0) / num(row, "revenue")
        for row in income[:MARGIN_WINDOW]
        if num(row, "revenue") > 0
        and reported(row, "operatingIncome") is not None
    ]
    margin_skipped = len(income[:MARGIN_WINDOW]) - len(margin_history)
    if margin_history:
        margin_value, margin_rule, margin_why = margin_from_history(
            margin_history)
        diagnostics["operating_margin_rule"] = margin_rule
        diagnostics["operating_margin_window"] = list(margin_history)
        diagnostics["operating_margin_trend_span"] = margin_trend_span(
            margin_history)
        if margin_skipped:
            margin_why += (f"; our data source has no figure for "
                           f"{margin_skipped} more")
    else:
        margin_value, margin_why = None, ""
    operating_margin = derive(
        "operating_margin", margin_value, CLAMP_OPERATING_MARGIN, margin_why,
        0.0,
        ("our data source has no operating income for any year; "
         "assumed nil"
         if margin_skipped else "no usable revenue history; assumed nil"),
    )
    diagnostics["operating_margin_by_year"] = [
        (r.get("fiscalYear"),
         (reported(r, "operatingIncome") / num(r, "revenue"))
         if num(r, "revenue") > 0 and reported(r, "operatingIncome") is not None
         else None)
        for r in income
    ]

    # --- Effective tax rate ------------------------------------------
    #
    # Three sources, tried in order of how directly they answer the
    # question. The fall-through is about the quality of the data, never
    # about the answer being inconvenient: a company that genuinely pays
    # very little keeps its rate.
    #
    #   1. The reported provision over pre-tax income, across profitable
    #      years that actually reported a provision.
    #   2. Yahoo's own normalized effective rate, where the reported
    #      figures are missing, negative, or measuring one-off items.
    #   3. The US statutory rate, said out loud as a default.
    #
    # The first of those used to be the only one, and it read a year with
    # no tax line as a year of no tax: `num` returns zero for an absent
    # field, and Yahoo serves a datacentre IP a thinner income statement
    # than it serves a laptop. Amazon came out of the deployed backend at
    # $61.63 a share against $36.09 from the same code run locally. Zero
    # tax is the single most value-inflating thing this model can assume,
    # and it was being inferred from silence.
    tax_ratios: list[float] = []
    profitable_years = 0      # years that could have shown a rate
    unreported_years = 0      # ...of which, none did
    for row in window:
        pretax = num(row, "incomeBeforeTax")
        if pretax <= 0:
            continue          # a loss produces a benefit, not a rate
        profitable_years += 1
        expense = reported(row, "incomeTaxExpense")
        if expense is None:
            unreported_years += 1
            continue
        tax_ratios.append(expense / pretax)

    reported_rate = median(tax_ratios) if tax_ratios else None
    spread = max(tax_ratios) - min(tax_ratios) if len(tax_ratios) > 1 else 0.0

    normalized = [r for r in (reported(row, "effectiveTaxRate")
                              for row in window) if r is not None]
    normalized_rate = median(normalized) if normalized else None

    # Why the reported figures cannot be used, in words, or "" if they can.
    # The tests are symmetric: a median too low to be a rate, and a median
    # too high to be one, each confirmed by a second signal before the
    # reported figures are set aside. Neither fires on a number that is
    # merely unusual - only on one the data cannot support.
    if reported_rate is None:
        # "no profitable year" IS a fact about the company, drawn
        # from figures we have. A missing tax provision is not: it
        # is in every income statement ever filed.
        rejected = ("our data source has no tax figure for "
                    + count(profitable_years, "profitable year")
                    if profitable_years
                    else "no profitable year in the window")
    elif reported_rate <= 0:
        rejected = (f"the reported provisions median to {reported_rate:.1%}, "
                    "which is a one-off benefit rather than a rate this "
                    "company pays")
    elif reported_rate < TAX_IMPLAUSIBLY_LOW and spread > TAX_VOLATILE_SPREAD:
        rejected = (f"the reported provisions swing {spread:.0%} across the "
                    f"window and median to {reported_rate:.1%}, which "
                    "measures one-off items rather than a rate")
    elif (reported_rate > TAX_IMPLAUSIBLY_HIGH
          and normalized_rate is not None
          and abs(reported_rate - normalized_rate)
          > TAX_NORMALIZED_DISAGREEMENT):
        rejected = (f"the reported provisions median to {reported_rate:.1%}, "
                    "inflated by one-off levies and impairments, against a "
                    f"published rate of {normalized_rate:.1%}")
    else:
        rejected = ""

    if not rejected:
        tax_value = reported_rate
        tax_detail = ("median effective rate over "
                      + count(len(tax_ratios), "profitable year"))
        if unreported_years:
            # Said out loud, because a rate drawn from one year of three is
            # a weaker number than the same rate drawn from three.
            tax_detail += (f"; our data source has no tax figure "
                           f"for {unreported_years} more")
    elif normalized_rate is not None:
        tax_value = normalized_rate
        tax_detail = (f"normalized effective rate as published, median over "
                      f"{count(len(normalized), 'year')}, because {rejected}")
    else:
        tax_value = None
        tax_detail = ""

    tax_rate = derive(
        "tax_rate", tax_value, CLAMP_TAX_RATE, tax_detail,
        FALLBACK_TAX_RATE,
        f"tax data unavailable ({rejected}, and no normalized rate was "
        "published); used US statutory rate",
    )
    diagnostics["tax_rate_by_year"] = [
        (row.get("fiscalYear", "?"),
         (reported(row, "incomeTaxExpense") / num(row, "incomeBeforeTax")
          if num(row, "incomeBeforeTax") > 0
          and reported(row, "incomeTaxExpense") is not None else None),
         reported(row, "effectiveTaxRate"))
        for row in window
    ]

    # D&A and capex come from the cash flow statement, which reports them as
    # actual cash movements rather than accounting allocations.
    da_value, da_years, da_skipped = median_ratio(
        cf_window, "depreciationAndAmortization", window)
    da_pct = derive(
        "da_pct", da_value, CLAMP_DA_PCT,
        measured(f"median D&A / revenue over {da_years} years",
                 da_years, da_skipped),
        0.0, "no cash flow history",
    )

    # --- Capex: where it is now, and where it settles ----------------------
    #
    # Two numbers rather than one. A three-year median applied flat to every
    # projected year understates a company mid-buildout by construction - the
    # median of a rising series is its middle year, a level already left
    # behind - and that understatement is worth 71% of Alphabet's value and
    # 114% of Meta's. Holding the current rate forever is the opposite error.
    #
    # So the projection starts at what the company is spending now and glides
    # to a normalized level. See dcf.capex_path().
    capex_ratios, capex_skipped = _ratio_series(
        cf_window, window, "capitalExpenditure", absolute=True)

    # The anchor: the mean, not the median, of the recent past. For a series
    # that trends, the mean sits closer to where the company is heading - it
    # registers how far the level moved, where the median only reports which
    # year was in the middle. On a flat series the two are the same number to
    # within a rounding error, which is why this is a near no-op for the
    # companies that are not ramping.
    capex_terminal_value = (sum(capex_ratios) / len(capex_ratios)
                            if capex_ratios else None)

    # If no year reported capital spending, the fallback cannot be nil.
    # Nil capex is the single most value-inflating assumption available to
    # this model - worth +111% on Alphabet, three times what a zero tax
    # rate was worth - and a company that reported nothing is not a company
    # that spent nothing. Depreciation is the standing proxy for the
    # spending needed to keep the existing asset base intact, so a business
    # whose capital spending did not arrive is modelled as replacing what
    # it consumes and no more. It is a convention, it is named as one, and
    # it is bounded by the company's own figures rather than by zero.
    capex_missing_detail, capex_assumed = "", 0.0
    if capex_terminal_value is None:
        if da_value is not None:
            capex_assumed = da_value
            capex_missing_detail = (
                f"our data source has no capital spending for "
                f"{count(capex_skipped, 'year')}; assumed equal to "
                f"depreciation at {da_value:.1%} of revenue")
        else:
            capex_missing_detail = (
                "our data source has neither capital spending nor "
                "depreciation; assumed nil, which flatters the "
                "valuation")

    capex_terminal_pct = derive(
        "capex_terminal_pct", capex_terminal_value, CLAMP_CAPEX_PCT,
        measured(f"mean capex / revenue over {len(capex_ratios)} years",
                 len(capex_ratios), capex_skipped),
        capex_assumed, capex_missing_detail or "no cash flow history",
    )

    # The start: trailing-twelve-month intensity, the same figure the base
    # year displays, so year one of the projection visibly IS the base year.
    #
    # It is a ratio of two figures converted by the same scalar, so no
    # currency conversion is needed or wanted here - the rate cancels.
    ttm_capex_ratio = _ttm_capex_ratio(fin)
    if ttm_capex_ratio is not None:
        capex_value = ttm_capex_ratio
        # The whole glide in one line, because the number on screen is only
        # the first year of it and a reader seeing 33.9% is entitled to know
        # the forecast does not hold it there.
        capex_detail = (
            f"capex / revenue, trailing twelve months; fades from "
            f"{ttm_capex_ratio:.1%} (current) to {capex_terminal_pct:.1%} "
            f"(3-yr mean) over the forecast")
    else:
        # Our data source carries no trailing capital expenditure for
        # Alibaba, which files one. Falling back to the
        # median keeps the old behaviour for the start as well as the anchor,
        # which collapses the fade to a flat line - the honest outcome when
        # there is nothing current to fade from.
        capex_value, capex_years, skipped = median_ratio(
            cf_window, "capitalExpenditure", window, absolute=True)
        capex_detail = measured(
            f"median capex / revenue over {capex_years} years "
            "(our data source has no trailing figure)",
            capex_years, skipped)
    capex_pct = derive(
        "capex_pct", capex_value, CLAMP_CAPEX_PCT, capex_detail,
        capex_assumed, capex_missing_detail or "no cash flow history",
    )
    diagnostics["capex_by_year"] = [
        (r.get("fiscalYear", "?"), ratio)
        for r, ratio in zip(window, capex_ratios)
    ]

    # --- Change in NWC as a share of revenue growth ------------------------
    # The working capital a business ties up, as the share of revenue it has
    # actually held - not the change between two years.
    #
    # This was a two-endpoint delta: (NWC_newest - NWC_oldest) divided by the
    # change in revenue. It is the same shape of mistake the revenue CAGR
    # used to make, and it failed the same way. Two endpoints cannot tell a
    # structural ratio from a transitional drift, and when a company's
    # working capital is drifting the delta reports the drift as if it were
    # the structure.
    #
    # Alibaba is the case that exposed it. Its working capital is negative -
    # a marketplace collects from buyers before it pays merchants, so growth
    # is funded by the float - but it has been eroding, from -23.0% of
    # revenue to -15.1% over four years. The delta read that erosion as
    # +0.292: every extra dollar of revenue consumes 29 cents. Carried into
    # a perpetuity that assumes the ratio swings 44 points, crosses zero in
    # year eight and settles at +29%, which nothing in the filings proposes.
    # It made the company appear to destroy value by growing.
    #
    # A median of year-on-year changes does not fix it and was measured
    # rather than assumed: for Alibaba it gives +0.459, worse than the
    # endpoint, because every delta over this window carries the same drift.
    # The disagreement is not noise against robustness. It is two different
    # questions - "how has working capital moved lately" against "what share
    # of revenue does this business tie up" - and only the second is a
    # statement about the next thirty years.
    #
    # So the level, across every year rather than the latest, and the median
    # rather than the mean so that one unusual balance-sheet date cannot
    # carry it. Where the ratio really is stable the two methods agree, and
    # most companies barely move.
    nwc_value, nwc_detail = None, ""
    ratios, nwc_skipped = [], 0
    for row, revenue in zip(balance, revenues):
        if revenue <= 0:
            continue
        working_capital = _net_working_capital(row)
        if working_capital is None:
            # A balance sheet that does not split current from non-current,
            # which is every bank and most insurers. Reading that as nil
            # working capital would be a claim about the business drawn
            # from the absence of a classification.
            nwc_skipped += 1
            continue
        ratios.append(working_capital / revenue)
    if ratios:
        nwc_value = median(ratios)
        nwc_detail = measured(
            f"median working capital as a share of revenue across "
            f"FY{years[-1]}-FY{years[0]} ({len(ratios)} years)",
            len(ratios), nwc_skipped)
        diagnostics["nwc_ratios"] = ratios
    nwc_pct = derive(
        "nwc_pct", nwc_value, CLAMP_NWC_PCT, nwc_detail,
        0.0,
        ("our data source has no current assets and liabilities on "
         "any balance sheet; working capital assumed to stay flat"
         if nwc_skipped else
         "no year had revenue to measure working capital against"),
    )

    # --- WACC: derived from CAPM + the company's own capital structure -----
    # Derived after tax_rate, which the after-tax cost of debt depends on.
    wacc_value, wacc_detail, wacc_components = _derive_wacc(fin, tax_rate, record_input)
    diagnostics["wacc_components"] = wacc_components

    if wacc_value is None:
        wacc = record("wacc", DEFAULT_WACC, "default",
                      f"derivation failed ({wacc_detail}); fell back to global default")
    else:
        wacc = record("wacc", wacc_value, "derived", wacc_detail)

    # --- Terminal growth: the rate is the ceiling, not a suggestion --------
    #
    # The slider runs from nothing to the current risk-free rate and rests at
    # the top. That is a deliberate shape. Long-run growth above the
    # risk-free rate is the assumption that quietly produces enormous
    # figures, so rather than leaving it reachable and warning about it, it
    # is simply not offered: the user can argue the company down from the
    # rate, never up past it.
    #
    # The ceiling is held below WACC as well, because a perpetuity divides by
    # the gap between them. For a company whose cost of capital is close to
    # the risk-free rate the binding limit is WACC, not the rate.
    #
    # The range is company-specific, so it travels with the value rather than
    # living in the control.
    rf_for_growth = wacc_components.get("risk_free_rate")
    wacc_ceiling = max(wacc - TERMINAL_GROWTH_SAFETY_MARGIN, 0.0)

    if rf_for_growth is None:
        ceiling = min(LONG_RUN_NOMINAL_GROWTH, wacc_ceiling)
        terminal_growth = record(
            "terminal_growth", ceiling, "default",
            f"no risk-free rate available; the ceiling is "
            f"{long_run_growth_source()}, held at least "
            f"{TERMINAL_GROWTH_SAFETY_MARGIN * 100:.0f} percentage points "
            "below WACC; adjustable "
            "downward to 0%",
            allowed_min=0.0, allowed_max=ceiling)
        diagnostics["terminal_growth_capped"] = ceiling < LONG_RUN_NOMINAL_GROWTH
        diagnostics["terminal_growth_uncapped"] = LONG_RUN_NOMINAL_GROWTH
    else:
        uncapped = float(rf_for_growth)
        ceiling = max(terminal_growth_ceiling(uncapped, wacc), 0.0)
        capped = ceiling < uncapped

        # Which of the three limits produced the number, said plainly. A
        # reader who wants to argue with the figure needs to know which
        # argument to have.
        if ceiling >= uncapped - 1e-12:
            why = ("defaults to the current risk-free rate (US 10-year "
                   "Treasury), which is the lowest of the three limits here")
        elif ceiling >= LONG_RUN_NOMINAL_GROWTH - 1e-12:
            why = (f"held at {long_run_growth_source()} rather than at the "
                   f"{uncapped:.2%} risk-free rate, because no company "
                   "outgrows its own economy in perpetuity")
        else:
            why = (f"held {TERMINAL_GROWTH_SAFETY_MARGIN * 100:.0f} "
                   "percentage points below this "
                   f"company's {wacc:.2%} discount rate, which binds before "
                   f"either the {uncapped:.2%} risk-free rate or long-run "
                   "growth; that minimum spread is a modelling judgement "
                   "rather than a published standard, chosen so an ordinary "
                   "error in the discount rate cannot dominate a terminal "
                   "value that is most of the answer")
        detail = f"{why}; adjustable downward to 0%"

        terminal_growth = record("terminal_growth", ceiling, "derived", detail,
                                 allowed_min=0.0, allowed_max=ceiling)
        diagnostics["terminal_growth_capped"] = capped
        diagnostics["terminal_growth_uncapped"] = uncapped
        diagnostics["terminal_growth_binding"] = (
            "risk_free_rate" if ceiling >= uncapped - 1e-12
            else "long_run_growth"
            if ceiling >= LONG_RUN_NOMINAL_GROWTH - 1e-12 else "wacc_margin")

    diagnostics["terminal_growth_ceiling"] = ceiling

    # --- The growth structure ----------------------------------------------
    #
    # Three rates rather than one, because a single held rate says the same
    # thing about next year as about year nine and those are not the same
    # claim. What a company just did is close to a fact; what it does in
    # five years is a judgement; what it does in ten is arithmetic
    # converging on the economy's growth rate.
    #
    # Ten years for every company, not only for fast growers. The horizon
    # was five or ten depending on growth, which made the SHAPE of the model
    # depend on the figure being modelled; and a shorter forecast only moves
    # value into the perpetuity, which is the part nobody can check.
    # LENGTHEN ONLY, and the comment above is the reason.
    #
    # A shorter forecast moves value into the perpetuity, which is the one
    # part of the model nobody can check - and it is the direction someone
    # reaches for when they do not like a refusal. Amazon measured $54.99
    # at five years against $35.38 at ten, and nothing about shortening
    # the forecast makes the larger figure more true.
    #
    # Lengthening does the opposite: more of the answer comes from years
    # that are forecast rather than assumed. Apple runs $190.25 at ten
    # years to $224.84 at twenty, with the terminal share falling from
    # 54.8% to 32.8%. That is a reader taking on more of the model, not
    # less, so it is offered.
    projection_years = record(
        "projection_years", DEFAULT_PROJECTION_YEARS, "default",
        f"{DEFAULT_PROJECTION_YEARS} years by default: a shorter forecast "
        f"only moves value into the perpetuity, so it can be lengthened to "
        f"{MAX_PROJECTION_YEARS} but not shortened",
        allowed_min=DEFAULT_PROJECTION_YEARS, allowed_max=MAX_PROJECTION_YEARS)

    # Years two to five hold the measured trend rather than the latest year,
    # which may be a single good or bad twelve months. Derived first,
    # because year one falls back to it where the latest year is unusable.
    years_two_to_five = record(
        "years_two_to_five_growth", revenue_growth, "derived",
        f"the {GROWTH_WINDOW_YEARS}-year rate, held for years two to five")

    latest = diagnostics.get("latest_revenue_growth")
    if latest is None:
        year_one = record(
            "year_one_growth", years_two_to_five, "derived",
            f"the {GROWTH_WINDOW_YEARS}-year rate, because the latest year "
            f"on its own could not be measured")
    else:
        capped, bit = _clamp(latest, (0.0, YEAR_ONE_GROWTH_CAP))
        year_one = record(
            "year_one_growth", capped,
            "derived (clamped)" if bit else "derived",
            (f"the latest financial year's own growth of {latest:.1%}, "
             f"capped at {YEAR_ONE_GROWTH_CAP:.0%}"
             if bit else
             f"the latest financial year's own growth"),
            **({"raw": latest, "limit": capped, "why": "range"} if bit else {}))

    # The shape of the decline from year six is a choice between two named
    # curves, not a quantity, so it stays out of the numeric provenance
    # channel - which exists to say where a NUMBER came from - and is
    # recorded as a diagnostic. Exponential is a ratio and needs both ends
    # positive to mean anything; where they are not, the straight line is
    # used and this says so.
    supplied_pattern = str(
        overrides.get("growth_decline_pattern", DEFAULT_FADE_PATTERN)).lower()
    decline_pattern = (supplied_pattern
                       if supplied_pattern in (FADE_LINEAR, FADE_EXPONENTIAL)
                       else DEFAULT_FADE_PATTERN)
    usable = years_two_to_five > 0 and terminal_growth > 0
    diagnostics["growth_decline_pattern"] = (
        decline_pattern if usable else FADE_LINEAR)
    diagnostics["growth_decline_pattern_source"] = (
        "override" if "growth_decline_pattern" in overrides else "default")
    diagnostics["growth_decline_fell_back"] = (
        decline_pattern == FADE_EXPONENTIAL and not usable)

    # The old single-rate fade is off: the three-phase path replaces it, and
    # running both would apply two different shapes to one forecast.
    fade_enabled = record("fade_enabled", False, "default",
                          "replaced by the three-phase growth path")
    fade_start_year = record("fade_start_year", DEFAULT_FADE_START_YEAR,
                             "default", "unused while the fade is off")
    fade_pattern = DEFAULT_FADE_PATTERN
    diagnostics["fade_pattern"] = fade_pattern
    diagnostics["fade_pattern_source"] = "default"

    # --- How the forecast pays for growth -----------------------------------
    #
    # Two methods, and the difference is what investment is a share OF. The
    # capital-spending path makes it a share of revenue, so a company spends
    # whether or not it is growing. The sales-to-capital rule makes it a
    # share of the growth itself - Damodaran's approach, and the one the
    # terminal rule here already uses.
    #
    # The first is the default because the second divides by invested
    # capital from the balance sheet, and buybacks make that figure
    # unreliable in exactly the way they made book equity unreliable for the
    # discount rate. Measured, it values Meta at $1,152 against a $561
    # price and takes Coinbase negative. It is offered rather than hidden,
    # because for a company mid-build-out it is the more defensible of the
    # two - it lifts Amazon from $34 to $94 and halves its terminal share.
    method = str(overrides.get("reinvestment_method", "capex_path")).lower()
    diagnostics["reinvestment_method"] = method
    if method == "sales_to_capital":
        invested = _invested_capital(fin)
        revenue = num(income[0], "revenue") if income else 0.0
        ratio = (revenue / invested
                 if invested and invested > 0 and revenue > 0 else None)
        if ratio is not None:
            ratio = min(max(ratio, SALES_TO_CAPITAL_CLAMP[0]),
                        SALES_TO_CAPITAL_CLAMP[1])
            diagnostics["sales_to_capital"] = ratio
            # Net capital spending goes to nil and the whole cost of growth
            # moves into the working-capital term, which is already a share
            # of revenue GROWTH rather than of revenue.
            capex_pct = record(
                "capex_pct", da_pct, "override",
                f"net capital spending set to nil: on this method the cost "
                f"of growth is {1 / ratio:.2f} of each new dollar of revenue, "
                f"not a share of all of it")
            capex_terminal_pct = capex_pct
            nwc_pct = record(
                "nwc_pct", 1 / ratio, "override",
                f"the company's own sales-to-capital of {ratio:.2f}: every "
                f"dollar of new revenue costs {1 / ratio:.2f} of capital")
        else:
            diagnostics["sales_to_capital"] = None

    # --- An optional target margin ------------------------------------------
    #
    # Nothing derived. The margin from the filings is the one figure in the
    # model that came from the company rather than from a judgement about
    # the company, and holding it is the honest default. A reader who
    # believes it improves or erodes says so, and says by when.
    target_margin = overrides.get("target_operating_margin")
    margin_year = overrides.get("margin_convergence_year")
    if target_margin is not None:
        target_margin = float(target_margin)
        margin_year = int(margin_year or projection_years)
        record("target_operating_margin", target_margin, "override",
               f"your figure, reached by year {margin_year} from the "
               f"{operating_margin:.1%} in the filings")
        record("margin_convergence_year", float(margin_year), "override",
               "your figure")
    else:
        margin_year = None

    # --- Tax converging to the marginal rate --------------------------------
    marginal_tax = record(
        "marginal_tax_rate", MARGINAL_TAX_RATE, "default",
        f"the US marginal rate, reached by year {int(projection_years)}; the "
        f"effective {tax_rate:.1%} is what was paid, and the reasons it sits "
        f"below the statutory rate expire")

    # --- Terminal return on capital -----------------------------------------
    roic_now = _current_roic(fin, tax_rate)
    if roic_now is None:
        terminal_roic = record(
            "terminal_roic", wacc, "default",
            "the discount rate, because the company's own return on capital "
            "could not be measured; growth then creates no value")
    else:
        halfway = (roic_now + wacc) / 2
        capped, bit = _clamp(halfway, (0.0, TERMINAL_ROIC_CAP))
        # The floor outranks the ceiling, and the order is the whole point.
        #
        # Below a cost of capital of TERMINAL_ROIC_CAP the two orders agree,
        # and that is everywhere the app can currently reach: a measured beta
        # is capped at 4.00, which puts the build-up's ceiling near 22%, and
        # the slider stops at 20%. Above it they disagree. Flooring first and
        # capping second - which is what this did - settles the long-run
        # return BELOW the cost of capital, so a company would be assumed to
        # destroy value by growing, forever. That is the one outcome the
        # floor exists to prevent.
        #
        # The ceiling is a claim about how long a competitive advantage can
        # last. The floor is a claim about whether the arithmetic means
        # anything at all. The second outranks the first.
        if wacc > capped:
            capped, bit = wacc, False
        terminal_roic = record(
            "terminal_roic", capped,
            "derived (clamped)" if bit else "derived",
            (f"halfway from the {roic_now:.1%} it earns now to its "
             f"{wacc:.1%} cost of capital, capped at "
             f"{TERMINAL_ROIC_CAP:.0%}: a perpetual return far above the "
             f"cost of capital is a claim that an advantage never erodes"
             if bit else
             f"halfway from the {roic_now:.1%} it earns now to its "
             f"{wacc:.1%} cost of capital, on the view that competition "
             f"takes about half the excess"),
            **({"raw": halfway, "limit": capped, "why": "range"} if bit else {}))
    diagnostics["current_roic"] = roic_now

    # Sent outright rather than left to be inferred.
    #
    # The Dart engine previews what this one confirms, and it used to decide
    # whether the perpetuity reinvests by looking for `terminal_roic` in the
    # response and reading its presence as the answer. That worked only
    # because every DCF built here happens to send both. Reading one key to
    # learn about another is a guess that holds until it doesn't, so the
    # answer is stated. Structural rather than adjustable, like
    # `fade_enabled`: the app shows no row for it and sends no override.
    terminal_reinvestment = record(
        "terminal_reinvestment", True, "default",
        "on for every valuation: the perpetuity is built from profit after "
        "the reinvestment that growth requires, not from the last forecast "
        "year's cash flow, which carries whatever that one year happened "
        "to spend")

    # --- Where investment and depreciation settle ---------------------------
    #
    # Capex already glided to `capex_terminal_pct`. Depreciation's end point
    # is set so the LAST forecast year reinvests exactly what the perpetuity
    # does - otherwise the two are a year apart and charge different amounts
    # for the same thing. Amazon's year ten reinvested 7.3% of revenue while
    # the perpetuity starting the next year reinvested 2.3%, and that five
    # point step was most of why its terminal value reached 160% of
    # enterprise value.
    # THE SEAM MATCH IS NOT HERE, AND THIS IS WHY.
    #
    # Setting depreciation so the last forecast year reinvests exactly what
    # the perpetuity does closes the seam - Amazon's terminal value fell
    # from 160% of enterprise value to 111% - and it breaks three other
    # things, because it makes depreciation a plug rather than a fact about
    # an asset base:
    #
    #   * it neuters the refusal guard. The `negative_fcf` check asks
    #     whether the last forecast year produces cash; a plug that forces
    #     that year's net investment to the small terminal figure means it
    #     always does. No capital-spending rate refuses a company any more,
    #     and Tesla - refused since 1.0.38 for exactly this - is valued.
    #   * it drives depreciation to nil for asset-light companies, which is
    #     not a describable business.
    #   * it drives depreciation to EQUAL capex for heavy ones, which is the
    #     "investment is free" bug 1.0.40 removed, returning by another door.
    #
    # The real fault is in which end gives way. The forecast was made to
    # meet the terminal; it should be the terminal that follows the
    # company's own steady-state investment. That is a change to the
    # terminal rule, not to depreciation, and it is not made here.
    required_net = ((terminal_growth / terminal_roic)
                    * operating_margin * (1 - marginal_tax)
                    if terminal_roic else 0.0)
    diagnostics["terminal_net_investment"] = required_net
    # Depreciation's end point is the industry's own relationship to the
    # investment that produces it: the share of spending a company in
    # this industry covers out of depreciation, from the same Damodaran
    # table 1.0.40 already uses for the speculative path and the
    # hypothetical. One mechanism, three callers.
    cover, cover_industry = depreciation_cover(
        industry_capex_for(fin.ticker))
    da_terminal_pct = record(
        "da_terminal_pct", capex_terminal_pct * cover, "derived",
        f"{cover:.0%} of the {capex_terminal_pct:.1%} invested, which is "
        f"what {cover_industry} companies cover out of depreciation "
        f"(Damodaran); the {capex_terminal_pct * (1 - cover):.1%} gap is "
        f"net investment, and it does not go away")
    diagnostics["mature_cover"] = cover
    diagnostics["mature_cover_industry"] = cover_industry

    assumptions = Assumptions(
        revenue_growth=revenue_growth,
        operating_margin=operating_margin,
        tax_rate=tax_rate,
        da_pct=da_pct,
        capex_pct=capex_pct,
        capex_terminal_pct=capex_terminal_pct,
        nwc_pct=nwc_pct,
        wacc=wacc,
        terminal_growth=terminal_growth,
        projection_years=int(projection_years),
        fade_enabled=bool(fade_enabled),
        fade_start_year=int(fade_start_year),
        fade_pattern=str(fade_pattern),
        year_one_growth=year_one,
        years_two_to_five_growth=years_two_to_five,
        growth_decline_pattern=str(diagnostics["growth_decline_pattern"]),
        marginal_tax_rate=marginal_tax,
        terminal_reinvestment=bool(terminal_reinvestment),
        terminal_roic=terminal_roic,
        da_terminal_pct=da_terminal_pct,
        target_operating_margin=target_margin,
        margin_convergence_year=(int(margin_year) if margin_year else None),
    )

    unknown = (set(overrides) - set(provenance) - set(wacc_inputs)
               - {"fade_pattern", "growth_decline_pattern",
                  "reinvestment_method"})
    if unknown:
        known = sorted(set(provenance) | set(wacc_inputs))
        raise ValueError(
            f"Unknown assumption override(s): {', '.join(sorted(unknown))}. "
            f"Valid names: {', '.join(known)}"
        )

    return DerivedAssumptions(assumptions=assumptions,
                              provenance=provenance,
                              wacc_inputs=wacc_inputs,
                              diagnostics=diagnostics)
