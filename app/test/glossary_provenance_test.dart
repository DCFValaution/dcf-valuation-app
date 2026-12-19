/// "Where this figure comes from" - the backend's own sentence, on the
/// phone.
///
/// The provenance detail already reached the API response and the
/// spreadsheet export. It did not reach the screen, so a reader was told
/// "Currently 4.2%" and never where 4.2% came from. The sentence that
/// names the Fed's projections, or the years a median was taken over,
/// existed the whole time; it was shown to people reading JSON.
///
/// THE RULE THESE TESTS EXIST FOR: the figures in a sheet and the
/// sentence explaining them come from ONE valuation response. The sheet
/// opens over a result that a slider can change, and a detail left
/// behind under a fresh number is the same defect that the local preview
/// was turned off to prevent - a figure on screen that nothing confirms.
library;

import 'dart:convert';
import 'dart:io';

import 'package:dcf_app/glossary_sheet.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/valuation_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

final List<dynamic> _cases =
    jsonDecode(File('test/fixtures/method_cases.json').readAsStringSync())
        as List<dynamic>;

ValuationSuccess successFor(String ticker) => ValuationSuccess.fromJson(
  _cases.cast<Map<String, dynamic>>().firstWhere(
        (c) => c['ticker'] == ticker,
      )['body']
      as Map<String, dynamic>,
);

/// The scope exactly as the app builds it, from one response.
Widget scoped(ValuationSuccess result, {required Widget child}) =>
    GlossaryValues(
      values: {for (final a in result.assumptions) a.name: '${a.value}'},
      details: {
        for (final a in result.assumptions)
          if (a.detail.trim().isNotEmpty) a.name: a.detail,
      },
      child: child,
    );

Widget app(Widget child) => MaterialApp(
  theme: buildDarkTheme(),
  home: Scaffold(body: Center(child: child)),
);

