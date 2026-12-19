"""The provenance details are read by people now, not only by the API.

They were written for the workbook and the API response, where a reader
is assumed to be technical and the string is a working note. The glossary
sheet now shows them on a phone, so the register has to change: no
`year(s)`, no code constants printed at a reader, no `x` where a
multiplication sign belongs.

These are guards, not style preferences. Each one here was found in a
string a reader could already reach.
"""

import re
from pathlib import Path

import pytest

from assumptions import count, long_run_growth_source


# The modules whose strings reach a reader through `detail`.
READER_FACING = [
    "assumptions.py",
    "roic.py",
    "speculative_assumptions.py",
    "analysis.py",
    "ddm_assumptions.py",
]


TRIPLE = ('"' * 3, "'" * 3)


def code_lines(name: str) -> list[tuple[int, str]]:
    """Every line of real code, numbered from 1.

    Comments and docstrings are skipped. Both are documentation, and the
    ones here necessarily quote the writing they warn against: a
    docstring that cannot name the parenthesised-plural form cannot
    explain why count() exists.

    The triple-quote tracking is deliberately simple. It does not
    understand a triple quote nested inside a string literal, which
    these files do not contain. If one ever appears, the scan reads the
    rest of the file as documentation and quietly stops catching
    anything, so the positive control below is what keeps it honest.
    """
    out = []
    in_doc = False
    for i, line in enumerate(Path(name).read_text(encoding="utf-8").splitlines(), 1):
        marks = sum(line.count(mark) for mark in TRIPLE)
        if in_doc:
            if marks:
                in_doc = False
            continue
        if line.lstrip().startswith("#"):
            continue
        if marks == 1:
            in_doc = True
            continue
        if marks >= 2:
            # Opens and closes on one line: a one-line docstring.
            continue
        out.append((i, line))
    return out


class TestCount:
    def test_one_is_singular(self):
        assert count(1, "year") == "1 year"

    def test_more_than_one_is_plural(self):
        assert count(3, "year") == "3 years"

    def test_none_is_plural_too(self):
        # "0 years" is what English does, and the alternative - "0 year" -
        # is the same defect as "year(s)" wearing a different coat.
        assert count(0, "year") == "0 years"

    def test_a_phrase_pluralises_on_its_last_word(self):
        assert count(1, "profitable year") == "1 profitable year"
        assert count(2, "profitable year") == "2 profitable years"

    def test_an_irregular_plural_can_be_given(self):
        assert count(1, "company", "companies") == "1 company"
        assert count(4, "company", "companies") == "4 companies"


