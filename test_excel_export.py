"""
Tests for the .xlsx export.

The central claim being tested is that the workbook is *live*: assumption and
base-year cells hold numbers, and everything downstream is a formula wired to
them. A workbook of precomputed values would satisfy a naive "file opens"
check while being inert, so these tests assert formula strings and their
references explicitly.

Yahoo is mocked throughout; no network calls, no rate limits.

Run with:  python -m pytest test_excel_export.py -v
"""

from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

import analysis
import assumptions as A
import excel_export as E
from sheet_eval import Sheet
from analysis import value_company
from api import app
from test_api import (LOSSMAKING, PROFITABLE, THROTTLED, UNKNOWN,
                      fake_fetch_financials)

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture(autouse=True)
def _mock_market_data(monkeypatch):
    monkeypatch.setattr(analysis, "fetch_financials", fake_fetch_financials)
    monkeypatch.setattr(A, "fetch_risk_free_rate",
                        lambda tenor="year10": (0.045, "pinned for test"))


@pytest.fixture
def report():
    return value_company(PROFITABLE)


@pytest.fixture
def sheet(report):
    """The generated workbook, round-tripped through bytes as a client sees it."""
    wb = load_workbook(BytesIO(E.workbook_bytes(report)))
    return wb["DCF Model"]


@pytest.fixture
def client():
    return TestClient(app)


def formula(sheet, row, col=2) -> str:
    value = sheet.cell(row=row, column=col).value
    return value if isinstance(value, str) else ""


# ---------------------------------------------------------------------------
# The file opens and has the expected structure
# ---------------------------------------------------------------------------

def test_workbook_opens_and_has_named_sheet(report):
    wb = load_workbook(BytesIO(E.workbook_bytes(report)))
    assert wb.sheetnames == ["DCF Model"]


def test_file_is_a_real_xlsx_zip(report):
    assert E.workbook_bytes(report)[:2] == b"PK"


def test_all_five_sections_present(sheet):
    headings = [sheet.cell(row=r, column=1).value or ""
                for r in range(1, sheet.max_row + 1)]
    joined = " ".join(headings)
    for section in ("1.  ASSUMPTIONS", "2.  BASE-YEAR DATA", "3.  UNLEVERED FREE CASH FLOW",
                    "4.  ENTERPRISE & EQUITY VALUE", "5.  SENSITIVITY"):
        assert section in joined, f"missing section: {section}"


def test_sheet_scrolls_freely(sheet):
    """
    Regression: freezing at B24 pinned 23 rows, which filled the viewport and
    left the sheet effectively unscrollable until the user disabled freezing.
    """
    assert sheet.freeze_panes is None


def test_downloaded_sheet_scrolls_freely(client):
    """The same guarantee through the endpoint, not just the builder."""
    r = client.get(f"/valuation/{PROFITABLE}/excel")
    assert load_workbook(BytesIO(r.content))["DCF Model"].freeze_panes is None


def test_recalculation_on_open_is_forced(report):
    """openpyxl writes no cached values, so the file must ask Excel to compute."""
    wb = load_workbook(BytesIO(E.workbook_bytes(report)))
    assert wb.calculation.fullCalcOnLoad is True


# ---------------------------------------------------------------------------
# Inputs are values; everything else is a formula
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("row,name", [
    (E.R_GROWTH, "revenue_growth"), (E.R_MARGIN, "operating_margin"),
    (E.R_TAX, "tax_rate"), (E.R_DA, "da_pct"), (E.R_CAPEX, "capex_pct"),
    (E.R_NWC, "nwc_pct"), (E.R_WACC, "wacc"), (E.R_TERMINAL, "terminal_growth"),
])
def test_assumption_cells_hold_editable_numbers(sheet, report, row, name):
    value = sheet.cell(row=row, column=2).value
    assert isinstance(value, (int, float)), f"{name} must be an editable number"
    assert value == pytest.approx(getattr(report.derived.assumptions, name))


def test_assumption_cells_are_blue_and_highlighted(sheet):
    cell = sheet.cell(row=E.R_WACC, column=2)
    assert cell.font.color.rgb.endswith("0000FF"), "inputs must be blue"
    assert cell.fill.fill_type == "solid"


def test_assumption_provenance_is_recorded_beside_each_input(sheet, report):
    source = sheet.cell(row=E.R_WACC, column=3).value
    assert source == report.derived.provenance["wacc"].source


