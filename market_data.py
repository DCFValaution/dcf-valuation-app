"""
Market data via Yahoo Finance (yfinance).

Replaces the previous Financial Modeling Prep fetcher. Yahoo is free and
covers far more tickers - companies that FMP's free tier gated behind a paid
plan now return real data.

WHY THIS MODULE LOOKS LIKE THE OLD ONE
--------------------------------------
Everything downstream - assumption derivation, the suitability guard, the DCF
engine, the API and the Excel export - reads statement rows as dicts with
FMP's field names (`revenue`, `operatingIncome`, `shortTermDebt`, ...). Rather
than rewrite all of that, this module normalises Yahoo's DataFrames into
exactly that shape. The mapping is the only thing that changed; the contract
is identical, which is why no other module needed touching.

FIELD MAPPING, VERIFIED NOT GUESSED
-----------------------------------
Yahoo labels rows differently from FMP, and its labels are not stable across
companies. Every mapping below was checked against real responses, and the
AAPL FY2025 figures reconcile exactly with the FMP numbers the model was
previously verified against:

    Total Revenue                                416,161mm   exact
    Operating Income                             133,050mm   exact
    Pretax Income / Tax Provision        132,729 / 20,719mm  exact
    Diluted Average Shares                      15,004.7mm   exact
    Current Debt + Long Term Debt                 98,657mm   exact
    Cash + Other STI + Investments And Advances  132,420mm   exact
    Depreciation And Amortization                 11,698mm   exact

Two mappings remain judgement calls, kept identical to the treatment the
model was built and tested against:

  total_debt = Current Debt + Long Term Debt
      Excludes capital leases. Yahoo also publishes "Total Debt" and
      "... And Capital Lease Obligation" variants; the unqualified pair is
      the lease-free figure.

  cash = Cash And Cash Equivalents + Other Short Term Investments
         + Investments And Advances
      Includes LONG-term marketable securities. Yahoo's
      "Cash Cash Equivalents And Short Term Investments" (54,697 for AAPL)
      omits the long-term portfolio and badly understates the cash a DCF
      should credit.

LABELS VARY BY INDUSTRY
-----------------------
Berkshire publishes no "Operating Income" line at all, and no current
assets/liabilities, because insurers do not present a classified balance
sheet. Every lookup is therefore a fallback chain rather than a single name,
and a missing line degrades to a documented default instead of an exception.

NO API KEY
----------
Yahoo needs no credentials, so the FMP_API_KEY dependency is gone entirely.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable, Iterable, Sequence

import price_source
from dcf import BaseYearData
from public_data import (ECB_ATTRIBUTION, TREASURY_COLUMNS, ecb_fx_rate,
                         treasury_par_yield)

# yfinance chats to stderr about 404s and retries. In a server that is noise
# on someone else's terminal, and it is not how this module reports failure.
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

import yfinance as yf  # noqa: E402  (import after the logger is quieted)

try:  # pragma: no cover - depends on the installed yfinance version
    from yfinance.exceptions import YFRateLimitError
except Exception:  # pragma: no cover
    class YFRateLimitError(Exception):
        """Placeholder when the installed yfinance predates this exception."""

DEFAULT_HISTORY_YEARS = 5


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class MarketDataError(Exception):
    """Any data-source failure, carrying a human-readable message."""


class TickerNotFoundError(MarketDataError):
    """
    The symbol is unknown, delisted, or has no financial statements to value.

    Maps to HTTP 404. Covers ETFs and funds too: they quote fine but publish
    no income statement, so there is nothing to build a DCF from.
    """


# What a reader is told when the market data needed to value a company
# did not arrive. One definition, because there is one situation: the
# suitability guard reaches it from the equity value and `_resolve_shares`
# reaches it from the share count, and a reader should not be able to
# tell which noticed first.
MARKET_DATA_UNAVAILABLE = (
    "Market data for this company isn't available right now, so the "
    "discount rate can't be worked out. Try again later."
)


# The same situation as MARKET_DATA_UNAVAILABLE and deliberately not the
# same sentence: that one names the discount rate, which is not what failed
# when the reporting currency cannot be established. Same voice, same
# promise that trying later is worth it.
REPORTING_CURRENCY_DISAGREES = (
    "The two sources for this company's reporting currency don't agree, "
    "so its figures can't be placed on the same footing as its share "
    "price. Rather than show a figure that could be wrong by an exchange "
    "rate, it isn't valued. Try again later."
)

REPORTING_CURRENCY_UNAVAILABLE = (
    "Market data for this company isn't available right now, so the "
    "currency its figures are reported in can't be confirmed. Try again "
    "later."
)


class DataUnavailableError(MarketDataError):
    """
    Yahoo is reachable but did not return usable data right now.

    Distinct from TickerNotFoundError because it is transient: the same
    request may well succeed a minute later. Maps to HTTP 502.
    """


class RateLimitedError(DataUnavailableError):
    """Yahoo is throttling us. Maps to HTTP 429."""


class UnsupportedListingError(MarketDataError):
    """
    The data is real but cannot be used to value this listing correctly.

    Raised for foreign listings whose financial statements are reported in a
    different currency from the quote - see _check_currency(). Permanent for
    that listing rather than transient, so retrying will not help.
    """


# Kept so `except FMPError` in any older caller still works. New code should
# use MarketDataError.
FMPError = MarketDataError


# ---------------------------------------------------------------------------
# Caching
# ---------------------------------------------------------------------------

class _TTLCache:
    """
    Small thread-safe TTL cache.

    Yahoo is rate-limited and flaky, and a single valuation triggers several
    calls; re-fetching the same ticker for every slider confirmation would be
    both slow and a good way to get throttled. Failures are cached too, for a
    shorter period - repeatedly asking about a delisted ticker is exactly the
    traffic that earns a rate limit.
    """

    def __init__(self, ttl_seconds: float, max_entries: int = 256):
        self.ttl = ttl_seconds
        self.max_entries = max_entries
        self._data: dict[Any, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: Any) -> Any | None:
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            stored_at, value = entry
            if time.monotonic() - stored_at > self.ttl:
                self._data.pop(key, None)
                return None
            return value

    def put(self, key: Any, value: Any) -> None:
        with self._lock:
            if len(self._data) >= self.max_entries:
                # Cheap eviction: drop the oldest entry.
                oldest = min(self._data.items(), key=lambda kv: kv[1][0])[0]
                self._data.pop(oldest, None)
            self._data[key] = (time.monotonic(), value)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


# Fundamentals change quarterly; the price inside them is the only fast-moving
# part, and a few minutes of staleness is irrelevant to a DCF.
_FINANCIALS_TTL = 15 * 60
_FAILURE_TTL = 60
_RATE_TTL = 30 * 60

# Beta is built from five years of monthly closes. Another hour of trading
# cannot move it materially, and caching it for that long keeps the chart
# endpoint - the one Yahoo still serves us - from being hammered.
_BETA_TTL = 6 * 60 * 60

_financials_cache = _TTLCache(_FINANCIALS_TTL)
_failure_cache = _TTLCache(_FAILURE_TTL)
_rate_cache = _TTLCache(_RATE_TTL)
# An exchange rate moves continuously, but a valuation that shifted between
# two sliders of the same session would be worse than one a few minutes
# stale: the figure is meant to respond to the assumptions, not to the tape.
_fx_cache = _TTLCache(_RATE_TTL)
_beta_cache = _TTLCache(_BETA_TTL)
# The market series is identical for every ticker, so it is cached apart from
# them: valuing thirty companies costs one index fetch, not thirty.
_market_cache = _TTLCache(_BETA_TTL)
# Relative valuation touches several companies per request. Who watches what
# and which industry a company is in change slowly; prices and trailing
# figures are cached on the same terms as the financials.
_peer_cache = _TTLCache(_BETA_TTL)
_figures_cache = _TTLCache(_FINANCIALS_TTL)
# Trailing figures update once a quarter; they are cached on the same terms as
# the annual statements they sit beside.
_ttm_cache = _TTLCache(_FINANCIALS_TTL)


def clear_caches() -> None:
    """Drop everything cached. Used by tests and after a deliberate refresh."""
    _financials_cache.clear()
    _failure_cache.clear()
    _rate_cache.clear()
    _fx_cache.clear()
    _reporting_currency_cache.clear()
    _currency_sources.clear()
    _beta_cache.clear()
    _market_cache.clear()
    _peer_cache.clear()
    _figures_cache.clear()
    _ttm_cache.clear()
    _search_cache.clear()
    # Prices cache themselves on the market's clock rather than on a TTL, so
    # they live in their own module. Clearing them here keeps "drop
    # everything cached" meaning what it says.
    price_source.clear_caches()


# ---------------------------------------------------------------------------
# Statement rows
# ---------------------------------------------------------------------------

@dataclass
class CompanyFinancials:
    """A company's profile plus aligned multi-year statements, newest first."""
    ticker: str
    profile: dict
    income: list[dict] = field(default_factory=list)
    balance: list[dict] = field(default_factory=list)
    cashflow: list[dict] = field(default_factory=list)

    # What currency the statements are now in, and how they got there.
    #
    # After fetch_financials() the statements are always in the trading
    # currency, so this is a record of what was done rather than something a
    # consumer has to act on. `fx` is None when no conversion was needed; a
    # consumer that ignores it is still correct, which is the point.
    reporting_currency: str = ""
    trading_currency: str = ""
    fx: dict | None = None

    # Trailing-twelve-month and latest-quarter figures, where they could be
    # fetched and trusted. None means the base year comes from the latest
    # annual statements instead.
    #
    # Carried here rather than fetched where it is used, because
    # base_year_from() is a pure function of this object and has to stay one:
    # every test that fakes a company does it by faking fetch_financials, and
    # a second I/O path further down would walk straight past that - reaching
    # the network from an offline suite and, once, valuing the placeholder
    # ticker "GOOD" with Gladstone Commercial's real revenue.
    ttm: "TTMBase | None" = None

    @property
    def company_name(self) -> str:
        return self.profile.get("companyName") or self.ticker

    @property
    def sector(self) -> str:
        return self.profile.get("sector") or "Unknown"

    @property
    def industry(self) -> str:
        return self.profile.get("industry") or "Unknown"

    @property
    def exchange(self) -> str:
        return self.profile.get("exchange") or "?"

    @property
    def years_available(self) -> int:
        return len(self.income)


def num(row: dict, name: str, default: float = 0.0) -> float:
    """Read a numeric field that may legitimately be absent or null."""
    value = row.get(name)
    if value is None:
        return default
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return default if result != result else result  # NaN guard


def reported(row: dict, name: str, default=None) -> float | None:
    """The field as reported, or None where it was not reported at all.

    The companion to `num`, and the distinction between them is the whole
    of a bug that was worth 70% of Amazon's value. `num` reads an absent
    field as zero, which is right for a quantity being added up and wrong
    for one being read as evidence: a missing tax provision is not a tax
    provision of nothing, and a missing capital expenditure is not a
    company that spent nothing.

    Use `num` where zero is the correct reading of silence - an optional
    deduction, a line that genuinely may not exist. Use this one wherever
    the value is evidence for a derived ratio, and let the caller decide
    between skipping the year, falling back, and saying so.
    """
    value = row.get(name)
    if value is None:
        return default
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return default if result != result else result  # NaN guard


def total_debt_of(balance_row: dict) -> float:
    """
    Interest-bearing debt, matching the base-year mapping.

    Excludes capital leases, and stays consistent with base_year_from()
    because this figure is the denominator of the cost-of-debt calculation
    and the D in the WACC weighting.

    Either line may legitimately be absent - plenty of companies carry no
    short-term debt - so an absent line reads as nil here. What cannot be
    read as nil is BOTH being absent, which is a balance sheet that did not
    arrive rather than a company with no borrowings, and nets $0 of debt
    into the equity bridge. debt_was_reported() answers that separately,
    because this function has to keep returning a number for the
    arithmetic around it.
    """
    return num(balance_row, "shortTermDebt") + num(balance_row, "longTermDebt")


def debt_was_reported(balance_row: dict) -> bool:
    """Whether either debt line was actually on the balance sheet."""
    return (reported(balance_row, "shortTermDebt") is not None
            or reported(balance_row, "longTermDebt") is not None)


# ---------------------------------------------------------------------------
# Yahoo -> canonical field mapping
# ---------------------------------------------------------------------------

def _frame_value(frame, names: Sequence[str], column: int) -> float | None:
    """
    First usable value among `names` in the given period column.

    Yahoo's row labels differ by industry, so every lookup is a chain. Returns
    None when nothing matches, so callers can decide between a default and an
    error rather than silently receiving a zero.
    """
    if frame is None or getattr(frame, "empty", True):
        return None
    if column >= frame.shape[1]:
        return None

    for name in names:
        if name not in frame.index:
            continue
        try:
            value = frame.iloc[:, column].loc[name]
        except Exception:
            continue
        # A duplicated label yields a Series; take its first usable entry.
        if hasattr(value, "iloc"):
            candidates: Iterable = value.tolist()
        else:
            candidates = [value]
        for candidate in candidates:
            try:
                number = float(candidate)
            except (TypeError, ValueError):
                continue
            if number == number:  # not NaN
                return number
    return None


def _period_label(frame, column: int) -> tuple[str, str]:
    """(fiscalYear, date) for a period column."""
    try:
        stamp = frame.columns[column]
    except Exception:
        return "?", "?"
    try:
        as_date = stamp.date() if hasattr(stamp, "date") else stamp
        # Yahoo labels the period by its END date. A fiscal year ending in
        # early-calendar months is therefore labelled a year later than a
        # 10-K would call it; harmless for the model, which only uses the
        # ordering, but worth knowing when reading the output.
        return str(as_date.year), str(as_date)
    except Exception:
        return "?", str(stamp)


# --- Rebuilding revenue, rather than substituting for it -------------------
#
# Both of Yahoo's TotalRevenue series were retired in December 2026. The
# obvious replacement, OperatingRevenue, is identical for fifteen of the
# seventeen companies measured, 3.6% below for BABA, and 2.36x ABOVE for
# NVO - where it reported DKK 729.42bn against an income statement that
# reconciles twice to DKK 309.06bn. Gross revenue, set against net-basis
# costs, which put Novo Nordisk on screen at $141.56 against a $41.57
# price.
#
# These two sums are identities of the income statement, not substitutes
# for the top line:
#
#     GrossProfit   + CostOfRevenue   = revenue
#     TotalExpenses + OperatingIncome = revenue
#
# For NVO both give 309.06bn and agree with each other exactly. Across all
# seventeen they equal TotalRevenue wherever TotalRevenue exists. So where
# the top line is missing they rebuild it, and OperatingRevenue is left as
# a last resort rather than the first.
#
# This is the same move _income_row already makes for operating income,
# which it rebuilds from pre-tax income plus interest for the insurers and
# conglomerates that publish no operating line.
_REVENUE_IDENTITIES = (("GrossProfit", "CostOfRevenue"),
                       ("TotalExpenses", "OperatingIncome"))

# Spelled as Yahoo spells them in a statement frame, for the annual path.
_REVENUE_IDENTITIES_FRAME = (("Gross Profit", "Cost Of Revenue"),
                             ("Total Expenses", "Operating Income"))


def _rebuilt_revenue(get, prefix: str = "") -> tuple[float | None, str | None]:
    """(revenue, how) from the first identity whose both halves are present.

    *get* takes a series name and returns a float or None.
    """
    for left, right in _REVENUE_IDENTITIES:
        a, b = get(f"{prefix}{left}"), get(f"{prefix}{right}")
        if a is not None and b is not None:
            return a + b, f"{prefix}{left} + {prefix}{right}"
    return None, None


def _rebuilt_revenue_frame(frame, column: int) -> tuple[float | None, str | None]:
    """The same identities, read from a statement frame."""
    for left, right in _REVENUE_IDENTITIES_FRAME:
        a = _frame_value(frame, (left,), column)
        b = _frame_value(frame, (right,), column)
        if a is not None and b is not None:
            return a + b, f"{left} + {right}"
    return None, None


def _income_row(frame, column: int) -> dict:
    fiscal_year, period_end = _period_label(frame, column)

    # Total Revenue, then the statement's own identities, and only then
    # Operating Revenue - which is a different measurement for at least one
    # filer and silently 2.36x too high for it.
    revenue = _frame_value(frame, ("Total Revenue",), column)
    if revenue is None:
        revenue, _how = _rebuilt_revenue_frame(frame, column)
    if revenue is None:
        revenue = _frame_value(frame, ("Operating Revenue",), column)
    pretax = _frame_value(frame, ("Pretax Income",), column)
    interest = _frame_value(
        frame, ("Interest Expense", "Interest Expense Non Operating"), column)

    # Insurers and some conglomerates publish no "Operating Income" line at
    # all (Berkshire is the case that surfaced this). EBIT is the closest
    # equivalent; failing that, rebuild it from pre-tax income by adding back
    # interest.
    operating_income = _frame_value(
        frame,
        ("Operating Income", "Total Operating Income As Reported", "EBIT"),
        column,
    )
    if operating_income is None and pretax is not None:
        operating_income = pretax + (interest or 0.0)

    return {
        "fiscalYear": fiscal_year,
        "date": period_end,
        "revenue": revenue,
        "operatingIncome": operating_income,
        "incomeBeforeTax": pretax,
        "incomeTaxExpense": _frame_value(frame, ("Tax Provision",), column),
        # Yahoo's own normalized effective rate, carried as a second
        # opinion on the line above. It agrees with the reported provision
        # to about a basis point where both exist - Alphabet .1678/.1680,
        # Coca-Cola .1788/.1788, TSMC .1697/.1697 - and stays sensible
        # exactly where the raw provision does not: AMD's provision swings
        # -2.5%, +19.2%, -70.3% across three profitable years while this
        # row reads 25.6%, 19.0%, 25.8%. It is a rate, not money, so it is
        # deliberately absent from _MONEY_FIELDS_INCOME.
        "effectiveTaxRate": _frame_value(frame, ("Tax Rate For Calcs",), column),
        "interestExpense": abs(interest) if interest is not None else None,
        "weightedAverageShsOutDil": _frame_value(
            frame, ("Diluted Average Shares", "Basic Average Shares"), column),
        "weightedAverageShsOut": _frame_value(
            frame, ("Basic Average Shares",), column),
        "depreciationAndAmortization": _frame_value(
            frame, ("Reconciled Depreciation",), column),
        # For the dividend discount model: earnings available to common
        # shareholders, after preferred dividends, which is what a common
        # dividend is paid out of.
        "netIncomeCommon": _frame_value(
            frame, ("Net Income Common Stockholders",
                    "Diluted NI Availto Com Stockholders", "Net Income"), column),
        "dilutedEPS": _frame_value(frame, ("Diluted EPS", "Basic EPS"), column),
        # For the speculative estimate: a company that loses money on what it
        # sells, before any operating cost, has no path to operating profit.
        "grossProfit": _frame_value(frame, ("Gross Profit",), column),
        # For telling a fee-earning financial from a lender. Interest income
        # is the lender's revenue, not its cost, and a company whose expense
        # line is missing can still be given away by what it earns: probing
        # found fee businesses at or below 2.9% of revenue and lenders at or
        # above 35%.
        "interestIncome": _frame_value(
            frame, ("Interest Income", "Total Interest Income",
                    "Interest Income Non Operating"), column),
        # Underwriting, which no fee business does. Present for insurers even
        # where the industry label says otherwise - an asset manager that
        # earns premiums has an insurer inside it.
        "premiumsEarned": _frame_value(
            frame, ("Net Premiums Earned", "Total Premiums Earned"), column),
        "policyholderBenefits": _frame_value(
            frame, ("Policyholder Benefits Gross", "Policyholder Benefits Ceded",
                    "Total Policyholder Benefits"), column),
    }


