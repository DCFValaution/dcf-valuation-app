/// The wording review of December 2026, pinned.
///
/// Six of the ten items on that list were about what a sentence says
/// rather than what it computes, and a sentence has no test unless
/// somebody writes one. Each group here names the line that was wrong and
/// what it now says.
library;

import 'package:dcf_app/assumption_sliders.dart';
import 'package:dcf_app/formatting.dart';
import 'package:dcf_app/glossary.dart';
import 'package:dcf_app/valuation_api.dart';
import 'package:flutter_test/flutter_test.dart';

Assumption _clamped({
  double value = 0.25,
  double? limit = 0.25,
  double? raw = 0.288,
  bool isPercent = true,
  String source = 'derived (clamped)',
}) => Assumption(
  name: 'terminal_roic',
  value: value,
  source: source,
  detail: 'halfway from the 48.2% it earns now to its 9.6% cost of '
      'capital, capped at 25%',
  isPercent: isPercent,
  limit: limit,
  raw: raw,
);

void main() {
  // -----------------------------------------------------------------
  // Item 6: "derived (clamped)" -> "derived (capped at 25%)"
  // -----------------------------------------------------------------
  group('a clamped source names the bound', () {
    test('a ceiling is said as a cap, with the figure', () {
      // WHAT THE READER SAW. "derived (clamped)" sat on the slider
      // beside a terminal return on capital the model had quietly held
      // to 25%, and said neither the number nor which direction it was
      // held from. "Clamped" is the word for what the code did.
      expect(_clamped().sourceLabel, 'derived (capped at 25%)');
    });

    test('a bound that bit from below is a floor, not a cap', () {
      // APPLE'S NET WORKING CAPITAL. Measured at -28.7% of revenue and
      // held UP to -10%, and the backend's `why` says "range" for that
      // exactly as it does for a ceiling. A label built from `why` called
      // it "capped at -10%", which is a second wrong answer in place of a
      // vague one.
      expect(
        _clamped(value: -0.10, limit: -0.10, raw: -0.287).sourceLabel,
        'derived (floored at -10%)',
      );
      // The speculative screen's discount rate is the other case: 7.2%
      // measured, held up to the 10% this model will not go below.
      expect(
        _clamped(value: 0.10, limit: 0.10, raw: 0.072).sourceLabel,
        'derived (floored at 10%)',
      );
    });

    test('a bound that bit from above is a cap', () {
      expect(
        _clamped(value: 0.25, limit: 0.25, raw: 0.288).sourceLabel,
        'derived (capped at 25%)',
      );
      expect(
        _clamped(value: 0.15, limit: 0.15, raw: 0.481).sourceLabel,
        'derived (capped at 15%)',
      );
    });

    test('with no raw figure there is no direction to claim', () {
      // Older recordings, and the few clamps that do not write the raw
      // figure into their detail, leave nothing to compare. The bound is
      // still worth saying; which way it bit is not worth guessing.
      expect(
        _clamped(value: 0.25, limit: 0.25, raw: null).sourceLabel,
        'derived (capped at 25%)',
      );
    });

    test('a figure that was not clamped is left exactly as it came', () {
      // The label is a presentation of one source value, not a rewrite
      // of the vocabulary: "derived", "published", "override" and
      // "derived (industry)" all pass through untouched.
      for (final source in const [
        'derived',
        'published',
        'override',
        'default',
        'derived (industry)',
      ]) {
        expect(_clamped(source: source, limit: null).sourceLabel, source);
      }
    });

    test('a clamped figure with no bound sent falls back to the token', () {
      // Honest rather than invented. An older backend, or a clamp that
      // did not record where it clamped to, leaves the app with nothing
      // to name - and "capped at 0%" would be a claim about the company.
      expect(_clamped(limit: null).sourceLabel, 'derived (clamped)');
    });

    test('a bound that is not a percentage is not printed as one', () {
      // Projection years is the case: a count, clamped to 20.
      expect(
        _clamped(value: 20, limit: 20, raw: 26, isPercent: false).sourceLabel,
        'derived (capped at 20.00)',
      );
    });

    test('a bound on a source that was not clamped changes nothing', () {
      // The guard is on the TOKEN, not merely on the bound being there.
      // An override carries the value the reader typed and nothing was
      // held anywhere, so relabelling it would be an invention; and a
      // future source that happens to record a bound must not be
      // silently rewritten as a clamp.
      expect(
        _clamped(source: 'override', limit: 0.25, raw: 0.4).sourceLabel,
        'override',
      );
      expect(
        _clamped(source: 'derived (industry)', limit: 0.25, raw: 0.4)
            .sourceLabel,
        'derived (industry)',
      );
    });

    test('the bound comes off the wire', () {
      final a = Assumption.fromJson(const {
        'name': 'terminal_roic',
        'value': 0.25,
        'source': 'derived (clamped)',
        'detail': 'capped at 25%',
        'is_percent': true,
        'limit': 0.25,
        'raw': 0.288,
      });

      expect(a.limit, 0.25);
      expect(a.raw, 0.288);
      expect(a.sourceLabel, 'derived (capped at 25%)');
    });
  });

  group('a policy limit loses its trailing zeros', () {
    test('a round cap reads round', () {
      // "capped at 25.00%" claims a precision a policy does not have.
      expect(percentTrim(0.25), '25%');
      expect(percentTrim(0.40), '40%');
      expect(percentTrim(0.10), '10%');
      expect(percentTrim(1.00), '100%');
    });

    test('and a cap that is not round keeps the digits it needs', () {
      // Rounding to whole points would misstate the one limit that is
      // not a round number, which is the worse failure of the two.
      expect(percentTrim(0.125), '12.5%');
      expect(percentTrim(0.0725), '7.25%');
      expect(percentTrim(-0.40), '-40%');
    });
  });

  group('the help text under a slider', () {
    test('explains the terminal return without algebra', () {
      // "Growth costs g ÷ this in reinvestment" is the formula written
      // out with one symbol left as a symbol, which is the one form of
      // explanation that helps nobody: a reader who knows what g is did
      // not need the sentence, and a reader who does not has been handed
      // algebra in a help string.
      final spec = kAdjustable.firstWhere((s) => s.name == 'terminal_roic');

      expect(spec.help, contains('puts back into the business'));
      expect(spec.help, isNot(contains('÷')));
      expect(spec.help, isNot(contains(' g ')));
    });
  });

  // -----------------------------------------------------------------
  // Item 9: the capex glide note, in plain words
  // -----------------------------------------------------------------
  group('the capex glide note', () {
    test('says what happens after the forecast, not "the perpetuity"', () {
      // "The perpetuity beyond that assumes the lower rate, not this one"
      // asks the reader to know what a perpetuity is and which of two
      // rates is the lower, in a note whose whole job is to stop them
      // misreading the number directly above it.
      final note = capexGlideNote(start: 0.339, anchor: 0.051, years: 10)!;

      expect(note, contains('After the forecast, the long-run figure'));
      expect(note, isNot(contains('perpetuity')));
    });

    test('names the direction the glide actually runs', () {
      expect(capexGlideNote(start: 0.339, anchor: 0.051, years: 10),
          contains('glides down to 5.10%'));
      expect(capexGlideNote(start: 0.020, anchor: 0.051, years: 10),
          contains('glides up to 5.10%'));
    });

    test('and names the forecast length the reader set', () {
      // Not the ten every company used to get.
      expect(capexGlideNote(start: 0.339, anchor: 0.051, years: 15),
          contains('by year 15'));
    });

    test('nothing is said where the glide is not a fact about the company', () {
      // Within half a percentage point the fade is invisible in the
      // figures it produces, so the note would be noise.
      expect(capexGlideNote(start: 0.050, anchor: 0.0504, years: 10), isNull);
      expect(capexGlideNote(start: 0.050, anchor: 0.056, years: 10),
          isNotNull);
    });
  });

  // -----------------------------------------------------------------
  // Item 10: a spaced hyphen is not a dash
  // -----------------------------------------------------------------
  group('the glossary uses dashes, not hyphens', () {
    test('no entry sets off a clause with a spaced hyphen', () {
      // "Not the cost of running them - the cost of buying them" is a
      // dash's job done by a hyphen, and at this size the difference is
      // the difference between a typeset sentence and a plain-text one.
      final offenders = <String>[];
      for (final entry in kGlossary.values) {
        for (final text in [
          entry.term,
          entry.definition,
          entry.inThisApp,
          entry.maths ?? '',
          entry.seeAlso ?? '',
          entry.source,
        ]) {
          if (text.contains(' - ')) {
            offenders.add('${entry.term}: $text');
          }
        }
      }

      expect(offenders, isEmpty,
          reason: 'use an em dash (—) to set off a clause');
    });

    test('the three the review named now read as dashes', () {
      // Named so a blanket pass that silently skipped them would still
      // fail, rather than the rule above passing on an empty glossary.
      final all = kGlossary.values
          .map((e) => '${e.definition} ${e.inThisApp}')
          .join(' ');

      expect(all, contains('running them — the cost'));
      expect(all, contains('final year — lighter'));
      expect(all, contains('business — the money'));
    });
  });
}
