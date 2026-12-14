"""Operating income as filed against operating income as aggregated.

Read-only. Nothing here writes to the model or to production, and nothing
it prints changes what the app serves. It answers one question:

    If the operating margin were taken from the figure the company filed
    with the SEC instead of the figure our data provider reports, what
    would the margin be, and what would a share be worth?

Run:
    PUBLIC_DATA_CONTACT='Name you@example.com' \
        python -I tools/edgar_operating_income.py --tickers KO,JNJ
    ... --usual --json out.json

Why operating income specifically. It is the one input the margin rule
reads, the margin is the largest single lever on the forecast, and the two
sources disagree about it more often than about revenue, because a provider
normalises where a filer does not: a restructuring charge, a legal
settlement or an impairment is inside the filed figure and frequently
outside the aggregated one. That is not a data error on either side. It is
two different questions, and the model has to answer one of them.

The margin rule is applied to each source's own history, not to a blended
one: the point is what the rule does with each set of inputs, including
whether the two sources land on different RULES as well as different
numbers (the rule taken is printed per source for exactly that reason).
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import assumptions as A
import edgar_data as E
import market_data as M
from analysis import assess_suitability, uses_dividend_discount_model
from dcf import run_dcf
from market_data import base_year_from, num, reported

USUAL = ["NVDA", "AAPL", "GOOGL", "KO", "JNJ", "XOM", "TSLA", "COIN", "JPM",
         "TSM", "BP", "O", "PLD", "BRK-B", "AMZN", "META", "MSFT"]


def _margin_rows(fin) -> list[tuple]:
    """(fiscalYear, operatingIncome, revenue, margin) newest first.

    Over the rule's own window, and reading the same two fields the rule
    reads, so a row missing here is a row the rule skipped.
    """
    out = []
    for row in fin.income[:A.MARGIN_WINDOW]:
        revenue = num(row, "revenue")
        income = reported(row, "operatingIncome")
        out.append((
            row.get("fiscalYear"),
            income,
            revenue if revenue else None,
            (income / revenue) if (revenue and income is not None) else None,
        ))
    return out


def _value(fin) -> dict:
    """Derive and value *fin*, reporting a refusal as a refusal.

    A refused company still has a margin worth printing: the table is about
    the input, and "the margin moved and the company is still refused" is a
    result, not a gap.
    """
    out: dict = {}
    derived = A.derive_assumptions(fin)
    diag = derived.diagnostics or {}
    out["margin"] = derived.assumptions.operating_margin
    out["rule"] = diag.get("operating_margin_rule")
    out["window"] = diag.get("operating_margin_window")
    out["trend_span"] = diag.get("operating_margin_trend_span")
    base, meta = base_year_from(fin)
    suitability = assess_suitability(fin, derived, base, meta)
    if not suitability.suitable:
        out["refused"] = (suitability.reasons[0] if suitability.reasons
                          else "unsuitable")
        return out
    out["per_share"] = run_dcf(base, derived.assumptions
                               ).intrinsic_value_per_share
    return out


def _value_with_margin(fin, margin: float) -> dict:
    """Value *fin* with its operating margin replaced by *margin*.

    This is the column that isolates the question. Valuing EDGAR's whole
    statement set answers a different one: its balance sheet and cash flow
    differ too, so NVDA's per-share figure moves by 1.3% on a margin that
    did not move at all. Overriding one assumption on the aggregator's own
    statements leaves every other input where it was, so what the figure
    moves by is what operating income did.
    """
    out: dict = {}
    derived = A.derive_assumptions(fin, overrides={"operating_margin": margin})
    base, meta = base_year_from(fin)
    suitability = assess_suitability(fin, derived, base, meta)
    if not suitability.suitable:
        out["refused"] = (suitability.reasons[0] if suitability.reasons
                          else "unsuitable")
        return out
    out["per_share"] = run_dcf(base, derived.assumptions
                               ).intrinsic_value_per_share
    return out


def compare(ticker: str, years: int) -> dict:
    out: dict = {"ticker": ticker}
    try:
        theirs = M.fetch_financials(ticker)
    except Exception as exc:
        out["error"] = f"aggregator: {type(exc).__name__}: {exc}"
        return out
    if uses_dividend_discount_model(theirs):
        # A bank's operating income is not what the model reads, so a
        # margin comparison for one would be a number about nothing.
        out["skipped"] = "valued with the dividend discount model"
        return out
    try:
        # The profile is lent for sector and price only; the statements
        # compared are entirely EDGAR's.
        ours = E.edgar_financials(ticker, years=years, profile=theirs.profile)
    except Exception as exc:
        out["error"] = f"edgar: {type(exc).__name__}: {exc}"
        return out

    out["rows"] = {"aggregator": _margin_rows(theirs),
                   "edgar": _margin_rows(ours)}
    for label, fin in (("aggregator", theirs), ("edgar", ours)):
        try:
            out[label] = _value(fin)
        except Exception as exc:
            out[label] = {"error": f"{type(exc).__name__}: {exc}"}

    sec_margin = out.get("edgar", {}).get("margin")
    if sec_margin is not None:
        try:
            out["isolated"] = _value_with_margin(theirs, sec_margin)
        except Exception as exc:
            out["isolated"] = {"error": f"{type(exc).__name__}: {exc}"}
    return out


def _pct(x) -> str:
    return "--" if x is None else f"{x * 100:.1f}%"


def _money(d: dict) -> str:
    if "error" in d:
        return "error"
    if "refused" in d:
        return "refused"
    v = d.get("per_share")
    return "--" if v is None else f"{v:,.2f}"


def report(results: list[dict]) -> None:
    print("\n" + "=" * 92)
    print("OPERATING MARGIN AND VALUE PER SHARE: AS AGGREGATED vs AS FILED")
    print("=" * 92)
    head = (f"{'ticker':<8}{'margin agg':>12}{'margin SEC':>12}{'diff':>9}"
            f"{'rule agg':>10}{'rule SEC':>10}{'/share now':>12}"
            f"{'/share SEC':>12}{'/share all':>12}{'move':>9}")
    print("  /share now = today's figure.  /share SEC = the margin swapped, "
          "nothing else.\n  /share all = EDGAR's whole statement set, for "
          "context only - other fields move it too.")
    print(head)
    print("-" * len(head))
    for r in results:
        if "error" in r or "skipped" in r:
            note = r.get("error") or r.get("skipped")
            print(f"{r['ticker']:<8}{note}")
            continue
        agg, sec = r.get("aggregator", {}), r.get("edgar", {})
        ma, ms = agg.get("margin"), sec.get("margin")
        diff = ("--" if ma is None or ms is None
                else f"{(ms - ma) * 100:+.1f}pp")
        iso = r.get("isolated", {})
        now, only = agg.get("per_share"), iso.get("per_share")
        move = ("--" if now in (None, 0) or only is None
                else f"{(only / now - 1) * 100:+.1f}%")
        print(f"{r['ticker']:<8}{_pct(ma):>12}{_pct(ms):>12}{diff:>9}"
              f"{str(agg.get('rule') or '--'):>10}"
              f"{str(sec.get('rule') or '--'):>10}"
              f"{_money(agg):>12}{_money(iso):>12}{_money(sec):>12}{move:>9}")

    print("\n" + "=" * 92)
    print("THE WINDOW, YEAR BY YEAR (the input the rule reads)")
    print("=" * 92)
    for r in results:
        if "rows" not in r:
            continue
        print(f"\n{r['ticker']}")
        for label in ("aggregator", "edgar"):
            cells = []
            for year, income, revenue, margin in r["rows"][label]:
                cells.append(f"FY{year} {_pct(margin)}"
                             if margin is not None else f"FY{year} --")
            source = "as filed " if label == "edgar" else "aggregated"
            rule = r.get(label, {}).get("rule") or "--"
            print(f"  {source}  " + "  ".join(f"{c:>14}" for c in cells)
                  + f"   -> {rule}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickers", default="KO,JNJ")
    ap.add_argument("--usual", action="store_true",
                    help="the standard fixture list")
    ap.add_argument("--years", type=int, default=5)
    ap.add_argument("--json")
    args = ap.parse_args()

    if not os.environ.get("PUBLIC_DATA_CONTACT"):
        print("PUBLIC_DATA_CONTACT is not set. The SEC requires a contact "
              "address in the User-Agent; this tool will not invent one.",
              file=sys.stderr)
        return 2

    tickers = (USUAL if args.usual
               else [t.strip().upper() for t in args.tickers.split(",")
                     if t.strip()])
    results = []
    for ticker in tickers:
        print(f"... {ticker}", file=sys.stderr, flush=True)
        results.append(compare(ticker, args.years))
    report(results)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(results, fh, indent=2, default=str)
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