def test_base_year_cells_hold_reported_numbers(sheet, report):
    assert sheet.cell(row=E.R_REVENUE_IN, column=2).value == pytest.approx(report.base.revenue)
    assert sheet.cell(row=E.R_SHARES_IN, column=2).value == pytest.approx(report.base.shares)
    assert sheet.cell(row=E.R_PRICE_IN, column=2).value == pytest.approx(report.base.current_price)


# ---------------------------------------------------------------------------
# Projection formulas
# ---------------------------------------------------------------------------

def test_revenue_compounds_by_its_own_years_growth(sheet):
    """Every year reads the growth row above it, and that row reads the
    input cells. One shared cell could not drive a three-phase path."""
    assert formula(sheet, E.R_REVENUE, 3) == \
        f"=B{E.R_REVENUE}*(1+C{E.R_GROWTH_PCT})"
    assert formula(sheet, E.R_REVENUE, 4) == \
        f"=C{E.R_REVENUE}*(1+D{E.R_GROWTH_PCT})"


def test_base_revenue_links_to_the_input_cell(sheet):
    assert formula(sheet, E.R_REVENUE, 2) == f"=$B${E.R_REVENUE_IN}"


@pytest.mark.parametrize("row,references", [
    (E.R_EBIT, [f"$B${E.R_MARGIN}"]),
    # Tax and depreciation each glide between two cells, so both ends have
    # to be reachable from the formula or half the assumption is frozen.
    (E.R_TAXES, [f"$B${E.R_TAX}", f"$B${E.R_TAX_MARGINAL}"]),
    (E.R_DA_ADD, [f"$B${E.R_DA}", f"$B${E.R_DA_TERMINAL}"]),
    (E.R_NWC_LESS, [f"$B${E.R_NWC}"]),
    (E.R_CAPEX_PCT, [f"$B${E.R_CAPEX}", f"$B${E.R_CAPEX_TERMINAL}"]),
])
def test_ufcf_lines_reference_their_assumption(sheet, row, references):
    text = formula(sheet, row, 3)
    assert text.startswith("="), "must be a formula, not a value"
    for reference in references:
        assert reference in text, f"row {row} should be driven by {reference}"


def test_capex_is_driven_by_its_own_year_not_one_shared_cell(sheet):
    """Capex fades, so each year has its own intensity.

    Pointing every year at the single assumption cell would make the workbook
    recalculate to a different answer than the API returned the moment anyone
    opened it - a spreadsheet that disagrees with the screen it came from.
    """
    for col, letter in ((3, "C"), (4, "D")):
        text = formula(sheet, E.R_CAPEX_LESS, col)
        assert text == f"=-{letter}{E.R_REVENUE}*{letter}{E.R_CAPEX_PCT}"
        assert "$B$" not in text


def test_the_capex_intensity_row_interpolates_between_its_two_cells(sheet):
    """It used to be a frozen number per year, which meant a reader could
    not argue with where capital spending settles - only with where it
    starts. Both ends are cells now and the row reads them."""
    for col in (3, 4):
        text = formula(sheet, E.R_CAPEX_PCT, col)
        assert text.startswith("=")
        assert f"$B${E.R_CAPEX}" in text
        assert f"$B${E.R_CAPEX_TERMINAL}" in text


def test_ufcf_adds_its_terms_and_not_the_intensity_row(sheet):
    """The intensity row sits inside what used to be a contiguous block, so a
    SUM over it would add a percentage to a pile of dollars."""
    text = formula(sheet, E.R_UFCF, 3)
    assert "SUM" not in text
    assert f"C{E.R_CAPEX_PCT}" not in text
    for row in (E.R_NOPAT, E.R_DA_ADD, E.R_CAPEX_LESS, E.R_NWC_LESS):
        assert f"C{row}" in text


def test_discount_factor_uses_wacc_and_period_row(sheet):
    text = formula(sheet, E.R_DISCOUNT, 3)
    assert text == f"=1/(1+$B${E.R_WACC})^C${E.R_PERIOD}"


