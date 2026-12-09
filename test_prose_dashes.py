"""A spaced hyphen is not a dash.

WHAT THIS IS FOR
----------------
"Not the cost of running them - the cost of buying them" is a dash's job
done by a hyphen, and the glossary was full of it. The app's own glossary
has a rule test of its own; this is the backend half, over the prose the
API sends: caveats, clamp warnings, refusal reasons and peer exclusions.

HOW IT DECIDES WHAT IS PROSE
----------------------------
An f-string's braces come out first, then: a lowercase word, a space, a
hyphen, a space, then a lowercase word. That is a hyphen setting off a
clause. It is deliberately not the same thing as every " - " in the file:

  * `{capex_pct - da:.1%}` is arithmetic that happens to sit in an
    f-string. Two identifiers either side of a minus sign look exactly
    like two words either side of a dash, which is why the braces are
    removed before the pattern ever sees them - the first draft of this
    file relied on the operands not being words, and its own self-test
    proved that wrong.
  * "SENSITIVITY - intrinsic value per share" is a spreadsheet heading,
    where a hyphen is the convention. It is capitalised, so it is skipped.
  * `_normalise_industry` converts the provider's em dash INTO " - " on
    purpose, so the search endpoint's "Banks-Diversified" and the quote
    endpoint's "Banks - Diversified" compare equal. That is in ALLOWED.

Run with:  python -m pytest test_prose_dashes.py -v
"""

import ast
import io
import re

import pytest

# The modules whose string literals reach a reader as prose.
#
# Not here, and why: the four *_excel_export modules and the export
# section of analysis.py write a spreadsheet, not a note; api.py's strings
# are docstrings and OpenAPI field descriptions, which are read by
# developers; industry_betas.SIC_JUDGEMENTS documents mapping decisions
# and is imported by nothing.
MODULES = [
    "plain_language.py",
    "gate.py",
    "relative.py",
    "assumptions.py",
    "ddm_assumptions.py",
    "speculative_assumptions.py",
    "market_data.py",
    "analysis.py",
    "reinvestment.py",
]

PROSE = re.compile(r"[a-z]{2,} - [a-z]{2,}")
# An f-string replacement field, emptied before the pattern runs.
BRACED = re.compile(r"\{[^{}]*\}")


def _prose_hyphen(text: str) -> bool:
    """True where a hyphen is doing a dash's job in *text*."""
    return bool(PROSE.search(BRACED.sub("{}", text)))
LITERAL = re.compile('"[^"]*"' + "|'[^']*'")

# Justified exceptions, each with the reason it is one. Matched as a
# substring of the offending literal.
ALLOWED = [
    # Deliberately converts an em dash to " - " so two endpoints' spellings
    # of the same industry compare equal. Reversing it breaks peer matching.
    'replace("—", " - ")',
]


def _offenders(path: str) -> list[str]:
    hits = []
    for number, line in enumerate(io.open(path, encoding="utf-8"), 1):
        stripped = line.strip()
        # Comments and docstrings explain the code to whoever maintains it.
        if stripped.startswith("#") or '"""' in line:
            continue
        for match in LITERAL.finditer(line):
            text = match.group(0)
            if not _prose_hyphen(text):
                continue
            if any(allowed in text for allowed in ALLOWED):
                continue
            hits.append(f"{path}:{number}: {text}")
    return hits


@pytest.mark.parametrize("module", MODULES)
def test_no_clause_is_set_off_with_a_hyphen(module):
    offenders = _offenders(module)
    assert not offenders, (
        "use an em dash (—) to set off a clause:\n  "
        + "\n  ".join(offenders))


def test_the_rule_can_actually_fail():
    """A rule test that cannot fail is a comment.

    Written against a string built here rather than a real file, so this
    stays true whatever the modules above happen to contain.
    """
    assert _prose_hyphen("faster than a company can keep up - the forecast")
    assert not _prose_hyphen("{capex_pct - da:.1%}")
    assert not _prose_hyphen("the {capex_pct - da:.1%} gap is net investment")
    assert not _prose_hyphen("SENSITIVITY - intrinsic value per share")
    assert not _prose_hyphen("Shares outstanding - Diluted")
    # And the braces do not swallow the prose around them.
    assert _prose_hyphen("{whose} revenue grew {_pct(raw)} a year - faster than")


def test_the_dashes_that_replaced_them_are_really_there():
    """The other half: the rule above also passes on a file with no prose.

    These are four of the lines the December 2026 review named, read off
    the modules themselves, so a pass cannot come from the prose having
    been deleted instead of punctuated.
    """
    plain = io.open("plain_language.py", encoding="utf-8").read()
    assert "a year over the period used — faster" in plain
    assert "for year one instead — the most" in plain

    gate = io.open("gate.py", encoding="utf-8").read()
    assert "lifts the limit — it is free" in gate

    rel = io.open("relative.py", encoding="utf-8").read()
    assert "— too different in size to compare fairly" in rel


# ---------------------------------------------------------------------------
# A gap in our data is never a fact about the company
# ---------------------------------------------------------------------------
# The cost-of-debt label said "FY2024 to FY2026 report no interest expense"
# of a company whose own 10-K reports it in all three years. Nine more
# notes said the same kind of thing about the tax provision, capital
# spending, book value and the rest. The fix was to make us the subject of
# the sentence; this keeps it that way.
#
# Only phrasings where the FILER is the implied subject are banned. A note
# may still say a company reports no borrowings - market_data.py checks
# that the balance sheet named its debt lines first, which makes it a real
# finding - and edgar_data.py may say "not reported in any quarterly
# filing", because there the filings are the source.

