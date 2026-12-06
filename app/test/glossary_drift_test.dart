/// The glossary is a claim about the code. These check it still is.
///
/// A glossary rots in a way most text does not. Every entry asserts
/// something about how the model works, and the model changes: the
/// forecast was ten years for every company and is now a control; the
/// return on capital was computed two ways and is now one; the refusal
/// spoke in percentages and now speaks in multiples. Each of those
/// silently falsified a sentence a reader would be shown as fact.
///
/// Prose cannot be type-checked, so these test the four things that can
/// be: that every term on screen has an entry, that every entry is
/// reachable from the screen, that every token an entry asks for is one
/// the app supplies, and that no entry leaks an identifier at a reader.
library;

import 'package:dcf_app/assumption_sliders.dart';
import 'package:dcf_app/glossary.dart';
import 'package:flutter_test/flutter_test.dart';

/// Every token the app fills in - READ FROM THE BUILDER THAT FILLS THEM,
/// not from a list written beside it.
///
/// It was a hand-written constant, and a hand-written constant is a claim
/// about the code rather than a reading of it. `speculative_wacc_floor`
/// sat in that list while nothing anywhere supplied it, so the one test
/// meant to catch an unfillable token was asserting that token was fine.
final Set<String> kSuppliedTokens =
    glossaryValuesFor(const {}, currentPrice: 1, tvShare: 1).keys.toSet();

final _token = RegExp(r'\{(\w+)\}');

/// Identifiers: anything a reader would recognise as code rather than
/// English. Checked against the fields a reader is SHOWN, never
/// `source`, which exists to carry exactly these.
final _identifier = RegExp(
  r'\b\w+\.(py|dart)\b'          // file names
  r'|\b[a-z]+_[a-z_]+\b'         // snake_case
  r'|\b[a-z]+[A-Z]\w*\b'         // camelCase
  r'|\(\)',                      // function calls
);

void main() {
  group('1. every term on screen has an entry', () {
    // The slider specs are the screen's own list of what it shows, so
    // this cannot drift out of step with a label being renamed.
    final labelled = <String>[
      for (final s in kAdjustable) s.label,
      for (final s in kSpeculativeAdjustable) s.label,
      kForecastHorizon.label,
    ];

    test('EVERY slider label resolves to an entry', () {
      // All of them, not a chosen few. A label renamed in the UI - and
      // they have been, more than once - breaks the tap silently, and
      // the only thing that notices is this.
      for (final label in labelled) {
        expect(glossaryFor(label), isNotNull,
            reason: '"$label" is on screen and explains nothing. Add an '
                'entry, or an alias to the one it means.');
      }
    });

    test('no alias points at a term that does not exist', () {
      for (final entry in kGlossaryAliases.entries) {
        expect(kGlossary.containsKey(entry.value), isTrue,
            reason: '"${entry.key}" is aliased to "${entry.value}", which '
                'is not an entry');
      }
    });

    test('the headline terms are all there', () {
      for (final term in [
        'Intrinsic value per share',
        'Market price',
        'Discount rate',
        'Weighted average cost of capital',
        // By the name a reader looks it up under, which the alias
        // resolves - the screen calls it "Value after the forecast".
        'Terminal value',
        'Return on invested capital',
        'Sensitivity',
        'Forecast length',
      ]) {
        // glossaryFor, not containsKey: a term renamed on screen and
        // kept as an alias is still there, and this test is about the
        // reader finding it, not about which key it is filed under.
        expect(glossaryFor(term), isNotNull, reason: term);
      }
    });
  });

  group('2. every entry is reachable', () {
    test('no entry is keyed to a term nothing shows', () {
      // An entry nobody can open is an entry nobody maintains. This is
      // the weaker direction of the same invariant: it cannot see every
      // string in the UI, so it checks the keys are at least well-formed
      // labels rather than leftovers.
      for (final key in kGlossary.keys) {
        expect(kGlossary[key]!.term, key,
            reason: 'the entry under "$key" calls itself '
                '"${kGlossary[key]!.term}"');
        expect(key.trim(), key, reason: '"$key" has stray whitespace');
        expect(key, isNot(contains('_')),
            reason: '"$key" looks like an identifier, not a label');
      }
    });
  });

  group('3. every token is one the app supplies', () {
    test('no entry asks for a value nothing fills', () {
      for (final entry in kGlossary.values) {
        for (final text in [entry.inThisApp, entry.maths ?? '']) {
          for (final m in _token.allMatches(text)) {
            expect(kSuppliedTokens, contains(m.group(1)),
                reason: '"${entry.term}" asks for {${m.group(1)}}, which '
                    'nothing supplies - a reader would be shown the braces');
          }
        }
      }
    });

    test('a token left unfilled survives rather than vanishing', () {
      // A visible {terminal_roic} is obviously broken and gets fixed. A
      // sentence with a hole in it reads as finished prose that happens
      // to say nothing.
      expect(fillTokens('rate of {wacc} today', const {}),
          'rate of {wacc} today');
      expect(fillTokens('rate of {wacc} today', const {'wacc': '9.6%'}),
          'rate of 9.6% today');
      expect(fillTokens('rate of {wacc} today', const {'wacc': ''}),
          'rate of {wacc} today',
          reason: 'an empty value is a missing value');
    });
  });

  group('4. no entry speaks in code', () {
    test('the shown fields carry no identifiers', () {
      for (final entry in kGlossary.values) {
        for (final field in [
          entry.definition,
          entry.inThisApp,
          entry.maths ?? '',
        ]) {
          // Tokens are the one exception: they are replaced before a
          // reader sees them.
          final prose = field.replaceAll(_token, 'VALUE');
          final hit = _identifier.firstMatch(prose);
          expect(hit, isNull,
              reason: '"${entry.term}" shows "${hit?.group(0)}" to a reader');
        }
      }
    });

    test('but source does, because that is what it is for', () {
      // The opposite assertion, so a well-meaning cleanup that strips
      // identifiers out of `source` fails loudly. Without it the drift
      // tests lose the one field that says where to look.
      final anyHasFile = kGlossary.values
          .any((e) => RegExp(r'\.(py|dart)').hasMatch(e.source));
      expect(anyHasFile, isTrue,
          reason: 'source is where a claim was checked; it is never shown');
    });

    test('nothing tells the reader about the project', () {
      // "This used to be computed two ways" belongs in a commit message.
      for (final entry in kGlossary.values) {
        for (final field in [entry.definition, entry.inThisApp]) {
          for (final banned in [
            'used to',
            'previously',
            'we changed',
            'bug',
            'fixed',
            'TODO',
          ]) {
            expect(field.toLowerCase(), isNot(contains(banned)),
                reason: '"${entry.term}" tells the reader about the '
                    'project rather than the model');
          }
        }
      }
    });
  });
}
