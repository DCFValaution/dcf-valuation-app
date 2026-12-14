"""A second opinion on the fundamentals, built from SEC EDGAR.

**One thing in production calls this: reporting_currency_for().** The rest
is a shadow fetcher: it builds the
same `CompanyFinancials` object `market_data.fetch_financials()` builds, from
companies' own XBRL filings rather than from an aggregator, so the two can be
compared figure by figure before anything is switched over. The switch is a
later stage and a separate decision; this stage is for finding out what the
switch would do.

Why bother. Every statement figure the model uses today comes from an
aggregator whose terms prohibit automated collection, which is the single
blocker on a public release (see `SOURCES.md`). EDGAR is the primary source
those figures are derived from, is public domain, and is explicitly open to
automated access on one condition - that the client says who it is.

What EDGAR cannot supply, and why this is a shadow rather than a replacement:

  * **No prices.** No market cap, no beta, no price history. Those need
    their own source, licensed separately.
  * **No sector or industry label** in a form the router can use. EDGAR
    carries an SIC code, which is not the aggregator's taxonomy.
  * **Annual only, for foreign private issuers.** A 20-F filer files once a
    year, so there are no quarterly facts to build a trailing-twelve-month
    base from. For those companies the base year is the latest annual period
    and that is the best that exists.

Three further things are different in kind rather than in quality, and the
comparison harness classifies them rather than calling them errors:

  * **As filed, including restatements.** Where a figure was restated, EDGAR
    holds both and this module takes the most recently filed. The aggregator
    sometimes holds the original.
  * **Company-chosen tags.** Two companies reporting the same thing may tag
    it differently; revenue alone has four plausible tags in current US
    GAAP. The chains below are ordered, and a wrong order is a bug in this
    file rather than a difference between the sources.
  * **No normalisation.** The aggregator computes lines no filer reports -
    "Tax Rate For Calcs", "Reconciled Depreciation", a single "Total Debt".
    EDGAR has only what was filed, so some of those have to be assembled
    here, and some cannot be.
"""

from __future__ import annotations

import io
import json
import logging
import os
import threading
import time
import zipfile
from datetime import date, datetime
from typing import Any, Iterable, Sequence

from market_data import CompanyFinancials
from public_data import _get, public_data_contact, public_user_agent

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# The SEC's one condition
# ---------------------------------------------------------------------------

class EdgarNotConfigured(RuntimeError):
    """Raised when the SEC's declared-client requirement is not met."""


# Measured, not assumed. The SEC serves a request whose User-Agent looks like
# a contact ("Company Name admin@company.com", their own documented example)
# and returns 403 to one that looks like a crawler - our project string,
# "dcf-valuation-app/1.0 (+https://github.com/...)", is refused with "Your
# Request Originates from an Undeclared Automated Tool" even over an
# otherwise ordinary connection. So the contact address is not a courtesy
# here as it is for Treasury and the ECB: without one there is no data.
#
# It is still not hard-coded. See public_data for why.
SEC_RATE_LIMIT_PER_SECOND = 10
_rate_lock = threading.Lock()
_last_request = 0.0


def sec_user_agent() -> str:
    """The User-Agent in the shape the SEC serves, or raise if we cannot."""
    contact = public_data_contact()
    if not contact:
        raise EdgarNotConfigured(
            "The SEC requires an automated client to declare a contact "
            "address and refuses one that does not.\n"
            "  Set PUBLIC_DATA_CONTACT to the address the operator wants "
            "the SEC to use, e.g.\n"
            "    PUBLIC_DATA_CONTACT='Intrinsic ops@example.com'\n"
            "  It is deliberately not committed to this repository.")
    return contact if "@" in contact else f"{public_user_agent()} {contact}"


def _throttle() -> None:
    """Keep under the SEC's published ten requests a second, process-wide."""
    global _last_request
    with _rate_lock:
        gap = 1.0 / SEC_RATE_LIMIT_PER_SECOND
        wait = gap - (time.monotonic() - _last_request)
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()


def _fetch(url: str, *, timeout: int = 60) -> str | None:
    """GET *url* from the SEC, declared and throttled."""
    agent = sec_user_agent()
    _throttle()
    return _get(url, timeout=timeout, agent=agent)


# ---------------------------------------------------------------------------
# Ticker to CIK
# ---------------------------------------------------------------------------

_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
_cik_lock = threading.Lock()
_cik_index: dict[str, tuple[str, str]] | None = None


def _load_cik_index() -> dict[str, tuple[str, str]]:
    """{TICKER: (zero-padded CIK, registrant name)} from the SEC's own list."""
    global _cik_index
    with _cik_lock:
        if _cik_index is not None:
            return _cik_index
        body = _fetch(_TICKERS_URL)
        if not body:
            raise EdgarNotConfigured(
                "The SEC's ticker-to-CIK list could not be fetched.")
        index: dict[str, tuple[str, str]] = {}
        for entry in json.loads(body).values():
            ticker = str(entry.get("ticker") or "").upper()
            cik = entry.get("cik_str")
            if ticker and cik is not None:
                index[ticker] = (f"{int(cik):010d}",
                                 str(entry.get("title") or ""))
        _cik_index = index
        return index


# The SEC's ticker list holds one registrant per ticker, and after a
# holding-company reorganisation that registrant can be the new shell rather
# than the entity with the filing history. Worse, the history can be split
# rather than moved, with the old registrant keeping the annual accounts
# while the new one files the quarters since.
#
# XOM is both at once, which is why an override carries a tuple of CIKs and
# not one. The ticker list points at "ExxonMobil Holdings Corporation" (CIK
# 2115436), which has no annual revenue figure at all; fifty years of
# accounts and the 10-Qs to 2026-05-04 sit under "Exxon Mobil Corporation"
# (CIK 34088), and the June and September 2026 10-Qs sit under the holding
# company. Neither CIK alone holds a complete trailing year, so the facts
# are read from every CIK named and merged.
#
# There is no machine-readable link from a successor to its predecessor, so
# this is a hand-maintained map with a date and a reason per entry, and
# edgar_financials() refuses loudly rather than silently returning an empty
# company when a CIK has no annual history - which is how the next one gets
# found rather than shipped.
CIK_OVERRIDES: dict[str, tuple[tuple[str, ...], str]] = {
    # ticker: ((CIKs, newest registrant last), why)
    "XOM": (("0000034088", "0002115436"),
            "the SEC's list points at ExxonMobil Holdings Corporation (CIK "
            "2115436), a 2026 holding company with no annual filings; the "
            "annual history and the 10-Qs to 2026-05-04 are under Exxon "
            "Mobil Corporation (CIK 34088), and the June and September 2026 "
            "10-Qs are under the holding company, so a trailing twelve "
            "months needs both (checked 18 Nov 2026)"),
}


def ciks_for(ticker: str) -> tuple[tuple[str, str], ...]:
    """Every (CIK, registrant name) that holds filings for *ticker*.

    Usually one. An override may name several, in which case all of them are
    read and their facts merged: a reorganisation can leave one registrant
    with the annual history and another with the recent quarters.

    The aggregator's symbol and the SEC's are not always the same string.
    A class suffix is written with a hyphen by the aggregator (BRK-B) and
    with neither separator nor at all by the SEC, so both spellings are
    tried before giving up.
    """
    index = _load_cik_index()
    override = CIK_OVERRIDES.get((ticker or "").upper().strip())
    if override is not None:
        ciks, _why = override
        # Names still come from the SEC's list where it has one, so an
        # override carries CIKs and not a second source of truth.
        by_cik = {listed: name for listed, name in index.values()}
        return tuple((cik, by_cik.get(cik, "")) for cik in ciks)
    wanted = (ticker or "").upper().strip()
    for candidate in (wanted, wanted.replace("-", "."),
                      wanted.replace("-", ""), wanted.split("-")[0]):
        if candidate in index:
            return (index[candidate],)
    return ()