def _balance_row(frame, column: int) -> dict:
    fiscal_year, period_end = _period_label(frame, column)

    short_investments = _frame_value(
        frame, ("Other Short Term Investments",), column) or 0.0
    long_investments = _frame_value(
        frame, ("Investments And Advances", "Long Term Equity Investment"),
        column) or 0.0

    return {
        "fiscalYear": fiscal_year,
        "date": period_end,
        # Unqualified debt lines exclude capital leases; the
        # "... And Capital Lease Obligation" variants include them.
        "shortTermDebt": _frame_value(
            frame, ("Current Debt", "Current Debt And Capital Lease Obligation"),
            column),
        "longTermDebt": _frame_value(
            frame, ("Long Term Debt", "Long Term Debt And Capital Lease Obligation"),
            column),
        "cashAndCashEquivalents": _frame_value(
            frame,
            ("Cash And Cash Equivalents",
             "Cash Cash Equivalents And Short Term Investments"),
            column),
        "shortTermInvestments": short_investments,
        "totalInvestments": short_investments + long_investments,
        # Absent for insurers, which do not present a classified balance
        # sheet. The NWC derivation already treats a missing pair as "no
        # working-capital investment" rather than failing.
        "totalCurrentAssets": _frame_value(frame, ("Current Assets",), column),
        "totalCurrentLiabilities": _frame_value(
            frame, ("Current Liabilities",), column),
        # Common equity, excluding preferred - the base a common dividend's
        # return on equity is measured against.
        "commonStockEquity": _frame_value(
            frame, ("Common Stock Equity", "Stockholders Equity"), column),
        # The lender's stock in trade. Absent entirely for fee businesses, and
        # the clearest line between the two: probing put fee businesses at or
        # below 0.26x revenue and every lender at or above 2.4x.
        "loans": _frame_value(
            frame, ("Net Loan", "Gross Loan", "Loans Receivable",
                    "Loans And Advances"), column),
        # Scale of the balance sheet the business runs, for the one case where
        # nothing else distinguishes an asset manager from an insurer wearing
        # its label.
        "totalAssets": _frame_value(frame, ("Total Assets",), column),
        # The outside shareholders' claim on partly-owned subsidiaries.
        #
        # One exact label, deliberately, with no chain behind it. Yahoo
        # publishes three other lines whose names contain these same words -
        # "Total Equity Gross Minority Interest", "Total Liabilities Net
        # Minority Interest", "Total Non Current Liabilities Net Minority
        # Interest" - and every one of them means something else. _frame_value
        # matches the index exactly rather than by substring, so a chain is
        # not needed to stay clear of them; it is the fallbacks that would
        # bring them within reach.
        #
        # None when the line is absent, which the caller reads as nil. That
        # was checked rather than assumed: across thirty-two companies, every
        # absent line belonged to a company whose equity confirmed it had no
        # minority interest.
        "minorityInterest": _frame_value(frame, ("Minority Interest",), column),
    }


def _cashflow_row(frame, column: int) -> dict:
    fiscal_year, period_end = _period_label(frame, column)
    return {
        "fiscalYear": fiscal_year,
        "date": period_end,
        "depreciationAndAmortization": _frame_value(
            frame,
            ("Depreciation And Amortization", "Depreciation Amortization Depletion",
             "Depreciation"),
            column),
        # Yahoo reports capex as a negative outflow, as FMP did; the
        # derivation takes its absolute value.
        #
        # The chain reaches property companies, which do not file a capital
        # expenditure line at all: Realty Income and Prologis report
        # "Purchase Of Investment Properties" instead, and reading its
        # absence as nil capex valued both as though they never spent
        # anything on the portfolio. Gross purchases, not the net of
        # purchases and sales - selling a building is a disposal, not
        # negative capital spending.
        "capitalExpenditure": _frame_value(
            frame, ("Capital Expenditure", "Purchase Of PPE",
                    "Purchase Of Investment Properties"), column),
        "changeInWorkingCapital": _frame_value(
            frame, ("Change In Working Capital",), column),
        # Both reported as negative outflows. Banks report a single "Cash
        # Dividends Paid" line; insurers such as Travelers also split out the
        # common dividend.
        "dividendsPaid": _frame_value(
            frame, ("Cash Dividends Paid", "Common Stock Dividend Paid"), column),
        "stockRepurchased": _frame_value(
            frame, ("Repurchase Of Capital Stock", "Common Stock Payments"), column),
    }


def _column_index(frame) -> dict:
    """Period end -> column position, for aligning the three statements."""
    if frame is None or getattr(frame, "empty", True):
        return {}
    return {stamp: i for i, stamp in enumerate(frame.columns)}


def _aligned_rows(income_frame, balance_frame, cashflow_frame,
                  years: int) -> tuple[list[dict], list[dict], list[dict]]:
    """
    Build the three statements as period-aligned lists, newest first.

    Two problems this solves, both of which produced quietly wrong numbers
    when the statements were simply truncated to `years` independently:

    1. Yahoo pads the oldest column with NaN when it has partial coverage -
       AAPL's fifth income column carries no revenue at all. Treating that as
       a zero made the revenue CAGR undefined, and the derivation silently
       fell back to its default growth rate. Periods without revenue are not
       usable periods, so they are dropped.

    2. The three statements do not always share the same periods (Berkshire
       returns five income columns but four balance-sheet columns). The
       derivation zips them positionally, so an offset would have paired one
       year's cash flow with another year's revenue. Rows are matched on the
       period end date instead, and a statement missing a period contributes
       an empty row rather than shifting everything up.
    """
    if income_frame is None or getattr(income_frame, "empty", True):
        return [], [], []

    balance_by_period = _column_index(balance_frame)
    cashflow_by_period = _column_index(cashflow_frame)

    income: list[dict] = []
    balance: list[dict] = []
    cashflow: list[dict] = []

    for position, stamp in enumerate(income_frame.columns):
        if len(income) >= years:
            break

        row = _income_row(income_frame, position)
        if row.get("revenue") is None:
            continue  # a period Yahoo padded with NaN

        income.append(row)

        balance_position = balance_by_period.get(stamp)
        balance.append(_balance_row(balance_frame, balance_position)
                       if balance_position is not None else {})

        cashflow_position = cashflow_by_period.get(stamp)
        cashflow.append(_cashflow_row(cashflow_frame, cashflow_position)
                        if cashflow_position is not None else {})

    return income, balance, cashflow


# ---------------------------------------------------------------------------
# Currency conversion
#
# The statements arrive in the currency the company reports in; the price and
# market capitalisation arrive in the currency the share trades in. For a
# foreign listing those differ, and mixing them is not a cosmetic problem:
# TSM reported revenue of 3.8 trillion TWD against a $435 price and produced
# a confident valuation 809% above the market.
#
# Less obviously, it also corrupts the discount rate. The capital-structure
# weights in derive_assumptions() add a trading-currency market
# capitalisation to reporting-currency debt, so a yen-reporting company had
# its debt counted at roughly 158 times its true weight. Measured, conversion
# moves TSM's WACC from 9.38% to 12.87%.
#
# Both faults have the same cure, and it has to be applied in the same place:
# convert the statements themselves, here, before anything reads them. Every
# consumer downstream - the base year, the derived assumptions, the WACC, the
# return on capital, the workbook, the on-device preview engine - then sees a
# single currency and needs to know nothing about any of this.
# ---------------------------------------------------------------------------

# Level amounts, which are money and must be converted. Share counts are
# counts, and the period labels are not numbers; both are left alone.
_MONEY_FIELDS_INCOME = (
    "revenue", "operatingIncome", "incomeBeforeTax", "incomeTaxExpense",
    "interestExpense",
    # These three were missing, and their absence was not harmless. A
    # converted company had its revenue restated into the trading currency
    # while its net income stayed in the reporting one, so every ratio
    # drawn across the two was wrong by the exchange rate: TSMC's net
    # margin read 1475%, Alibaba's 69%.
    #
    # The damage reached further than a ratio on a screen. The dividend
    # model divides net income by equity for return on equity, and equity
    # was already converted - Mitsubishi UFJ's came out at 1726% against a
    # true 11%. It divides dividends paid, also already converted, by the
    # same net income for the payout ratio, which came out at 0.2% against
    # 35%. Both feed dividend growth.
    #
    # dilutedEPS belongs here too. It is money per share, not a count, and
    # a per-share figure in one currency beside a price in another is a
    # price/earnings ratio that means nothing: Alibaba's was 2.5 rather
    # than 16.6.
    "netIncomeCommon", "dilutedEPS", "grossProfit",
    # Found by the guard that now watches this list rather than by the bug
    # they would have caused. Interest income is divided by revenue to tell
    # a lender from a fee business, and read 97% of revenue for Toyota
    # against a true 0.6%; it does not currently misclassify anything,
    # because an industry gate runs first, but it is one reordering away
    # from doing so. The insurance lines are only tested for being present
    # at all, so scaling them changes nothing today and keeps them honest
    # if that ever becomes a magnitude.
    "interestIncome", "premiumsEarned", "policyholderBenefits",
    # The income statement's own depreciation line. Nothing reads it today
    # - the cash flow statement's copy is the one the model uses, and that
    # one was already converted - but it is money on a statement being
    # restated, and leaving it behind is how this list went wrong before.
    "depreciationAndAmortization",
)
_MONEY_FIELDS_BALANCE = (
    "shortTermDebt", "longTermDebt", "cashAndCashEquivalents",
    "shortTermInvestments", "totalInvestments", "totalCurrentAssets",
    "totalCurrentLiabilities", "commonStockEquity", "loans", "totalAssets",
    # A balance-sheet amount like any other, and it has to travel with them:
    # it is subtracted in the equity bridge alongside debt, so leaving it in
    # the reporting currency would mix currencies in exactly the way the
    # capital-structure weights used to.
    "minorityInterest",
)
_MONEY_FIELDS_CASHFLOW = (
    "depreciationAndAmortization", "capitalExpenditure",
    "changeInWorkingCapital", "dividendsPaid", "stockRepurchased",
)

# How far the forward and inverse quotes may disagree before the rate is
# treated as unusable. Measured across nine pairs the worst disagreement was
# 0.006%, so this is roughly two orders of magnitude of headroom - wide
# enough never to fire on ordinary bid/ask noise, narrow enough to catch a
# genuinely broken quote.
FX_CROSS_CHECK_TOLERANCE = 0.005


def fetch_fx_rate(frm: str, to: str) -> dict | None:
    """
    Units of *to* per one unit of *frm*, or None when it cannot be had.

    The ECB's published reference rates first; the aggregator's quote when
    the ECB does not cover the pair, which is the ordinary case rather than
    the exceptional one - the ECB quotes 29 currencies and the New Taiwan
    dollar, among others, is not one of them.

    Returns None rather than raising, so the caller decides whether a missing
    rate is fatal. For a company that needs conversion, it is.
    """
    frm, to = (frm or "").upper(), (to or "").upper()
    if not frm or not to:
        return None
    if frm == to:
        # Exactly 1.0, so that conversion is a true no-op for a company that
        # reports and trades in one currency: x * 1.0 == x.
        return {"rate": 1.0, "pair": None, "as_of": None, "cross_check": None}

    cached = _fx_cache.get((frm, to))
    if cached is not None:
        return cached

    official = ecb_fx_rate(frm, to)
    if official is not None:
        _fx_cache.put((frm, to), official)
        return official

    return _quoted_fx_rate(frm, to)


def _quoted_fx_rate(frm: str, to: str) -> dict | None:
    """
    The aggregator's quote for the pair, the fallback source.

    Fetched over the chart endpoint rather than the quote endpoint, because
    Yahoo mints the crumb that authenticates quotes only rarely for a
    datacentre IP while serving charts normally.

    The inverse pair is fetched as well and the two are required to agree.
    It costs one extra request and it is the only independent check available
    on a number that silently scales the entire valuation - a rate delivered
    the wrong way round would be wrong by its own square and would still look
    like a number. The ECB path above needs no such check: it reads one
    published table, which cannot disagree with itself.
    """
    forward = _fx_close(f"{frm}{to}=X")
    if forward is None:
        _fx_cache.put((frm, to), None)
        return None
    rate, as_of = forward
    if not (rate > 0):
        return None

    # The cross-check is advisory: if the inverse pair is simply not quoted
    # the forward rate still stands, but a disagreement means neither can be
    # trusted.
    drift = None
    inverse = _fx_close(f"{to}{frm}=X")
    if inverse is not None and inverse[0] > 0:
        implied = 1.0 / inverse[0]
        drift = abs(implied - rate) / rate
        if drift > FX_CROSS_CHECK_TOLERANCE:
            logging.getLogger(__name__).warning(
                "%s%s=X and its inverse disagree by %.3f%%; refusing the rate",
                frm, to, drift * 100)
            _fx_cache.put((frm, to), None)
            return None

    out = {"rate": rate, "pair": f"{frm}{to}=X", "as_of": as_of,
           "cross_check": drift, "source": "quote",
           "basis": f"market quote for {frm}{to}=X"}
    _fx_cache.put((frm, to), out)
    return out


def _timeseries_rows_and_codes(body: str) -> tuple[int, set[str]]:
    """How many data rows the response carries, and the currencies on them.

    Parsed rather than pattern-matched, because "did anything come back at
    all" cannot be answered by looking for currencyCode: a response with no
    rows and a response whose rows are untagged both have none of them, and
    only the first is a failure on the provider's side.

    `meta` and `timestamp` are not data. A result entry that carries only
    those is the shape a retired type name produces.

    That exclusion is belt-and-braces today and kept deliberately: as Yahoo
    currently serves it, `meta` is an object rather than a list and
    `timestamp` holds bare integers, so both are already skipped by the two
    isinstance guards below. Naming them costs nothing and means a `meta`
    that one day arrives as a list of objects cannot be counted as data -
    which would make an empty response look full and put us straight back
    into the December 2026 outage. test_a_meta_block_is_never_data pins it.
    """
    try:
        payload = json.loads(body)
    except ValueError:
        return 0, set()

    results = (((payload or {}).get("timeseries") or {}).get("result") or [])
    rows, codes = 0, set()
    for entry in results:
        if not isinstance(entry, dict):
            continue
        for key, cells in entry.items():
            if key in ("meta", "timestamp") or not isinstance(cells, list):
                continue
            for cell in cells:
                if not isinstance(cell, dict):
                    continue
                rows += 1
                code = cell.get("currencyCode")
                if code:
                    codes.add(str(code).strip().upper())
    return rows, codes


CURRENCY_SOURCE_EDGAR = "EDGAR: the units on the filing's own figures"
CURRENCY_SOURCE_PROVIDER = "the data provider's currencyCode"
# The third path, and the one a laptop takes. quoteSummary carries
# financialCurrency and needs a crumb, so this answers locally and almost
# never from a datacentre IP - which is why it was missed first time round:
# the two paths above are the ones Render takes, and nothing recorded this
# one, so the served provenance was null for exactly the companies a
# developer looks at.
CURRENCY_SOURCE_PROFILE = "the data provider's financialCurrency field"

# ticker -> which source named the currency. Read by the API so a broken
# EDGAR path cannot hide behind a working fallback, which is the failure
# this whole week was: a thing that quietly stopped answering, with
# something plausible in its place and nothing on screen to say so.
_currency_sources: dict[str, str] = {}


def reporting_currency_source(ticker: str) -> str | None:
    """Which source named this ticker's reporting currency, if one has."""
    return _currency_sources.get(yahoo_symbol(_validate_ticker(ticker)))


def _edgar_reporting_currency(ticker: str) -> tuple[str | None, str | None]:
    """EDGAR's answer alone: (currency, None) or (None, why).

    Separate from _currency_with_source because the caller now needs
    EDGAR's answer BESIDE the provider's rather than instead of it - the
    two are compared, and a function that falls back cannot be compared
    with the thing it falls back to.

    Imported inside, not at the top: edgar_data imports CompanyFinancials
    from this module, so a module-level import is a cycle.
    """
    import edgar_data

    return edgar_data.reporting_currency_for(ticker)


def _currency_with_source(ticker: str) -> tuple[str | None, str | None]:
    """
    (currency, why the source failed), EDGAR first, provider second.

    Keeps _reporting_currency_lookup's three-outcome contract exactly:
    ("USD", None) known, (None, "why") the source failed, (None, None) the
    source answered and did not agree with itself.

    EDGAR first because the currency is a property of an XBRL fact rather
    than a field beside it, so there is no name to retire. It is skipped
    without a configured contact address, which is the ordinary case in a
    test run and on any instance where the operator has not set one, and
    then this is exactly what it was before.
    """
    # Imported here, not at the top: edgar_data imports CompanyFinancials
    # from this module, so a module-level import is a cycle. After the
    # first call it is a dict lookup in sys.modules.
    import edgar_data

    code, _why = edgar_data.reporting_currency_for(ticker)
    if code:
        _currency_sources[yahoo_symbol(ticker)] = CURRENCY_SOURCE_EDGAR
        return code, None

    # EDGAR's reason is deliberately dropped rather than returned. It is
    # not a failure a reader can act on while the provider still answers,
    # and returning it would make an unconfigured contact address look
    # like an outage to callers that refuse on a failure note.
    found, failure = _reporting_currency_lookup(ticker)
    if found:
        _currency_sources[yahoo_symbol(ticker)] = CURRENCY_SOURCE_PROVIDER
    return found, failure


