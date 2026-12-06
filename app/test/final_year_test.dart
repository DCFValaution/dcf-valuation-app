/// Prose that names the forecast's last year has to name the real one.
///
/// WHAT WAS WRONG
/// --------------
/// Three strings said "year 10" because the forecast was ten years for
/// every company when they were written. It is a control now, 10 to 20,
/// and at fifteen all three sat directly below an Advanced panel saying
/// the glide "reach[es] it exactly at year 15" - and contradicted it on
/// the same screen, in smaller type, which is the worst way to disagree
/// with yourself.
///
///   Growth, years 2-5      "declining to the terminal rate by year 10"
///   Tax rate, long run     "the rate the effective rate converges to by
///                           year 10"
///   Depreciation, year 10  the LABEL, which no substitution can fix
///
/// The first two take the forecast's own length. The third was renamed:
/// "final year" is true at every length, and the old label is kept as a
/// glossary alias so a save or a link written against it still resolves.
library;

import 'package:dcf_app/assumption_sliders.dart';
import 'package:dcf_app/glossary.dart';
import 'package:dcf_app/theme.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// Every spec the panel shows, with a value for each so nothing is
/// skipped for want of one.
Map<String, double> _valuesFor(List<AdjustableAssumption> specs) => {
      for (final s in specs) s.name: (s.min + s.max) / 2,
    };

Future<void> pumpPanel(WidgetTester tester, {int? finalYear}) async {
  tester.view.physicalSize = const Size(500, 3000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);

  await tester.pumpWidget(MaterialApp(
    theme: buildLightTheme(),
    home: Scaffold(
      body: SingleChildScrollView(
        child: AssumptionSliders(
          derived: _valuesFor(kAdjustable),
          current: _valuesFor(kAdjustable),
          sources: {for (final s in kAdjustable) s.name: 'derived'},
          busy: false,
          onChanged: (_, _) {},
          onChangeEnd: () {},
          onReset: () {},
          statusLine: const SizedBox.shrink(),
          finalYear: finalYear ?? 10,
        ),
      ),
    ),
  ));
  await tester.pumpAndSettle();
}

void main() {
  group('the help text follows the forecast', () {
    testWidgets('AT FIFTEEN YEARS, NOTHING SAYS TEN', (tester) async {
      await pumpPanel(tester, finalYear: 15);

      expect(find.textContaining('by year 15'), findsNWidgets(2),
          reason: 'the growth glide and the tax rate both name the last '
              'forecast year, and both should say fifteen');
      expect(find.textContaining('by year 10'), findsNothing,
          reason: 'a row still saying ten contradicts the Advanced panel '
              'directly above it, which says the glide reaches the '
              'terminal rate at year fifteen');
    });

    testWidgets('at the default it still reads ten', (tester) async {
      // The other half: substitution must not turn an unchanged forecast
      // into prose that looks edited.
      await pumpPanel(tester);

      expect(find.textContaining('by year 10'), findsNWidgets(2));
      expect(find.textContaining('by year 15'), findsNothing);
    });

    testWidgets('NO ROW EVER SHOWS THE RAW TOKEN', (tester) async {
      // The failure mode the glossary had: a sentence with a brace in it
      // in front of a reader. One substitution point, and this is what
      // says it was reached.
      for (final years in [10, 15, 20]) {
        await pumpPanel(tester, finalYear: years);
        final shown = tester
            .widgetList<Text>(find.byType(Text))
            .map((t) => t.data ?? '')
            .join('\n');
        expect(shown, isNot(contains('{')),
            reason: 'a help text reached a reader unsubstituted at '
                '$years years');
      }
    });
  });

  group('the renamed row', () {
    test('is labelled for any forecast length', () {
      final spec = kAdjustable.firstWhere((s) => s.name == 'da_terminal_pct');
      expect(spec.label, 'Depreciation, final year');
      expect(spec.label, isNot(contains('10')),
          reason: 'a label cannot be substituted, so it must not name a '
              'year at all');
    });

    test('and the old label still opens its entry', () {
      // A save, a screenshot or a link written against the old name has
      // to keep working; an alias costs one line and the alternative is
      // a dead mark.
      expect(glossaryFor('Depreciation, final year'), isNotNull);
      expect(glossaryFor('Depreciation, year 10'), isNotNull);
      expect(glossaryFor('Depreciation, year 10'),
          same(glossaryFor('Depreciation, final year')));
    });
  });

  group('the token itself', () {
    test('is only ever used where it can be substituted', () {
      // `{final_year}` is resolved by AssumptionSliders alone. A spec
      // carrying it that some other widget renders would print the
      // braces, so the only specs allowed to use it are the ones that
      // panel shows.
      final elsewhere = [
        ...kSpeculativeAdjustable,
        ...kDdmAdjustable,
        kForecastHorizon,
      ].where((s) => s.help.contains('{final_year}'));

      expect(elsewhere, isEmpty,
          reason: '${elsewhere.map((s) => s.label).join(', ')} '
              'use the token outside the panel that fills it');
    });
  });
}