def cik_for(ticker: str) -> tuple[str, str] | None:
    """The CIK with *ticker*'s filing history, or None if unlisted.

    The first of `ciks_for`, which for an override is the registrant holding
    the annual accounts. Callers that need every CIK - anything building a
    trailing twelve months - want `ciks_for` instead.
    """
    found = ciks_for(ticker)
    return found[0] if found else None


# ---------------------------------------------------------------------------
# Company facts: bulk file if there is one, the API if not
# ---------------------------------------------------------------------------

_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

# The SEC publishes every company's facts in one nightly archive. Pointing
# this at a local copy is the right way to run the comparison harness: the
# harness reads dozens of companies at once and would otherwise make dozens
# of requests for data that arrives in one file, which is precisely the
# traffic the SEC's fair-access guidance asks callers to avoid.
#
# It is opt-in rather than automatic because the archive is large. For a
# handful of companies the per-company endpoint is the lighter choice, which
# is why both paths exist rather than one.
BULK_FACTS_VAR = "EDGAR_BULK_FACTS"

_bulk_lock = threading.Lock()
_bulk_zip: Any = None


def bulk_facts_path() -> str:
    return (os.environ.get(BULK_FACTS_VAR) or "").strip()


def _bulk_archive() -> Any:
    """The opened companyfacts archive, or None when none is configured."""
    global _bulk_zip
    path = bulk_facts_path()
    if not path:
        return None
    with _bulk_lock:
        if _bulk_zip is None:
            if not os.path.exists(path):
                log.warning("%s points at %s, which does not exist; falling "
                            "back to the per-company endpoint",
                            BULK_FACTS_VAR, path)
                return None
            _bulk_zip = zipfile.ZipFile(path)
        return _bulk_zip


def reset_bulk() -> None:
    """Close the archive. Used by tests."""
    global _bulk_zip
    with _bulk_lock:
        if _bulk_zip is not None:
            try:
                _bulk_zip.close()
            except Exception:
                pass
        _bulk_zip = None


def company_facts(cik: str) -> dict | None:
    """Every XBRL fact the SEC holds for *cik*, from the bulk file or the API."""
    archive = _bulk_archive()
    if archive is not None:
        name = f"CIK{cik}.json"
        try:
            with archive.open(name) as handle:
                return json.loads(handle.read().decode("utf-8"))
        except KeyError:
            # A company in the ticker list but not the archive is ordinary:
            # the archive is a nightly snapshot and a new registrant can be
            # in one and not the other. Fall through rather than fail.
            log.info("%s not in the bulk archive; asking the API", name)
        except Exception as exc:
            log.warning("reading %s from the bulk archive failed: %s",
                        name, exc)

    body = _fetch(_FACTS_URL.format(cik=cik))
    if not body:
        return None
    try:
        return json.loads(body)
    except ValueError:
        return None


def merge_facts(parts: Sequence[dict]) -> dict:
    """One facts document from several, concatenating the point lists.

    A fact is identified by its taxonomy, tag, unit and period, and two
    registrants covering one company report disjoint periods - that is what
    made the split worth merging. Where they do overlap, concatenation is
    safe because every reader downstream picks per period by `filed` date:
    the successor's restatement of a period wins over the predecessor's
    original for the same reason a 10-K's comparative column wins over last
    year's original.

    Points are tagged with the CIK they came from where the caller supplied
    one, so a figure can still be traced to the registrant that filed it.
    """
    merged: dict = {"facts": {}}
    for part in parts:
        if not part:
            continue
        cik = part.get("cik")
        for taxonomy, tags in (part.get("facts") or {}).items():
            into_taxonomy = merged["facts"].setdefault(taxonomy, {})
            for tag, entry in (tags or {}).items():
                into_tag = into_taxonomy.setdefault(
                    tag, {"label": entry.get("label"),
                          "description": entry.get("description"),
                          "units": {}})
                for unit, points in (entry.get("units") or {}).items():
                    into_tag["units"].setdefault(unit, []).extend(
                        {**point, "cik": cik} if cik is not None else point
                        for point in points or ())
    return merged


def facts_for(ticker: str) -> tuple[dict | None, tuple[tuple[str, str], ...]]:
    """Every fact the SEC holds for *ticker*, and the CIKs it came from.

    One request for the ordinary case, and for a ticker whose history is
    split across registrants, one per CIK with the results merged.
    """
    found = ciks_for(ticker)
    if not found:
        return None, ()
    parts = [facts for facts in (company_facts(cik) for cik, _name in found)
             if facts is not None]
    if not parts:
        return None, found
    if len(parts) == 1:
        return parts[0], found
    return merge_facts(parts), found


# ---------------------------------------------------------------------------
# Tag chains
# ---------------------------------------------------------------------------

# One ordered chain per field the model reads, in the taxonomies filers
# actually use. Order matters: the first tag that yields a figure for a
# period wins, so a more specific tag must come before a broader one.
#
# `us-gaap` for domestic filers, `ifrs-full` for the foreign private issuers
# that report under IFRS, `dei` for the entity-level facts that are not in
# either. A single chain spans all three rather than one chain per
# taxonomy, because what matters is which tag answers, not whose book it
# came from.
DURATION = "duration"
INSTANT = "instant"

INCOME_TAGS: dict[str, tuple[str, ...]] = {
    "revenue": (
        # The current US GAAP revenue tag, then the ASC-605 era one, then
        # the catch-alls. "Revenues" is last because a filer that uses a
        # specific tag and also files "Revenues" usually means a different,
        # broader total by it.
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "Revenues",
        "RevenueFromSaleOfGoods",      # ifrs-full
        "Revenue",                     # ifrs-full
    ),
    "operatingIncome": (
        "OperatingIncomeLoss",
        "ProfitLossFromOperatingActivities",   # ifrs-full
    ),
    "incomeBeforeTax": (
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesForeign",
        "ProfitLossBeforeTax",                 # ifrs-full
    ),
    "incomeTaxExpense": (
        "IncomeTaxExpenseBenefit",
        "IncomeTaxExpenseContinuingOperations",  # ifrs-full
    ),
    "interestExpense": (
        "InterestExpense",
        "InterestExpenseDebt",
        "InterestExpenseNonoperating",
        # A bank's interest expense IS operating, which is why none of the
        # above answered for JPMorgan.
        "InterestExpenseOperating",
        "InterestIncomeExpenseNet",
        "FinanceCosts",                        # ifrs-full
    ),
    "weightedAverageShsOutDil": (
        "WeightedAverageNumberOfDilutedSharesOutstanding",
        "WeightedAverageNumberOfSharesOutstandingBasicAndDiluted",
        "WeightedAverageNumberOfDilutedSharesOutstandingIfrs",  # ifrs-full
        # Last, and only because some filers tag no diluted count at all.
        # Exxon has tagged basic alone since 2014; for a company with no
        # convertibles and a small option programme the two differ by about
        # a tenth of a per cent, which is a far smaller error than having
        # no share count. Ahead of the diluted tags it would understate
        # dilution for every company that reports both, so it comes last.
        "WeightedAverageNumberOfSharesOutstandingBasic",
    ),
    "weightedAverageShsOut": (
        "WeightedAverageNumberOfSharesOutstandingBasic",
        "WeightedAverageNumberOfSharesOutstandingBasicAndDiluted",
    ),
    "netIncomeCommon": (
        "NetIncomeLossAvailableToCommonStockholdersBasic",
        "NetIncomeLoss",
        "ProfitLossAttributableToOwnersOfParent",   # ifrs-full
        # BP's wording for the same thing, and more precise than the above:
        # it names ordinary equity holders explicitly.
        "ProfitLossAttributableToOrdinaryEquityHoldersOfParentEntity",
    ),
    "dilutedEPS": (
        "EarningsPerShareDiluted",
        "EarningsPerShareBasicAndDiluted",
        "DilutedEarningsLossPerShare",              # ifrs-full
    ),
    "grossProfit": (
        "GrossProfit",
    ),
    "interestIncome": (
        "InterestAndDividendIncomeOperating",
        "InterestIncomeOperating",
        "InvestmentIncomeInterest",
        # The big cash piles. Apple, Alphabet and Microsoft each tag this
        # differently and none of them used a tag above, so interest income
        # read as nil for all three - and for Coinbase, where it is a real
        # part of the business rather than a rounding.
        "InvestmentIncomeInterestAndDividend",
        "InterestIncomeOther",
        "InvestmentIncomeNet",
        "RevenueFromInterest",                      # ifrs-full
    ),
    "premiumsEarned": (
        "PremiumsEarnedNet",
        "PremiumsWrittenNet",
        "InsuranceRevenue",                         # ifrs-full
    ),
    "policyholderBenefits": (
        "PolicyholderBenefitsAndClaimsIncurredNet",
        "BenefitsLossesAndExpenses",
        "InsuranceServiceExpenseFromInsuranceContractsIssued",  # ifrs-full
    ),
}