def _reporting_currency_lookup(ticker: str) -> tuple[str | None, str | None]:
    """(currency, why the source failed) - at most one of the two is set.

    THE THIRD OUTCOME IS THE WHOLE POINT. "We could not get an answer" and
    "we got an answer that does not name a currency" are indistinguishable
    to a caller handed only None, and they are not the same thing: the
    first is our fault and clears on a retry, the second is a property of
    the listing and never will. Conflating them is what put "it does not
    value this listing" in front of readers for every company in the index
    while the provider was the thing at fault.

    So: ("USD", None) where it is known, (None, "why") where the source
    did not answer usefully, and (None, None) where it answered and the
    rows do not agree on one currency - a restated series, where picking
    one would be a guess.
    """
    ticker = yahoo_symbol(ticker)
    cached = _reporting_currency_cache.get(ticker)
    if cached is not None:
        return (cached or None), None

    try:
        response = _browser_session().get(
            f"{_TIMESERIES_BASE}/{ticker}",
            params={
                "symbol": ticker,
                "type": ",".join(_CURRENCY_TYPES),
                # A window wide enough to cover any filing history.
                "period1": 493590046,
                "period2": int(time.time()),
                "merge": "false",
                "lang": "en-US",
                "region": "US",
            },
            timeout=20,
        )
        status, body = response.status_code, response.text
    except Exception as exc:
        # Narrow enough to keep a transport failure from failing a valuation,
        # but logged: a bare swallow here once turned a typo in this function
        # into "this company has no stated currency", which reads as a fact
        # about the company rather than a fault in the code. Reading the
        # status and the body belongs inside this guard for the same reason
        # the request does - a response object that does not carry them is
        # the source failing, not a company without a currency.
        logging.getLogger(__name__).warning(
            "reporting-currency lookup for %s failed: %s", ticker, exc)
        return None, f"the lookup could not be completed: {exc}"

    if status != 200:
        return None, f"the lookup returned HTTP {status}"

    rows, codes = _timeseries_rows_and_codes(body)
    if rows == 0:
        # HTTP 200 WITH NOTHING IN IT. December 2026: Yahoo retired
        # annualTotalRevenue, the only type this asked for, and kept
        # answering 200 with a meta block and no rows. The old guard
        # checked the status code alone, so an empty success read as a
        # company that does not state its currency, and production
        # refused every ticker for a day before anyone looked.
        return None, (f"the lookup returned no data rows for any of "
                      f"{len(_CURRENCY_TYPES)} requested fields")

    # More than one currency across the rows means the series has been
    # restated at some point, and picking one would be a guess. No currency
    # at all, on rows that did arrive, is the same kind of unknown.
    if len(codes) != 1:
        return None, None

    code = codes.pop().upper()
    _reporting_currency_cache.put(ticker, code)
    return code, None


# The second field name Yahoo retired inside a week.
#
# annualDilutedAverageShares and annualBasicAverageShares both answer with
# no rows as of 9 December 2026, which is why every income statement row
# now arrives with weightedAverageShsOutDil set to None. Measured that day
# for AAPL: those two returned 0 rows each, annualOrdinarySharesNumber
# returned 4 and quarterlyOrdinarySharesNumber 5.
#
# Both names here mean shares OUTSTANDING. annualShareIssued is served
# too and is deliberately not used: issued counts stock a company
# repurchased and holds in treasury rather than retired, and only the
# outstanding count belongs under a per-share figure.
#
# Measured for AAPL the two are identical to the share in all four years,
# because Apple retires its buybacks - which is the argument for care
# here rather than against it. AAPL is what the canary checks, so a
# company that does hold treasury stock would be divided by a count that
# is too high, report a per-share value that is too low, and trip
# nothing.
_SHARE_COUNT_TYPES = (
    "annualOrdinarySharesNumber",
    "quarterlyOrdinarySharesNumber",
)


def fetch_ordinary_share_count(ticker: str) -> tuple[float | None, str | None]:
    """The newest point-in-time share count, and the date it is as of.

    A POINT-IN-TIME COUNT, AND SAID SO. This is not the weighted diluted
    average the statements used to carry and that `_resolve_shares` prefers
    for good reason: it does not account for shares issued partway through
    the year, and it excludes the convertibles dilution covers. It is a
    worse denominator than the statements' own figure and a far better one
    than refusing to value the company, which is what the alternative was.

    Rows are picked by their asOfDate rather than by their position. Yahoo
    serves them oldest-first on this endpoint, the opposite of the
    statements, and an off-by-one at the wrong end of that is a share count
    three years stale with nothing to show it.
    """
    ticker = yahoo_symbol(ticker)
    try:
        response = _browser_session().get(
            f"{_TIMESERIES_BASE}/{ticker}",
            params={
                "symbol": ticker,
                "type": ",".join(_SHARE_COUNT_TYPES),
                "period1": 493590046,
                "period2": int(time.time()),
                "merge": "false",
                "lang": "en-US",
                "region": "US",
            },
            timeout=20,
        )
        status, body = response.status_code, response.text
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "share-count lookup for %s failed: %s", ticker, exc)
        return None, None

    if status != 200:
        return None, None

    try:
        payload = json.loads(body)
    except ValueError:
        return None, None

    best_date, best_count = "", None
    results = (((payload or {}).get("timeseries") or {}).get("result") or [])
    for entry in results:
        if not isinstance(entry, dict):
            continue
        for key, cells in entry.items():
            if key in ("meta", "timestamp") or not isinstance(cells, list):
                continue
            for cell in cells:
                if not isinstance(cell, dict):
                    continue
                raw = (cell.get("reportedValue") or {}).get("raw")
                as_of = str(cell.get("asOfDate") or "")
                if raw and float(raw) > 0 and as_of >= best_date:
                    best_date, best_count = as_of, float(raw)

    return best_count, (best_date or None)


def fetch_reporting_currency(ticker: str) -> str | None:
    """
    The currency the statements are reported in, without a crumb.

    Taken from the fundamentals-timeseries endpoint - the same response the
    statement figures themselves come from, which tags every row with its
    currencyCode. That makes it a better source than the profile's
    financialCurrency even where both are available: it is the currency of
    the actual numbers rather than a separate field that could disagree with
    them. Checked across sixteen companies, the two agreed every time.

    It matters most where the profile is unavailable. The quoteSummary
    endpoint that carries financialCurrency answers 401 without a crumb,
    which is the ordinary case from a datacentre IP, so without this the
    crumb-free fallback could not name a reporting currency at all - and
    refusing on a missing label would refuse every company on Render.

    None whether the source failed or answered unusably, because the one
    caller that reads this does not act differently on the two. Anything
    that needs to tell them apart calls _reporting_currency_lookup.
    """
    code, _ = _currency_with_source(ticker)
    return code


_TIMESERIES_BASE = ("https://query2.finance.yahoo.com/ws/fundamentals-timeseries"
                    "/v1/finance/timeseries")

# Several fields, and that is the point.
#
# This asked for annualTotalRevenue alone until December 2026, when Yahoo
# retired that one name: the endpoint went on answering HTTP 200 with a
# meta block and no rows, and every company served from Render was told
# its reporting currency was unknown. One retired field should not be able
# to do that again, so four are requested and the currency is taken from
# whichever came back with rows. annualTotalRevenue stays in the list - if
# Yahoo restores it, it is used again, and keeping it costs nothing.
_CURRENCY_TYPES = (
    "annualNetIncome",
    "annualTotalRevenue",
    "annualTotalAssets",
    "annualStockholdersEquity",
)
_reporting_currency_cache = _TTLCache(_FINANCIALS_TTL)


def _fx_close(symbol: str) -> tuple[float, str] | None:
    """Latest close for an FX symbol, with the date it belongs to.

    Only ever the fallback now: exchange rates come from the ECB, and this
    fires for the pairs the ECB does not publish (TWD, SAR, AED) or when it
    cannot be reached. Routed through the price source like every other
    quoted figure, so a provider switch carries it.
    """
    try:
        found = price_source.daily_close(symbol)
    except price_source.PriceUnavailable:
        return None
    if found is None:
        return None
    close, as_of = found
    return (close, as_of) if close > 0 else None


def _convert_rows(rows: list[dict], fields: Sequence[str], rate: float) -> None:
    """Multiply *fields* of every row by *rate*, in place."""
    for row in rows:
        for key in fields:
            value = row.get(key)
            if value is None:
                continue
            try:
                row[key] = float(value) * rate
            except (TypeError, ValueError):
                continue


def convert_statements(income: list[dict], balance: list[dict],
                       cashflow: list[dict], rate: float) -> None:
    """Restate all three statements into another currency, in place."""
    _convert_rows(income, _MONEY_FIELDS_INCOME, rate)
    _convert_rows(balance, _MONEY_FIELDS_BALANCE, rate)
    _convert_rows(cashflow, _MONEY_FIELDS_CASHFLOW, rate)


def _check_currency(info: dict, ticker: str) -> None:
    """
    Refuse a listing whose statements and quote are in different currencies.

    Yahoo's wider coverage brings in many foreign listings and ADRs, and it
    reports their financials in the home currency while quoting the share
    price in the listing currency. TSM is the clearest case: revenue of
    3.8 trillion TWD against a $435 USD price. Dividing a TWD equity value by
    the share count and comparing it to a USD price produced a valuation
    809% above the market - a confident, meaningless number.

    Conversion is deliberately not attempted here. Every derived assumption
    is a ratio and so is currency-neutral, which means a single spot rate
    would in principle be enough for the level figures - but that is a
    modelling decision with its own error, and guessing at it silently is
    exactly the failure this guard exists to prevent.
    """
    reporting, trading = (info if isinstance(info, tuple) else (None, None))
    if reporting is None:
        raise TypeError("_check_currency expects a (reporting, trading) pair")

    # Absence used to be treated as "nothing to compare" and the valuation
    # went ahead. That was safe only while nothing converted: it meant an
    # unlabelled foreign listing was valued in whatever currency its
    # statements happened to be in. Now that conversion exists, not knowing
    # which currency a figure is in is precisely the case that must not
    # proceed - there is nothing to convert from or to.
    if not reporting or not trading:
        missing = "reporting" if not reporting else "trading"
        verb = "reports in" if not reporting else "trades in"
        raise UnsupportedListingError(
            f"The data provider did not say which currency {ticker} {verb}.\n"
            f"  Without the {missing} currency its figures cannot be placed "
            "on the same footing as its share price, and a valuation that "
            "guessed would be confidently wrong. Rather than show a "
            "misleading figure, it does not value this listing."
        )


def currency_pair_of(info: dict, profile: dict | None = None,
                     ticker: str = "") -> tuple[str, str]:
    """
    (reporting, trading) currencies, from whichever source has them.

    The profile is consulted as well as the raw quote because on the
    crumb-free path the quote is empty and the profile is what was rebuilt
    from the endpoints that do answer. The reporting currency falls back to
    the statements' own currencyCode, which is the only source that survives
    a missing crumb.
    """
    def first(*values: object) -> str:
        for value in values:
            text = (str(value) if value else "").strip().upper()
            if text:
                return text
        return ""

    profile = profile or {}
    trading = first(info.get("currency"), profile.get("currency"))
    provider = first(info.get("financialCurrency"),
                     profile.get("financialCurrency"))

    # EDGAR FIRST, which is what phase 1 set out to do and what the code
    # here never did. _currency_with_source tries EDGAR before the
    # provider, but it was only reached when the provider had said nothing
    # - so for every company the provider answered for, which is every
    # company on an instance where the quote endpoint works, EDGAR was
    # never asked and its docstring described an order that never ran.
    #
    # The currency is a property of an XBRL fact's own unit rather than a
    # field beside it, so there is no name to retire; the provider's
    # version is a field, and a field named annualTotalRevenue being
    # retired is what refused every non-dollar company for four days in
    # December 2026.
    edgar = ""
    if ticker:
        found, _why = _edgar_reporting_currency(ticker)
        edgar = first(found)

    # BOTH ANSWERED AND THEY DISAGREE. One of them is wrong about what
    # currency this company's own figures are in, and there is no way to
    # tell which from here. Every downstream number - the FX conversion,
    # the comparison against a share price, the per-share figure a reader
    # acts on - is then wrong by an exchange rate, silently, and that is
    # the shape of the fault that put a Toyota valuation out by the
    # depositary ratio. Refusing is the only honest option, and it is a
    # market-data failure rather than an unsupported listing: nothing is
    # wrong with the company.
    #
    # Measured over 40 large caps on 14 December 2026 this refused none of
    # them: 30 agreed, and the other 10 are foreign private issuers whose
    # facts EDGAR serves under a taxonomy the currency lookup does not ask
    # for, so it says nothing and the provider stands alone. It is a
    # tripwire, not a filter.
    if edgar and provider and edgar != provider:
        logging.getLogger(__name__).error(
            "%s: reporting currency disagreement, EDGAR says %s and the "
            "provider says %s; refusing rather than guessing",
            ticker, edgar, provider)
        raise DataUnavailableError(REPORTING_CURRENCY_DISAGREES)

    if edgar:
        reporting = edgar
        _currency_sources[yahoo_symbol(ticker)] = CURRENCY_SOURCE_EDGAR
    else:
        reporting = provider
        if reporting and ticker:
            _currency_sources[yahoo_symbol(ticker)] = CURRENCY_SOURCE_PROFILE

    if not reporting and ticker:
        found, failure = _currency_with_source(ticker)
        reporting = first(found)
        if not reporting and failure:
            # THE SOURCE IS DOWN; THE LISTING IS NOT UNSUPPORTED. Both
            # fields above come from quoteSummary, which needs a crumb, so
            # on a datacentre IP this lookup is not a fallback - it is the
            # only source there is. When it fails nothing is known about
            # this company either way, and refusing as an unsupported
            # listing tells the reader the company is at fault for our
            # outage. This is the transient failure it actually is.
            logging.getLogger(__name__).warning(
                "reporting currency unavailable for %s: %s", ticker, failure)
            raise DataUnavailableError(REPORTING_CURRENCY_UNAVAILABLE)
    return reporting, trading


REPORTS_IN_ANOTHER_CURRENCY = (
    "Companies that report in a currency other than US dollars cannot be "
    "valued reliably yet")


def refuse_unless_us_dollars(fin: "CompanyFinancials") -> None:
    """
    Refuse a listing whose statements are not in US dollars.

    WHY THIS IS A REFUSAL AND NOT A WARNING
    ---------------------------------------
    Because the figures were wrong by five and ten times and looked fine.

    Measured 9 December 2026, against the price on the same screen:

        TM      $20.08 against $209.53      10.04x too many shares
        TSM     $70.15 against $340.49       5.00x
        BABA    $21.05 against  $87.89       7.99x
        NVO    $141.56 against  $41.57       revenue 2.36x too high

    Those multiples are the depositary ratios. One ADR is ten Toyota
    shares, five TSMC, eight Alibaba. The equity value was right - TM's
    came to $236.5bn against a $245.9bn market capitalisation, four per
    cent apart - and it was divided by the whole company's ordinary share
    count while being compared with the price of an ADR.

    The share basis is what makes this a refusal rather than a disclosure.
    A reader cannot be expected to notice that a figure is out by the
    depositary ratio of a listing, and nothing on the screen said which
    basis either number was on.

    NVO is a second and separate fault: both of the provider's
    TotalRevenue series are retired, and the OperatingRevenue that remains
    reports DKK 729.42bn where its own statement reconciles twice to DKK
    309.06bn, gross revenue set against net-basis costs.

    So this is deliberately wider than either fault. Neither is about
    being foreign - an ADR ratio is a listing structure and a revenue
    series is a revenue series - but every listing that reaches either one
    today reports in another currency, and until the basis is established
    per figure rather than assumed, a plausible number is worse than none.
    """
    reporting = (fin.reporting_currency or "").upper()
    if not reporting or reporting == "USD":
        return
    raise UnsupportedListingError(
        f"{fin.company_name or ''} reports its results in {reporting}, not "
        "US dollars.\n"
        f"  {REPORTS_IN_ANOTHER_CURRENCY}. The share count a value per share "
        "is divided by and the price it is compared with are not always "
        "counted the same way, and on measurement that put several listings "
        "out by five to ten times. Rather than show a figure that looks "
        "exact and is not, it does not value this listing.\n"
        "  This is a limit of this app today, not a judgement about the "
        "company."
    )


def _unconvertible(ticker: str, reporting: str, trading: str) -> UnsupportedListingError:
    """The refusal for a listing whose rate could not be established."""
    return UnsupportedListingError(
        f"{ticker} reports its results in {reporting}, but its shares trade "
        f"in {trading}, and the {reporting}/{trading} exchange rate could not "
        "be obtained just now.\n"
        f"  A value worked out from {reporting} figures cannot be compared "
        f"with a share price in {trading} without it. Rather than convert at "
        "a guessed rate, it does not value this listing. This is usually a "
        "temporary limit on the data provider's side — try again shortly."
    )


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Talking to Yahoo like a browser
#
# Yahoo does not serve its finance API to anything that looks automated. It
# fingerprints the TLS handshake as well as the headers, so a plain requests
# Session with a spoofed User-Agent is still recognisable and still refused.
# curl_cffi reproduces a real Chrome handshake, which is what gets us served
# from a datacentre IP at all.
#
# The session is shared and reused: Yahoo issues a cookie and a crumb on first
# contact, and carrying them across requests means one handshake per process
# instead of one per ticker - both faster and far less likely to be throttled.
# ---------------------------------------------------------------------------

_IMPERSONATE = "chrome"

_session_lock = threading.Lock()
_session: Any = None


def _browser_session() -> Any:
    """The shared impersonating session, created on first use."""
    global _session
    with _session_lock:
        if _session is None:
            from curl_cffi import requests as _creq
            _session = _creq.Session(impersonate=_IMPERSONATE)
        return _session


def reset_session() -> None:
    """
    Drop the shared session so the next call starts a fresh handshake.

    Used after a block or a rate limit: the cookie and crumb we hold may have
    been invalidated, and reusing them just repeats the failure.
    """
    global _session
    with _session_lock:
        old, _session = _session, None
    if old is not None:
        try:
            old.close()
        except Exception:
            pass


_SEARCH_URL = "https://query2.finance.yahoo.com/v1/finance/search"


def probe_symbol(ticker: str) -> tuple[str, str]:
    """
    Ask Yahoo whether *ticker* exists, via an endpoint that needs no crumb.

    This is what separates "no such company" from "Yahoo refused to talk to
    us". The distinction matters: an empty `info` dict is produced by BOTH,
    so believing it on its own turns every blocked request into a confident,
    wrong 404.

    Returns (verdict, detail) where verdict is one of:

      "found"      - Yahoo returned a match. The symbol is real.
      "absent"     - Yahoo answered normally and had no match. A true 404.
      "blocked"    - Yahoo refused or answered with something other than JSON.
      "unreachable"- the request itself failed.

    Only "absent" is a genuine not-found, and only because Yahoo answered
    with HTTP 200 and an empty result list - a positive statement that the
    symbol does not exist, rather than an absence of evidence.
    """
    ticker = yahoo_symbol(ticker)
    # The chart endpoint is an exact-symbol lookup: HTTP 200 describing that
    # symbol for a real listing, HTTP 404 with a "Not Found" error for an
    # unknown one. It replaced the search endpoint here because search is
    # fuzzy and not even deterministic - it returned no exact match for BAC
    # on one call and ranked it first on the next - which is no basis for
    # telling someone their ticker does not exist.
    try:
        response = _browser_session().get(
            _CHART_URL.format(ticker),
            params={"range": "5d", "interval": "1d"},
            timeout=20,
        )
    except Exception as e:
        return "unreachable", f"{type(e).__name__}: {e}"

    code = response.status_code
    try:
        payload = response.json()
    except Exception:
        # A consent interstitial or a CAPTCHA page - HTML where JSON belongs.
        payload = None

    if code == 200 and isinstance(payload, dict):
        result = (((payload.get("chart") or {}).get("result")) or [None])[0] or {}
        meta = result.get("meta") or {}
        if (meta.get("symbol") or "").upper() == ticker.upper():
            return "found", f"chart lists {meta['symbol']} ({meta.get('instrumentType') or 'unknown type'})"
        return "blocked", "HTTP 200 but the chart did not describe the symbol"

    # Only Yahoo's own structured "Not Found" counts as absent. A bare 404, or
    # one without the error body, is not a positive statement about the
    # symbol and is treated as a refusal.
    if code == 404 and isinstance(payload, dict):
        error = (payload.get("chart") or {}).get("error") or {}
        if str(error.get("code") or "").lower() == "not found":
            return "absent", "chart endpoint: HTTP 404 Not Found"

    if code == 200:
        return "blocked", "HTTP 200 but the body was not JSON"
    return "blocked", f"HTTP {code}"