def test_every_projection_cell_is_a_formula(sheet, report):
    rows = [E.R_REVENUE, E.R_EBIT, E.R_TAXES, E.R_NOPAT, E.R_DA_ADD,
            E.R_CAPEX_LESS, E.R_NWC_LESS, E.R_UFCF, E.R_DISCOUNT, E.R_PV_UFCF]
    last_col = 2 + report.derived.assumptions.projection_years
    for row in rows:
        for col in range(3, last_col + 1):
            assert formula(sheet, row, col).startswith("="), \
                f"cell R{row}C{col} is not a formula"


# ---------------------------------------------------------------------------
# Terminal value and equity bridge
# ---------------------------------------------------------------------------

def test_terminal_value_is_a_gordon_growth_formula(sheet):
    text = formula(sheet, E.R_TV)
    assert text.startswith("=")
    assert f"(1+$B${E.R_TERMINAL})" in text
    assert f"($B${E.R_WACC}-$B${E.R_TERMINAL})" in text


def test_the_terminal_value_charges_for_the_growth_it_assumes(sheet):
    """The perpetuity is built from profit less the reinvestment that
    growth needs, not from the final year's free cash flow.

    Before this, "Return on capital, long run" was an input cell nothing
    referenced - and the spreadsheet's own answer drifted from the figure
    printed above it. Neither of the tests either side of this one would
    have caught that: the Gordon denominator is unchanged, and the formula
    still hangs off the final column.
    """
    text = formula(sheet, E.R_TV)
    assert f"$B${E.R_TERMINAL_ROIC}" in text, text
    assert f"(1-$B${E.R_TERMINAL}/$B${E.R_TERMINAL_ROIC})" in text, text
    # Off NOPAT, not off free cash flow, which carries whatever investment
    # the final year happened to need.
    assert f"{E.R_NOPAT}*" in text, text
    assert f"{E.R_UFCF}*" not in text, text


def test_the_long_run_return_is_an_input_something_reads(sheet):
    """Every input cell has to be wired to a formula or it is decoration."""
    reads = [formula(sheet, r) for r in range(E.R_BASE_HEAD, 70)
             if isinstance(sheet.cell(r, 2).value, str)
             and str(sheet.cell(r, 2).value).startswith("=")]
    assert any(f"$B${E.R_TERMINAL_ROIC}" in f for f in reads),         "nothing in the workbook reads the long-run return on capital"


def test_equity_bridge_adds_cash_and_subtracts_debt_and_minority_interest(sheet):
    assert formula(sheet, E.R_PLUS_CASH) == f"=$B${E.R_CASH_IN}"
    assert formula(sheet, E.R_LESS_DEBT) == f"=-$B${E.R_DEBT_IN}"
    # Minority interest leaves with the debt: enterprise value counts a
    # partly-owned subsidiary's cash flows in full, and the outside
    # shareholders' share of them is not the parent's to value.
    assert formula(sheet, E.R_LESS_MINORITY) == f"=-$B${E.R_MINORITY_IN}"
    assert formula(sheet, E.R_EQUITY) == (
        f"=$B${E.R_EV}+$B${E.R_PLUS_CASH}+$B${E.R_LESS_DEBT}"
        f"+$B${E.R_LESS_MINORITY}")


def test_intrinsic_value_is_a_formula_not_a_number(sheet):
    text = formula(sheet, E.R_INTRINSIC)
    assert text == f"=$B${E.R_EQUITY}/$B${E.R_SHARES}", \
        "the headline figure must be computed by Excel, not baked in"


def test_pv_sum_spans_the_projection(sheet, report):
    last = chr(ord("C") + report.derived.assumptions.projection_years - 1)
    assert formula(sheet, E.R_PV_SUM) == f"=SUM(C{E.R_PV_UFCF}:{last}{E.R_PV_UFCF})"


# ---------------------------------------------------------------------------
# Sensitivity grid
# ---------------------------------------------------------------------------

def test_sensitivity_axes_are_anchored_to_the_assumption_cells(sheet):
    """So the grid re-centres when the user edits WACC or g."""
    assert formula(sheet, E.R_SENS_COLS, 3) == f"=$B${E.R_TERMINAL}-0.01"
    assert formula(sheet, E.R_SENS_COLS, 5) == f"=$B${E.R_TERMINAL}"
    assert formula(sheet, E.R_SENS_FIRST, 2) == f"=$B${E.R_WACC}-0.01"
    assert formula(sheet, E.R_SENS_FIRST + 2, 2) == f"=$B${E.R_WACC}"