BALANCE_TAGS: dict[str, tuple[str, ...]] = {
    "shortTermDebt": (
        "DebtCurrent",
        "LongTermDebtCurrent",
        "ShortTermBorrowings",
        "CommercialPaper",
        # Realty Income funds itself with commercial paper and tags nothing
        # broader, so without this its short-term debt read as nil - the
        # bug class this project has been bitten by three times now.
        "CurrentPortionOfLongTermBorrowings",       # ifrs-full
        "CurrentPortionOfLongtermBorrowings",       # ifrs-full, TSM's casing
        "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings",  # ifrs-full
    ),
    "longTermDebt": (
        "LongTermDebtNoncurrent",
        "LongTermDebt",
        "LongTermDebtAndCapitalLeaseObligations",
        "NoncurrentPortionOfLongTermBorrowings",    # ifrs-full
        "LongtermBorrowings",                       # ifrs-full, BP's casing
        # LAST, and only because JPMorgan tags nothing else. It INCLUDES
        # current maturities, which the tags above exclude, so where a
        # filer offers both this one would double-count the short-term
        # portion against shortTermDebt. Reaching it means the filer
        # published no non-current figure at all.
        "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
    ),
    "cashAndCashEquivalents": (
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "CashAndCashEquivalents",                   # ifrs-full
    ),
    "shortTermInvestments": (
        "ShortTermInvestments",
        "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
        "MarketableSecuritiesCurrent",
    ),
    "longTermInvestments": (
        "LongTermInvestments",
        "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent",
        "MarketableSecuritiesNoncurrent",
        # Each of the big balance sheets names this differently, and none
        # of them used a tag above: Alphabet $135.2bn, Exxon $44.3bn,
        # Coca-Cola $20.7bn all read as nil, and the equity bridge adds
        # this back to shareholders.
        "OtherLongTermInvestments",
        "LongTermInvestmentsAndReceivablesNet",
        # Equity-method stakes. Included because the aggregator includes
        # them and the point of this chain is to be comparable with it -
        # but they are a bottling network rather than a bank balance, and
        # whether the bridge should add them back at all is a separate
        # question. PARKED.md has it.
        "EquityMethodInvestments",
        # The property companies hold their non-operating capital in joint
        # ventures and net lease investments rather than in securities, and
        # tag neither of the above.
        "InvestmentsInAffiliatesSubsidiariesAssociatesAndJointVentures",
        "RealEstateInvestmentsUnconsolidatedRealEstateAndOtherJointVentures",
        "SalesTypeLeaseNetInvestmentInLeaseAfterAllowanceForCreditLoss",
    ),
    "totalCurrentAssets": (
        "AssetsCurrent",
        "CurrentAssets",                            # ifrs-full
    ),
    "totalCurrentLiabilities": (
        "LiabilitiesCurrent",
        "CurrentLiabilities",                       # ifrs-full
    ),
    "commonStockEquity": (
        "StockholdersEquity",
        "EquityAttributableToOwnersOfParent",       # ifrs-full
    ),
    "loans": (
        "LoansAndLeasesReceivableNetReportedAmount",
        "NotesReceivableNet",
        "FinancingReceivableExcludingAccruedInterestAfterAllowanceForCreditLoss",
        # Net of the credit-loss allowance first, then gross: a loan book is
        # worth what is expected back, and a zero on this field is how the
        # router decides a company is not a lender.
        "FinancingReceivableExcludingAccruedInterestAfterAllowanceForCreditLossNoncurrent",
        "FinancingReceivableExcludingAccruedInterestAfterAllowanceForCreditLossCurrent",
        "FinancingReceivableExcludingAccruedInterestBeforeAllowanceForCreditLossCurrent",
    ),
    "totalAssets": (
        "Assets",
    ),
    "minorityInterest": (
        "MinorityInterest",
        # NOT StockholdersEquityIncludingPortionAttributableToNoncontrolling-
        # Interest, which was here and is TOTAL equity including the
        # minority, not the minority. Johnson & Johnson tags
        # `MinorityInterest` once in its whole history and that tag in
        # twenty periods, so for the LATEST period this chain returned
        # $81.5bn - all of J&J's equity - as a minority interest to be
        # subtracted in the equity bridge. Alphabet, Amazon, Microsoft and
        # JPMorgan tag no minority interest at all and would have taken
        # their whole equity the same way.
        #
        # An absent figure is the right answer here: a company with no
        # material non-controlling interest does not report one, and the
        # bridge reads absent as nil, which is what it is.
        "NoncontrollingInterests",                  # ifrs-full
    ),
}

CASHFLOW_TAGS: dict[str, tuple[str, ...]] = {
    "depreciationAndAmortization": (
        "DepreciationDepletionAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
        "DepreciationAndAmortization",
        "Depreciation",
        "DepreciationAmortisationAndImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss",  # ifrs-full
        # Without impairment, which is the figure BP actually tags and the
        # better one: an impairment is not a recurring capital charge, and
        # D&A is used here as a proxy for one.
        "DepreciationAndAmortisationExpense",       # ifrs-full
    ),
    "capitalExpenditure": (
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
        "PaymentsToAcquirePropertyPlantAndEquipmentAndIntangibleAssets",
        # The property companies. Realty Income and Prologis file no capital
        # expenditure line at all, which read as nil capex and valued both
        # as though the portfolio cost nothing to maintain.
        "PaymentsToAcquireRealEstate",
        "PaymentsToAcquireCommercialRealEstate",
        "PurchaseOfPropertyPlantAndEquipment",      # ifrs-full
    ),
    "changeInWorkingCapital": (
        "IncreaseDecreaseInOperatingCapital",
        "OtherOperatingActivitiesCashFlowStatement",
        "AdjustmentsForDecreaseIncreaseInWorkingCapital",  # ifrs-full
    ),
    "dividendsPaid": (
        "PaymentsOfDividends",
        "PaymentsOfDividendsCommonStock",
        "DividendsPaidClassifiedAsFinancingActivities",    # ifrs-full
    ),
    "stockRepurchased": (
        "PaymentsForRepurchaseOfCommonStock",
        "PaymentsForRepurchaseOfEquity",
        "PaymentsToAcquireOrRedeemOwnShares",              # ifrs-full
    ),
}

# The forms an annual figure may come from. 10-K for domestic filers, 20-F
# for foreign private issuers, 40-F for the Canadian MJDS filers. The
# amendments count: an amended annual report is still the annual report, and
# is usually the one that corrected something.
ANNUAL_FORMS = frozenset({"10-K", "10-K/A", "10-KT", "10-KT/A",
                          "20-F", "20-F/A", "40-F", "40-F/A"})