def endpoint_report(ticker: str) -> dict:
    """
    Raw status of each Yahoo endpoint the fetch depends on, from this machine.

    Yahoo does not refuse everything equally: the public search endpoint is
    served freely while the crumb-authenticated ones are withheld. Knowing
    which is which is the difference between "try a different header" and
    "this data source is not available from this IP", so the diagnosis is
    measured rather than assumed.
    """
    ticker = yahoo_symbol(ticker)
    session = _browser_session()
    out: dict[str, str] = {}

    def check(name: str, url: str, **kwargs) -> None:
        try:
            r = session.get(url, timeout=20, **kwargs)
            body = (r.text or "")[:80].replace("\n", " ")
            out[name] = f"HTTP {r.status_code} len={len(r.text or '')} {body!r}"
        except Exception as e:
            out[name] = f"EXC {type(e).__name__}: {e}"

    # The crumb first, because two of the checks below are meaningless
    # without it. Labelling a call "crumb required" and then making it
    # with no crumb measures nothing: it reported 401 on quoteSummary and
    # an empty 200 on the timeseries from a machine where both work,
    # which is worse than not probing them at all.
    crumb = ""
    try:
        got = session.get("https://query2.finance.yahoo.com/v1/test/getcrumb",
                          timeout=20)
        if got.status_code == 200:
            crumb = (got.text or "").strip()
    except Exception:
        crumb = ""
    crumbed = {"crumb": crumb} if crumb else {}
    held = "with crumb" if crumb else "NO CRUMB HELD"

    check("search (no crumb needed)", _SEARCH_URL,
          params={"q": ticker, "quotesCount": 1, "newsCount": 0})
    check("getcrumb", "https://query2.finance.yahoo.com/v1/test/getcrumb")
    check("chart (no crumb needed)",
          f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}",
          params={"range": "5d", "interval": "1d"})
    check(f"quoteSummary ({held})",
          f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{ticker}",
          params={"modules": "price", **crumbed})
    # Does yfinance's own statement path work when .info does not? This is
    # the difference between "the data source is unusable here" and "only
    # the profile call is blocked".
    try:
        handle = yf.Ticker(ticker, session=session)
        frame = handle.income_stmt
        rows = 0 if frame is None or getattr(frame, "empty", True) else len(frame.columns)
        out["yfinance income_stmt"] = f"{rows} period(s) returned"
    except Exception as e:
        out["yfinance income_stmt"] = f"EXC {type(e).__name__}: {e}"

    # The fields the currency lookup actually asks for, not one hard-coded
    # name - this probe reported an empty 200 all through December 2026
    # because it asked for the retired field alone, exactly as the lookup
    # did, and so agreed with it instead of contradicting it.
    check(f"fundamentals-timeseries ({held})",
          f"{_TIMESERIES_BASE}/{ticker}",
          params={"symbol": ticker, "type": ",".join(_CURRENCY_TYPES),
                  "period1": 0, "period2": 9999999999, **crumbed})
    rows, codes = 0, set()
    try:
        answer = session.get(
            f"{_TIMESERIES_BASE}/{ticker}",
            params={"symbol": ticker, "type": ",".join(_CURRENCY_TYPES),
                    "period1": 493590046, "period2": int(time.time()),
                    "merge": "false", "lang": "en-US", "region": "US",
                    **crumbed},
            timeout=20)
        rows, codes = _timeseries_rows_and_codes(answer.text)
    except Exception as e:
        out["reporting currency"] = f"EXC {type(e).__name__}: {e}"
    else:
        out["reporting currency"] = (
            f"{rows} data row(s), currencies {sorted(codes) or 'NONE'}")
    return out


def _validate_ticker(ticker: str) -> str:
    ticker = (ticker or "").upper().strip()
    if not ticker:
        raise TickerNotFoundError("Ticker cannot be empty.")
    if not ticker.replace(".", "").replace("-", "").isalnum():
        raise TickerNotFoundError(
            f"'{ticker}' does not look like a valid ticker symbol.")
    return ticker


_RETRY_ATTEMPTS = 3
_RETRY_BACKOFF = (0.75, 2.0)  # seconds before the 2nd and 3rd attempts


def _is_rate_limit(e: Exception) -> bool:
    if isinstance(e, YFRateLimitError):
        return True
    message = str(e).lower()
    return ("too many requests" in message
            or "rate limit" in message
            or "429" in message)


def _call(description: str, ticker: str, fn: Callable[[], Any]) -> Any:
    """
    Run a yfinance call, translating its failure modes into ours.

    Retried with backoff. Yahoo's refusals from a datacentre IP are often
    intermittent - the same request a second later succeeds - so a single
    attempt reports a hard failure for what is frequently a blip. The session
    is reset between attempts on a throttle, since a stale crumb will
    otherwise fail identically however many times we retry.
    """
    last: Exception | None = None

    for attempt in range(_RETRY_ATTEMPTS):
        try:
            return fn()
        except Exception as e:
            last = e
            if attempt == _RETRY_ATTEMPTS - 1:
                break
            if _is_rate_limit(e):
                reset_session()
            time.sleep(_RETRY_BACKOFF[attempt])

    assert last is not None
    if _is_rate_limit(last):
        raise RateLimitedError(
            "The market data provider is rate-limiting requests right now. "
            "Wait a moment and try again."
        ) from last
    logging.getLogger(__name__).warning("%s: %s failed after retries: %r",
                                        ticker, description, last)
    raise DataUnavailableError(
        f"The market data provider did not return {description} for '{ticker}' just now. "
        "This is usually temporary — try again shortly."
    ) from last


# Quote types that genuinely publish no income statement. An allow-list
# rather than "anything that is not EQUITY", because Yahoo puts arbitrary
# values here in a degraded response and an unrecognised one must not be
# mistaken for a fund.
_NON_COMPANY_QUOTE_TYPES = frozenset({
    "ETF", "MUTUALFUND", "INDEX", "CURRENCY", "CRYPTOCURRENCY",
    "FUTURE", "OPTION", "ECNQUOTE",
})


def _is_empty_frame(frame) -> bool:
    return frame is None or bool(getattr(frame, "empty", True))


def _fetch_statement(description: str, ticker: str, attribute: str,
                     handle: Any, required: bool = False) -> Any:
    """
    Fetch one statement, retrying while it comes back empty.

    A throttled statement request is not an error in yfinance's eyes: it
    returns an empty DataFrame and no exception. _call() only retries on
    exceptions, so without this the commonest cloud failure got exactly one
    attempt and was reported as "no financial statements" - which reads to
    the user as though the company files none.

    Each retry builds a fresh Ticker on a fresh session. Both matter: a
    Ticker memoises the frame it fetched, so re-reading the same handle
    would return the cached empty result without asking Yahoo again, and the
    old session carries the cookie that was just refused.

    `required` marks the income statement, the one the model cannot proceed
    without. The balance sheet and cash flow are fetched once and allowed to
    stay empty - _aligned_rows() already contributes empty rows for a period
    a statement does not cover, and retrying them would triple the request
    volume that provoked the throttling in the first place.
    """
    frame = _call(description, ticker, lambda: getattr(handle, attribute))
    if not _is_empty_frame(frame) or not required:
        return frame

    for delay in _RETRY_BACKOFF:
        if delay:
            time.sleep(delay)
        reset_session()
        fresh = yf.Ticker(ticker, session=_browser_session())
        frame = _call(description, ticker, lambda: getattr(fresh, attribute))
        if not _is_empty_frame(frame):
            logging.getLogger(__name__).info(
                "%s: %s arrived on retry", ticker, description)
            return frame

    return frame


def _looks_like_a_real_quote(info: dict) -> bool:
    """
    Is this a real security, or Yahoo's empty-response stub?

    An unknown symbol does not raise. yfinance returns a dict with a single
    'trailingPegRatio' key, having logged a 404. A genuine quote carries a
    symbol and a quote type.
    """
    if not info or len(info) <= 3:
        return False
    return bool(info.get("symbol") or info.get("quoteType")
                or info.get("longName") or info.get("shortName"))


_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}"


def _search_exact(ticker: str, session: Any) -> dict | None:
    """The search result whose symbol is exactly *ticker*, or None."""
    try:
        found = session.get(_SEARCH_URL,
                            params={"q": ticker, "quotesCount": 8, "newsCount": 0},
                            timeout=20)
        if found.status_code != 200:
            return None
        wanted = ticker.upper()
        for quote in found.json().get("quotes") or []:
            # Exact only - the search is fuzzy, and naming a company after a
            # near-miss would be worse than leaving it blank.
            if (quote.get("symbol") or "").upper() == wanted:
                return quote
    except Exception:
        return None
    return None


# ---------------------------------------------------------------------------
# Company search, for the app's search-as-you-type dropdown
# ---------------------------------------------------------------------------
#
# Shaped by probing the live endpoint rather than by its documentation, and
# several of the rules below exist only because the probe showed the need:
#
#   * Preferred shares are typed EQUITY and listed on NYSE. "bank of am"
#     returned BAC and then five BAC-P* preferreds. Valuing one would pair
#     Bank of America's statements with a preferred's price - a wrong number,
#     not a refusal - so they must not be offered at all.
#   * Class shares share that hyphenated shape (BRK-B, BRK-A) and are
#     ordinary common stock, so the rule cannot be "no hyphens".
#   * People write class shares with a dot. "BRK.B" found only options and an
#     ETF, because Yahoo spells it BRK-B.
#   * Most of what Yahoo returns is unvaluable - futures, ETFs, options,
#     crypto, foreign and OTC listings - so it is asked for more results than
#     are shown, and the dropdown is filled from what survives.
#   * `shortname` is truncated at about 31 characters and sometimes padded
#     ("Apple Inc.                    R"); `longname` is preferred.

SEARCH_RESULT_LIMIT = 8
_SEARCH_FETCH_COUNT = 25
_SEARCH_MAX_QUERY_LENGTH = 50

# Tickers and company names change slowly; an hour of staleness costs nothing,
# and a dropdown typed by many users converges on the same few queries.
_SEARCH_TTL = 60 * 60
_search_cache = _TTLCache(_SEARCH_TTL)

# Main US exchanges, as Yahoo codes them. NASDAQ's three tiers, NYSE, NYSE
# American, and the two venues that list the odd operating company besides
# their ETFs (which the type filter removes). OTC ("PNK") is excluded: the
# probe found thinly covered foreign ordinaries there that the model refuses.
_US_EXCHANGES = frozenset({"NMS", "NGM", "NCM", "NYQ", "ASE", "PCX", "BTS"})

# Hyphen suffixes that are ordinary common stock. Anything else after a hyphen
# - a preferred (-PQ), a warrant (-WT), a unit (-UN), a right - is a different
# security priced independently of the company's statements.
_COMMON_CLASS_SUFFIXES = frozenset({"A", "B", "C"})

_CLASS_SHARE_WITH_DOT = re.compile(r"^([A-Za-z]{1,5})\.([A-Za-z])$")


@dataclass
class SearchResult:
    ticker: str
    name: str
    exchange: str       # human-readable, e.g. "NASDAQ"
    type: str           # human-readable, e.g. "Equity"


def _is_common_stock_symbol(symbol: str) -> bool:
    """False for preferreds, warrants and units; True for AAPL or BRK-B."""
    if not symbol or "." in symbol or "=" in symbol or "^" in symbol:
        return False
    if "-" not in symbol:
        return True
    base, _, suffix = symbol.partition("-")
    return bool(base) and suffix in _COMMON_CLASS_SUFFIXES


def _clean_name(quote: dict) -> str:
    name = quote.get("longname") or quote.get("shortname") or ""
    return " ".join(name.split())


def yahoo_symbol(ticker: str) -> str:
    """Rewrite a dotted class share into Yahoo's spelling: BRK.B -> BRK-B.

    WHY THIS IS NOT ONLY FOR SEARCH, WHICH IS WHERE IT STARTED
    ----------------------------------------------------------
    It was `_search_query`, applied to the search box and nowhere else, so
    looking up "BRK.B" found Berkshire and then valuing it failed with "The
    price source returned no price for BRK.B" - the lookup and the
    valuation disagreeing about the same company. Measured: `BF.B` and
    `BRK.B` both raise, `BF-B` and `BRK-B` both return figures.

    It reached the peer groups too. `company_sic_data.COMPANY_SIC` carries
    the index's own spelling, which is dotted, so `BF.B` entered Coca-Cola's
    peer group and was dropped as "no figures" every time - a real peer lost
    to a punctuation mark.

    Idempotent, so applying it at several layers is safe, and a hyphenated
    or ordinary ticker passes through untouched.
    """
    match = _CLASS_SHARE_WITH_DOT.match(ticker)
    return f"{match.group(1)}-{match.group(2)}" if match else ticker


def _search_query(query: str) -> str:
    """Kept as the name the search path already calls."""
    return yahoo_symbol(query)


def search_companies(query: str) -> list[SearchResult]:
    """
    Companies matching *query* - a ticker, a name, or a near-miss of either -
    restricted to listings the valuation can actually be run on.

    Returns at most SEARCH_RESULT_LIMIT results in Yahoo's own relevance order,
    and an empty list when nothing valuable matches. Raises RateLimitedError or
    DataUnavailableError when Yahoo cannot be asked, which is a different
    statement from "no matches" and must not be reported as one.
    """
    cleaned = " ".join((query or "").split())[:_SEARCH_MAX_QUERY_LENGTH]
    if not cleaned:
        return []

    key = cleaned.lower()
    cached = _search_cache.get(key)
    if cached is not None:
        return cached

    data = _get_json(
        _SEARCH_URL,
        {"q": _search_query(cleaned), "quotesCount": _SEARCH_FETCH_COUNT,
         "newsCount": 0, "listsCount": 0, "enableFuzzyQuery": "true"},
        "search results", cleaned)

    results: list[SearchResult] = []
    seen: set[str] = set()
    for quote in data.get("quotes") or []:
        symbol = (quote.get("symbol") or "").upper()
        if (quote.get("quoteType") or "").upper() != "EQUITY":
            continue
        if quote.get("exchange") not in _US_EXCHANGES:
            continue
        if not _is_common_stock_symbol(symbol) or symbol in seen:
            continue
        name = _clean_name(quote)
        if not name:
            continue
        seen.add(symbol)
        results.append(SearchResult(
            ticker=symbol, name=name,
            exchange=quote.get("exchDisp") or quote.get("exchange") or "",
            type=quote.get("typeDisp") or "Equity"))
        if len(results) >= SEARCH_RESULT_LIMIT:
            break

    # Only a real answer is cached. _get_json raises on a refused request, so
    # reaching here means Yahoo replied - an empty list included, since "no
    # company is called zzzzqqq" does not change within the hour.
    _search_cache.put(key, results)
    return results


def _normalise_industry(industry: str | None) -> str | None:
    """Search writes "Banks—Diversified"; the quote endpoint "Banks - Diversified"."""
    if not industry:
        return None
    return industry.replace("—", " - ")


def crumb_free_profile(ticker: str) -> dict | None:
    """
    Build a profile from endpoints that need no crumb, or None if that fails.

    Yahoo mints the crumb that authenticates its quote endpoint only rarely
    for a datacentre IP - measured at roughly one attempt in fourteen from
    Render - while serving the chart, search and fundamentals endpoints
    normally. Since the financial statements arrive over the unauthenticated
    path, the profile is the only thing standing between a cloud deployment
    and a working valuation, so it is rebuilt from what is actually served.

    What is recoverable: price, currency, exchange, company name, quote type,
    and - from search - sector and industry. What is not: marketCap and a
    quoted beta (beta is computed instead). `sharesOutstanding` is filled in
    by the caller from the fundamentals endpoint, which needs no crumb
    either.

    Beta's absence is the one with teeth - it drives the CAPM cost of equity,
    and its loss makes WACC fall back to the documented global default. That
    is reported in the valuation's assumption sourcing rather than hidden,
    and it is a far better outcome than refusing to value the company.

    The share count used to be unaffected, because it came from the income
    statement's diluted average. That is no longer true: Yahoo retired
    annualDilutedAverageShares and annualBasicAverageShares in December
    2026, every statement row now carries None, and the count comes from
    OrdinarySharesNumber instead - point-in-time rather than a weighted
    average, and labelled as such wherever it is used.
    """
    ticker = yahoo_symbol(ticker)
    session = _browser_session()

    # Search carries name, quote type, sector and industry without a crumb.
    # Sector is not cosmetic here: it decides whether a company is valued
    # with the DCF or the dividend discount model, and a bank arriving with no
    # sector would be sent down the wrong method. Search sometimes omits the
    # exact symbol from one call to the next, so it is asked twice.
    match = _search_exact(ticker, session) or _search_exact(ticker, session)
    name = quote_type = sector = industry = None
    if match:
        name = match.get("shortname") or match.get("longname")
        quote_type = match.get("quoteType")
        sector = match.get("sector") or match.get("sectorDisp")
        industry = _normalise_industry(match.get("industry") or match.get("industryDisp"))

    try:
        close = price_source.latest_close(ticker)
    except price_source.PriceUnavailable:
        close = None

    # A profile with no price is still a profile. This used to return None,
    # which refused the whole company - and on this path that is the wrong
    # trade, because the statements arrive over a different endpoint and are
    # usually fine. The price only decides what to compare the answer with.
    #
    # Only the trading currency goes with it, and that one matters: without
    # it nothing can tell whether the statements need converting. Rather
    # than guess, the reporting currency is used for both, which applies NO
    # conversion - the conservative choice, since an unverified rate is
    # worse than none - and `profileSource` says so. For a US filer, which
    # is almost all of this, the two were equal anyway.
    reporting = fetch_reporting_currency(ticker)
    if close is None and not (name or sector):
        # Nothing answered at all. There is no company here to describe.
        return None

    unpriced_note = ""
    if close is None:
        unpriced_note = ("; no price available, so no comparison with the "
                         "market and no currency conversion")

    return {
        "symbol": (close.symbol if close else None) or ticker,
        "companyName": (close.name if close else None) or name or ticker,
        "sector": sector,
        "industry": industry,
        "exchange": close.exchange if close else None,
        # Filled in by _with_computed_beta() below, from the price source.
        "beta": None,
        "marketCap": None,
        "price": close.price if close else None,
        # The date the price closed on, carried so nothing downstream has to
        # guess whether it is today's. A cached price and a live one are
        # otherwise indistinguishable on screen.
        "priceAsOf": close.as_of_iso if close else None,
        "priceAsOfText": (close.as_of_text if close
                          else "no price available"),
        "priceIsLastKnown": bool(close and close.is_last_known),
        "sharesOutstanding": None,
        "currency": (close.currency if close else None) or reporting,
        # The quoteSummary endpoint that carries this answers 401 without a
        # crumb, which is the ordinary case here. The statements' own
        # currencyCode is the crumb-free source, so it is asked for directly.
        "financialCurrency": reporting,
        "quoteType": quote_type or "EQUITY",
        "profileSource": "crumb-free fallback (chart + search)"
                         + ("" if sector else "; sector unavailable")
                         + unpriced_note,
    }