BLAME = re.compile(
    r"(?:reported|reports|report) (?:no|zero) "
    r"(?:interest|tax|capital|operating|book|trailing|revenue|figure)"
    r"|(?:no|zero) (?:interest expense|tax figure|capital spending|"
    r"operating income|book value|trailing figure) "
    r"(?:is |was |)report"
    r"|(?:capital spending|operating income|interest expense) "
    r"not reported",
    re.IGNORECASE)

# Where a claim about the company is legitimate, and why. Matched as a
# substring of the literal.
BLAME_ALLOWED = {
    # Guarded by debt_was_reported(): the balance sheet named its debt
    # lines and they are nil. That is the company's own statement, and the
    # branch beside it handles the data simply being absent.
    "market_data.py": ["reports no borrowings"],
    # EDGAR is the filings. "Not in any filing" is a fact about them.
    "edgar_data.py": ["not reported in any quarterly filing"],
    # A revenue of zero is a real condition - pre-revenue biotech is
    # the case the gate exists for - and a MISSING revenue never
    # reaches analysis.py: fetch_valuation_inputs raises
    # DataUnavailableError first, with a message that names the
    # provider. So the figure is there and it is zero.
    "analysis.py": ["reported no revenue in its"],
}


def _docstring_lines(source: str) -> set[int]:
    """The 1-based line numbers every docstring in *source* occupies.

    A docstring may quote a wording this rule bans, which is how the next
    reader learns what was wrong with it. The dash rule skips only the
    line carrying the triple quote, so a docstring's body reads as code -
    which is why assumptions.py's record of the old cost-of-debt sentence
    tripped this one. ast knows where they really are.
    """
    spans: set[int] = set()
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef,
                                 ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = getattr(node, "body", [])
        if not body:
            continue
        first = body[0]
        if (isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)):
            spans.update(range(first.lineno, (first.end_lineno or
                                              first.lineno) + 1))
    return spans


def _blamers(path: str) -> list[str]:
    hits = []
    allowed = BLAME_ALLOWED.get(path, [])
    source = io.open(path, encoding="utf-8").read()
    skip = _docstring_lines(source)
    for number, line in enumerate(source.splitlines(), 1):
        if number in skip or line.strip().startswith("#"):
            continue
        for match in LITERAL.finditer(line):
            text = match.group(0)
            if any(ok in text for ok in allowed):
                continue
            found = BLAME.search(BRACED.sub("{}", text))
            if found:
                hits.append(f"{path}:{number}: {text}  <- {found.group(0)!r}")
    return hits


@pytest.mark.parametrize("module", MODULES + ["edgar_data.py"])
def test_no_note_blames_the_company_for_our_data_gap(module):
    hits = _blamers(module)
    assert not hits, (
        "these read as facts about the company. If the figure is in "
        "every filing of its kind, the gap is our provider's — say so:"
        + "".join("\n  " + h for h in hits))


def test_the_blame_rule_can_actually_fail():
    """The sentence it was written for, and the ones the audit found."""
    for bad in ("FY2024 to FY2026 report no interest expense",
                "no tax figure reported in 3 profitable year(s)",
                "no capital spending reported in 2 year(s)",
                "2 more reported no figure",
                "operating income not reported in any year",
                "(no trailing figure reported)"):
        assert BLAME.search(BRACED.sub("{}", bad)), \
            f"should have been caught: {bad!r}"

    for fine in ("our data source has no interest expense for FY2024",
                 "Apple reports no borrowings in either the latest quarter",
                 "no profitable year in the window",
                 "no usable revenue history; assumed nil",
                 "its book value is not positive"):
        assert not BLAME.search(BRACED.sub("{}", fine)), \
            f"should have passed: {fine!r}"


# ---------------------------------------------------------------------------
# The scanners themselves
# ---------------------------------------------------------------------------
# Everything above either tests a predicate directly or asserts that a
# real module has no offenders. A scanner hard-wired to find nothing
# satisfies all of it. These two give each one a file that does offend.

def _write(tmp_path, name: str, body: str) -> str:
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return str(path)


def test_the_dash_scanner_reports_an_offender_it_is_given(tmp_path):
    path = _write(tmp_path, "offends.py", 'NOTE = "the cost of running them'
                  ' - the money it keeps"' + chr(10))
    hits = _offenders(path)
    assert len(hits) == 1, hits
    assert "the cost of running them" in hits[0]

    # And it does not invent one.
    clean = _write(tmp_path, "clean.py",
                   'NOTE = "the cost of running them — the money"' + chr(10))
    assert _offenders(clean) == []


def test_the_blame_scanner_reports_an_offender_it_is_given(tmp_path):
    path = _write(tmp_path, "blames.py",
                  'NOTE = "FY2024 to FY2026 report no interest expense"' + chr(10))
    hits = _blamers(path)
    assert len(hits) == 1, hits
    assert "report no interest" in hits[0], "and says which phrase did it"

    clean = _write(tmp_path, "fine.py", 'NOTE = "our data source has no '
                   'interest expense for FY2024"' + chr(10))
    assert _blamers(clean) == []


def test_the_blame_scanner_still_skips_a_docstring_that_quotes_one(tmp_path):
    """The exemption that let assumptions.py keep its record of the old
    wording. Asserted here rather than only through that module, which
    could lose the docstring and take the coverage with it."""
    path = _write(tmp_path, "quoted.py",
                  'def f():' + chr(10) +
                  '    """It used to say "FY2024 to FY2026 report no '
                  'interest expense"."""' + chr(10) +
                  '    return 1' + chr(10))
    assert _blamers(path) == []
