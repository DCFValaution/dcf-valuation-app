/// The sheet a mark opens has to be about the words the mark is next to.
///
/// WHAT WAS WRONG
/// --------------
/// Reported from a real phone: the ⓘ on "Capital expenditure" and the one
/// on "Depreciation, final year" both opened a sheet titled
/// "Reinvestment", which never uses either word. A reader who taps a mark
/// beside "Capital expenditure" is asking what capital expenditure is; a
/// sheet about a different idea at a different level reads as the app
/// having answered a question nobody asked. Two more were the same shape:
/// "WACC (discount rate)" opened an entry that said neither WACC nor
/// discount rate, and "Shape of the glide" opened one that said neither
/// shape nor glide.
///
/// THE RULE
/// --------
/// Every word of a label, bar the function words, appears somewhere in
/// the entry it opens - its title, its definition, its "In this app", or
/// its maths. Not a style rule: it is the cheapest check that the sheet
/// is about the thing the reader pointed at.
///
/// MEASURED BY RENDERING, like reachability, and for the same reason. The
/// pairs are not all written down anywhere: a slider row's term comes
/// from its spec, the method badge's from which model ran, an eyebrow's
/// from a field. Reading the source finds the labels that are easy to
/// find. Rendering finds the ones a reader can actually reach.
library;

import 'package:dcf_app/glossary.dart';
import 'package:dcf_app/glossary_sheet.dart';
import 'package:flutter_test/flutter_test.dart';

import 'glossary_reachability_test.dart' show walkEveryScreen;

/// Words that carry no meaning of their own, so a label is not held to
/// them. Deliberately short: every word NOT in here is one a reader would
/// expect the sheet to be about.
final Set<String> _functionWords = _words(
  'the a an of and or to in on for is it its with what how as at by from '
  'that this be are was were not no than then so one two per each any all '
  'your you way',
);

Set<String> _words(String text) =>
    RegExp('[a-z]+').allMatches(text.toLowerCase()).map((m) => m[0]!).toSet();

/// Labels whose words are deliberately absent from the entry they open,
/// each with the reason. EMPTY IS THE GOAL. A name here is a reader being
/// shown a sheet that does not use their words, and the reason has to be
/// better than "it reads well".
const Map<String, String> kWordingExceptions = {};

/// Every (what the label says, which entry it opens) pair on screen.
Map<String, String> _pairsNow(WidgetTester tester) {
  final out = <String, String>{};
  for (final label
      in tester.widgetList<GlossaryLabel>(find.byType(GlossaryLabel))) {
    if (glossaryFor(label.term) == null) continue;
    final key = kGlossary.containsKey(label.term)
        ? label.term
        : kGlossaryAliases[label.term]!;
    // The visible text, which is what the reader's question is made of -
    // not the key, which is the answer's filing.
    out[label.text ?? label.term] = key;
  }
  return out;
}

/// Everything a reader is shown in the sheet, as one blob of words.
String _prose(GlossaryEntry entry) =>
    '${entry.term} ${entry.definition} ${entry.inThisApp} ${entry.maths ?? ''}';

void main() {
  testWidgets('EVERY MARK OPENS A SHEET THAT USES ITS OWN WORDS',
      (tester) async {
    final pairs = <String, String>{};
    await walkEveryScreen(tester, (t) => pairs.addAll(_pairsNow(t)));

    // The walk has to have found something, or this passes by finding
    // nothing - which is how the reachability test was once green for
    // the wrong reason.
    expect(pairs.length, greaterThan(20),
        reason: 'only ${pairs.length} marks were reached, so most of the '
            'app is not being checked');

    final broken = <String>[];
    pairs.forEach((shown, key) {
      if (kWordingExceptions.containsKey(shown)) return;
      final missing = _words(shown)
          .difference(_functionWords)
          .difference(_words(_prose(kGlossary[key]!)));
      if (missing.isNotEmpty) {
        broken.add('"$shown" opens "$key", which never says '
            '${missing.map((w) => '"$w"').join(', ')}');
      }
    });

    expect(broken, isEmpty,
        reason: 'a reader tapped these words and got a sheet about '
            'something else:\n  ${broken.join('\n  ')}');
  });

  testWidgets('and the title of the sheet is the term, not the label',
      (tester) async {
    // The label may be shorter or louder than the term - "Years" under a
    // heading that says which years, an eyebrow in capitals - but what
    // opens has to be titled with the full term, because that is the
    // thing a reader will look up again later.
    final pairs = <String, String>{};
    await walkEveryScreen(tester, (t) => pairs.addAll(_pairsNow(t)));

    for (final key in pairs.values.toSet()) {
      expect(kGlossary[key]!.term, key,
          reason: 'the entry filed under "$key" is titled '
              '"${kGlossary[key]!.term}", so the sheet a reader opens is '
              'named something other than the entry they reached');
    }
  });

  group('the exception list cannot rot', () {
    test('every name on it is a label that really fails the rule', () {
      // An exception for a label that now passes is a licence nobody
      // needs, and it would hide the next real failure of that label.
      for (final shown in kWordingExceptions.keys) {
        final key = kGlossary.containsKey(shown)
            ? shown
            : kGlossaryAliases[shown];
        expect(key, isNotNull,
            reason: '"$shown" is not a label that opens anything');
        final missing = _words(shown)
            .difference(_functionWords)
            .difference(_words(_prose(kGlossary[key]!)));
        expect(missing, isNotEmpty,
            reason: '"$shown" passes the rule now, so take it off the list');
      }
    });

    test('every exception gives a reason somebody can argue with', () {
      for (final entry in kWordingExceptions.entries) {
        expect(entry.value.trim().length, greaterThan(40),
            reason: '"${entry.key}" needs a reason, not a word');
      }
    });
  });
  group('the alias map cannot contradict the glossary', () {
    test('no alias shadows a real entry of the same name', () {
      // `glossaryFor` reads `kGlossary[label]` before it reads the
      // aliases, so an alias whose key is also an entry key is dead: the
      // entry always wins. Dead is not harmless. "Capital expenditure"
      // was an alias pointing at Reinvestment, and when it got its own
      // entry the alias stayed behind, saying in the source that the one
      // thing points at the other while the app does something else. The
      // next person to read that line would believe it.
      final shadowed =
          kGlossaryAliases.keys.where(kGlossary.containsKey).toList();
      expect(shadowed, isEmpty,
          reason: '${shadowed.join(', ')} - each of these is both an entry '
              'and an alias, and the alias can never be reached');
    });
  });
}