# ---------------------------------------------------------------------------
# Beta, computed rather than quoted
#
# Yahoo publishes a beta, but only through the quote endpoint it will not
# authenticate for a datacentre IP. Losing it meant WACC silently fell back
# to a market beta of 1.0 - and worse, inconsistently: on the rare request
# where the crumb happened to mint, the same company came back with a real
# beta and a materially different valuation.
#
# Computing it from the chart endpoint, which Yahoo does serve us, makes it
# both available and deterministic. The convention matches Yahoo's own -
# five years of monthly returns against the S&P 500 - and reproduces their
# published figure to a mean absolute difference of 0.04 across a
# fifteen-ticker check, so the number is not a different quantity wearing
# the same name.
# ---------------------------------------------------------------------------

MARKET_INDEX = "^GSPC"

# Below this many overlapping months the estimate is too noisy to trust; a
# company listed for under two years does not have a meaningful five-year
# beta, and pretending otherwise is worse than admitting the default.
_MIN_BETA_MONTHS = 24


def _monthly_closes(symbol: str) -> list[tuple[int, float]]:
    """Month-end closes for *symbol*. Delegated to the price source.

    Kept as a name here because the beta regression and its tests are
    written against it, but it owns no request any more: the fetching, the
    adjusted-close preference and the duplicate-bar fix all live in
    price_source.YahooPriceSource.monthly_closes, so a different provider
    inherits them.
    """
    return price_source.monthly_closes(symbol)


def _returns(closes: Sequence[tuple[int, float]]) -> dict[int, float]:
    """Period-over-period returns, keyed by the closing timestamp."""
    return {later: (end / start) - 1.0
            for (_, start), (later, end) in zip(closes, closes[1:])
            if start}


def _market_returns() -> dict[int, float]:
    cached = _market_cache.get(MARKET_INDEX)
    if cached is not None:
        return cached
    returns = _returns(_monthly_closes(MARKET_INDEX))
    _market_cache.put(MARKET_INDEX, returns)
    return returns


@dataclass(frozen=True)
class BetaRegression:
    """A beta, and how much the regression that produced it is worth.

    The beta alone says nothing about whether it was measured. Lockheed's
    0.07 and Apple's 1.08 are both slopes of the same regression, but
    Apple's monthly returns track the index (r-squared 0.47) and Lockheed's
    do not (0.001) - so Lockheed's slope is a number the data cannot
    distinguish from zero, or from 0.5, and Apple's is not.

    `std_error` is the standard error of the slope and `t_statistic` the
    slope over it. A |t| below about 2 means the regression has not
    established that this company moves with the market at all.

    These are REPORTED and not acted on, which is deliberate. 1.0.32 used
    the t-statistic to decide whether a company's own beta could be used,
    and that was wrong twice over: it tests the beta against zero when the
    question is whether it beats the industry's figure, and since
    t = beta / se with standard errors clustered in one band, it is very
    nearly a test of whether the beta is large. See the note above
    `assumptions.DEFAULT_BETA`. They stay because they belong in the record
    and because the replacement worth building uses them properly.
    """

    beta: float
    std_error: float
    t_statistic: float
    r_squared: float
    months: int
    source: str


def fetch_beta_regression(ticker: str) -> BetaRegression | None:
    """Regress *ticker*'s monthly returns on the index, or None.

    Cached, and the market series is cached separately so a batch of
    valuations costs one index fetch.
    """
    ticker = yahoo_symbol(ticker)
    cached = _beta_cache.get(ticker)
    if cached is not None:
        return cached

    try:
        market = _market_returns()
        stock = _returns(_monthly_closes(ticker))
    except Exception:
        return None

    # Only months both series cover, so a mismatched calendar cannot pair a
    # company's return with the wrong month of the index.
    months = sorted(set(stock) & set(market))
    n = len(months)
    if n < _MIN_BETA_MONTHS:
        return None

    xs = [market[m] for m in months]
    ys = [stock[m] for m in months]
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n

    sxx = sum((x - mean_x) ** 2 for x in xs)
    syy = sum((y - mean_y) ** 2 for y in ys)
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    if sxx <= 0:
        return None

    beta = sxy / sxx
    if beta != beta:  # NaN
        return None

    # Residual sum of squares the short way: SYY - beta x SXY. The slope's
    # standard error is sqrt(RSS / (n - 2) / SXX), the textbook ordinary
    # least squares figure, with n - 2 because the line costs two
    # parameters.
    residual = syy - beta * sxy
    if residual < 0:          # floating-point noise on a perfect fit
        residual = 0.0
    std_error = math.sqrt(residual / (n - 2) / sxx) if n > 2 else 0.0
    t_statistic = beta / std_error if std_error > 0 else float("inf")
    r_squared = (sxy * sxy / (sxx * syy)) if syy > 0 else 0.0

    result = BetaRegression(
        beta=beta, std_error=std_error, t_statistic=t_statistic,
        r_squared=r_squared, months=n,
        # "the S&P 500", not "^GSPC". The ticker is how the data is
        # fetched; it is not how the index is named to a reader.
        source=f"computed from {n} monthly returns against the S&P 500 "
               f"over five years, the convention market data providers use")
    _beta_cache.put(ticker, result)
    return result


def fetch_beta(ticker: str) -> tuple[float, str] | None:
    """
    Beta of *ticker* against the S&P 500, or None if it cannot be computed.

    Returns (beta, source_description). The slope alone, for callers that
    want nothing else; `fetch_beta_regression` carries how well it was
    measured, which is what decides whether it should be used at all.
    """
    ticker = yahoo_symbol(ticker)
    found = fetch_beta_regression(ticker)
    return None if found is None else (found.beta, found.source)


# ---------------------------------------------------------------------------
# Dividends
# ---------------------------------------------------------------------------

def fetch_dividends(ticker: str) -> list[tuple[int, float]]:
    """
    Cash dividends per share for *ticker* as (unix_time, amount), oldest first.

    Read from the chart endpoint's dividend events, which Yahoo serves without
    a crumb - unlike the quote endpoint, which a datacentre IP rarely gets.
    Amounts are split-adjusted by Yahoo. Ten years, so growth is measured over
    complete years with room to spare.

    An empty list is a positive statement: Yahoo answered and recorded no
    dividends. A refused or failed request raises instead. That distinction
    is load-bearing - reading a throttled request as "pays no dividend" would
    refuse a bank for a reason that is simply untrue.
    """
    ticker = yahoo_symbol(ticker)
    ticker = _validate_ticker(ticker)
    try:
        events = price_source.dividend_events(ticker)
    except price_source.PriceRateLimited as e:
        # Kept distinct from a generic failure: "wait a moment" is true and
        # actionable, and the API turns it into an HTTP 429 so a client can
        # back off rather than retry immediately.
        raise RateLimitedError(str(e)) from e
    except price_source.PriceUnavailable as e:
        logging.getLogger(__name__).warning(
            "%s: dividend history unavailable: %r", ticker, e)
        raise DataUnavailableError(
            f"Could not read {ticker}'s dividend history just now. "
            "Try again shortly.") from e
    return [(stamp, amount) for stamp, amount in events if amount > 0]


# ---------------------------------------------------------------------------
# Peers and market multiples
#
# Relative valuation needs a handful of companies' current figures, and has to
# get them without a crumb, because a cloud deployment rarely has one. Probing
# showed what that leaves:
#
#   - Yahoo's industry constituent lists and its screener both refuse without
#     a crumb (HTTP 401 from a fresh session). There is no crumb-free way to
#     ask for "every company in this industry".
#   - "People also watch" (recommendationsbysymbol) answers crumb-free with
#     five co-watched symbols - noisy on its own (JPM -> KO, CAT -> JNJ), a
#     usable candidate pool once filtered by industry.
#   - Search gives each symbol's industry, crumb-free.
#   - One fundamentals-timeseries request returns every trailing figure a
#     multiple needs, each tagged with its reporting currency - which is how an
#     ADR reporting in CNY but trading in USD is caught without another
#     request. The chart supplies the price.
# ---------------------------------------------------------------------------

_ALSO_WATCH_URL = "https://query2.finance.yahoo.com/v6/finance/recommendationsbysymbol/{}"
_TIMESERIES_URL = ("https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/"
                   "finance/timeseries/{}")

# Candidate series per figure, tried in order, first one with a value wins.
#
# A TUPLE RATHER THAN A NAME, BECAUSE THIS IS THE THIRD TIME.
# December 2026, in one week: annualTotalRevenue went, taking the
# reporting currency with it; the average share counts went, taking every
# denominator; and then trailingTotalRevenue and trailingEBITDA went,
# taking two of the three multiples this lens needs. Each was served as
# HTTP 200 with no rows. Measured on 9 December 2026 for MSFT:
#
#     trailingTotalRevenue        0 rows
#     trailingOperatingRevenue    346.44B
#     trailingEBITDA              0 rows
#     trailingOperatingIncome     163.19B
#     trailingDepreciationAndAmortization  42.13B
#
# The retired names are kept at the front of each tuple. If Yahoo
# restores one it is used again, and keeping it costs nothing.
#
# EBITDA IS NOT IN HERE AND IS NOT FETCHED. See _ebitda_of below.
_FIGURE_SERIES = {
    # The identities below are requested so revenue can be rebuilt; see
    # _REVENUE_IDENTITIES. trailingOperatingRevenue stays last.
    "revenue": ("trailingTotalRevenue", "trailingOperatingRevenue"),
    "gross_profit": ("trailingGrossProfit",),
    "cost_of_revenue": ("trailingCostOfRevenue",),
    "total_expenses": ("trailingTotalExpenses",),
    "net_income": ("trailingNetIncomeCommonStockholders",),
    "operating_income": ("trailingOperatingIncome",),
    # trailingDepreciation is absent for CRM and present for MSFT and
    # ADBE, measured the same minute, so the alternatives are not
    # decoration.
    "depreciation_amortization": ("trailingDepreciationAndAmortization",
                                  "trailingDepreciationAmortizationDepletion",
                                  "trailingReconciledDepreciation"),
    "total_debt": ("quarterlyTotalDebt",),
    "cash_and_investments": ("quarterlyCashCashEquivalentsAndShortTermInvestments",),
    "cash": ("quarterlyCashAndCashEquivalents",),
    "shares": ("quarterlyOrdinarySharesNumber",),
    "common_equity": ("quarterlyCommonStockEquity",),
}
_FIGURES_LOOKBACK_SECONDS = 2 * 365 * 24 * 3600
_CLASSIFICATION_ATTEMPTS = 3


@dataclass
class MarketFigures:
    """A company's current price and trailing figures, for market multiples."""
    ticker: str
    name: str | None
    trading_currency: str | None
    reporting_currency: str | None
    price: float | None
    revenue: float | None           # trailing twelve months, in reporting currency
    ebitda: float | None
    net_income: float | None        # to common shareholders
    total_debt: float | None        # latest quarter
    cash: float | None              # cash and short-term investments, latest quarter
    shares: float | None            # ordinary shares outstanding, latest quarter
    common_equity: float | None     # book value of common equity, latest quarter
    as_of: str | None               # period end of the latest trailing figure

    # WHERE THE TWO RECONSTRUCTED FIGURES CAME FROM.
    #
    # Both are reported rather than assumed, because neither is the series
    # it used to be and a reader comparing a multiple across companies is
    # entitled to know it was computed the same way for all of them.
    # Defaults keep every existing keyword construction valid, including
    # the test fixtures that set `ebitda` directly.
    revenue_source: str | None = None
    ebitda_source: str | None = None

    @property
    def market_cap(self) -> float | None:
        if self.price is None or not self.shares:
            return None
        return self.price * self.shares

    @property
    def enterprise_value(self) -> float | None:
        cap = self.market_cap
        if cap is None:
            return None
        return cap + (self.total_debt or 0.0) - (self.cash or 0.0)


def _ebitda_of(operating_income: float | None,
               depreciation: float | None) -> tuple[float | None, str | None]:
    """EBITDA as operating income plus depreciation and amortisation.

    CALCULATED, NOT TAKEN. Yahoo serves trailingNormalizedEBITDA, which
    still answers, and it is deliberately not used: the normalisation is
    Yahoo's own, they decide what counts as a one off item, and the
    adjustment runs in the direction that raises EBITDA and so lowers
    EV/EBITDA. A figure that makes every company look cheaper by an
    amount nobody outside Yahoo can reconstruct does not belong in a
    comparison. Measured for MSFT on 9 December 2026: normalised 218.32B
    against 205.32B from the two figures below.

    Operating income plus depreciation and amortisation is the ordinary
    definition, both parts come straight off the filings, and the same
    arithmetic is applied to the company and to every peer. Where a peer
    is missing either part it has no EBITDA, which drops it out of the
    EV/EBITDA median alone and leaves it in the group for the other
    multiples.
    """
    if operating_income is None or depreciation is None:
        return None, None
    return (operating_income + depreciation,
            "calculated from the filings (operating income plus "
            "depreciation and amortisation)")


def _get_json(url: str, params: dict, what: str, ticker: str) -> dict:
    """GET a crumb-free endpoint, raising this module's errors rather than Yahoo's."""
    try:
        response = _browser_session().get(url, params=params, timeout=30)
    except Exception as e:
        logging.getLogger(__name__).warning("%s: %s request failed: %r", ticker, what, e)
        raise DataUnavailableError(
            f"Could not reach the market data provider for {ticker}'s {what} just now. "
            "Try again shortly.") from e
    if response.status_code == 429:
        raise RateLimitedError(
            "The market data provider is rate-limiting requests right now. Wait a moment and try again.")
    if response.status_code == 404:
        raise TickerNotFoundError(f"No security found for '{ticker}' with the market data provider.")
    if response.status_code != 200:
        logging.getLogger(__name__).warning("%s: %s returned HTTP %s",
                                            ticker, what, response.status_code)
        raise DataUnavailableError(
            f"The market data provider did not return {ticker}'s {what} just now. Try again shortly.")
    try:
        return response.json()
    except Exception as e:
        raise DataUnavailableError(f"The market data provider returned an unreadable {what} for {ticker}.") from e


def fetch_also_watched(ticker: str) -> list[str]:
    """Symbols Yahoo Finance commonly watched alongside *ticker*: candidates, not peers."""
    ticker = yahoo_symbol(ticker)
    ticker = _validate_ticker(ticker)
    key = ("also_watched", ticker)
    cached = _peer_cache.get(key)
    if cached is not None:
        return cached
    data = _get_json(_ALSO_WATCH_URL.format(ticker), {}, "related companies", ticker)
    try:
        rows = data["finance"]["result"][0]["recommendedSymbols"]
        symbols = [row["symbol"].upper() for row in rows if row.get("symbol")]
    except (KeyError, IndexError, TypeError):
        symbols = []
    _peer_cache.put(key, symbols)
    return symbols


def fetch_classification(ticker: str) -> dict:
    """
    Sector, industry, quote type and name for *ticker*, from search.

    Search sometimes leaves the exact symbol out of one response and includes
    it in the next - it dropped Bank of America while JPMorgan's peers were
    being selected, costing JPMorgan its third peer. So it is asked up to
    three times, with backoff, before concluding there is no match, and a miss
    is not cached: an unlucky response must not exclude a genuine peer for hours.
    """
    ticker = yahoo_symbol(ticker)
    ticker = _validate_ticker(ticker)
    key = ("classification", ticker)
    cached = _peer_cache.get(key)
    if cached is not None:
        return cached

    match = {}
    for attempt in range(_CLASSIFICATION_ATTEMPTS):
        if attempt:
            time.sleep(_RETRY_BACKOFF[min(attempt - 1, len(_RETRY_BACKOFF) - 1)])
        data = _get_json(_SEARCH_URL, {"q": ticker, "quotesCount": 8, "newsCount": 0},
                         "classification", ticker)
        match = next((q for q in data.get("quotes") or []
                      if (q.get("symbol") or "").upper() == ticker), {})
        if match:
            break

    result = {
        "sector": match.get("sector") or match.get("sectorDisp"),
        "industry": _normalise_industry(match.get("industry") or match.get("industryDisp")),
        "quote_type": match.get("quoteType"),
        "name": match.get("shortname") or match.get("longname"),
    }
    if match:
        _peer_cache.put(key, result)
    return result


def fetch_market_figures(ticker: str) -> MarketFigures:
    """Current price and trailing figures for *ticker*: two requests, cached."""
    ticker = yahoo_symbol(ticker)
    ticker = _validate_ticker(ticker)
    cached = _figures_cache.get(ticker)
    if cached is not None:
        return cached

    now = int(time.time())
    data = _get_json(_TIMESERIES_URL.format(ticker),
                     {"symbol": ticker, "type": ",".join(
                          name for names in _FIGURE_SERIES.values()
                          for name in names),
                      "period1": now - _FIGURES_LOOKBACK_SECONDS, "period2": now},
                     "current financial figures", ticker)
    latest: dict[str, dict] = {}
    for item in ((data.get("timeseries") or {}).get("result") or []):
        series = ((item.get("meta") or {}).get("type") or [None])[0]
        rows = [row for row in (item.get(series) or []) if row and row.get("reportedValue")]
        if series and rows:
            latest[series] = rows[-1]

    def sourced(name: str) -> tuple[float | None, str | None]:
        """The first candidate series that answered, and which one it was."""
        for series in _FIGURE_SERIES[name]:
            row = latest.get(series)
            raw = (row.get("reportedValue") or {}).get("raw") if row else None
            if raw is not None:
                return float(raw), series
        return None, None

    def value(name: str) -> float | None:
        return sourced(name)[0]

    def value_of_series(series: str) -> float | None:
        """One named series, for the revenue identities."""
        row = latest.get(series)
        raw = (row.get("reportedValue") or {}).get("raw") if row else None
        return float(raw) if raw is not None else None

    try:
        close = price_source.latest_close(ticker)
    except price_source.PriceRateLimited as e:
        raise RateLimitedError(str(e)) from e
    except price_source.PriceUnavailable as e:
        raise DataUnavailableError(
            f"The price source could not be reached for {ticker}.") from e
    if close is None:
        raise DataUnavailableError(
            f"The price source returned no price for {ticker}.")

    price = close.price
    trailing_dates = [row.get("asOfDate") for series, row in latest.items()
                      if series.startswith("trailing") and row.get("asOfDate")]
    cash = value("cash_and_investments")
    revenue, revenue_series = sourced("revenue")
    if revenue_series == "trailingOperatingRevenue":
        # The retired top line is gone; try the statement's own arithmetic
        # before accepting a series that means something else.
        rebuilt, how = _rebuilt_revenue(value_of_series, "trailing")
        if rebuilt is not None:
            revenue, revenue_series = rebuilt, how
    ebitda, ebitda_source = _ebitda_of(value("operating_income"),
                                       value("depreciation_amortization"))

    figures = MarketFigures(
        ticker=ticker,
        name=close.name,
        trading_currency=close.currency,
        reporting_currency=next((row.get("currencyCode") for row in latest.values()
                                 if row.get("currencyCode")), None),
        price=float(price) if price is not None else None,
        revenue=revenue,
        ebitda=ebitda,
        net_income=value("net_income"),
        total_debt=value("total_debt"),
        cash=cash if cash is not None else value("cash"),
        shares=value("shares"),
        common_equity=value("common_equity"),
        as_of=max(trailing_dates) if trailing_dates else None,
        revenue_source=revenue_series,
        ebitda_source=ebitda_source,
    )
    _figures_cache.put(ticker, figures)
    return figures


