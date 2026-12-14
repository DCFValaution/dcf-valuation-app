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

    def record(name, response, is_the_case):
        """Record a response, but only once it still IS the case.

        The check is the point of this script. An earlier version asked for
        a growth rate the API had since started refusing, so it could not
        be run at all while the fixture it had written sat in the repo
        describing a response the backend no longer produced.
        """
        body = response.json()
        grid = body["sensitivity"]["grid"]
        blanks = sum(cell is None for row in grid for cell in row)
        ok = response.status_code == 200 and is_the_case(body)
        print(f"  {'ok' if ok else '!!'} {name}: HTTP {response.status_code}, "
              f"{blanks} blank cells")
        if not ok:
            raise SystemExit(1)
        cases[name] = body

    # Growth at its ceiling: there is no room above it, so the axes turn
    # rather than offer cells the model cannot value. Growth runs DOWN from
    # the company's own rate and the discount rate UP, the company's own
    # case sits in the top-right corner, and every cell is computable.
    #
    # This case used to be recorded for its BLANK cells, which is what the
    # grid produced before the axes adapted - first by computing them at a
    # rate their column header did not name, then, briefly, by declining
    # them and leaving most of the table empty. Neither reaches a reader
    # now. A DCF grid with a valid centre has no blank cells at all, so the
    # app's blank rendering is exercised by the speculative case below and
    # by a grid built by hand in the test.
    #
    # The WACC has to be under 7% for the ceiling to bind: growth is capped
    # at the lowest of the risk-free rate, long-run nominal growth (4.0%)
    # and WACC less three points, and only below 7% is the third the one
    # that binds.
    record("aapl_one_sided_axes",
           client.post("/valuation", json={
               "ticker": "AAPL", "overrides": {"wacc": 0.06, "terminal_growth": 0.03}}),
           lambda body: (body["sensitivity"]["one_sided"] is True
                         and body["sensitivity"]["centre_row"] == 0
                         and body["sensitivity"]["centre_col"] == 4))

    # Speculative at its default: the 0% margin row is blank.
    record("rivn_zero_margin_row", client.get("/valuation/RIVN/speculative"),
           lambda body: all(cell is None
                            for cell in body["sensitivity"]["grid"][0]))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(cases, indent=2), encoding="utf-8")
    print(f"\nWrote {len(cases)} cases to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
