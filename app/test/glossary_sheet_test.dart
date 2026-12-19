/// The whole entry has to be reachable, on the smallest screen anyone
/// reads this on, at the largest text they read it at.
///
/// WHAT WAS WRONG
/// --------------
/// The sheet took its content's full height and whatever did not fit was
/// cut off. The terminal value entry lost its last sentence - the one
/// saying when no figure is reported at all - and the WACC entry lost the
/// whole of "The maths". The scroll view inside it could not help:
/// without a maximum height it had no bound to scroll within.
///
/// It only showed on long entries, and only where there was least room,
/// which is the combination nobody photographs: a 320px phone at 200%
/// text turns three lines into nine.
library;

import 'package:dcf_app/glossary.dart';
import 'package:dcf_app/glossary_sheet.dart';
import 'package:dcf_app/theme.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// Every token the sheet might ask for, so nothing is measured short
/// because a value was missing.
const _values = {
  'wacc': '9.6%',
  'current_price': r'$346.85',
  'risk_free_rate': '5.1%',
  'equity_risk_premium': '4.4%',
  'beta': '1.04',
  'operating_margin': '31.0%',
  'projection_years': '15',
  'tv_share': '54.8%',
  'terminal_growth': '4.0%',
  'terminal_roic': '25.0%',
  'years_to_profitability': '6',
  'target_operating_margin': '10.0%',
  'speculative_wacc_floor': '10%',
};

/// The entry with the most words, found rather than named: the longest
/// one changes as entries are edited, and a test pinned to today's
/// longest would stop testing the worst case the moment one grew.
GlossaryEntry longestEntry() {
  final entries = kGlossary.values.toList()
    ..sort((a, b) {
      final al = a.definition.length +
          a.inThisApp.length +
          (a.maths?.length ?? 0);
      final bl = b.definition.length +
          b.inThisApp.length +
          (b.maths?.length ?? 0);
      return bl.compareTo(al);
    });
  return entries.first;
}

/// The last words of an entry, which are the ones that get cut off.
String lastWordsOf(GlossaryEntry e) {
  final text = e.maths ?? e.inThisApp;
  final filled = fillTokens(text, _values);
  final words = filled.trim().split(RegExp(r'\s+'));
  return words.sublist(words.length - 4).join(' ').replaceAll('.', '');
}

Future<void> openSheet(
  WidgetTester tester,
  String term, {
  required Size size,
  required double textScale,
  bool dark = false,
  String? provenance,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);

  await tester.pumpWidget(MaterialApp(
    theme: dark ? buildDarkTheme() : buildLightTheme(),
    builder: (context, child) => MediaQuery(
      data: MediaQuery.of(context)
          .copyWith(textScaler: TextScaler.linear(textScale)),
      child: child!,
    ),
    home: Scaffold(
      body: Builder(
        builder: (context) => Center(
          child: ElevatedButton(
            onPressed: () => showGlossarySheet(
              context,
              term,
              values: _values,
              provenance: provenance,
            ),
            child: const Text('open'),
          ),
        ),
      ),
    ),
  ));
  await tester.tap(find.text('open'));
  await tester.pumpAndSettle();
}