def _empty_quote_error(ticker: str) -> MarketDataError:
    """
    Decide what an empty profile for *ticker* actually means.

    Yahoo returns an empty dict both for a symbol that does not exist and for
    a request it has decided not to serve. Guessing "not found" is the more
    damaging error of the two: it tells the user their perfectly real ticker
    is unknown, and invites them to correct spelling that was never wrong.
    So we corroborate against an endpoint that answers without a crumb.
    """
    verdict, detail = probe_symbol(ticker)

    if verdict == "found":
        # Yahoo knows the symbol but would not give us its profile. That is a
        # fault on the data source's side, not a missing company.
        reset_session()
        logging.getLogger(__name__).warning("%s: empty profile, probe found it (%s)",
                                            ticker, detail)
        return DataUnavailableError(
            f"The market data provider recognises '{ticker}' but returned no data for it "
            "just now.\n"
            "  This is a temporary problem on the data provider's side, not an "
            "unknown ticker. Try again shortly."
        )

    if verdict == "blocked":
        reset_session()
        logging.getLogger(__name__).warning("%s: data provider blocked us (%s)",
                                            ticker, detail)
        return RateLimitedError(
            "The market data provider is limiting requests right now.\n"
            "  This is temporary, not a problem with the ticker. Try again "
            "shortly."
        )

    if verdict == "unreachable":
        reset_session()
        logging.getLogger(__name__).warning("%s: data provider unreachable (%s)",
                                            ticker, detail)
        return DataUnavailableError(
            f"Could not reach the market data provider to look up '{ticker}' just now.\n"
            "  Try again shortly."
        )

    # "absent": Yahoo answered normally and positively had no such symbol.
    return TickerNotFoundError(
        f"No security found for '{ticker}' with the market data provider.\n"
        "  Check the spelling. Delisted companies and some foreign "
        "listings are not covered."
    )


def _price_source_note(fin: "CompanyFinancials") -> str:
    """What to say about where the share price came from.

    This used to read "market data provider quote (live)" unconditionally.
    It was not checked and, once prices were cached until the next market
    close, it was usually false: the figure is the last close, which on a
    Sunday is Friday's. A date is both honest and more useful than the word
    "live".
    """
    if not fin.profile.get("price"):
        return "no share price available"
    text = fin.profile.get("priceAsOfText")
    if fin.profile.get("priceIsLastKnown"):
        return (f"market data provider unavailable; last known "
                f"{text or 'price'}")
    if text:
        return f"market data provider: {text}"
    return "market data provider quote, date unavailable"


def _profile_from(info: dict, ticker: str) -> dict:
    """A profile from the quote endpoint, with the price from one place.

    The price comes from the price source, not from the quote - even here,
    where the quote carries one of its own. Two sources for one number is
    how AAPL's beta came back at 1.085 and 1.088 on the same afternoon
    depending on which endpoint answered, and the same unpredictability in
    a share price moves the upside percentage a reader acts on.

    The quote's own figure is the fallback for when the price source has
    nothing, and the parsing of it lives in price_source so that Yahoo's
    field names stay inside the Yahoo module - which a guard in
    test_price_source asserts.
    """
    try:
        close = price_source.latest_close(ticker)
    except price_source.PriceUnavailable:
        close = None
    if close is None:
        close = price_source.close_from_quote(info, ticker)

    return {
        "priceAsOf": close.as_of_iso if close else None,
        "priceAsOfText": (close.as_of_text if close
                          else "no price available"),
        # True when the price source would not answer and the newest price
        # we ever got was used instead. The figure is real and was real on
        # its date; what is not current is the date.
        "priceIsLastKnown": bool(close and close.is_last_known),
        "price": close.price if close else None,
        "symbol": info.get("symbol") or ticker,
        "companyName": info.get("longName") or info.get("shortName") or ticker,
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "exchange": info.get("fullExchangeName") or info.get("exchange"),
        "beta": info.get("beta"),
        "marketCap": info.get("marketCap"),
        "sharesOutstanding": info.get("sharesOutstanding")
                             or info.get("impliedSharesOutstanding"),
        "currency": info.get("currency"),
        "financialCurrency": info.get("financialCurrency"),
        "quoteType": info.get("quoteType"),
    }


def _with_computed_beta(profile: dict, ticker: str) -> None:
    """
    Ensure *profile* carries a beta, computed from price history where possible.

    Mutates the profile in place and records which path produced the number,
    so the valuation can say where its beta came from instead of presenting a
    quoted figure and a computed one as though they were the same thing.

    The computed beta is preferred even when Yahoo quotes one, and that is
    deliberate. The quote endpoint answers only when the crumb happens to
    mint, so trusting it first would leave the beta - and the valuation -
    depending on which endpoint Yahoo felt like serving: AAPL came back 1.085
    quoted and 1.088 computed on the same afternoon. A small difference, but
    an unpredictable one, and unpredictability is the whole complaint. The
    chart endpoint is served consistently, so preferring it makes the number
    the same on every request.

    The two agree closely - a mean absolute difference of 0.037 across a
    fifteen-ticker check against Yahoo's published figure - so this buys
    determinism at no real cost in accuracy. A quoted beta is still used if
    the computation fails, and only then does the default apply.
    """
    computed = fetch_beta_regression(ticker)
    if computed is not None:
        profile["beta"] = computed.beta
        profile["betaSource"] = computed.source
        # How well it was measured travels with it. Without these the
        # derivation can only judge a beta by its size, which is how a
        # regression indistinguishable from zero came to be used as one.
        profile["betaStdError"] = computed.std_error
        profile["betaTStatistic"] = computed.t_statistic
        profile["betaRSquared"] = computed.r_squared
        profile["betaMonths"] = computed.months
        return

    quoted = profile.get("beta")
    if isinstance(quoted, (int, float)) and quoted == quoted and quoted != 0:
        profile["betaSource"] = (
            "quoted by the market data provider; price history was unavailable to compute one")
        return

    profile["beta"] = None
    profile["betaSource"] = (
        "unavailable — neither computable from price history nor quoted")


def fetch_financials(ticker: str,
                     years: int = DEFAULT_HISTORY_YEARS) -> CompanyFinancials:
    """
    Fetch profile plus `years` of annual statements for *ticker*.

    Cached, so repeated valuations of the same company during a session make
    one round trip rather than many.
    """
    ticker = yahoo_symbol(ticker)
    ticker = _validate_ticker(ticker)
    key = (ticker, years)

    cached = _financials_cache.get(key)
    if cached is not None:
        return cached

    # Re-raise a recent failure rather than hammering Yahoo with a request we
    # already know fails.
    failure = _failure_cache.get(key)
    if failure is not None:
        raise failure

    try:
        handle = yf.Ticker(ticker, session=_browser_session())
        info = _call("a company profile", ticker, lambda: handle.info) or {}

        profile: dict | None = None
        quote_ok = _looks_like_a_real_quote(info)

        if quote_ok:
            # The currency check waits until the statements are in hand. It
            # used to run here, which meant an ETF was refused for having no
            # stated currency rather than for being an ETF - a true statement
            # and a useless one.
            profile = _profile_from(info, ticker)
        else:
            # An empty profile is ambiguous - an unknown symbol and a refused
            # request look identical here. Ask Yahoo directly before deciding,
            # so a block is never reported as a missing company.
            error = _empty_quote_error(ticker)

            if isinstance(error, TickerNotFoundError):
                raise error

            # The symbol is real; Yahoo simply would not authenticate the
            # quote endpoint. The statements come over a path that needs no
            # crumb, so rebuild the profile from what is served rather than
            # failing a valuation we can very nearly complete.
            profile = crumb_free_profile(ticker)
            if profile is None:
                raise error
            logging.getLogger(__name__).warning(
                "%s: quote endpoint unavailable, using crumb-free profile",
                ticker)

        _with_computed_beta(profile, ticker)

        # A DENOMINATOR, FROM AN ENDPOINT THAT NEEDS NO CRUMB.
        #
        # Fetched here and carried on the profile for the same reason `ttm`
        # is: base_year_from() is a pure function of CompanyFinancials and
        # has to stay one. _resolve_shares() sits inside its call tree, and
        # a network call down there would walk straight past every test
        # that fakes a company by faking fetch_financials - which is how
        # the placeholder ticker "GOOD" once got valued with Gladstone
        # Commercial's real revenue.
        #
        # Only where the quote endpoint gave us nothing, so a working
        # sharesOutstanding is never overwritten by a coarser figure. On
        # Render the quote endpoint is the one that cannot be reached, and
        # on 9 December 2026 that left _resolve_shares with no denominator
        # at all for any company: the statements' own share counts had been
        # retired the same week.
        if not profile.get("sharesOutstanding"):
            count, as_of = fetch_ordinary_share_count(ticker)
            if count:
                profile["sharesOutstanding"] = count
                profile["sharesOutstandingSource"] = (
                    "statements: OrdinarySharesNumber (point-in-time, no "
                    f"weighted average, as of {as_of})" if as_of else
                    "statements: OrdinarySharesNumber (point-in-time, no "
                    "weighted average)")

        # SHADOW ONLY, and read in the same breath as the figure it will
        # be compared with. Nothing divides by this; see
        # share_count_crosscheck below for what it is for and why it is
        # fetched here rather than where it is used.
        shadow, shadow_as_of, _why = edgar_diluted_shares(ticker)
        if shadow:
            profile["edgarDilutedShares"] = shadow
            profile["edgarDilutedSharesAsOf"] = shadow_as_of

        # SHADOW ONLY, same rule, same reason it is fetched here. The
        # series rather than one figure, because operating income is a flow
        # and the comparison has to be between the same two periods; see
        # operating_income_crosscheck.
        #
        # The REASON is carried as well as the series. Four large caps tag
        # no operating income at all and one stopped in 2014, and a bare
        # absence reads as "EDGAR agreed" to anybody looking at the field.
        op_series, op_why = edgar_annual_operating_income(ticker)
        if op_series:
            profile["edgarOperatingIncome"] = op_series
        if op_why:
            profile["edgarOperatingIncomeWhy"] = op_why

        # Throttled statement requests do not raise - yfinance hands back an
        # empty DataFrame. The exception retry above therefore never fires
        # for the single most common cloud failure mode, so emptiness is
        # retried explicitly here.
        income_frame = _fetch_statement(
            "an income statement", ticker, "income_stmt", handle, required=True)
        balance_frame = _fetch_statement(
            "a balance sheet", ticker, "balance_sheet", handle)
        cashflow_frame = _fetch_statement(
            "a cash flow statement", ticker, "cashflow", handle)

        income, balance, cashflow = _aligned_rows(
            income_frame, balance_frame, cashflow_frame, years)

        if not income and income_frame is not None \
                and not getattr(income_frame, "empty", True):
            # Statements came back, but no period carried revenue - so there
            # is nothing to project, and saying "no statements" would be wrong.
            raise DataUnavailableError(
                f"The market data provider returned an income statement for '{ticker}' "
                "with no revenue in any period, so there is nothing to "
                "project from."
            )

        if not income:
            quote_type = (info.get("quoteType") or "").upper()
            # Only a type we positively recognise as not-a-company justifies a
            # 404. Yahoo answers "NONE" - and other junk - in a degraded
            # response, and treating anything that merely is not "EQUITY" as
            # a fund produced the memorable "'HOLX' is a none, not a company"
            # for a perfectly ordinary listed business during a throttle.
            if quote_type in _NON_COMPANY_QUOTE_TYPES:
                raise TickerNotFoundError(
                    f"'{ticker}' is a {quote_type.lower()}, not a company.\n"
                    "  ETFs and funds publish no income statement, so there "
                    "is nothing to build a discounted cash flow from."
                )
            # The profile loaded, so the symbol is real and Yahoo is talking
            # to us - but the statement endpoints came back empty. For a
            # listed company that is far more often throttling of those
            # heavier endpoints than a genuine absence of filings, so report
            # it as transient rather than as an unknown ticker.
            raise DataUnavailableError(
                f"The market data provider returned no financial statements for '{ticker}' "
                "just now.\n"
                "  The ticker is valid and trading, so this is most likely a "
                "temporary limit on the data provider's side. Try again shortly — "
                "if it keeps happening, the company may be newly listed or not "
                "covered."
            )

        # Everything downstream reads the statements, so this is the last
        # moment at which one currency can be imposed on all of them. It runs
        # after the checks above so that a company with nothing to value is
        # told that, rather than told its currency is unknown.
        reporting, trading = currency_pair_of(info, profile, ticker)
        _check_currency((reporting, trading), ticker)
        fx = None
        if reporting and trading and reporting != trading:
            fx = fetch_fx_rate(reporting, trading)
            if fx is None or not (fx.get("rate", 0) > 0):
                raise _unconvertible(ticker, reporting, trading)
            convert_statements(income, balance, cashflow, fx["rate"])

        financials = CompanyFinancials(
            ticker=ticker,
            profile=profile,
            income=income,
            balance=balance,
            cashflow=cashflow,
            reporting_currency=reporting,
            trading_currency=trading,
            fx=fx,
            # Fetched here, with the rest of the I/O, so that the base year
            # can be built from this object alone. A failure is not fatal:
            # None simply means the latest annual statements are the base.
            ttm=_usable_ttm(ticker, reporting),
        )
    except MarketDataError as e:
        # Cache the refusal briefly; transient problems get a short TTL so a
        # retry is still possible soon.
        _failure_cache.put(key, e)
        raise

    # Without a sector the company cannot be routed to a method, and the
    # fallback - "not in the Financial Services sector" - is the dangerous
    # reading: it sends an insurer down the DCF path. TRV arrived this way
    # during a throttle and was valued at $1,205 against a $375 price, with
    # every caveat in the response still phrased as though the model applied.
    #
    # Raised outside the try on purpose, so this lands in neither cache. The
    # sector is missing because a search call was throttled, not because the
    # company has none; recording that for fifteen minutes would turn one
    # unlucky request into a quarter-hour of wrong answers for that ticker,
    # which is exactly what happened here.
    if not profile.get("sector"):
        raise DataUnavailableError(
            f"The market data provider did not report a sector for '{ticker}' just now, so "
            "it cannot be told whether a discounted cash flow applies to it.\n"
            "  Banks and insurers need a different model, and valuing one as an "
            "ordinary company produces a confident but meaningless figure. This "
            "is usually a temporary limit on the data provider's side — try again "
            "shortly."
        )

    _financials_cache.put(key, financials)
    return financials


# ---------------------------------------------------------------------------
# The trailing-twelve-month base year
# ---------------------------------------------------------------------------
#
# The latest complete fiscal year is audited and internally consistent, and it
# is also up to eleven months old. NVIDIA's FY2026 revenue is $216bn against a
# trailing twelve months of $303bn - a 40% understatement of the business the
# model is about to project forward. The trailing figures close that gap.
#
# Three things make this safe rather than merely fresher, and all three are
# load-bearing:
#
#   Currency. The trailing series arrive in the company's REPORTING currency
#   while the annual statements have already been converted to the trading
#   one. TSM's trailing revenue is 4.9 trillion TWD beside an annual $116bn
#   USD. Reading one against the other is a 4,156% error, and it is the same
#   error class the income-statement conversion bug was. Every monetary field
#   goes through the identical scalar; share counts and ratios never do.
#
#   Debt definition. Yahoo's quarterlyTotalDebt INCLUDES capital lease
#   obligations; the annual path deliberately excludes them. Taking the
#   convenient field would quietly redefine debt mid-model - $98.8bn of it on
#   AMZN, 12.8 percentage points of its per-share value. The components are
#   summed instead, matching the annual convention exactly.
#
#   Vintage. The balance-sheet series do not all update together. A debt
#   figure from one quarter against cash from another is not a balance sheet,
#   so the required fields must share a quarter-end or the whole base falls
#   back to the annual one.
#
# Fallback is per field wherever a field can stand alone. Alibaba publishes no
# trailing capital expenditure at all, and losing its entire trailing base
# over one display figure would be the wrong trade.

# Candidate series per figure, tried in order, first one with a value wins.
#
# THE QUIETEST OF THE FOUR. December 2026's retirement of
# trailingTotalRevenue did not only cost us the reporting currency: this
# map read the same name, `revenue` is the one figure the trailing base
# cannot be built without, and so fetch_ttm_base returned None for every
# company on earth. Nothing raised. Every valuation silently moved to the
# last full financial year, which the app discloses per company and which
# is not the base it is supposed to use.
#
# Measured for TSLA on 9 December 2026, and the reason this mattered:
#
#                      annual FY2025     trailing
#     revenue             94,827          103,570
#     capex                8,527           15,414
#     forecast PV         +$4.64bn        -$17.6bn
#     terminal share       78% of EV       45x EV
#     verdict             $14.24          refused
#
# Same margin, same growth, same WACC, same discount rate. Only the base
# moved, and with it capex, and a company the model is supposed to refuse
# was being given a price.
#
# trailingDilutedAverageShares went with the annual average share counts
# and has no trailing replacement: a point-in-time count is not an
# average, so rather than quietly substitute one, that figure is left
# absent and `shares_ordinary` below is what the base falls back on - the
# same substitution _resolve_shares makes, labelled the same way.
_TTM_SERIES = {
    "revenue": ("trailingTotalRevenue", "trailingOperatingRevenue"),
    "gross_profit": ("trailingGrossProfit",),
    "cost_of_revenue": ("trailingCostOfRevenue",),
    "total_expenses": ("trailingTotalExpenses",),
    "operating_income": ("trailingOperatingIncome",),
    "capex": ("trailingCapitalExpenditure",),
    "shares_diluted": ("trailingDilutedAverageShares",),
    "shares_ordinary": ("quarterlyOrdinarySharesNumber",),
    "current_debt": ("quarterlyCurrentDebt",),
    "long_term_debt": ("quarterlyLongTermDebt",),
    "cash_and_short_term": ("quarterlyCashCashEquivalentsAndShortTermInvestments",),
    "investments": ("quarterlyInvestmentsAndAdvances",),
    "minority_interest": ("quarterlyMinorityInterest",),
}

# The balance sheet must be one snapshot. These three decide its date, and
# nothing may be read from an older quarter than the newest of them.
_TTM_BALANCE_FIELDS = ("current_debt", "long_term_debt", "cash_and_short_term")

# What to call each of these in a sentence meant for someone who does not
# know the provider's field names. These notes appear on screen; the first
# draft of them read "quarterlyCurrentDebt last reported 2025-03-31, 548
# days before the 2026-09-30 balance sheet", which is true, precise, and
# written for whoever wrote the fetcher.
_PLAIN_FIELD = {
    "current_debt": "short-term debt",
    "long_term_debt": "long-term debt",
    "cash_and_short_term": "cash",
    "investments": "long-term investments",
    "shares_diluted": "its share count",
    "shares_ordinary": "its share count",
    "capex": "capital spending",
    "minority_interest": "minority interest",
    "revenue": "revenue",
}