def test_all_25_sensitivity_cells_are_formulas(sheet):
    for row in range(E.R_SENS_FIRST, E.R_SENS_LAST + 1):
        for col in range(3, 8):
            text = formula(sheet, row, col)
            assert text.startswith("=SUMPRODUCT") or text.startswith("=IF"), \
                f"sensitivity cell R{row}C{col} is not a live formula"


def test_sensitivity_cells_recompute_the_whole_valuation(sheet):
    text = formula(sheet, E.R_SENS_FIRST, 3)
    assert "SUMPRODUCT" in text, "must re-discount the UFCF line"
    assert f"$B${E.R_CASH_IN}" in text and f"$B${E.R_DEBT_IN}" in text, "must apply the equity bridge"
    assert f"$B${E.R_SHARES_IN}" in text, "must divide by shares"


def test_sensitivity_guards_against_growth_exceeding_wacc(sheet):
    text = formula(sheet, E.R_SENS_FIRST, 3)
    assert text.startswith("=IF(") and '"n/a"' in text


def test_no_sensitivity_cell_contains_a_hardcoded_number(sheet):
    for row in range(E.R_SENS_FIRST, E.R_SENS_LAST + 1):
        for col in range(3, 8):
            assert not isinstance(sheet.cell(row=row, column=col).value, (int, float))


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------

def test_building_a_workbook_for_a_refused_company_raises():
    refused = value_company(LOSSMAKING)
    with pytest.raises(ValueError, match="suitability guard"):
        E.build_workbook(refused)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

def test_excel_endpoint_returns_a_downloadable_file(client):
    r = client.get(f"/valuation/{PROFITABLE}/excel")
    assert r.status_code == 200
    assert r.headers["content-type"] == XLSX_MEDIA_TYPE
    assert f'filename="{PROFITABLE}_DCF_Model.xlsx"' in r.headers["content-disposition"]
    assert r.content[:2] == b"PK"


def test_downloaded_file_opens_and_is_live(client):
    r = client.get(f"/valuation/{PROFITABLE}/excel")
    ws = load_workbook(BytesIO(r.content))["DCF Model"]
    assert str(ws.cell(row=E.R_INTRINSIC, column=2).value).startswith("=")


def test_excel_endpoint_refuses_unsuitable_company(client):
    r = client.get(f"/valuation/{LOSSMAKING}/excel")
    assert r.status_code == 422
    assert r.json()["code"] == "not_suitable"
    assert r.headers["content-type"].startswith("application/json"), \
        "a refusal must not masquerade as a spreadsheet"


def test_excel_endpoint_reports_upstream_rate_limiting(client):
    r = client.get(f"/valuation/{THROTTLED}/excel")
    assert r.status_code == 429
    assert r.json()["code"] == "upstream_rate_limited"


def test_excel_endpoint_reports_unknown_ticker(client):
    r = client.get(f"/valuation/{UNKNOWN}/excel")
    assert r.status_code == 404
    assert r.json()["code"] == "ticker_not_found"


def test_excel_post_bakes_overrides_into_the_input_cells(client):
    r = client.post("/valuation/excel",
                    json={"ticker": PROFITABLE, "overrides": {"wacc": 0.123}})
    assert r.status_code == 200
    ws = load_workbook(BytesIO(r.content))["DCF Model"]
    assert ws.cell(row=E.R_WACC, column=2).value == pytest.approx(0.123)
    assert ws.cell(row=E.R_WACC, column=3).value == "override"


