"""
Records real backend responses whose sensitivity grids contain blank cells.

The ordinary fixtures have complete grids, so they cannot show that the app
renders the backend's null cells as blanks rather than as broken numbers.
These are what the backend actually sends at the edges.

Run:
    python tools/generate_sensitivity_fixtures.py

Writes: app/test/fixtures/sensitivity_cases.json
"""

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from api import app  # noqa: E402

OUT = (pathlib.Path(__file__).resolve().parents[1]
       / "app" / "test" / "fixtures" / "sensitivity_cases.json")


def main() -> int:
    client = TestClient(app)
    cases = {}

    def record(name, response, cell_is_null):
        body = response.json()
        grid = body["sensitivity"]["grid"]
        blanks = sum(cell is None for row in grid for cell in row)
        ok = response.status_code == 200 and blanks > 0 and cell_is_null(grid)
        print(f"  {'ok' if ok else '!!'} {name}: HTTP {response.status_code}, "
              f"{blanks} blank cells")
        if not ok:
            raise SystemExit(1)
        cases[name] = body

    # Growth at its ceiling: the upper-right cells are inside the band where
    # the perpetuity stops meaning anything, so the backend declines them.
    #
    # The old parameters here were wacc 5% with growth 4.5%, which the API
    # has refused with `invalid_override` since terminal growth gained a
    # ceiling of WACC less three points - so this generator could not be run
    # and the recorded fixture described a response the backend no longer
    # produced. Growth is now set AT that ceiling, which is accepted, and the
    # band still bites at the grid's own edges because the rows reach a
    # percentage point below the company's WACC.
    #
    # The WACC has to be under 7% for this case to exist at all: the growth
    # ceiling is the lowest of the risk-free rate, long-run nominal growth
    # (4.0%) and WACC less three points, and only below 7% is the third the
    # one that binds. Above that the cap is 4.0% whatever the WACC, the band
    # never reaches the grid, and no cell is declined.
    record("aapl_growth_near_wacc",
           client.post("/valuation", json={
               "ticker": "AAPL", "overrides": {"wacc": 0.06, "terminal_growth": 0.03}}),
           lambda g: g[0][4] is None)

    # Speculative at its default: the 0% margin row is blank.
    record("rivn_zero_margin_row", client.get("/valuation/RIVN/speculative"),
           lambda g: all(cell is None for cell in g[0]))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(cases, indent=2), encoding="utf-8")
    print(f"\nWrote {len(cases)} cases to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