_MONTHS = ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December")


def _month_year(iso_date: str) -> str:
    """"2025-03-31" -> "March 2025". A reader does not need the day."""
    try:
        year, month, _ = str(iso_date).split("-")[:3]
        return f"{_MONTHS[int(month) - 1]} {year}"
    except Exception:
        return str(iso_date)

# One quarter of slack, in days, before a field counts as a different vintage.
# Below this, in millions of the reporting currency, a company's borrowings
# are treated as nil rather than as a figure. A few million of finance
# leases on a multi-billion balance sheet is not a capital structure, and
# carrying it only invites a cost-of-debt computed from rounding.
_NIL_DEBT_MM = 1.0

_TTM_MAX_LAG_DAYS = 100

_TTM_LOOKBACK_SECONDS = 3 * 365 * 24 * 3600


@dataclass(frozen=True)
class TTMBase:
    """Trailing-twelve-month and latest-quarter figures, in reporting currency.

    `values` holds only the fields that were actually reported; a caller asks
    with .get() and falls back per field. `notes` records every fallback, so
    the provenance can say what was read and what was not.
    """
    values: dict[str, float]
    as_of: dict[str, str]
    period_end: str
    currency: str | None
    notes: list[str]
    # Fields dropped for being older than the balance sheet, and the date
    # each was last reported. Kept as data so the sentence about it can be
    # written once, beside the sentence about what was used instead.
    stale: dict[str, str] = field(default_factory=dict)


def _ttm_rows(ticker: str) -> dict[str, dict]:
    """Newest reported row of each trailing/quarterly series, by series name."""
    now = int(time.time())
    data = _get_json(_TIMESERIES_URL.format(ticker),
                     {"symbol": ticker, "type": ",".join(
                          name for names in _TTM_SERIES.values()
                          for name in names),
                      "period1": now - _TTM_LOOKBACK_SECONDS, "period2": now},
                     "trailing financial figures", ticker)
    latest: dict[str, dict] = {}
    for item in ((data.get("timeseries") or {}).get("result") or []):
        series = ((item.get("meta") or {}).get("type") or [None])[0]
        rows = [row for row in (item.get(series) or []) if row and row.get("reportedValue")]
        if series and rows:
            latest[series] = rows[-1]
    return latest


def _days_between(later: str, earlier: str) -> int | None:
    try:
        a = date.fromisoformat(later)
        b = date.fromisoformat(earlier)
    except (TypeError, ValueError):
        return None
    return (a - b).days


# Why the trailing base was not used, per ticker, set by fetch_ttm_base and
# _usable_ttm and read by base_year_from. A plain dict rather than a return
# value because `ttm` is carried on CompanyFinancials as None-or-a-base, and
# threading a reason through every caller to explain an absence would be a
# worse change than this.
_ttm_declined: dict[str, str] = {}


def ttm_declined_reason(ticker: str) -> str | None:
    """Why *ticker* has no trailing base, if it was asked and refused."""
    return _ttm_declined.get(_validate_ticker(ticker))


def fetch_ttm_base(ticker: str) -> TTMBase | None:
    """
    Trailing-twelve-month figures for *ticker*, or None where they cannot be
    trusted as one coherent base year.

    None is returned - and the annual base used instead - when the trailing
    revenue is missing, when the balance-sheet fields that must share a
    quarter-end do not, or when a figure is absent that the base cannot be
    built without. Everything else degrades field by field.
    """
    ticker = yahoo_symbol(ticker)
    ticker = _validate_ticker(ticker)
    cached = _ttm_cache.get(ticker)
    if cached is not None:
        return cached or None

    try:
        latest = _ttm_rows(ticker)
    except Exception as e:
        logging.getLogger(__name__).info("%s: trailing figures unavailable: %r", ticker, e)
        _ttm_declined[ticker] = ("the data source returned no trailing "
                                 "figures at all")
        return None

    values: dict[str, float] = {}
    as_of: dict[str, str] = {}
    currencies: set[str] = set()
    supplied_by: dict[str, str] = {}
    for name, candidates in _TTM_SERIES.items():
        # The first candidate that answered. The retired name stays at the
        # front of each tuple, so a restored series is used again.
        answered = next((s for s in candidates
                         if latest.get(s)
                         and (latest[s].get("reportedValue") or {}).get("raw")
                         is not None), None)
        row = latest.get(answered) if answered else None
        if not row:
            continue
        supplied_by[name] = answered
        raw = (row.get("reportedValue") or {}).get("raw")
        if raw is None:
            continue
        try:
            values[name] = float(raw)
        except (TypeError, ValueError):
            continue
        if row.get("asOfDate"):
            as_of[name] = row["asOfDate"]
        # Share counts carry a currency tag too, and it is meaningless on a
        # count. Only the monetary series get a vote on what currency this is.
        if name not in ("shares_diluted", "shares_ordinary") and row.get("currencyCode"):
            currencies.add(row["currencyCode"])

    notes: list[str] = []
    stale: dict[str, str] = {}

    # The top line, rebuilt from the statement's own identities where the
    # retired TotalRevenue series is gone. Done before the guard below, so a
    # company whose revenue can be rebuilt keeps its trailing base, and
    # before anything reads values["revenue"], so nothing sees the
    # last-resort figure.
    if (values.get("revenue") is None
            or supplied_by.get("revenue") == "trailingOperatingRevenue"):
        # The identities are carried under this map's own names, not the
        # provider's, so the lookup is by figure rather than by series.
        for left, right in (("gross_profit", "cost_of_revenue"),
                            ("total_expenses", "operating_income")):
            a, b = values.get(left), values.get(right)
            if a is None or b is None:
                continue
            values["revenue"] = a + b
            supplied_by["revenue"] = f"{left} + {right}"
            notes.append(
                "the trailing revenue figure was rebuilt from the income "
                f"statement ({left.replace('_', ' ')} plus "
                f"{right.replace('_', ' ')}), because the data source no "
                "longer reports a trailing total revenue")
            break

    revenue = values.get("revenue")
    if revenue is None:
        _ttm_declined[ticker] = ("the data source reported no "
                                 "trailing revenue figure")
        return None
    if revenue <= 0:
        # A rebuilt top line of zero is not a damaged figure. It is a
        # pre-revenue company, and the identity above is reporting that
        # correctly: with no sales, total expenses and the operating loss
        # cancel exactly.
        #
        # Handing it on was the fault. _ttm_base_year_from refuses a
        # non-positive revenue with DataUnavailableError, which the API
        # serves as a 502 saying the figure "did not convert to a usable
        # figure" - a company's own plain state reported as a fault in our
        # data, which is the honesty rule exactly backwards. QuantumScape
        # went from a refusal naming the company to an upstream error the
        # moment the rebuild landed in 847405d.
        #
        # Declining here puts it back on the annual statements, which say
        # the same thing and reach the refusal that names it.
        _ttm_declined[ticker] = ("the trailing figures show no revenue")
        return None

    # --- One balance sheet, not several ------------------------------------
    balance_dates = [as_of[f] for f in _TTM_BALANCE_FIELDS if f in as_of]
    if not balance_dates:
        _ttm_declined[ticker] = ("no quarterly balance sheet date could be "
                                 "established")
        return None
    period_end = max(balance_dates)
    for field_name in _TTM_BALANCE_FIELDS:
        if field_name not in values:
            # Absent entirely is a different claim from stale, and it is
            # handled by the caller as a nil component. Debt needs at least
            # one of its two halves.
            continue
        lag = _days_between(period_end, as_of.get(field_name, period_end))
        if lag is not None and lag > _TTM_MAX_LAG_DAYS:
            # Recorded as a date rather than written up here. The same fact
            # produces a second note further down - the field is dropped,
            # so it then reads as nil - and two notes about one fact is one
            # too many. The sentence is written once, where both are known.
            stale[field_name] = as_of[field_name]
            values.pop(field_name)
            as_of.pop(field_name, None)

    # Debt absent is NOT a reason to discard the trailing base.
    #
    # This used to `return None` when neither quarterly debt line was
    # reported, which is exactly what a debt-free company looks like: the
    # aggregator publishes no `quarterlyCurrentDebt` and no
    # `quarterlyLongTermDebt` for Palantir or Arista because there is
    # nothing to publish. The whole trailing year went with it and a
    # twelve-month-old annual base was used instead - Palantir on $4.5bn of
    # revenue when $7.3bn was sitting in the response, a 63% understatement
    # that nothing on screen mentioned.
    #
    # The caller fills debt from the annual balance sheet, or treats it as
    # nil, and says which. Revenue and cash are what the base cannot be
    # built without, and they are checked above and below.
    if "cash_and_short_term" not in values:
        _ttm_declined[ticker] = ("the latest quarterly cash figure is "
                                 "missing or too old to use")
        return None

    _ttm_declined.pop(ticker, None)
    result = TTMBase(values=values, as_of=as_of, period_end=period_end,
                     currency=(currencies.pop() if len(currencies) == 1 else None),
                     notes=notes, stale=stale)
    _ttm_cache.put(ticker, result)
    return result


def _usable_ttm(ticker: str, reporting_currency: str) -> TTMBase | None:
    """The trailing base for *ticker*, or None to use the annual one.

    The currency check is the gate. The trailing series arrive in whatever
    currency the company reports in, and the scalar that converts the annual
    statements is only the right scalar if that is the currency it was built
    from. Where the two disagree there is no safe rate to apply, so the
    annual base is used instead.
    """
    ttm = fetch_ttm_base(ticker)
    if ttm is None:
        return None
    reporting = (reporting_currency or "").upper()
    if ttm.currency and reporting and ttm.currency.upper() != reporting:
        logging.getLogger(__name__).info(
            "%s: trailing figures are in %s but statements report in %s; "
            "using the annual base", ticker, ttm.currency, reporting)
        _ttm_declined[_validate_ticker(ticker)] = (
            f"the trailing figures are reported in {ttm.currency} while the "
            f"statements are in {reporting}, so there is no safe rate to "
            "convert them with")
        return None
    return ttm


def _short_name(fin: CompanyFinancials) -> str:
    """The company, as a person would say it: "Alphabet", not "Alphabet Inc."."""
    name = (fin.company_name or fin.ticker or "This company").strip()
    for suffix in (" Incorporated", ", Inc.", " Inc.", " Inc", " Corporation",
                   " Corp.", " Corp", " Company", " Co.", " plc", " PLC",
                   " Limited", " Ltd.", " Ltd", " S.A.", " SA", " N.V.",
                   " NV", " AG", " SE", " Holdings", " Group", " p.l.c."):
        if name.endswith(suffix):
            name = name[: -len(suffix)].strip()
    return name.rstrip(",.") or fin.ticker


def _missing_note(fin: CompanyFinancials, ttm: "TTMBase", field_name: str) -> str:
    """One sentence for a figure that is not there and is read as zero.

    Where the figure was dropped for being stale, that is the same fact and
    goes in the same sentence: the reader does not need two notes to learn
    that one number is missing.
    """
    thing = _PLAIN_FIELD.get(field_name, field_name.replace("_", " "))
    since = (ttm.stale or {}).get(field_name)
    when = f" (last reported {_month_year(since)})" if since else ""
    # "investments" takes a plural verb; everything else here is singular.
    it = "they're" if field_name == "investments" else "it's"
    return (f"{_short_name(fin)}'s latest filing doesn't report {thing}"
            f"{when}, so {it} counted as zero.")


def _ttm_base_year_from(fin: CompanyFinancials,
                        ttm: TTMBase) -> tuple[BaseYearData, dict]:
    """Build the base year from trailing figures, falling back field by field.

    Every monetary figure is multiplied by the same scalar the annual
    statements were converted with - the one thing that must not vary between
    fields - and no share count is touched by it.
    """
    ticker = fin.ticker
    income = fin.income[0]
    rate = float((fin.fx or {}).get("rate") or 1.0)
    notes = list(ttm.notes)

    def money(name: str) -> float | None:
        raw = ttm.values.get(name)
        return None if raw is None else float(raw) * rate / 1e6

    # A missing price is not fatal: it costs the comparison with the market
    # and leaves the valuation itself untouched. It used to raise, which
    # refused a company whose statements had all arrived.
    price = fin.profile.get("price")
    current_price = float(price) if price else None

    revenue_mm = money("revenue")
    if revenue_mm is None or revenue_mm <= 0:
        raise DataUnavailableError(
            f"The trailing revenue for '{ticker}' did not convert to a usable figure.")

    # Current debt and long-term debt, summed - never Yahoo's TotalDebt, which
    # folds capital leases in and would mean something different from the
    # annual figure it replaces. That difference is $98.8bn on AMZN.
    current_debt = money("current_debt")
    long_term_debt = money("long_term_debt")
    if current_debt is None and long_term_debt is None:
        # Neither half reported. Either the company has no debt, or the
        # quarterly lines are simply absent - and the annual balance sheet
        # distinguishes them, because it is the same company a few months
        # earlier.
        annual_row = fin.balance[0] if fin.balance else {}
        annual_debt_mm = (total_debt_of(annual_row) * rate / 1e6
                          if annual_row else 0.0)
        if annual_debt_mm > _NIL_DEBT_MM:
            total_debt_mm = annual_debt_mm
            notes.append(
                f"{_short_name(fin)}'s borrowings are not in the latest "
                f"quarterly figures, so the {income.get('fiscalYear', '?')} "
                f"year-end figure of ${annual_debt_mm:,.0f}m is used.")
        elif debt_was_reported(annual_row):
            # The balance sheet names its debt lines and they are nil or
            # near it. That is a statement about the company.
            total_debt_mm = 0.0
            notes.append(
                f"{_short_name(fin)} reports no borrowings in either the "
                "latest quarter or its year-end balance sheet, so debt is "
                "treated as nil.")
        else:
            # Neither balance sheet names a debt line at all, which is the
            # data being absent rather than the company being debt-free -
            # the distinction debt_was_reported() exists to draw. Nil is
            # still the only arithmetic available, and it flatters the
            # company by subtracting nothing, so it is said plainly rather
            # than dressed up as a finding about the business.
            total_debt_mm = 0.0
            notes.append(
                f"No borrowings figure could be read for "
                f"{_short_name(fin)} in either the latest quarter or its "
                "year-end balance sheet, so debt is counted as zero. If it "
                "has any, this values the shares too high.")
    else:
        if current_debt is None:
            notes.append(_missing_note(fin, ttm, "current_debt"))
        if long_term_debt is None:
            notes.append(_missing_note(fin, ttm, "long_term_debt"))
        total_debt_mm = (current_debt or 0.0) + (long_term_debt or 0.0)

    cash_mm = (money("cash_and_short_term") or 0.0) + (money("investments") or 0.0)
    if ttm.values.get("investments") is None:
        notes.append(_missing_note(fin, ttm, "investments"))

    reported_minority = ttm.values.get("minority_interest")
    if reported_minority is None:
        minority_mm = 0.0
        minority_source = ("no minority interest reported, treated as nil "
                           "(inferred, not read)")
    else:
        minority_mm = float(reported_minority) * rate / 1e6
        minority_source = (f"latest quarterly balance sheet ({ttm.period_end}): "
                           "Minority Interest")

    shares_raw = ttm.values.get("shares_diluted")
    shares_source = ("trailing diluted average shares "
                     f"({ttm.as_of.get('shares_diluted', ttm.period_end)})")
    if not shares_raw or shares_raw <= 0:
        shares_raw = ttm.values.get("shares_ordinary")
        shares_source = ("latest quarterly ordinary shares outstanding "
                         f"({ttm.as_of.get('shares_ordinary', ttm.period_end)}; "
                         "point-in-time, no weighted average)")
    if not shares_raw or shares_raw <= 0:
        shares_mm, shares_source = _resolve_shares(fin, current_price)
        notes.append(
            f"{_short_name(fin)}'s share count comes from the annual "
            "accounts rather than the latest quarter.")
    else:
        shares_mm = float(shares_raw) / 1e6

    # Base-year capital expenditure, as actually spent rather than inferred
    # from a ratio. Display only: the projection applies a percentage of each
    # year's revenue, exactly as it did before.
    capex_mm = money("capex")
    if capex_mm is None:
        notes.append(
            f"{_short_name(fin)} doesn't report capital spending for the "
            "last twelve months, so the forecast uses its annual accounts "
            "instead.")
    else:
        capex_mm = abs(capex_mm)

    base = BaseYearData(
        revenue=revenue_mm,
        total_debt=total_debt_mm,
        cash=cash_mm,
        shares=shares_mm,
        current_price=current_price,
        minority_interest=minority_mm,
    )
    revenue_as_of = ttm.as_of.get("revenue", ttm.period_end)
    meta = {
        "ticker": ticker,
        "company_name": fin.company_name,
        "exchange": fin.exchange,
        "sector": fin.sector,
        "industry": fin.industry,
        "fiscal_year": income.get("fiscalYear", "?"),
        "base_period": "ttm",
        "base_label": f"TTM as of {revenue_as_of}",
        "period_end": revenue_as_of,
        "balance_sheet_as_of": ttm.period_end,
        "base_capex": capex_mm,
        "revenue_source": f"trailing twelve months to {revenue_as_of}: Total Revenue",
        "debt_source": (f"latest quarterly balance sheet ({ttm.period_end}): "
                        "Current Debt + Long Term Debt (excl. capital leases)"),
        "cash_source": (f"latest quarterly balance sheet ({ttm.period_end}): "
                        "Cash And Cash Equivalents And Short Term Investments + "
                        "Investments And Advances"),
        "shares_source": shares_source,
        # Shadow only; nothing divides by it. See share_count_crosscheck.
        "shares_crosscheck": share_count_crosscheck(fin, shares_mm),
        # Shadow only; nothing forecasts from it. See
        # operating_income_crosscheck.
        "operating_income_crosscheck": operating_income_crosscheck(fin),
        "minority_interest_source": minority_source,
        "minority_interest_reported": reported_minority is not None,
        "price_source": _price_source_note(fin),
        "price_as_of": fin.profile.get("priceAsOf"),
        "price_as_of_text": fin.profile.get("priceAsOfText")
                            or "close date unavailable",
        "currency": fin.trading_currency or None,
        "reporting_currency": fin.reporting_currency or None,
    }
    if notes:
        meta["base_notes"] = notes
    if fin.fx and fin.fx.get("pair"):
        meta["fx"] = dict(fin.fx)
        meta["currency_source"] = (
            f"trailing figures and statements converted from "
            f"{fin.reporting_currency} to {fin.trading_currency} at "
            f"{fin.fx['rate']:.6g} ({fin.fx['pair']}, {fin.fx['as_of']})")
    return base, meta