void main() {
  group('the whole entry is reachable', () {
    for (final (label, size, scale) in [
      ('a 320px phone', const Size(320, 640), 1.0),
      ('a 320px phone at 200% text', const Size(320, 640), 2.0),
      ('a tall phone at 200% text', const Size(390, 844), 2.0),
    ]) {
      testWidgets('the last line of the longest entry, on $label',
          (tester) async {
        final entry = longestEntry();
        await openSheet(tester, entry.term, size: size, textScale: scale);

        final tail = lastWordsOf(entry);
        // Scroll the sheet rather than asserting it happens to fit: the
        // point is that the reader CAN get there, not that they need not.
        await tester.dragUntilVisible(
          find.textContaining(tail, findRichText: true),
          find.byType(SingleChildScrollView),
          const Offset(0, -200),
        );
        await tester.pumpAndSettle();

        expect(find.textContaining(tail, findRichText: true), findsOneWidget,
            reason: '"${entry.term}" ends "$tail", which a reader on $label '
                'cannot reach');
      });
    }

    testWidgets('THE OVERFLOW BECOMES SCROLLABLE, NOT CUT OFF',
        (tester) async {
      // The assertion that actually catches it, and the three above did
      // not: `dragUntilVisible` finds a widget in the render tree
      // whether or not it is visually clipped, so all three passed with
      // the bug still in place.
      //
      // An unbounded sheet takes its content's full height, so from the
      // scroll view's point of view everything fits and there is nothing
      // to scroll - maxScrollExtent is zero while the last sentence sits
      // off the bottom of the screen. Bounded, the same content exceeds
      // the sheet and the remainder becomes scrollable.
      await openSheet(tester, longestEntry().term,
          size: const Size(320, 640), textScale: 2.0);

      final position = tester
          .state<ScrollableState>(find.byType(Scrollable).first)
          .position;
      expect(position.maxScrollExtent, greaterThan(0),
          reason: 'the longest entry at 200% text on a 320px phone does '
              'not scroll, which means the rest of it is off the screen '
              'rather than below the fold');
    });

    testWidgets('a short entry needs no scrolling at all', (tester) async {
      // The other half: the fix must not turn every sheet into a
      // full-height panel with a scrollbar on a two-sentence entry.
      await openSheet(tester, 'Implied upside / downside',
          size: const Size(390, 844), textScale: 1.0);

      final position = tester
          .state<ScrollableState>(find.byType(Scrollable).first)
          .position;
      expect(position.maxScrollExtent, 0,
          reason: 'a two-sentence entry should fit without scrolling');
    });

    testWidgets('A LONG ENTRY SHOWS THAT THERE IS MORE BELOW',
        (tester) async {
      // What was actually missing. The sheet always scrolled and the end
      // was always reachable - measured at 592 of 640 pixels on a small
      // phone at 200% text - but the last visible line sat flush against
      // the bottom edge, which reads as the end of the text rather than
      // the edge of a window onto it.
      await openSheet(tester, longestEntry().term,
          size: const Size(320, 640), textScale: 2.0);

      expect(find.byKey(const Key('glossary-more-below')), findsOneWidget,
          reason: 'nothing tells the reader the entry continues');
    });

    testWidgets('and stops saying so once the end is reached',
        (tester) async {
      await openSheet(tester, longestEntry().term,
          size: const Size(320, 640), textScale: 2.0);

      final position = tester
          .state<ScrollableState>(find.byType(Scrollable).first)
          .position;
      position.jumpTo(position.maxScrollExtent);
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('glossary-more-below')), findsNothing,
          reason: 'a fade over the last line of the last sentence is a '
              'decoration that lies');
    });

    testWidgets('a short entry never shows it at all', (tester) async {
      await openSheet(tester, 'Implied upside / downside',
          size: const Size(390, 844), textScale: 1.0);

      expect(find.byKey(const Key('glossary-more-below')), findsNothing);
    });

    testWidgets('a long entry shows a scrollbar', (tester) async {
      // For the web reader with a mouse, where there is no inertia to
      // discover the scroll by accident.
      await openSheet(tester, longestEntry().term,
          size: const Size(320, 640), textScale: 2.0);

      final bar = tester.widget<Scrollbar>(find.byType(Scrollbar));
      expect(bar.thumbVisibility, isTrue);
    });

    testWidgets('AND KEEPS IT AT THE END, WHERE THE FADE GOES',
        (tester) async {
      // The two answer different questions. The fade says "there is more
      // below you"; the scrollbar says "this entry is longer than the
      // sheet". Reaching the end settles the first and not the second,
      // and a bar that vanished there would make the reader wonder
      // whether they had lost their place.
      await openSheet(tester, longestEntry().term,
          size: const Size(320, 640), textScale: 2.0);
      final position = tester
          .state<ScrollableState>(find.byType(Scrollable).first)
          .position;
      position.jumpTo(position.maxScrollExtent);
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('glossary-more-below')), findsNothing);
      expect(tester.widget<Scrollbar>(find.byType(Scrollbar)).thumbVisibility,
          isTrue);
    });

    testWidgets('a short entry shows no scrollbar', (tester) async {
      await openSheet(tester, 'Implied upside / downside',
          size: const Size(390, 844), textScale: 1.0);

      expect(tester.widget<Scrollbar>(find.byType(Scrollbar)).thumbVisibility,
          isFalse);
    });

    testWidgets('the maths box is reachable, not just the prose',
        (tester) async {
      // It was the part that vanished on the WACC sheet, because it sits
      // last.
      await openSheet(tester, 'Weighted average cost of capital',
          size: const Size(320, 640), textScale: 2.0);

      await tester.dragUntilVisible(
        find.byKey(const Key('glossary-maths')),
        find.byType(SingleChildScrollView),
        const Offset(0, -200),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('glossary-maths')), findsOneWidget);
    });
  });

  group('with the provenance section, which makes every sheet longer', () {
    // The real one, as the backend writes it: the longest detail any
    // assumption carries, measured from the recordings. A sheet that
    // fits the short ones proves nothing about this.
    const longest =
        'Equity costs 9.68%, from the risk-free rate of 4.98% plus a beta '
        'of 1.07 × the equity risk premium of 4.41%. Debt costs 3.54% '
        'before tax and 2.66% after it. The company is funded 98.4% by '
        'equity and 1.6% by debt, so those two costs are blended in that '
        'proportion.';

    for (final (label, size, scale) in [
      ('a 320px phone', const Size(320, 640), 1.0),
      ('a 320px phone at 200% text', const Size(320, 640), 2.0),
      ('a tall phone at 200% text', const Size(390, 844), 2.0),
    ]) {
      testWidgets('the sentence is reachable on $label', (tester) async {
        final entry = longestEntry();
        await openSheet(
          tester,
          entry.term,
          size: size,
          textScale: scale,
          provenance: longest,
        );

        await tester.dragUntilVisible(
          find.byKey(const Key('glossary-provenance')),
          find.byType(SingleChildScrollView),
          const Offset(0, -80),
        );
        expect(
          find.byKey(const Key('glossary-provenance')),
          findsOneWidget,
        );
      });

      testWidgets('and nothing overflows on $label', (tester) async {
        await openSheet(
          tester,
          longestEntry().term,
          size: size,
          textScale: scale,
          provenance: longest,
        );
        // A RenderFlex overflow is reported through the error handler
        // rather than thrown, so a sheet can look fine in a passing test
        // while showing a black-and-yellow bar on a real phone.
        expect(tester.takeException(), isNull);
      });
    }

    testWidgets('the longest entry still ends where it ends', (tester) async {
      // The section is added, not substituted. The last line of the
      // entry itself has to survive the sheet getting longer.
      final entry = longestEntry();
      await openSheet(
        tester,
        entry.term,
        size: const Size(320, 640),
        textScale: 2.0,
        provenance: longest,
      );
      final tail = lastWordsOf(entry);
      await tester.dragUntilVisible(
        find.textContaining(tail, findRichText: true),
        find.byType(SingleChildScrollView),
        const Offset(0, -200),
      );
      await tester.pumpAndSettle();
      expect(
        find.textContaining(tail, findRichText: true),
        findsOneWidget,
        reason: 'the section is added below the entry, not in place of '
            'its last line',
      );
    });
  });
}