# A fiscal year is not 365 days. A 52/53-week retailer runs 364 or 371; a
# transition period runs anything. This band accepts a year and rejects a
# quarter, a half and a two-year comparative without needing to know which
# calendar the filer keeps.
ANNUAL_DAYS = (330, 400)


# ---------------------------------------------------------------------------
# Reading facts
# ---------------------------------------------------------------------------

def _points(facts: dict, tag: str, *, forms: frozenset = ANNUAL_FORMS,
            days: tuple[int, int] | None = ANNUAL_DAYS) -> list[dict]:
    """Every point for *tag*, in any taxonomy, with its unit attached.

    Flattened across taxonomies on purpose: a filer uses one of them and the
    caller does not care which. The unit is carried through because for a
    foreign filer it is the only statement of the reporting currency that
    comes from the filing itself.

    *forms* and *days* select which filings and which period lengths count.
    The defaults give the annual figures; the trailing-twelve-month build
    asks for 10-Q periods of any length and sorts them out itself, because
    a quarterly filing carries a three-month period and a year-to-date one
    side by side and which is wanted depends on what the other filings hold.
    """
    out: list[dict] = []
    for taxonomy, tags in (facts.get("facts") or {}).items():
        entry = tags.get(tag)
        if not entry:
            continue
        for unit, points in (entry.get("units") or {}).items():
            for point in points:
                if point.get("form") not in forms:
                    continue
                end = point.get("end")
                if not end:
                    continue
                start = point.get("start")
                span = None
                if start is not None:
                    try:
                        span = (date.fromisoformat(end)
                                - date.fromisoformat(start)).days
                    except (TypeError, ValueError):
                        continue
                    if days is not None and not days[0] <= span <= days[1]:
                        continue
                out.append({**point, "unit": unit, "taxonomy": taxonomy,
                            "tag": tag, "span": span})
    return out


def _latest_per_period(points: Iterable[dict]) -> dict[str, dict]:
    """{period end: the most recently filed point for it}.

    A 10-K carries two or three years of comparatives, so the same period
    appears under several accession numbers, and a restatement appears under
    a later one with a different value. The most recently filed figure is
    the company's current view of its own past, which is what a valuation
    should use.
    """
    best: dict[str, dict] = {}
    for point in points:
        end = point["end"]
        current = best.get(end)
        if current is None or str(point.get("filed") or "") > str(
                current.get("filed") or ""):
            best[end] = point
    return best


def _series(facts: dict, chain: tuple[str, ...]) -> dict[str, dict]:
    """{period end: point} for the first tag in *chain* that answers.

    Per period rather than per chain: a filer that changed tags mid-history -
    the ASC 606 transition did this to almost everyone - has one tag covering
    the early years and another the late ones. Falling back per period
    stitches those together; falling back per chain would throw away
    whichever half came second.
    """
    merged: dict[str, dict] = {}
    for tag in chain:
        for end, point in _latest_per_period(_points(facts, tag)).items():
            merged.setdefault(end, point)
    return merged


