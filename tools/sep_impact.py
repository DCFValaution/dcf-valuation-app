"""Before/after for a change to the long-run growth ceiling.

    python -I tools/sep_impact.py [--to 0.042] [--tickers A,B,C]

Values each company twice - once at the ceiling that ships today, once at
a proposed one - and reports the terminal growth, which of the three
limits bound, and the figure a reader sees.

The statements, the price, the beta, the risk-free rate and the premium
are fetched ONCE per company and lent to both runs, so a difference in
the answer is the ceiling and nothing else.

The ceiling is min(risk-free rate, long-run nominal growth, WACC less the
safety margin), so most companies are not affected by a change to the
middle term: it only matters where it is the lowest of the three. The
report says which companies those are rather than leaving it implied.

Nothing here changes anything. It is the before/after for a decision.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import analysis as An
import assumptions as A
import market_data as M

# A spread of types rather than the biggest names: the cap binds by WACC,
# and WACC tracks the business, so a list of megacap technology companies
# would report one answer five times.
USUAL = ["AAPL", "MSFT", "GOOGL", "NVDA", "AMZN", "META",
         "JNJ", "KO", "PEP", "XOM", "CVX", "MCD", "ABBV",
         "JPM", "BAC", "C", "ALL", "CB",          # banks and insurers
         "O", "PLD", "SO", "DUK",                 # REITs and utilities
         "TSLA", "COIN", "TSM", "BP", "WMT", "PG"]


def valued(fin) -> dict:
    """The production valuation, routed the way production routes it."""
    out: dict = {}
    original = An.fetch_financials
    try:
        An.fetch_financials = lambda ticker, **kwargs: fin
        report = An.value_company(fin.ticker)
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    finally:
        An.fetch_financials = original

    out["method"] = report.method
    out["suitable"] = report.suitable
    if not report.suitable:
        out["error"] = "refused: " + "; ".join(report.suitability.reasons[:1])[:60]
        return out
    if report.result is not None:
        out["value"] = report.result.intrinsic_value_per_share

    # The terminal growth a reader sees comes from whichever model ran.
    # Reading the DCF's derivation for a dividend-model company reports a
    # number the app never shows: the first version of this tool did that
    # and had JPMorgan's growth moving 4.00 -> 4.20 beside a value that
    # did not move at all, because the DDM's terminal growth is a flat
    # default that the ceiling never touches.
    if report.method == "ddm":
        # Read it off the report the app built, rather than deriving it
        # again here: deriving it needs the dividend record fetched a
        # second time, and a tool that rebuilds the answer can disagree
        # with the one on screen.
        a = report.derived.assumptions
        out["wacc"] = a.cost_of_equity
        out["wacc_label"] = "cost of equity"
        out["terminal_growth"] = a.terminal_growth
        out["binding"] = "ddm_default"
        return out

    try:
        derived = A.derive_assumptions(fin)
    except Exception as exc:
        out["error"] = f"derive: {type(exc).__name__}: {exc}"
        return out
    d = derived.diagnostics or {}
    out["wacc"] = derived.assumptions.wacc
    out["wacc_label"] = "WACC"
    out["terminal_growth"] = d.get("terminal_growth_ceiling")
    out["binding"] = d.get("terminal_growth_binding")
    out["risk_free"] = (d.get("wacc_components") or {}).get("risk_free_rate")
    return out


def at_ceiling(fin, ceiling: float) -> dict:
    """Value with LONG_RUN_NOMINAL_GROWTH set to `ceiling`.

    analysis.py imports the constant by name, so it holds its own binding
    and patching assumptions alone would leave the warning text and the
    diagnostics describing the old figure while the arithmetic used the
    new one. Both are set, and restored.
    """
    was_a, was_an = A.LONG_RUN_NOMINAL_GROWTH, An.LONG_RUN_NOMINAL_GROWTH
    try:
        A.LONG_RUN_NOMINAL_GROWTH = ceiling
        An.LONG_RUN_NOMINAL_GROWTH = ceiling
        return valued(fin)
    finally:
        A.LONG_RUN_NOMINAL_GROWTH = was_a
        An.LONG_RUN_NOMINAL_GROWTH = was_an


def pct(x) -> str:
    return "     -" if x is None else f"{x * 100:6.2f}"


def money(x) -> str:
    return "       -" if x is None else f"{x:8.2f}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--to", type=float, default=0.042,
                    help="the proposed ceiling (default 0.042)")
    ap.add_argument("--tickers", default=",".join(USUAL))
    args = ap.parse_args()

    now = A.LONG_RUN_NOMINAL_GROWTH
    print(f"long-run nominal growth: {now:.3%}  ->  {args.to:.3%}\n")
    header = (f"{'ticker':7} {'method':9} {'WACC':>6} {'g now':>6} "
              f"{'g new':>6} {'binds now':>16} {'binds new':>16} "
              f"{'value now':>9} {'value new':>9} {'move':>7}")
    print(header)
    print("-" * len(header))

    moved, unaffected, failed = [], [], []
    for ticker in [t.strip().upper() for t in args.tickers.split(",") if t.strip()]:
        try:
            fin = M.fetch_financials(ticker)
        except Exception as exc:
            print(f"{ticker:7} fetch failed: {type(exc).__name__}")
            failed.append(ticker)
            continue
        a = at_ceiling(fin, now)
        b = at_ceiling(fin, args.to)
        if a.get("error") or b.get("error"):
            print(f"{ticker:7} {a.get('error') or b.get('error')}")
            failed.append(ticker)
            continue
        va, vb = a.get("value"), b.get("value")
        delta = ("      -" if not va or not vb
                 else f"{(vb / va - 1) * 100:+6.2f}%")
        print(f"{ticker:7} {str(a['method'])[:9]:9} {pct(a['wacc'])} "
              f"{pct(a['terminal_growth'])} {pct(b['terminal_growth'])} "
              f"{str(a['binding'] or '-'):>16} "
              f"{str(b['binding'] or '-'):>16} "
              f"{money(va)} {money(vb)} {delta}")
        same = (a.get("terminal_growth") == b.get("terminal_growth"))
        (unaffected if same else moved).append(ticker)

    print(f"\n  terminal growth moved:  {len(moved)}  {' '.join(moved)}")
    print(f"  unchanged:              {len(unaffected)}  {' '.join(unaffected)}")
    if failed:
        print(f"  could not compare:      {len(failed)}  {' '.join(failed)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