class TestNoDeveloperWritingReachesAReader:
    @pytest.mark.parametrize("name", READER_FACING)
    def test_nothing_says_year_s(self, name):
        found = [n for n, line in code_lines(name) if "year(s)" in line]
        assert not found, (
            f"{name} lines {found} still say 'year(s)'. Use count(n, 'year'), "
            "which these strings now need because they are on screen."
        )

    @pytest.mark.parametrize("name", READER_FACING)
    def test_the_scan_actually_reads_the_file(self, name):
        # The positive control, and it has to exercise code_lines itself.
        # Asserting that a sample string contains "year(s)" proves nothing
        # about the scan: a code_lines that returns [] passes every test
        # above while catching nothing. Mutation testing found exactly
        # that, so this pins a line the file really has.
        lines = code_lines(name)
        assert len(lines) > 100, f"{name} has more code than this"
        assert any("def " in line for _, line in lines), (
            "the scan is skipping real code, so the guards above are vacuous"
        )

    def test_the_scan_skips_documentation_but_not_code(self):
        # count()'s own docstring names the form it exists to replace.
        # If that line were scanned, the guard could only pass by making
        # the explanation unwriteable.
        lines = code_lines("assumptions.py")
        assert not any("is the mark of a string" in line for _, line in lines)
        assert any("def count(" in line for _, line in lines)

    @pytest.mark.parametrize("name", READER_FACING)
    def test_no_bounds_tuple_is_printed_at_a_reader(self, name):
        # "clamped to [3, 15]" and "clamped to [3%, 12%]" both printed a
        # bounds constant in interval notation. The opening "[{" is the
        # tell: prose does not start a bracket with an interpolation.
        offenders = [
            n for n, line in code_lines(name)
            if '"' in line and "[{" in line.split('"', 1)[1]
        ]
        assert not offenders, (
            f"{name} lines {offenders} print a bounds pair at a reader; "
            "say the range in words"
        )

    def test_that_pattern_matches_the_ones_that_were_there(self):
        both = [
            'f"; {raw} year(s) clamped to [{B[0]}, {B[1]}]"',
            'f"raw {g:.1%} clamped to [{C[0]:.0%}, {C[1]:.0%}]"',
        ]
        for line in both:
            assert "[{" in line.split('"', 1)[1]
        assert "[{" not in 'f"held inside that range"'.split('"', 1)[1]

    def test_the_wacc_build_up_multiplies_with_a_sign_not_an_x(self):
        text = Path("assumptions.py").read_text(encoding="utf-8")
        assert "beta of {beta:.3g} × the equity risk premium" in text
        assert "{beta:.3g}x{erp" not in text, (
            "a lowercase x between two numbers reads as a variable"
        )

    def test_the_wacc_build_up_says_the_weights_in_words(self):
        text = Path("assumptions.py").read_text(encoding="utf-8")
        assert "funded " in text and "by equity and" in text
        assert "E / " not in text.split("def _ratio_series")[0], (
            "'98.4%E / 1.6%D' is a notation, not a sentence"
        )


class TestNoConstantNameIsShownToAReader:
    """A reader cannot "see DDM_HIGH_GROWTH_YEARS"; they have no files.

    Found in the dividend model's own forecast-length row, which told a
    reader to go and look at a Python constant. It had been there since
    the row existed, and read as an answer because it was followed by a
    word that looked like one.
    """

    # A SHOUTING_NAME of two or more words, which prose does not contain
    # and a constant always is.
    SHOUTED = re.compile(r"[A-Z][A-Z0-9]*_[A-Z0-9_]+")

    @pytest.mark.parametrize("name", READER_FACING)
    def test_no_detail_string_names_one(self, name):
        offenders = []
        for n, line in code_lines(name):
            # Only inside the string literals a reader sees, not in the
            # code that reads the constants themselves.
            for quoted in re.findall(r'"([^"]*)"', line):
                # Drop the interpolations first. `{MAX_HIGH_GROWTH_YEARS}`
                # reaches a reader as "15"; it is the name sitting in the
                # literal text, outside any braces, that reaches them as
                # itself.
                literal = re.sub(r"\{[^}]*\}", "", quoted)
                if self.SHOUTED.search(literal):
                    offenders.append((n, quoted))
        assert not offenders, (
            f"{name} shows a constant's name to a reader: {offenders}"
        )

    def test_the_pattern_matches_a_real_one(self):
        # Positive control: the exact string that was being shipped.
        assert self.SHOUTED.search("see DDM_HIGH_GROWTH_YEARS")
        assert not self.SHOUTED.search("the long-run rate")


class TestTheFedIsNamedAsItNamesItself:
    def test_not_by_the_acronym_of_its_report(self):
        text = long_run_growth_source()
        assert "the Fed's long-run projections" in text
        assert "SEP" not in text, (
            "SEP is the name of the publication, not of the thing a reader "
            "is being told"
        )

    def test_the_two_halves_still_add_up(self):
        # Kept here as well as in test_terminal_growth_ceiling because this
        # file is where the wording is guarded, and the wording quotes the
        # arithmetic.
        from assumptions import LONG_RUN_NOMINAL_GROWTH

        halves = re.findall(r"(\d+\.\d+)%", long_run_growth_source())
        assert len(halves) >= 2
        total = sum(float(h) for h in halves[:2]) / 100
        assert total == pytest.approx(LONG_RUN_NOMINAL_GROWTH, abs=1e-9)
