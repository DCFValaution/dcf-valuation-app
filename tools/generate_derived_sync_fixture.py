"""Record a real pair of responses either side of one override.

`override_parity_cases.json` keeps flat name -> value maps, which is all
the engine needs. The app needs whole responses: it parses them, builds
its rows from them, and the bug this fixture exists for was in that
parsing step, not in the arithmetic.

The pair is MSFT with WACC dragged from its derived 9.52% to 11.50%. The
backend re-derives the long-run return on capital from 18.37% to 19.36%,
because it sits halfway from the return the company earns now to its cost
of capital. The app used to go on showing 18.37% beside a figure built
with 19.36%.

    python -m uvicorn api:app --port 8000
    python -I tools/generate_derived_sync_fixture.py
"""

import json
import pathlib
import urllib.request

BASE_URL = "http://127.0.0.1:8000"
TICKER = "MSFT"
OUT = (pathlib.Path(__file__).resolve().parents[1] / "app" / "test" /
       "fixtures" / "derived_sync_case.json")

CASES = [
    # The ordinary case, and the one that was on screen when this was
    # found: a drag well inside the WACC slider's own range.
    ("rederived", {"wacc": 0.115}),
    # The reachable one, and the one that moves two rows at once: at a
    # WACC of 6% the terminal growth ceiling is 3%, so perpetual growth
    # comes down from the Fed's 4.2% as well as the return on capital.
    ("two rows rederived", {"wacc": 0.060}),
    # The same lever far enough to push the re-derived value into its cap,
    # so the row's *label* changes too and not just its number. 24% is past
    # the WACC slider's own maximum of 20%, and MSFT cannot be taken there
    # from the app today - no lever that can be dragged pushes this
    # company's long-run return on capital to the 25% ceiling. It is
    # recorded because the label change is real and another company will
    # reach it; what is under test is the app's handling of a response
    # that carries one.
    ("rederived and clamped", {"wacc": 0.24}),
]


def main():
    try:
        urllib.request.urlopen(f"{BASE_URL}/health", timeout=10).read()
    except Exception as e:
        print(f"Backend not reachable at {BASE_URL}: {e}")
        print("Start it with:  python -m uvicorn api:app --port 8000")
        raise SystemExit(1)

    with urllib.request.urlopen(
            f"{BASE_URL}/valuation/{TICKER}", timeout=180) as r:
        before = json.loads(r.read())

    def flat(d):
        return {a["name"]: (a["value"], a["source"]) for a in d["assumptions"]}

    fb = flat(before)
    cases = []
    for label, overrides in CASES:
        body = json.dumps({"ticker": TICKER, "overrides": overrides}).encode()
        req = urllib.request.Request(
            f"{BASE_URL}/valuation", data=body,
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=180) as r:
            after = json.loads(r.read())

        fa = flat(after)
        moved = sorted(k for k in fa if k in fb and fb[k] != fa[k]
                       and k not in overrides)
        if not moved:
            print(f"  {label}: nothing was re-derived, so it proves nothing.")
            print("  The model may have changed; pick another lever.")
            raise SystemExit(1)

        cases.append({
            "label": label,
            "overrides": overrides,
            # Named here so a reader sees the point without running anything.
            "rederived": moved,
            "after": after,
        })
        for k in moved:
            print(f"  {label}: {k} {fb[k][0]:.6f} ({fb[k][1]}) -> "
                  f"{fa[k][0]:.6f} ({fa[k][1]})")
        print(f"  {label}: value {before['intrinsic_value_per_share']:.4f} -> "
              f"{after['intrinsic_value_per_share']:.4f}")

    OUT.write_text(json.dumps({
        "ticker": TICKER,
        "before": before,
        "cases": cases,
    }, indent=2) + "\n", encoding="utf-8")
    print(f"\nWrote {len(cases)} cases to {OUT}")


if __name__ == "__main__":
    main()