void main() {
  group('the sentence reaches the screen', () {
    testWidgets('an assumption row opens the sheet with its own detail', (
      tester,
    ) async {
      final result = successFor('AAPL');
      final wacc = result.assumptions.firstWhere((a) => a.name == 'wacc');
      expect(
        wacc.detail,
        isNotEmpty,
        reason: 'the recording carries what the backend sends',
      );

      await tester.pumpWidget(
        app(
          scoped(
            result,
            child: const GlossaryLabel(
              term: 'WACC (discount rate)',
              text: 'WACC',
              detailKey: 'wacc',
            ),
          ),
        ),
      );
      await tester.tap(find.byKey(const Key('glossary-tap-WACC (discount rate)')));
      await tester.pumpAndSettle();

      expect(find.text('Where this figure comes from'), findsOneWidget);
      expect(
        find.byKey(const Key('glossary-provenance')),
        findsOneWidget,
      );
      final shown = tester
          .widget<Text>(find.byKey(const Key('glossary-provenance')))
          .data;
      expect(
        shown,
        capitaliseProvenance(wacc.detail),
        reason: 'the backend wrote it; the app changes only the first letter',
      );
      expect(
        shown,
        wacc.detail,
        reason: 'and this one already opens with a capital, so nothing moved',
      );
    });

    testWidgets('a sentence written to follow a row opens with a capital', (
      tester,
    ) async {
      // Terminal growth is the case that made this worth doing: the
      // backend writes "held at long-run US nominal growth..." to read on
      // from the figure beside it, and under a heading of its own that
      // opened mid-sentence.
      final result = successFor('AAPL');
      final g = result.assumptions
          .firstWhere((a) => a.name == 'terminal_growth');
      expect(
        g.detail.isNotEmpty && g.detail[0] == g.detail[0].toLowerCase(),
        isTrue,
        reason: 'the recording still carries a lowercase opening, so this '
            'test is still exercising something',
      );

      await tester.pumpWidget(
        app(
          scoped(
            result,
            child: const GlossaryLabel(
              term: 'Terminal growth',
              text: 'Terminal growth',
              detailKey: 'terminal_growth',
            ),
          ),
        ),
      );
      await tester.tap(
        find.byKey(const Key('glossary-tap-Terminal growth')),
      );
      await tester.pumpAndSettle();

      final shown = tester
          .widget<Text>(find.byKey(const Key('glossary-provenance')))
          .data!;
      expect(shown[0], 'H', reason: 'capitalised for the heading above it');
      expect(
        shown.substring(1),
        g.detail.substring(1),
        reason: 'and nothing past the first letter was touched',
      );
    });

    test('capitalising leaves everything but the first letter alone', () {
      // A general-purpose sentence-caser would damage every one of these.
      expect(capitaliseProvenance('held at 4.2%'), 'Held at 4.2%');
      expect(
        capitaliseProvenance('CAPM: the risk-free rate'),
        'CAPM: the risk-free rate',
        reason: 'an acronym must not be lowered to fix the first letter',
      );
      expect(
        capitaliseProvenance('median of 3 years in USD, per Damodaran'),
        'Median of 3 years in USD, per Damodaran',
        reason: 'a currency code and a name keep their case',
      );
      expect(capitaliseProvenance('4.2% of revenue'), '4.2% of revenue',
          reason: 'a digit has no capital, and must not be dropped');
      expect(capitaliseProvenance(''), '');
      expect(capitaliseProvenance('   '), '');
      expect(capitaliseProvenance('  held at'), 'Held at',
          reason: 'leading space would otherwise hide the first letter');
    });

    testWidgets('and it sits below "In this app", not above it', (
      tester,
    ) async {
      await tester.pumpWidget(
        app(
          scoped(
            successFor('AAPL'),
            child: const GlossaryLabel(
              term: 'WACC (discount rate)',
              text: 'WACC',
              detailKey: 'wacc',
            ),
          ),
        ),
      );
      await tester.tap(find.byKey(const Key('glossary-tap-WACC (discount rate)')));
      await tester.pumpAndSettle();

      final inThisApp = tester
          .getTopLeft(find.byKey(const Key('glossary-in-this-app')))
          .dy;
      final provenance = tester
          .getTopLeft(find.byKey(const Key('glossary-provenance')))
          .dy;
      expect(
        provenance,
        greaterThan(inThisApp),
        reason: 'what the model does with the term first, then where this '
            "company's number came from",
      );
    });

    testWidgets('a term with no detail shows no section at all', (
      tester,
    ) async {
      // Not every term in the glossary is one of this valuation's
      // assumptions. An empty heading over nothing reads as a figure
      // whose source we lost, rather than a term nobody derived.
      await tester.pumpWidget(
        app(
          scoped(
            successFor('AAPL'),
            // A headline figure, not one of the assumption rows, so
            // it names no detail key.
            child: const GlossaryLabel(
              term: 'Intrinsic value per share',
              text: 'Intrinsic value',
            ),
          ),
        ),
      );
      await tester.tap(
        find.byKey(const Key('glossary-tap-Intrinsic value per share')),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('glossary-in-this-app')), findsOneWidget);
      expect(find.text('Where this figure comes from'), findsNothing);
      expect(find.byKey(const Key('glossary-provenance')), findsNothing);
    });

    testWidgets('a detail that is only whitespace shows nothing either', (
      tester,
    ) async {
      await tester.pumpWidget(
        app(
          GlossaryValues(
            values: const {'wacc': '9.5%'},
            details: const {'wacc': '   '},
            child: const GlossaryLabel(
              term: 'WACC (discount rate)',
              text: 'WACC',
              detailKey: 'wacc',
            ),
          ),
        ),
      );
      await tester.tap(find.byKey(const Key('glossary-tap-WACC (discount rate)')));
      await tester.pumpAndSettle();

      expect(find.text('Where this figure comes from'), findsNothing);
    });
  });

  group('one response, both halves', () {
    test('the scope carries the figures and the sentences together', () {
      // The structural guarantee. They are fields of one widget built
      // from one result, so there is no call site that could pair this
      // valuation's number with the last one's sentence.
      final result = successFor('AAPL');
      final scope = GlossaryValues(
        values: {for (final a in result.assumptions) a.name: '${a.value}'},
        details: {
          for (final a in result.assumptions)
            if (a.detail.trim().isNotEmpty) a.name: a.detail,
        },
        child: const SizedBox(),
      );

      for (final name in scope.details.keys) {
        expect(
          scope.values,
          contains(name),
          reason: '$name has a sentence but no figure, so they came from '
              'different places',
        );
      }
      expect(scope.details, isNotEmpty);
    });

    testWidgets('the label never takes a detail from its caller', (
      tester,
    ) async {
      // If GlossaryLabel accepted provenance directly, a screen could
      // hand it one from anywhere. It reads the scope instead, so a
      // label outside a scope shows no sentence rather than a wrong one.
      await tester.pumpWidget(
        app(const GlossaryLabel(
              term: 'WACC (discount rate)',
              text: 'WACC',
              detailKey: 'wacc',
            )),
      );
      await tester.tap(find.byKey(const Key('glossary-tap-WACC (discount rate)')));
      await tester.pumpAndSettle();

      expect(find.text('Where this figure comes from'), findsNothing);
    });

    testWidgets('a widget reading the details rebuilds when they change', (
      tester,
    ) async {
      // updateShouldNotify has to look at details, not only at values.
      //
      // Today the only reader is a tap callback, which reads the scope
      // as it stands and so cannot notice. That makes this easy to get
      // wrong and impossible to see: the figures and the sentences
      // usually move together, and the case where they do not - the same
      // numbers with newer wording, as when the Fed's projections go
      // stale and the source line gains a sentence - is exactly the one
      // nobody tries. So this registers a real dependency.
      // The child is built ONCE and the same instance is handed to every
      // scope, so its element is reused and nothing rebuilds it from
      // above. Rebuilding the whole tree with pumpWidget would not test
      // this: the Builder would run again because its parent did,
      // whatever updateShouldNotify returned. Mutation testing caught
      // that - returning a flat `false` passed the first version.
      await tester.pumpWidget(app(const _ScopeHarness()));
      expect(find.text('the older wording'), findsOneWidget);

      tester
          .state<_ScopeHarnessState>(find.byType(_ScopeHarness))
          .setDetail('the newer wording');
      await tester.pump();

      expect(find.text('the newer wording'), findsOneWidget);
      expect(find.text('the older wording'), findsNothing);
    });

    testWidgets('a second response replaces the first one\'s sentences', (
      tester,
    ) async {
      // updateShouldNotify has to see details change, not only values.
      // Without that a sheet opened after a slider moved would show the
      // new figure under the old working.
      Widget withDetail(String detail) => app(
        GlossaryValues(
          values: const {'wacc': '9.5%'},
          details: {'wacc': detail},
          child: const GlossaryLabel(
              term: 'WACC (discount rate)',
              text: 'WACC',
              detailKey: 'wacc',
            ),
        ),
      );

      await tester.pumpWidget(withDetail('the first response said this'));
      await tester.pumpWidget(withDetail('the second response says this'));
      await tester.tap(find.byKey(const Key('glossary-tap-WACC (discount rate)')));
      await tester.pumpAndSettle();

      // Through the helper, because this test is about which response the
      // sentence came from, not about how it is capitalised.
      expect(
        find.text(capitaliseProvenance('the second response says this')),
        findsOneWidget,
      );
      expect(
        find.text(capitaliseProvenance('the first response said this')),
        findsNothing,
      );
    });
  });
}

/// A scope whose details change while its child widget does not.
///
/// The child is created once, in a field, and the same instance is
/// passed on every rebuild. Flutter skips rebuilding a child it is
/// handed the identical widget for, so the only thing that can make the
/// Builder run again is the inherited dependency firing - which is
/// precisely what updateShouldNotify decides.
class _ScopeHarness extends StatefulWidget {
  const _ScopeHarness();

  @override
  State<_ScopeHarness> createState() => _ScopeHarnessState();
}

class _ScopeHarnessState extends State<_ScopeHarness> {
  String _detail = 'the older wording';

  // Built once, deliberately. A fresh Builder each rebuild would make
  // this harness prove nothing.
  late final Widget _child = Builder(
    builder: (context) =>
        Text(GlossaryValues.detailsOf(context)['wacc'] ?? ''),
  );

  void setDetail(String detail) => setState(() => _detail = detail);

  @override
  Widget build(BuildContext context) => GlossaryValues(
    // Unchanged across the swap, so only the details can trigger it.
    values: const {'wacc': '9.5%'},
    details: {'wacc': _detail},
    child: _child,
  );
}
