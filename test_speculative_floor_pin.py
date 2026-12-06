"""The discount-rate floor is stated to a reader. Both sides have to agree.

The glossary entry behind "Discount rate" on the speculative screen says
the rate is "held to a minimum of 10%", and the 10% is filled from a Dart
constant because the floor never travels in an assumption the response
carries - there is nothing for the client to read it off.

So the figure exists twice: MIN_SPECULATIVE_WACC here, which is the one
that is actually enforced, and kSpeculativeWaccFloor in the app, which is
the one a reader is shown. Changing this one alone would leave the sheet
stating something untrue, with no symptom anywhere: the valuation would
be right and only the explanation of it would be wrong, which is the kind
of error nobody reports.

This reads the Dart source rather than restating the number, so it fails
on a change to EITHER side.
"""

import re
from pathlib import Path

import speculative_assumptions

GLOSSARY = Path(__file__).parent / "app" / "lib" / "glossary.dart"

_CONSTANT = re.compile(
    r"const\s+double\s+kSpeculativeWaccFloor\s*=\s*([0-9.]+)\s*;")


def _dart_floor() -> float:
    source = GLOSSARY.read_text(encoding="utf-8")
    found = _CONSTANT.search(source)
    assert found is not None, (
        f"kSpeculativeWaccFloor is gone from {GLOSSARY.name}. If the entry no "
        "longer quotes the floor, delete this test with it; if it was "
        "renamed, rename it here.")
    return float(found.group(1))


def test_the_app_shows_the_floor_the_backend_enforces():
    assert _dart_floor() == speculative_assumptions.MIN_SPECULATIVE_WACC, (
        "the speculative screen tells readers the discount rate is floored "
        f"at {_dart_floor():.0%}, but this backend floors it at "
        f"{speculative_assumptions.MIN_SPECULATIVE_WACC:.0%}")


def test_the_floor_is_a_whole_percentage():
    # The entry formats it with no decimal places, so a floor of 10.5%
    # would be shown to a reader as 10% or 11%.
    floor = speculative_assumptions.MIN_SPECULATIVE_WACC
    assert round(floor * 100, 6) == round(floor * 100), (
        "the glossary prints this floor with no decimals; a fractional one "
        "would be rounded in front of a reader")