def base_year_from(fin: CompanyFinancials) -> tuple[BaseYearData, dict]:
    """Map *fin* onto BaseYearData: the trailing twelve months where they are
    trustworthy, the most recent fiscal year where they are not."""
    ticker = fin.ticker
    if not fin.income:
        raise TickerNotFoundError(f"No income statement available for '{ticker}'.")

    if fin.ttm is not None:
        return _ttm_base_year_from(fin, fin.ttm)

    income = fin.income[0]
    balance = fin.balance[0] if fin.balance else {}

    revenue = income.get("revenue")
    if revenue is None:
        raise DataUnavailableError(
            f"The market data provider did not report revenue for '{ticker}', which the "
            "model requires."
        )
    revenue_mm = float(revenue) / 1e6

    price = fin.profile.get("price")
    current_price = float(price) if price else None

    fiscal_year = income.get("fiscalYear", "?")
    period_end = income.get("date", "?")

    # See the module docstring for why leases are excluded and long-term
    # investments are included.
    total_debt_mm = total_debt_of(balance) / 1e6
    cash_mm = (num(balance, "cashAndCashEquivalents")
               + num(balance, "totalInvestments")) / 1e6

    # Absent is treated as nil, as it is for minority interest below, and
    # for the same reason: the arithmetic needs a number. But the two are
    # not the same claim, and net debt of nil moves Alphabet's per-share
    # figure by 7.5% in the direction that flatters it, so a reader is
    # entitled to know which one was made.
    annual_notes = []
    if not debt_was_reported(balance):
        annual_notes.append(
            f"{_short_name(fin)}'s balance sheet doesn't report any debt, "
            "so it's counted as zero.")
    if (reported(balance, "cashAndCashEquivalents") is None
            and reported(balance, "totalInvestments") is None):
        annual_notes.append(
            f"{_short_name(fin)}'s balance sheet doesn't report any cash, "
            "so it's counted as zero.")

    balance_year = balance.get("fiscalYear", "?")
    if balance_year != fiscal_year:
        period_end = f"{period_end} (balance sheet FY{balance_year})"

    shares_mm, shares_source = _resolve_shares(fin, current_price)

    # Absent is treated as nil, but the two are not the same claim and the
    # provenance says which one was made. A reader looking at a holding
    # company is entitled to know whether the model read a figure or assumed
    # one. Deriving it from the equity lines when absent is deliberately not
    # attempted: that calculation was the instrument used to check this one,
    # and it is wrong by $34bn on ET, where the stockholders' equity line is
    # reported as zero.
    reported_minority = balance.get("minorityInterest")
    if reported_minority is None:
        minority_mm = 0.0
        minority_source = ("no minority interest reported, treated as nil "
                           "(inferred, not read)")
    else:
        minority_mm = float(reported_minority) / 1e6
        minority_source = "balance sheet: Minority Interest"

    base = BaseYearData(
        revenue=revenue_mm,
        total_debt=total_debt_mm,
        cash=cash_mm,
        shares=shares_mm,
        current_price=current_price,
        minority_interest=minority_mm,
    )
    meta = {
        "ticker": ticker,
        "company_name": fin.company_name,
        "exchange": fin.exchange,
        "sector": fin.sector,
        "industry": fin.industry,
        "fiscal_year": fiscal_year,
        "base_period": "annual",
        "base_label": f"FY{fiscal_year}",
        "ttm_declined": ttm_declined_reason(ticker),
        "period_end": period_end,
        "revenue_source": "income statement: Total Revenue",
        "debt_source": "balance sheet: Current Debt + Long Term Debt "
                       "(excl. capital leases)",
        "cash_source": "balance sheet: Cash And Cash Equivalents + "
                       "Other Short Term Investments + Investments And Advances",
        "base_notes": annual_notes,
        "shares_source": shares_source,
        # Shadow only; nothing divides by it. See share_count_crosscheck.
        "shares_crosscheck": share_count_crosscheck(fin, shares_mm),
        # Shadow only; nothing forecasts from it. See
        # operating_income_crosscheck.
        "operating_income_crosscheck": operating_income_crosscheck(fin),
        "minority_interest_source": minority_source,
        "minority_interest_reported": reported_minority is not None,
        "price_source": _price_source_note(fin),
        "price_as_of": fin.profile.get("priceAsOf"),
        "price_as_of_text": fin.profile.get("priceAsOfText")
                            or "close date unavailable",
        "currency": fin.trading_currency or None,
        "reporting_currency": fin.reporting_currency or None,
    }
    if fin.fx and fin.fx.get("pair"):
        # Recorded rather than merely applied: the figure now moves with this
        # rate, and a reader is entitled to see which rate, from when.
        meta["fx"] = dict(fin.fx)
        meta["currency_source"] = (
            f"statements converted from {fin.reporting_currency} to "
            f"{fin.trading_currency} at {fin.fx['rate']:.6g} "
            f"({fin.fx['pair']}, {fin.fx['as_of']})"
        )
    return base, meta


def edgar_diluted_shares(ticker: str) -> tuple[float | None, str | None,
                                               str | None]:
    """EDGAR's diluted weighted average, for comparison only.

    Wrapped rather than called directly so a test can stub one name, and
    imported inside the function because edgar_data imports this module.
    """
    import edgar_data

    return edgar_data.diluted_share_count_for(ticker)


def edgar_annual_operating_income(ticker: str) -> tuple[dict | None,
                                                        str | None]:
    """Every annual operating income the filer has tagged, for comparison
    only.

    Wrapped and imported inside the function for the same two reasons as
    edgar_diluted_shares above: a test stubs one name, and edgar_data
    imports this module.
    """
    import edgar_data

    return edgar_data.annual_operating_income(ticker)


# How far apart the two counts may be before it is worth saying so. The
# measured agreement on companies where both answer is far inside this:
# AAPL 0.0005%, TSLA 0.003%. NVO was 33% apart, which is the case this
# exists for, and 1% is wide enough that an ordinary buyback between two
# reporting dates does not trip it.
SHARE_COUNT_TOLERANCE = 0.01

# How far apart two period ends may be and still be the same fiscal year.
#
# A 52/53-week filer ends its year on a weekday near a month end - Apple on
# 27 September, PepsiCo on 27 December, NVIDIA on 25 January - and the
# aggregator rounds that to the month end it is nearest. Matching on the
# exact date therefore finds nothing for any of them, which is not a
# disagreement about operating income but a disagreement about how to
# write down a date.
#
# A week is wide enough for every 52/53-week calendar and far narrower than
# the three months that would be needed to confuse two fiscal years.
PERIOD_END_TOLERANCE_DAYS = 7

# How far the two operating income figures may differ before it is worth a
# reader's attention. Wider than the share count's 1% because the two are
# measuring genuinely different things where a charge is involved, and a
# fraction of a per cent is rounding in one source or the other.
OPERATING_INCOME_TOLERANCE = 0.01


def operating_income_crosscheck(fin: "CompanyFinancials") -> dict | None:
    """
    The two operating income figures for ONE period, or None.

    PURE, for the same reason share_count_crosscheck is: this is reached
    from base_year_from(), which is a pure function of its argument and has
    to stay one. The EDGAR series is read in fetch_financials and carried
    on the profile.

    SHADOW ONLY. Nothing forecasts, margins or values from this.

    WHAT IS COMPARED, AND WHY IT IS THE NEWEST ANNUAL YEAR
    -----------------------------------------------------
    The model has no single "base year operating income" to compare - the
    forecast margin comes from a window of four annual years, and on the
    TTM path the base period is not an annual year at all. So the figure
    compared is the newest year of that WINDOW, in both paths: the one
    whose weight in the margin rule is largest and whose divergence is
    therefore the one worth watching.

    PERIODS ARE MATCHED, NOT ASSUMED
    --------------------------------
    The newest figure from one source against the newest from another is a
    comparison of two different years whenever the sources are a filing
    apart - it would report a divergence for a company that agrees, and
    miss one for a company that does not. The match is within a week,
    because a 52/53-week filer and the aggregator write the same year-end
    down differently; see PERIOD_END_TOLERANCE_DAYS.

    WHERE IT SAYS NOTHING, IT SAYS WHY
    ----------------------------------
    Three real cases, and a reader cannot tell them apart from a bare
    absence: the filer tags no operating income at all (Exxon, BP, Realty
    Income, TSMC), the filer stopped tagging it years ago (Johnson &
    Johnson, last tagged for 2014), and EDGAR was never asked because no
    contact address is configured. Each is carried with its reason.
    """
    used = None
    period_end = ""
    if fin.income:
        row = fin.income[0]
        used = reported(row, "operatingIncome")
        period_end = str(row.get("date") or "")

    series = fin.profile.get("edgarOperatingIncome")
    why = fin.profile.get("edgarOperatingIncomeWhy")

    if used is None or not period_end:
        return None
    base = {
        "used": used,
        "period_end": period_end,
        "fiscal_year": (fin.income[0].get("fiscalYear") if fin.income else None),
    }
    if not series:
        return {**base, "edgar": None, "why": why or "EDGAR was not asked"}

    matched_end, matched_val = _nearest_period(series, period_end)
    if matched_val is None:
        newest = max(series)
        return {**base, "edgar": None,
                "why": ("EDGAR has no annual operating income for a period "
                        f"ending near {period_end}; the newest it has is "
                        f"{newest}")}

    divergence = (matched_val - used) / abs(used) if used else None
    return {
        **base,
        "edgar": matched_val,
        "edgar_period_end": matched_end,
        "divergence": divergence,
        "agrees": (divergence is not None
                   and abs(divergence) <= OPERATING_INCOME_TOLERANCE),
        "why": None,
    }


def _nearest_period(series: dict, period_end: str
                    ) -> tuple[str | None, float | None]:
    """The series entry whose end date is nearest *period_end*, within the
    tolerance, or (None, None).

    Nearest rather than first-within-tolerance: a filer with a 53-week year
    can end two consecutive years 371 days apart, and on a transition both
    could in principle fall inside a week of the same date. The nearer one
    is the one meant.
    """
    try:
        want = date.fromisoformat(period_end)
    except (ValueError, TypeError):
        return None, None
    best_end, best_val, best_gap = None, None, None
    for end, val in series.items():
        try:
            gap = abs((date.fromisoformat(str(end)) - want).days)
        except (ValueError, TypeError):
            continue
        if gap > PERIOD_END_TOLERANCE_DAYS:
            continue
        if best_gap is None or gap < best_gap:
            best_end, best_val, best_gap = end, float(val), gap
    return best_end, best_val


def share_count_crosscheck(fin: "CompanyFinancials",
                           used_millions: float | None) -> dict | None:
    """
    The two share counts side by side, or None where there is nothing to say.

    PURE. Reads what fetch_financials already put on the profile and does
    arithmetic. No I/O, because this is reached from base_year_from(),
    which is a pure function of its argument and has to stay one.

    WHY A COMPARISON AND NOT A FIX
    ------------------------------
    Because the two sources disagree by 33% for NVO and nothing noticed,
    and because the fallback that produces our figure only runs when the
    quote endpoint gave nothing - so at the moment it matters there is no
    second figure to compare against. From a laptop the quote answers and
    the divergence is invisible; from a datacentre IP only the fallback is
    available and nothing is watching.

    So the divergence is measured and served, and the figure in use does
    not change.

    WHAT IT DOES NOT CATCH, which was nearly written down as the opposite.
    It would NOT have caught the ADR fault on 9 December. A foreign filer
    tags its diluted average as filed, in ordinary shares, so EDGAR's
    figure for Toyota is on the same basis as the wrong one we used and
    would have agreed with it to within a buyback. The depositary ratio
    shows up here only when the count in use is the ADR-basis one, and
    even then this says the two disagree rather than which is right.

    What it does catch is a source disagreement on one basis - NVO's 33%,
    where the quote endpoint and the statements' own count differ and only
    one of them is available from a datacentre IP.
    """
    shadow = fin.profile.get("edgarDilutedShares")
    if not shadow or not used_millions:
        return None
    shadow_millions = float(shadow) / 1e6
    divergence = (shadow_millions - used_millions) / used_millions
    return {
        "used_millions": used_millions,
        "edgar_millions": shadow_millions,
        "edgar_as_of": fin.profile.get("edgarDilutedSharesAsOf"),
        "divergence": divergence,
        "agrees": abs(divergence) <= SHARE_COUNT_TOLERANCE,
    }


def _resolve_shares(fin: CompanyFinancials,
                    price: float | None) -> tuple[float, str]:
    """
    Resolve the share count (in millions) used to divide equity value.

    WHY DILUTED
    -----------
    A DCF values the entire equity claim. In-the-money options, RSUs and
    convertibles are real claims that will become shares before the projected
    cash flows are all earned, so dividing by a basic count spreads value over
    too few shares and overstates value per share. Diluted is the conservative
    and conventional denominator.

    The fallbacks are point-in-time rather than weighted averages, and say so,
    because the two measure slightly different moments.
    """
    # EVERY ROW, NEWEST FIRST - not only the latest one.
    #
    # This read `fin.income[0]` and stopped. Yahoo served production an
    # income statement whose LATEST row carried no share count while the
    # three behind it did, and the whole site went down on it: the
    # resolver raised, the equity value came out zero, and before the
    # guard existed the weights collapsed to all-debt and every figure was
    # discounted at the cost of debt instead of WACC.
    #
    # A share count from last year is a far better denominator than none,
    # and it is the kind of fallback this function already exists to
    # provide - it simply stopped one row too early. The year is named in
    # the source whenever it is not the latest, because a count from an
    # older statement is a different measurement and the reader is
    # entitled to know.
    rows = list(fin.income or [])

    def _from_rows(field: str, label: str) -> tuple[float, str] | None:
        for index, row in enumerate(rows):
            value = num(row, field)
            if value > 0:
                if index == 0:
                    return value / 1e6, f"income statement: {label}"
                year = row.get("fiscalYear") or "an earlier year"
                return (value / 1e6,
                        f"income statement: {label} (FY{year}; the latest "
                        f"statement reported none)")
        return None

    found = _from_rows("weightedAverageShsOutDil", "Diluted Average Shares")
    if found:
        return found

    found = _from_rows("weightedAverageShsOut",
                       "Basic Average Shares (diluted unavailable)")
    if found:
        return found

    # THE TRAILING COUNT THE BASE YEAR IS ALREADY USING.
    #
    # `_ttm_base_year_from` reads `shares_diluted` off the trailing base
    # before it ever calls this function, so on a trailing base year the
    # per-share figure is divided by a count this resolver had never
    # heard of. Production's annual statements carry no share count in ANY
    # row, so the base year found one and every other reader of this
    # function found nothing - which is how the equity value came out zero
    # while the valuation itself had a perfectly good denominator.
    #
    # Deliberately AFTER the annual statements rather than before them. A
    # valuation built on annual figures should be divided by the annual
    # count; moving this above them would silently change the denominator
    # for every company whose statements are complete.
    ttm = getattr(fin, "ttm", None)
    if ttm is not None:
        for key, label in (
            ("shares_diluted", "trailing diluted average shares"),
            ("shares_ordinary", "latest quarterly ordinary shares "
                                "outstanding (point-in-time, no weighted "
                                "average)"),
        ):
            raw = (getattr(ttm, "values", None) or {}).get(key)
            if raw and float(raw) > 0:
                when = ((getattr(ttm, "as_of", None) or {}).get(key)
                        or getattr(ttm, "period_end", None) or "latest quarter")
                return float(raw) / 1e6, f"{label} ({when})"

    outstanding = fin.profile.get("sharesOutstanding")
    if outstanding:
        # The source is carried rather than assumed. This said "quote:
        # sharesOutstanding" unconditionally, and since December 2026 the
        # figure can just as well have come from the fundamentals endpoint
        # because the quote endpoint served this server nothing - a
        # different measurement date, named as one.
        return (float(outstanding) / 1e6,
                fin.profile.get("sharesOutstandingSource")
                or "quote: sharesOutstanding (point-in-time, no weighted "
                   "average)")

    market_cap = fin.profile.get("marketCap")
    if market_cap and price > 0:
        return (float(market_cap) / price / 1e6,
                "derived from marketCap / price (last resort)")

    # THE SAME SENTENCE THE SUITABILITY REFUSAL USES.
    #
    # It said "Could not determine a share count for 'AAPL'. Without one
    # the model cannot produce a per-share value." - true, and about our
    # plumbing rather than about the company. A reader met one of two
    # different explanations for one situation depending on which code
    # path noticed first: this one raises from inside `base_year_from`,
    # before suitability runs, so the friendly refusal written for exactly
    # this never got the chance.
    #
    # The status differs and should: this is a 502, because the data
    # provider failed us, while the suitability guard is a 422 about this
    # company. The words a reader sees are the same either way, from one
    # definition.
    raise DataUnavailableError(MARKET_DATA_UNAVAILABLE)


# ---------------------------------------------------------------------------
# Risk-free rate
# ---------------------------------------------------------------------------

# Yahoo publishes Treasury yields as index quotes, in percent. Kept as the
# fallback: these are a redistribution of Treasury's own curve, so when the
# primary source is reachable there is no reason to prefer them.
_TREASURY_SYMBOLS = {
    "month3": ("^IRX", "13-week"),
    "year5": ("^FVX", "5-year"),
    "year10": ("^TNX", "10-year"),
    "year30": ("^TYX", "30-year"),
}


def _quoted_treasury_yield(tenor: str) -> tuple[float, str] | None:
    """The aggregator's index quote for *tenor*, the fallback source."""
    symbol_and_label = _TREASURY_SYMBOLS.get(tenor)
    if symbol_and_label is None:
        return None
    symbol, label = symbol_and_label

    try:
        found = price_source.daily_close(symbol)
    except price_source.PriceUnavailable:
        return None
    if found is None:
        return None
    rate, as_of = found
    if rate != rate:                     # NaN
        return None

    rate /= 100.0  # quoted in percent
    if not 0.0 < rate < 0.25:  # a Treasury yield outside this band is not real
        return None

    return rate, f"US Treasury {label} ({symbol}) as of {as_of}"


def fetch_risk_free_rate(tenor: str = "year10") -> tuple[float, str] | None:
    """
    Current Treasury yield for *tenor* as a decimal (0.0484 = 4.84%).

    Taken from Treasury's own Daily Treasury Par Yield Curve Rates, falling
    back to the aggregator's index quote for the same tenor. The primary
    source is preferred for three reasons and none of them is accuracy: it is
    citable in the provenance the app shows the reader, it carries a published
    licence that permits exactly this use, and it is the series the aggregator
    is itself republishing, so a disagreement between them can only mean the
    aggregator is stale or wrong.

    Returns (rate, source_description), or None when neither source answers -
    callers fall back to a documented static default rather than failing a
    valuation because a rate lookup did.
    """
    if tenor not in _TREASURY_SYMBOLS and tenor not in TREASURY_COLUMNS:
        return None

    cached = _rate_cache.get(tenor)
    if cached is not None:
        return cached

    result = treasury_par_yield(tenor) or _quoted_treasury_yield(tenor)
    if result is None:
        return None

    _rate_cache.put(tenor, result)
    return result


# ---------------------------------------------------------------------------
# Convenience wrappers
# ---------------------------------------------------------------------------

def data_source_name() -> str:
    return "Yahoo Finance (yfinance)"


def requires_api_key() -> bool:
    """Yahoo needs no credentials. Kept so /health can state this plainly."""
    return False


def fetch_with_meta(ticker: str) -> tuple[BaseYearData, dict]:
    """Fetch base-year inputs plus provenance metadata for *ticker*."""
    return base_year_from(fetch_financials(ticker))


def fetch_base_year_data(ticker: str) -> BaseYearData:
    """Convenience wrapper returning just the BaseYearData."""
    base, _ = fetch_with_meta(ticker)
    return base