def _money(point: dict | None) -> float | None:
    """The value of a monetary point, or None. Shares and EPS pass through."""
    if point is None:
        return None
    try:
        return float(point["val"])
    except (KeyError, TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# The reporting currency, which is the one thing production asks EDGAR for
# ---------------------------------------------------------------------------

_CONCEPT_URL = ("https://data.sec.gov/api/xbrl/companyconcept/"
                "CIK{cik}/us-gaap/{tag}.json")

# Tried in order until one answers with units. Deliberately not revenue
# first: "Revenues" is one of the least consistently used tags in US GAAP -
# filers use RevenueFromContractWithCustomerExcludingAssessedTax,
# SalesRevenueNet and others - whereas every filer with a balance sheet
# reports Assets, and its unit is the filing's currency just the same. The
# currency does not care which figure it is read off, only that the figure
# is monetary and present.
CURRENCY_TAGS = ("Assets", "StockholdersEquity", "Revenues")

# Not companyfacts. That document carries every fact a filer has ever
# tagged and runs to megabytes; companyconcept carries one tag. Paying
# several megabytes per company for a three-letter string, on a service
# whose cold start a user watches, is not a trade worth making - and it
# would be paid on the valuation path, not in a batch job.


def _currency_from_concept(body: dict) -> tuple[str | None, int]:
    """The best-supported currency in a companyconcept body, and its count.

    Counting rather than taking the first key, for the reason this whole
    week has been about: a response can be present and empty. A `units`
    object with a currency key whose list has no rows in it is not a
    currency, and `if body.get("units")` cannot tell the two apart.
    """
    counts: dict[str, int] = {}
    for unit, rows in ((body.get("units") or {})).items():
        code = str(unit).upper()
        if len(code) != 3 or not code.isalpha():
            # shares, pure, USD-per-share and the rest are not currencies.
            continue
        rows = [r for r in (rows or []) if isinstance(r, dict) and "val" in r]
        if rows:
            counts[code] = counts.get(code, 0) + len(rows)
    if not counts:
        return None, 0
    code, count = max(counts.items(), key=lambda kv: kv[1])
    return code, count


# EDGAR's answer for a ticker, for the life of the process.
#
# A company's reporting currency changes about as often as a country
# redenominates, so this is not a figure that goes stale inside one
# process - unlike a price, which has its own cache and its own expiry.
# What it is for is cost: reporting_currency_for is now asked on the path
# of EVERY valuation rather than only where the provider was silent, and
# it is one to three SEC round-trips, about 1-2 seconds. Paying that once
# per ticker per process is the difference between a comparison worth
# having and one that visibly slows the app down.
_currency_answers: dict[str, tuple[str | None, str | None]] = {}
_currency_answers_lock = threading.Lock()


def clear_currency_cache() -> None:
    """Forget EDGAR's currency answers. For tests, which fake them."""
    with _currency_answers_lock:
        _currency_answers.clear()


def reporting_currency_for(ticker: str) -> tuple[str | None, str | None]:
    """
    (currency, None) on success, or (None, why) - never both, never neither.

    The same three-outcome contract market_data._reporting_currency_lookup
    uses, because the caller falls back on one of them and must not confuse
    "EDGAR says EUR" with "EDGAR could not say".

    Why EDGAR for this at all: an XBRL monetary fact carries its own unit,
    so the currency is a property of the figure rather than a separate
    field that can be retired out from under us. The aggregator's version
    of this was a field named annualTotalRevenue, and when that name was
    retired in December 2026 every company reporting in anything other
    than dollars was refused for four days.

    Raises nothing. An unconfigured contact address, a company EDGAR does
    not list, a 20-F filer, a timeout: all of them are a reason string and
    a fallback, not an exception, because this sits on the path of every
    valuation.
    """
    key = (ticker or "").strip().upper()
    with _currency_answers_lock:
        if key in _currency_answers:
            return _currency_answers[key]

    answer = _reporting_currency_uncached(ticker)
    if key:
        with _currency_answers_lock:
            _currency_answers[key] = answer
    return answer


def _reporting_currency_uncached(ticker: str
                                 ) -> tuple[str | None, str | None]:
    """reporting_currency_for without the cache; see it for the contract."""
    try:
        agent_check = sec_user_agent()
    except EdgarNotConfigured:
        return None, ("no SEC contact address is configured, so EDGAR was "
                      "not asked")
    if not agent_check:
        return None, "no SEC contact address is configured"

    try:
        found = cik_for(ticker)
    except Exception as e:
        return None, f"the SEC ticker index could not be read ({e!r})"
    if not found:
        return None, f"EDGAR lists no filer for {ticker}"
    cik, _name = found

    tried: list[str] = []
    for tag in CURRENCY_TAGS:
        try:
            raw = _fetch(_CONCEPT_URL.format(cik=cik, tag=tag), timeout=30)
        except Exception as e:
            return None, f"the SEC request for {tag} failed ({e!r})"
        if not raw:
            tried.append(f"{tag}: no response")
            continue
        try:
            body = json.loads(raw)
        except ValueError:
            tried.append(f"{tag}: unreadable")
            continue
        code, count = _currency_from_concept(body)
        if code:
            return code, None
        tried.append(f"{tag}: no monetary rows")

    return None, ("EDGAR returned no monetary figure to read a currency "
                  f"from ({'; '.join(tried)})")


# The weighted diluted average, which is the measurement the model wants.
#
# ONE TAG, AND NO FALLBACK. The provider's annual and trailing diluted
# averages were both retired in December 2026 and what stood in for them
# was OrdinarySharesNumber, a point-in-time count. That substitution was
# wrong on two axes at once: a snapshot is not an average, and the
# company's ordinary share count is not the ADR basis its price is quoted
# on - which put Toyota on screen at $20.08 against a $209.53 price, out
# by exactly the depositary ratio of ten.
#
# So this asks for the diluted weighted average and reports nothing when
# the filer does not tag it. A different measurement is not a fallback for
# this one, and the whole point of fetching it is to compare like with
# like.
_DILUTED_SHARES_TAG = "WeightedAverageNumberOfDilutedSharesOutstanding"

# A share count is tagged in "shares", not a currency.
_SHARE_UNITS = ("shares",)


def diluted_share_count_for(ticker: str) -> tuple[float | None, str | None,
                                                  str | None]:
    """
    (count, as-of date, None), or (None, None, why).

    Raises nothing, for the same reason reporting_currency_for raises
    nothing: this is on the path of every valuation.

    SHADOW ONLY. Nothing divides by this. It is fetched so the figure the
    model does divide by can be compared with the one the filings report,
    because the two were found 33% apart for NVO and nothing noticed -
    see DCFValaution/dcf-valuation-app#4.
    """
    try:
        if not sec_user_agent():
            return None, None, "no SEC contact address is configured"
    except EdgarNotConfigured:
        return None, None, ("no SEC contact address is configured, so EDGAR "
                            "was not asked")

    try:
        found = cik_for(ticker)
    except Exception as e:
        return None, None, f"the SEC ticker index could not be read ({e!r})"
    if not found:
        return None, None, f"EDGAR lists no filer for {ticker}"
    cik, _name = found

    try:
        raw = _fetch(_CONCEPT_URL.format(cik=cik, tag=_DILUTED_SHARES_TAG),
                     timeout=30)
    except Exception as e:
        return None, None, f"the SEC request failed ({e!r})"
    if not raw:
        return None, None, "EDGAR returned nothing for the diluted average"
    try:
        body = json.loads(raw)
    except ValueError:
        return None, None, "EDGAR's response could not be read"

    # Newest END date wins, across every unit key. Not the first row and not
    # the last: a tag a filer stopped using keeps answering forever, and a
    # chain that falls back by preference rather than by date reaches into
    # the past without saying so. That is how a share count from 2013 once
    # got into a valuation.
    best_end, best_val = "", None
    for unit, rows in ((body.get("units") or {})).items():
        if unit not in _SHARE_UNITS:
            continue
        for row in (rows or []):
            if not isinstance(row, dict):
                continue
            val, end = row.get("val"), str(row.get("end") or "")
            if val is None or not end:
                continue
            try:
                val = float(val)
            except (TypeError, ValueError):
                continue
            if val > 0 and end >= best_end:
                best_end, best_val = end, val

    if best_val is None:
        return None, None, ("the filer does not tag a diluted weighted "
                            "average share count")
    return best_val, best_end, None


# US GAAP only, and only one tag, because _CONCEPT_URL asks the us-gaap
# namespace and an ifrs-full tag can only 404 there. INCOME_TAGS lists the
# IFRS name beside this one, which is right for edgar_financials - that
# reads the bulk facts, where every taxonomy is in the same file. Listing
# it here would spend a request per company to be told no.
#
# Foreign private issuers are gated out of the model anyway, so the only
# thing lost is a shadow figure for companies that cannot be valued.
_OPERATING_INCOME_TAGS = ("OperatingIncomeLoss",)


def annual_operating_income(ticker: str) -> tuple[dict[str, float] | None,
                                                  str | None]:
    """
    ({period end: operating income}, None), or (None, why).

    Every annual figure the filer has tagged, keyed by the END date of the
    period, so a caller can compare LIKE PERIODS. That is the whole reason
    this returns a series rather than the newest value the way
    diluted_share_count_for does. A share count is a level and the newest
    one is the one to compare; operating income is a flow, and the newest
    annual figure from one source against the newest from another is a
    comparison of two different years whenever the two sources are a filing
    apart. It would report a divergence for a company that agrees and miss
    one for a company that does not.

    SHADOW ONLY. Nothing multiplies, divides or forecasts from this. It is
    fetched so the figure the model DOES use can be compared with the one
    the filing reports, because the two differ by 6.1 points of margin for
    KO and 4.0 for JNJ on identical revenue - a restructuring charge the
    aggregator normalises out and the filing leaves in.

    Which of the two is right is not a question this answers, and is not a
    question with one answer: a charge genuinely belongs in some valuations
    and not others. See tools/edgar_operating_income.py for the measured
    effect on value per share, and SOURCES.md for why the model is not
    being switched to this basis.

    READ, NEVER RECONSTRUCTED, which is the difference between this and
    the operating income edgar_financials() builds. That one falls back to
    `income before tax + interest expense` where the filer tags no
    operating income, and for Johnson & Johnson - which stopped tagging
    OperatingIncomeLoss after 2014 - that fallback is the whole figure. A
    reconstruction is OUR arithmetic, not the filing's, so comparing one
    against the aggregator's figure measures our own derivation and reports
    it as a source disagreement. That is the class of error this crosscheck
    exists to find, so it is not going to be built into it: where the filer
    tags nothing, this says so and compares nothing.

    Raises nothing. This is on the path of every valuation.
    """
    try:
        if not sec_user_agent():
            return None, "no SEC contact address is configured"
    except EdgarNotConfigured:
        return None, ("no SEC contact address is configured, so EDGAR was "
                      "not asked")

    try:
        found = cik_for(ticker)
    except Exception as e:
        return None, f"the SEC ticker index could not be read ({e!r})"
    if not found:
        return None, f"EDGAR lists no filer for {ticker}"
    cik, _name = found

    series: dict[str, float] = {}
    for tag in _OPERATING_INCOME_TAGS:
        per_tag: dict[str, float] = {}
        try:
            raw = _fetch(_CONCEPT_URL.format(cik=cik, tag=tag), timeout=30)
        except Exception as e:
            return None, f"the SEC request failed ({e!r})"
        if not raw:
            continue
        try:
            body = json.loads(raw)
        except ValueError:
            return None, "EDGAR's response could not be read"

        for unit, rows in ((body.get("units") or {})).items():
            if not unit.startswith("USD") and len(unit) != 3:
                # A pure currency unit only. "USD-per-shares" and the like
                # are a per-share figure wearing a currency's name.
                continue
            if "-" in unit:
                continue
            for row in (rows or []):
                if not isinstance(row, dict):
                    continue
                if row.get("form") not in ANNUAL_FORMS:
                    continue
                start, end = str(row.get("start") or ""), str(row.get("end") or "")
                val = row.get("val")
                if val is None or not start or not end:
                    continue
                try:
                    span = (date.fromisoformat(end)
                            - date.fromisoformat(start)).days
                except ValueError:
                    continue
                if not ANNUAL_DAYS[0] <= span <= ANNUAL_DAYS[1]:
                    # A quarter, a half, or a two-year comparative.
                    continue
                try:
                    val = float(val)
                except (TypeError, ValueError):
                    continue
                # An amended filing restates the same period. Later filings
                # come later in the list, so the last one for a period end
                # wins - which is the restatement, not the original.
                per_tag[end] = val

        # Per PERIOD, not per chain, and the earlier tag wins: a filer that
        # changed tags mid-history has one covering the early years and
        # another the late ones. Breaking out at the first tag that answers
        # at all would have pinned Johnson & Johnson to a series ending in
        # 2014, the last year it tagged OperatingIncomeLoss.
        for end, val in per_tag.items():
            series.setdefault(end, val)

    if not series:
        return None, "the filer does not tag an annual operating income"
    return series, None


def reporting_currency_of(facts: dict) -> str | None:
    """The currency the filing is in, from the units on its own revenue.

    Unlike the aggregator, which carries a separate currency field that could
    disagree with the numbers, this is read off the figures themselves: an
    XBRL monetary fact names its unit, so a EUR filing cannot be mistaken for
    a USD one.
    """
    counts: dict[str, int] = {}
    for key in ("revenue", "operatingIncome", "netIncomeCommon"):
        for point in _series(facts, INCOME_TAGS[key]).values():
            unit = str(point.get("unit") or "")
            if len(unit) == 3 and unit.isalpha():
                counts[unit.upper()] = counts.get(unit.upper(), 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda kv: kv[1])[0]


# ---------------------------------------------------------------------------
# Building the statements
# ---------------------------------------------------------------------------

def _row(facts: dict, tags: dict[str, tuple[str, ...]], end: str,
         series: dict[str, dict[str, dict]]) -> dict:
    """One statement row for the period ending *end*."""
    row: dict[str, Any] = {}
    for key in tags:
        row[key] = _money(series[key].get(end))
    return row


def _instant_near(series: dict[str, dict], end: str,
                  tolerance: int = 10) -> dict | None:
    """A balance-sheet point at *end*, or within a few days of it.

    The balance sheet is dated the last day of the period and the income
    statement's period ends on the same day, so an exact match is the normal
    case. It is not the only one: a filer whose fiscal year ends on the
    Saturday nearest 31 December can date the two a day or two apart, and an
    exact-match-only lookup silently produced a company with an income
    statement and no balance sheet.
    """
    exact = series.get(end)
    if exact is not None:
        return exact
    try:
        target = date.fromisoformat(end)
    except (TypeError, ValueError):
        return None
    nearest, best = None, tolerance + 1
    for stamp, point in series.items():
        try:
            gap = abs((date.fromisoformat(stamp) - target).days)
        except (TypeError, ValueError):
            continue
        if gap < best:
            nearest, best = point, gap
    return nearest


def edgar_financials(ticker: str, years: int = 5, *,
                     profile: dict | None = None,
                     ttm: bool = True) -> CompanyFinancials:
    """Build a `CompanyFinancials` for *ticker* from EDGAR alone.

    *profile* is accepted so the comparison harness can lend the fields EDGAR
    cannot supply - price, sector, industry, beta. Passing nothing yields a
    profile carrying only what the filings state, which is enough to compare
    statements and not enough to route a company to a method. That asymmetry
    is the honest shape of this stage: the statements are replaceable today
    and the profile is not.
    """
    facts, found = facts_for(ticker)
    if not found:
        raise LookupError(
            f"'{ticker}' is not in the SEC's ticker list. Foreign issuers "
            "without a US listing, and symbols the aggregator spells "
            "differently, both land here.")
    cik, registrant = found[0]
    if facts is None:
        raise LookupError(
            "The SEC returned no facts for "
            + " or ".join(f"CIK {c}" for c, _n in found)
            + f" ('{ticker}').")

    income_series = {k: _series(facts, v) for k, v in INCOME_TAGS.items()}
    balance_series = {k: _series(facts, v) for k, v in BALANCE_TAGS.items()}
    cashflow_series = {k: _series(facts, v) for k, v in CASHFLOW_TAGS.items()}

    # Revenue decides which periods exist. Every other line is aligned to it,
    # the same rule market_data's _aligned_rows() follows and for the same
    # reason: a period with no revenue cannot be a base year or a growth
    # observation, so carrying it would only let it be mistaken for a zero.
    periods = sorted((end for end, point in income_series["revenue"].items()
                      if _money(point) is not None), reverse=True)[:years]

    if not periods:
        # A CIK with facts but no annual revenue is almost never a company
        # with no revenue. It is the wrong CIK - a holding company created
        # by a reorganisation, or a registrant that files only the parts of
        # a filing that are not the accounts. Refusing here is the point:
        # the first version of this returned an empty CompanyFinancials, the
        # derivation read every absent figure as zero, and XOM came out with
        # a 0% operating margin and no complaint from anything.
        raise LookupError(
            f"CIK {cik} ('{registrant}') has SEC facts but no annual revenue "
            f"for '{ticker}'.\n"
            "  That usually means the ticker maps to the wrong registrant - "
            "a holding company created by a reorganisation, for instance.\n"
            "  Check whether the filing history sits under a different CIK "
            "and add it to edgar_data.CIK_OVERRIDES with a reason.")

    # --- Fiscal-year labels ------------------------------------------------
    #
    # `fp == "FY"` means the fact appeared in an annual filing, NOT that its
    # period is fiscal year `fy`. A 10-K carries two or three comparative
    # columns and stamps every one of them with the filing's own fiscal-year
    # focus, so trusting `fy` per period gave Exxon's 2024 and 2023 columns
    # both the label FY2025, and Microsoft's 2025 and 2024 columns both
    # FY2026 - duplicate labels naming the wrong years in the provenance a
    # reader sees.
    #
    # Nor can the date decide it. Two rules were tried on the date and each
    # broke a real case. Johnson & Johnson's 52/53-week fiscal 2022 ENDED on
    # 2023-01-01, so the end year is a year ahead of the label. And for a
    # January year-end the convention genuinely differs between filers:
    # Walmart calls the year ending 31 January 2026 fiscal 2026, Target
    # calls the equivalent year fiscal 2025. There is no arithmetic that
    # gets both, because it is a naming choice rather than a fact.
    #
    # So the filer is believed exactly once - for the NEWEST period, which
    # is the filing's own and the one `fy` actually describes - and the
    # older periods are counted back from it. Annual periods are
    # consecutive, so that is sound, and the step is only taken while the
    # end dates really are about a year apart; where they are not, the
    # label falls back to the period's own end year.
    newest_point = income_series["revenue"][periods[0]]
    base_fy = None
    if newest_point.get("fy") and newest_point.get("fp") == "FY":
        try:
            base_fy = int(newest_point["fy"])
        except (TypeError, ValueError):
            base_fy = None

    labels: dict[str, int] = {}
    previous_end: date | None = None
    offset = 0
    for index, end in enumerate(periods):
        end_date = date.fromisoformat(end)
        if previous_end is not None:
            gap = (previous_end - end_date).days
            # A year, give or take a 52/53-week calendar. A bigger gap means
            # a period is missing and counting back would mislabel
            # everything after it.
            if not (365 - PERIOD_TOLERANCE_DAYS
                    <= gap <= 365 + PERIOD_TOLERANCE_DAYS):
                base_fy = None
            offset += 1
        labels[end] = (base_fy - offset) if base_fy is not None \
            else end_date.year
        previous_end = end_date

    income, balance, cashflow = [], [], []
    for end in periods:
        # A string, because that is what the aggregator's row builder puts
        # here: _period_label returns str(date.year), and "?" where it
        # cannot tell. This builder used to put an int, so the same fiscal
        # year was "2025" from one source and 2025 from the other, and any
        # join on the field silently matched nothing. Nothing in the model
        # does arithmetic on it - every use is a label or a string
        # comparison - so the aggregator's type is the one to match.
        fiscal_year = str(labels[end])
        point = income_series["revenue"][end]
        row = _row(facts, INCOME_TAGS, end, income_series)
        row["fiscalYear"] = fiscal_year
        row["date"] = end
        # The aggregator publishes a normalised effective rate beside the
        # reported provision. No filer reports one, so this is None and the
        # tax-rate source chain falls to its next source - which is the
        # behaviour change this stage exists to measure, not to hide.
        row["effectiveTaxRate"] = None
        interest = row.get("interestExpense")
        row["interestExpense"] = abs(interest) if interest is not None else None
        if row.get("operatingIncome") is None \
                and row.get("incomeBeforeTax") is not None:
            # Same reconstruction market_data does for insurers and
            # conglomerates that publish no operating income line.
            row["operatingIncome"] = (row["incomeBeforeTax"]
                                      + (row.get("interestExpense") or 0.0))
        # The aggregator carries D&A on both statements - "Reconciled
        # Depreciation" on the income statement and the cash-flow line
        # itself. Filers report it once, in the cash-flow statement, so it
        # is copied across to keep the row shapes identical.
        row["depreciationAndAmortization"] = _money(
            cashflow_series["depreciationAndAmortization"].get(end))
        income.append(row)

        brow: dict[str, Any] = {"fiscalYear": fiscal_year, "date": end}
        for key in BALANCE_TAGS:
            brow[key] = _money(_instant_near(balance_series[key], end))
        short = brow.pop("shortTermInvestments") or 0.0
        long_ = brow.pop("longTermInvestments") or 0.0
        brow["shortTermInvestments"] = short
        brow["totalInvestments"] = short + long_
        balance.append(brow)

        crow = _row(facts, CASHFLOW_TAGS, end, cashflow_series)
        crow["fiscalYear"] = fiscal_year
        crow["date"] = end
        # Filers tag cash *paid* as a positive number; the aggregator
        # publishes the same figures as negative outflows and every consumer
        # downstream takes an absolute value or expects a negative. Negating
        # here keeps the shape identical rather than making the comparison
        # harness compare two sign conventions.
        for key in ("capitalExpenditure", "dividendsPaid", "stockRepurchased"):
            value = crow.get(key)
            if value is not None and value > 0:
                crow[key] = -value
        cashflow.append(crow)

    currency = reporting_currency_of(facts) or ""
    merged = {
        "companyName": registrant or ticker,
        "cik": cik,
        "sector": "",
        "industry": "",
        "exchange": "",
        "financialCurrency": currency,
        "source": "edgar",
    }
    if profile:
        # The lent fields win, because they are the ones EDGAR does not have.
        merged.update({k: v for k, v in profile.items() if v is not None})
        merged["source"] = "edgar+lent-profile"
        merged["cik"] = cik

    return CompanyFinancials(
        ticker=ticker,
        profile=merged,
        income=income,
        balance=balance,
        cashflow=cashflow,
        reporting_currency=currency,
        trading_currency=(profile or {}).get("currency") or currency,
        fx=None,
        # Built for a 10-Q filer, None for a 20-F one. That asymmetry is
        # the filings' and not this code's: a foreign private issuer
        # publishes no quarterly figures, so no source has a trailing year
        # for them that was not estimated. base_year_from() already reads a
        # missing one as "use the annual base".
        ttm=(edgar_ttm_base(facts, currency) if ttm else None),
    )


# ---------------------------------------------------------------------------
# Trailing twelve months
# ---------------------------------------------------------------------------
#
# The aggregator's base year is a trailing-twelve-month figure. EDGAR's is
# the latest annual period, and for a fast grower the gap between the two is
# most of the difference between the sources: NVDA's base-year revenue came
# out 28.7% lower from EDGAR than from the aggregator, and not one basis
# point of that was a tagging difference - the annual figures agree.
#
# So the trailing year is rebuilt here from what the filer actually filed:
#
#     TTM = last annual + current year-to-date - prior year's same period
#
# which is the standard construction and needs only figures that exist in
# the filings. A 10-Q carries a year-to-date column; the matching column one
# year earlier is in the prior year's 10-Q. Subtracting the second from the
# first leaves the part of the trailing year that is not in the annual
# report, and adding the annual report completes it.
#
# Foreign private issuers file no 10-Q, so there is nothing to add and they
# keep the annual base. That is not a shortcoming of this code: a 20-F filer
# publishes no quarterly figures, so no source has a trailing year for them
# that was not estimated.

QUARTERLY_FORMS = frozenset({"10-Q", "10-Q/A"})

# How far two periods may differ and still be treated as the same window.
# A fiscal quarter is 13 weeks, and a 52/53-week filer shifts its quarter
# ends by up to a week between years, so the prior-year column can be
# several days off its anniversary without being a different period.
PERIOD_TOLERANCE_DAYS = 20

# A year-to-date column is anything from one quarter to three. Four would be
# the annual figure, which comes from the 10-K.
YTD_DAYS = (60, 310)


def _ttm_flow(facts: dict, chain: tuple[str, ...]
              ) -> tuple[float, str, str] | None:
    """
    (trailing twelve-month total, period end, how it was built), or None.

    Returns the annual figure unchanged when the company has filed nothing
    since its annual report - which is correct rather than a fallback, since
    the latest twelve months and the latest fiscal year are then the same
    twelve months.
    """
    annual = _series(facts, chain)
    if not annual:
        return None
    fy_end = max(annual)
    fy_value = _money(annual[fy_end])
    if fy_value is None:
        return None

    # Year-to-date columns from the quarterly filings.
    ytd: list[dict] = []
    for tag in chain:
        for point in _points(facts, tag, forms=QUARTERLY_FORMS,
                             days=YTD_DAYS):
            if _money(point) is not None:
                ytd.append(point)
    if not ytd:
        return fy_value, fy_end, "latest fiscal year; no quarter filed since"

    # The current year-to-date column: the one ending furthest past the
    # fiscal year end. Among equals, the longest - a 10-Q carries both a
    # three-month and a year-to-date column for the same end date, and the
    # year-to-date one is the whole of the year so far.
    after = [p for p in ytd if p["end"] > fy_end]
    if not after:
        return fy_value, fy_end, "latest fiscal year; no quarter filed since"
    newest_end = max(p["end"] for p in after)
    current = max((p for p in after if p["end"] == newest_end),
                  key=lambda p: (p["span"] or 0, str(p.get("filed") or "")))

    # The same window a year earlier. Matched on both length and anniversary
    # so a nine-month column cannot be paired with a six-month one.
    try:
        this_end = date.fromisoformat(current["end"])
        want_end = this_end.replace(year=this_end.year - 1)
    except (TypeError, ValueError):
        return None
    span = current["span"] or 0

    def fits(point: dict) -> bool:
        if abs((point["span"] or 0) - span) > PERIOD_TOLERANCE_DAYS:
            return False
        try:
            gap = abs((date.fromisoformat(point["end"]) - want_end).days)
        except (TypeError, ValueError):
            return False
        return gap <= PERIOD_TOLERANCE_DAYS

    candidates = [p for p in ytd if fits(p)]
    if not candidates:
        # The current year-to-date exists and its anniversary does not. That
        # happens to a company that listed within the year, and the honest
        # answer is the annual figure rather than a trailing year built by
        # pretending the missing column was zero - which would read as a
        # year of explosive growth.
        return (fy_value, fy_end,
                f"latest fiscal year; no prior-year column matching the "
                f"{span}-day period to {current['end']}")

    prior = max(candidates, key=lambda p: str(p.get("filed") or ""))
    total = fy_value + _money(current) - _money(prior)
    how = (f"{fy_end} fiscal year plus the {span}-day period to "
           f"{current['end']} less the same period to {prior['end']}")
    return total, current["end"], how


def _latest_instant(facts: dict, chain: tuple[str, ...]
                    ) -> tuple[float, str] | None:
    """The most recent balance-sheet value for *chain*, quarterly included.

    A balance sheet is a snapshot, not a total, so the trailing year does
    not apply to it: the right figure is simply the newest one filed.
    """
    # The NEWEST figure across the whole chain, with chain order breaking a
    # tie - not the first tag that answers.
    #
    # First-tag-wins is wrong for a balance sheet. A tag a filer stopped
    # using keeps answering forever, and it then beats one filed last
    # quarter: Exxon's `LongTermInvestments` last appeared on 2025-12-31 at
    # $271m and was preferred over `LongTermInvestmentsAndReceivablesNet`
    # at 2026-09-30 and $44,293m, and Alphabet's $376m from March 2025 beat
    # $135,230m from September 2026. The equity bridge adds this back to
    # shareholders, so the loss went straight into the valuation.
    #
    # It is the same mistake as the share count that came from 2013: a
    # chain that falls back by preference rather than by date will reach
    # into the past and not say so.
    best: tuple[str, float, int] | None = None
    for position, tag in enumerate(chain):
        for forms in (QUARTERLY_FORMS, ANNUAL_FORMS):
            for point in _points(facts, tag, forms=forms, days=None):
                if point.get("start") is not None:
                    continue           # a duration, not an instant
                value = _money(point)
                if value is None:
                    continue
                end = point["end"]
                if best is None or (end, -position) > (best[0], -best[2]):
                    best = (end, value, position)
    if best is None:
        return None
    return best[1], best[0]


def _ttm_weighted_average(facts: dict, chain: tuple[str, ...], *,
                          fy_end: str | None = None
                          ) -> tuple[float, str] | None:
    """Trailing-twelve-month weighted-average share count, and its date.

    A share count is already an average over its period, so the sum that
    builds a revenue figure is meaningless here: adding a year to a
    nine-month average and subtracting another nine-month average produced
    a count four times too small, and it looked plausible enough to ship.

    The arithmetic that is right works in share-quarters. If the annual
    average A covers four quarters and the year-to-date average C covers c
    of them, the trailing year holds 4A + cC - cP share-quarters, so its own
    average is A + c(C - P)/4.

    *fy_end* is the fiscal year the rest of the trailing base is built from,
    and the count is refused unless the share chain answers for that same
    year. Without that check the newest figure in the chain stands in
    whatever its date: Exxon stopped tagging a diluted count in 2013, and a
    4,419m average from 2013 was reported beside revenue to September 2026
    with nothing to say the two were thirteen years apart.
    """
    annual = _series(facts, chain)
    if not annual:
        return None
    if fy_end is not None:
        if fy_end not in annual:
            return None
        a = _money(annual[fy_end])
    else:
        fy_end = max(annual)
        a = _money(annual[fy_end])
    if a is None:
        return None

    ytd = [p for tag in chain
           for p in _points(facts, tag, forms=QUARTERLY_FORMS, days=YTD_DAYS)
           if _money(p) is not None]
    after = [p for p in ytd if p["end"] > fy_end]
    if not after:
        return a, fy_end

    newest_end = max(p["end"] for p in after)
    current = max((p for p in after if p["end"] == newest_end),
                  key=lambda p: (p["span"] or 0, str(p.get("filed") or "")))
    span = current["span"] or 0
    try:
        this_end = date.fromisoformat(current["end"])
        want_end = this_end.replace(year=this_end.year - 1)
    except (TypeError, ValueError):
        return a, fy_end

    prior = None
    for point in ytd:
        if abs((point["span"] or 0) - span) > PERIOD_TOLERANCE_DAYS:
            continue
        try:
            gap = abs((date.fromisoformat(point["end"]) - want_end).days)
        except (TypeError, ValueError):
            continue
        if gap <= PERIOD_TOLERANCE_DAYS and (
                prior is None
                or str(point.get("filed") or "") > str(prior.get("filed") or "")):
            prior = point
    if prior is None:
        return a, fy_end

    quarters = max(1, round(span / 91.0))
    total = a + quarters * (_money(current) - _money(prior)) / 4.0
    return total, current["end"]


def edgar_ttm_base(facts: dict, currency: str | None):
    """
    A trailing-twelve-month base built from the filings, or None.

    Mirrors market_data.TTMBase so the two can be compared field by field
    and, later, swapped. None when the company files no quarterly reports -
    a foreign private issuer on Form 20-F - which the caller reads as "use
    the annual base", the same way it reads a missing one from anywhere else.
    """
    from market_data import TTMBase

    values: dict[str, float] = {}
    as_of: dict[str, str] = {}
    notes: list[str] = []

    flows = {"revenue": INCOME_TAGS["revenue"],
             "capex": CASHFLOW_TAGS["capitalExpenditure"]}
    quarterly_seen = False
    for name, chain in flows.items():
        built = _ttm_flow(facts, chain)
        if built is None:
            continue
        total, end, how = built
        if name == "capex":
            # Filers tag cash paid as positive; everything downstream of
            # this expects the aggregator's negative outflow.
            total = -abs(total)
        values[name] = total
        as_of[name] = end
        notes.append(f"{name}: {how}")
        if "plus the" in how:
            quarterly_seen = True

    if not quarterly_seen:
        # Nothing was actually rebuilt, so this would be the annual base
        # wearing a trailing-year label. Saying so is better than returning
        # it: the caller already knows what to do with a missing one.
        return None

    instants = {
        "shares_ordinary": ("EntityCommonStockSharesOutstanding",),
        "current_debt": BALANCE_TAGS["shortTermDebt"],
        "long_term_debt": BALANCE_TAGS["longTermDebt"],
        "investments": BALANCE_TAGS["longTermInvestments"],
        "minority_interest": BALANCE_TAGS["minorityInterest"],
    }
    for name, chain in instants.items():
        found = _latest_instant(facts, chain)
        if found is None:
            notes.append(f"{name}: not reported in any quarterly filing")
            continue
        values[name], as_of[name] = found

    # Cash AND short-term investments, summed, because that is what the
    # field means and what the equity bridge adds back.
    #
    # This took cash alone, which silently dropped every marketable
    # security a company holds. Alphabet came out with $56.7bn against the
    # aggregator's $400.3bn, NVIDIA $22.4bn against $113.6bn, and the
    # bridge subtracted the difference from shareholders - a 14% to 19%
    # error in the headline figure with nothing on screen to show it. Two
    # filers can also split the same money differently, so the sum is the
    # only figure comparable across them.
    cash_parts: list[float] = []
    cash_dates: list[str] = []
    for chain in (BALANCE_TAGS["cashAndCashEquivalents"],
                  BALANCE_TAGS["shortTermInvestments"]):
        found = _latest_instant(facts, chain)
        if found is not None:
            cash_parts.append(found[0])
            cash_dates.append(found[1])
    if cash_parts:
        values["cash_and_short_term"] = sum(cash_parts)
        # The newest of the two dates, so the staleness check sees the
        # balance sheet this actually came from.
        as_of["cash_and_short_term"] = max(cash_dates)
        if len(cash_parts) == 1:
            notes.append("cash_and_short_term: cash only; no short-term "
                         "investments line was tagged")
    else:
        notes.append("cash_and_short_term: not reported in any quarterly "
                     "filing")

    # Tied to the revenue's own fiscal year, so a company that stopped
    # tagging a diluted count cannot contribute a decade-old average.
    revenue_years = _series(facts, INCOME_TAGS["revenue"])
    shares = _ttm_weighted_average(
        facts, INCOME_TAGS["weightedAverageShsOutDil"],
        fy_end=max(revenue_years) if revenue_years else None)
    if shares is not None:
        values["shares_diluted"], as_of["shares_diluted"] = shares
    else:
        notes.append("shares_diluted: no weighted-average count tagged for "
                     "the fiscal year the trailing figures are built from")

    period_end = max(
        (as_of[k] for k in ("current_debt", "long_term_debt",
                            "cash_and_short_term") if k in as_of),
        default=as_of.get("revenue", ""))

    return TTMBase(values=values, as_of=as_of, period_end=period_end,
                   currency=currency, notes=notes, stale={})
