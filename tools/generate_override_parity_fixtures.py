"""Record what a slider actually does, which the parity fixtures do not.

`generate_parity_fixtures.py` sends an override to the backend, records
the assumption set that comes back, and `dcf_engine_test.dart` feeds that
same set to the Dart engine. Both sides therefore start from the
backend's own derived values, and they agree exactly.

A slider does something different. The app holds the assumptions from the
*previous* response, changes the one that was dragged, and runs the
engine over the result. It cannot re-derive anything, because deriving
needs the company's financials and the app has a response.

That matters when one assumption is derived from another. `terminal_roic`
is halfway from the return a company earns now to its cost of capital, so
moving WACC moves it too - at the backend. The preview leaves it where it
was and computes a real valuation of an assumption set the backend would
never build.

So each case here records both responses: the one before the override and
the one after. The Dart test reconstructs what the preview would show and
compares it with what the backend actually returned.

    python -m uvicorn api:app --port 8000
    python -I tools/generate_override_parity_fixtures.py
"""

import json
import pathlib
import urllib.error
import urllib.request

BASE_URL = "http://127.0.0.1:8000"
OUT = pathlib.Path(__file__).resolve().parents[1] / "app" / "test" / "fixtures" / "override_parity_cases.json"

# One per lever a reader can drag that the backend derives something else
# from. Each is "value the company, then move this one thing".
CASES = [
    ("MSFT", "wacc up", {"wacc": 0.115}),
    ("MSFT", "wacc down", {"wacc": 0.080}),
    # Far enough down that the terminal growth ceiling - the WACC less
    # three points - bites before the Fed's long-run figure does. Two
    # rows move, not one, and 6% is well inside the slider's own range.
    ("MSFT", "wacc down to the growth ceiling", {"wacc": 0.060}),
    ("MSFT", "tax rate up", {"tax_rate": 0.30}),
    ("MSFT", "operating margin down", {"operating_margin": 0.30}),
    ("MSFT", "terminal growth down", {"terminal_growth": 0.02}),
    ("AAPL", "wacc up", {"wacc": 0.110}),
    ("AAPL", "capex down", {"capex_pct": 0.02}),
]


def get(ticker):
    with urllib.request.urlopen(f"{BASE_URL}/valuation/{ticker}", timeout=180) as r:
        return json.loads(r.read())


def post(ticker, overrides):
    body = json.dumps({"ticker": ticker, "overrides": overrides}).encode()
    req = urllib.request.Request(
        f"{BASE_URL}/valuation", data=body,
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read())


def flat(body):
    return {a["name"]: a["value"]
            for a in body.get("assumptions", []) + body.get("global_levers", [])}


def main():
    try:
        urllib.request.urlopen(f"{BASE_URL}/health", timeout=10).read()
    except Exception as e:
        print(f"Backend not reachable at {BASE_URL}: {e}")
        print("Start it with:  python -m uvicorn api:app --port 8000")
        raise SystemExit(1)

    base_cache = {}
    cases = []
    for ticker, label, overrides in CASES:
        if ticker not in base_cache:
            base_cache[ticker] = get(ticker)
        before = base_cache[ticker]
        try:
            after = post(ticker, overrides)
        except urllib.error.HTTPError as e:
            print(f"  SKIP {ticker}: {label}: HTTP {e.code}")
            continue

        a_before, a_after = flat(before), flat(after)
        moved = {k: [a_before.get(k), v] for k, v in a_after.items()
                 if a_before.get(k) != v and k not in overrides}
        cases.append({
            "label": f"{ticker}: {label}",
            "ticker": ticker,
            "overrides": overrides,
            # What the app would be holding when the drag starts.
            "base_year": before["base_year"],
            "assumptions_before": a_before,
            # What the backend derived once the override was applied, and
            # the figure it produced.
            "assumptions_after": a_after,
            # Named so a reader of the fixture can see the mechanism
            # without running anything.
            "derived_that_moved": moved,
            "backend_value": after["intrinsic_value_per_share"],
        })
        extra = f"  (also moved: {', '.join(sorted(moved))})" if moved else ""
        print(f"  captured {ticker}: {label:<24} -> "
              f"${after['intrinsic_value_per_share']:.4f}{extra}")

    OUT.write_text(json.dumps({"cases": cases}, indent=2) + "\n",
                   encoding="utf-8")
    print(f"\nWrote {len(cases)} cases to {OUT}")


if __name__ == "__main__":
    main()