def test_excel_endpoints_appear_in_the_openapi_schema(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert "/valuation/{ticker}/excel" in paths
    assert XLSX_MEDIA_TYPE in paths["/valuation/{ticker}/excel"]["get"]["responses"]["200"]["content"]


# ---------------------------------------------------------------------------
# A projection whose length the user chose
#
# Five years is the default and the floor, but the horizon is a slider now, so
# the workbook has to be built for the length the model actually ran rather
# than for the convention. The shape moves with it: the grid grows a column a
# year, the terminal value hangs off whichever year turned out to be last, and
# the PV sum spans exactly the columns that exist.
# ---------------------------------------------------------------------------

# The lengths a reader can actually choose. The horizon is lengthen-only
# now - ten years is the floor, because a shorter forecast only moves
# value into the perpetuity - so a grid at five years is a grid nothing
# can ask for. The point of these is that the sheet matches whatever
# length it was given, which holds as well going up as it did going down.
HORIZONS = [10, 12, 15, 18, 20]


@pytest.fixture(params=HORIZONS)
def horizon_case(request):
    years = request.param
    report = value_company(PROFITABLE, overrides={"projection_years": years})
    wb = load_workbook(BytesIO(E.workbook_bytes(report)))
    return years, report, wb["DCF Model"]


def test_the_grid_has_one_column_per_projected_year(horizon_case):
    years, report, sheet = horizon_case
    assert len(report.result.years) == years
    first, last = 3, 2 + years
    for col in range(first, last + 1):
        assert sheet.cell(row=E.R_PERIOD, column=col).value == col - 2
    # And stops there: the column past the last year is empty, so a longer
    # run's columns cannot be left behind by a shorter one.
    assert sheet.cell(row=E.R_PERIOD, column=last + 1).value in (None, "")


def test_every_projected_cell_is_live_at_any_length(horizon_case):
    years, _report, sheet = horizon_case
    rows = [E.R_REVENUE, E.R_EBIT, E.R_TAXES, E.R_NOPAT, E.R_DA_ADD,
            E.R_CAPEX_LESS, E.R_NWC_LESS, E.R_UFCF, E.R_DISCOUNT, E.R_PV_UFCF]
    for row in rows:
        for col in range(3, 2 + years + 1):
            assert formula(sheet, row, col).startswith("="), \
                f"row {row}, column {col} is not a formula at {years} years"


def test_the_terminal_value_hangs_off_the_final_projected_year(horizon_case):
    years, _report, sheet = horizon_case
    last = get_column_letter(2 + years)
    text = formula(sheet, E.R_TV)
    # The perpetuity is built from the final year's NOPAT, so moving the
    # horizon has to move which column it reads.
    assert f"{last}{E.R_NOPAT}*" in text, text
    assert formula(sheet, E.R_PV_TV) == f"=$B${E.R_TV}*{last}{E.R_DISCOUNT}"


def test_the_pv_sum_spans_exactly_the_columns_that_exist(horizon_case):
    years, _report, sheet = horizon_case
    last = get_column_letter(2 + years)
    assert formula(sheet, E.R_PV_SUM) == \
        f"=SUM(C{E.R_PV_UFCF}:{last}{E.R_PV_UFCF})"


def test_the_length_is_written_into_the_assumptions(horizon_case):
    years, _report, sheet = horizon_case
    assert sheet.cell(row=E.R_YEARS, column=2).value == years


# ---------------------------------------------------------------------------
# A faded growth path in the workbook
#
# With the fade off the file must be exactly what it always was - that is the
# first test here and the one that matters. With it on, each projected year
# has to compound off its own rate rather than a single shared cell, and the
# sheet has to say a fade is in effect so a reader is not left wondering why
# the growth assumption no longer drives anything.
# ---------------------------------------------------------------------------

FADE_ON = {"fade_enabled": 1, "fade_start_year": 2}


def test_year_one_reads_its_own_cell(sheet):
    assert formula(sheet, E.R_GROWTH_PCT, 3) == f"=$B${E.R_GROWTH_Y1}"


def test_years_two_to_five_read_theirs(sheet):
    for col in (4, 5, 6, 7):
        assert formula(sheet, E.R_GROWTH_PCT, col) == \
            f"=$B${E.R_GROWTH_Y25}", col


def test_years_six_onward_interpolate_to_the_terminal_rate(sheet, report):
    """And the last one reaches it exactly, so the handoff to the
    perpetuity has no step in it."""
    final = len(report.result.years)
    if final <= E.HOLD_UNTIL_YEAR:
        pytest.skip("this company's forecast has no decline phase")
    text = formula(sheet, E.R_GROWTH_PCT, 2 + final)
    assert f"$B${E.R_GROWTH_Y25}" in text
    assert f"$B${E.R_TERMINAL}" in text
    steps = final - E.HOLD_UNTIL_YEAR
    assert f"*{steps}/{steps}" in text, text


def test_the_growth_path_is_formulas_not_frozen_numbers(sheet, report):
    """The whole point of the file. A reader who moves either growth cell
    should see the path move with it."""
    for offset in range(len(report.result.years)):
        value = sheet.cell(row=E.R_GROWTH_PCT, column=3 + offset).value
        assert str(value).startswith("="), (offset, value)


def test_the_growth_cells_are_editable_inputs(sheet):
    for row in (E.R_GROWTH_Y1, E.R_GROWTH_Y25):
        cell = sheet.cell(row=row, column=2)
        assert "0000FF" in str(cell.font.color.rgb), row


def test_the_measured_trend_is_kept_beside_them(sheet):
    """It is what years two to five are derived from, and a reader
    comparing the two can see how far the model has moved from the
    company's own record."""
    assert "measured" in sheet.cell(row=E.R_GROWTH, column=1).value.lower()


def test_every_projection_row_is_a_formula(sheet, report):
    """Not one frozen number anywhere in the grid.

    This replaces a test that compared a faded workbook against an unfaded
    one, which no longer means anything: the decline is structural, so there
    is no second shape to compare against. What is worth holding is the
    thing that test was really protecting - that opening the file and
    changing an input recalculates everything below it.
    """
    for row in (E.R_REVENUE, E.R_GROWTH_PCT, E.R_EBIT, E.R_TAXES, E.R_NOPAT,
                E.R_DA_ADD, E.R_CAPEX_PCT, E.R_CAPEX_LESS, E.R_NWC_LESS,
                E.R_UFCF, E.R_DISCOUNT, E.R_PV_UFCF):
        for col in range(3, 3 + len(report.result.years)):
            text = formula(sheet, row, col)
            assert text.startswith("="), (row, col, text)


# ---------------------------------------------------------------------------
# The sheet and the engine have to agree
# ---------------------------------------------------------------------------
#
# Every other test in this file checks the SHAPE of a formula - that the
# Gordon denominator is there, that the terminal value hangs off the final
# column, that each year has a formula rather than a number. All of those
# stayed true while the sheet and the engine quietly diverged: the engine
# began charging for terminal growth and the sheet kept the old
# free-cash-flow form. The workbook's own answer was out by 7.6% on Nvidia,
# 21.4% on Coca-Cola and 59.2% on Amazon, and "Return on capital, long run"
# was an input cell nothing read.
#
# The only check that cannot drift is to work the sheet out.

def test_the_workbook_reaches_the_same_figure_the_app_printed(report, sheet):
    """Not approximately. The spreadsheet is the same model, written out."""
    worked_out = Sheet(sheet).at(E.R_INTRINSIC)
    # Not bit for bit: the glide rows write their fractions to six decimals
    # (=$B$15+($B$16-$B$15)*0.111111), so the two agree to about nine
    # significant figures. That is four orders of magnitude tighter than
    # the drift this test exists to catch, which was 7.6% on Nvidia.
    assert worked_out == pytest.approx(
        report.result.intrinsic_value_per_share, rel=1e-7)


def test_the_bridge_agrees_line_by_line(report, sheet):
    """So that a disagreement names the line it is on."""
    worked = Sheet(sheet)
    result = report.result
    for row, engine, what in (
        (E.R_PV_SUM, sum(y.pv_ufcf for y in result.years), "PV of the forecast"),
        (E.R_TV, result.terminal_value, "terminal value"),
        (E.R_PV_TV, result.pv_terminal_value, "PV of the terminal value"),
        (E.R_EV, result.enterprise_value, "enterprise value"),
        (E.R_EQUITY, result.equity_value, "equity value"),
    ):
        assert worked.at(row) == pytest.approx(engine, rel=1e-7), what


def test_moving_the_long_run_return_moves_the_answer(report, sheet):
    """An input cell nothing reads is decoration, and that is exactly what
    this one had become."""
    before = Sheet(sheet).at(E.R_INTRINSIC)
    sheet.cell(E.R_TERMINAL_ROIC, 2).value =         float(sheet.cell(E.R_TERMINAL_ROIC, 2).value) * 2
    after = Sheet(sheet).at(E.R_INTRINSIC)
    assert after > before, (before, after)


def test_every_per_year_column_works_out_too(report, sheet):
    """The columns are the argument; the bottom line is just their sum."""
    worked = Sheet(sheet)
    for i, year in enumerate(report.result.years):
        col = 3 + i
        assert worked.at(E.R_REVENUE, col) == pytest.approx(
            year.revenue, rel=1e-7), f"revenue, year {i + 1}"
        assert worked.at(E.R_UFCF, col) == pytest.approx(
            year.ufcf, rel=1e-7), f"free cash flow, year {i + 1}"
