/// The forecast length, which is a control again.
///
/// It was a slider once, then became ten years for every company, and is
/// now an Advanced-panel control that can be LENGTHENED but not
/// shortened. The direction is the whole argument: a shorter forecast
/// only moves value into the perpetuity, which is the one part of the
/// model nobody can check, and it is the direction somebody reaches for
/// when they do not like the answer. Amazon measures $54.99 at five years
/// against $35.38 at ten.
///
/// Three things have to hold, and the last one is the one that nearly
/// shipped broken:
///
///   the control exists and is bounded 10..20
///   moving it reaches the backend as an override
///   a save carries it, and reopening applies it
///
/// The horizon is not one of the top-level slider specs, so every loop
/// that walks those specs skips it. `_activeOverrides` skipped it, which
/// meant the control changed nothing and saved nothing; `_applyPendingSave`
/// skipped it, which meant a save that carried one reopened at ten with
/// nothing said. It is the one override a reader cannot spot from the
/// figure alone - every other difference shows up on a slider in front of
/// them.
library;

import 'package:dcf_app/advanced_panel.dart';
import 'package:dcf_app/assumption_sliders.dart';
import 'package:dcf_app/saved_valuation.dart';
import 'package:dcf_app/theme.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

Widget _wrap(Widget child, {bool dark = false}) => MaterialApp(
      theme: dark ? buildDarkTheme() : buildLightTheme(),
      home: Scaffold(body: SingleChildScrollView(child: child)),
    );

void main() {
  group('the control', () {
    test('is bounded ten to twenty, in whole years', () {
      expect(kForecastHorizon.min, 10);
      expect(kForecastHorizon.max, 20);
      expect(kForecastHorizon.step, 1);
      expect(kForecastHorizon.isPercent, isFalse);
    });

    test('CANNOT BE SHORTENED, which is the point', () {
      // Not a range chosen for looks. The backend refuses anything below
      // ten, so a control that offered nine would be offering a request
      // that comes back as an error.
      expect(kForecastHorizon.min, 10,
          reason: 'a shorter forecast moves value into the perpetuity');
    });

    testWidgets('says nothing extra at the default', (tester) async {
      await tester.pumpWidget(_wrap(ForecastHorizonControl(
        years: 10,
        onChanged: (_) {},
      )));

      expect(find.byKey(const Key('horizon-note')), findsNothing,
          reason: 'a note on every valuation is noise');
    });

    testWidgets('explains which way the figure moves once changed',
        (tester) async {
      await tester.pumpWidget(_wrap(ForecastHorizonControl(
        years: 15,
        onChanged: (_) {},
      )));

      expect(find.byKey(const Key('horizon-note')), findsOneWidget);
      expect(find.textContaining('15-year forecast instead of the usual 10'),
          findsOneWidget);
      expect(find.textContaining('usually raises the figure'), findsOneWidget);
    });

    testWidgets('the speculative one says where the years go', (tester) async {
      // After profitability. The path TO profitability has its own length
      // and its own slider on the main screen.
      await tester.pumpWidget(_wrap(const ForecastHorizonControl(
        years: 12,
        onChanged: _ignore,
        speculative: true,
      )));

      expect(find.text('Forecast after profitability'), findsOneWidget);
      expect(find.textContaining('once the target margin is reached'),
          findsOneWidget);
    });

    testWidgets('the standard one does not', (tester) async {
      await tester.pumpWidget(_wrap(const ForecastHorizonControl(
        years: 12,
        onChanged: _ignore,
      )));

      expect(find.text('Forecast length'), findsOneWidget);
      expect(find.textContaining('after profitability'), findsNothing);
    });
  });

  group('the speculative panel', () {
    testWidgets('is shut when the screen opens', (tester) async {
      await tester.pumpWidget(_wrap(SpeculativeAdvancedPanel(
        expanded: false,
        onExpandedChanged: (_) {},
        projectionYears: 10,
        onProjectionYearsChanged: (_) {},
      )));

      expect(find.byKey(const Key('speculative-advanced-header')),
          findsOneWidget);
      expect(find.text('Forecast after profitability'), findsNothing);
    });

    testWidgets('opens to the one control that belongs there',
        (tester) async {
      // One control, and that is deliberate rather than unfinished. The
      // decline shape would collide with the path this model already has,
      // and the terminal return on capital is not reachable on this path
      // at all - see PARKED.md.
      await tester.pumpWidget(_wrap(SpeculativeAdvancedPanel(
        expanded: true,
        onExpandedChanged: (_) {},
        projectionYears: 10,
        onProjectionYearsChanged: (_) {},
      )));
      await tester.pumpAndSettle();

      expect(find.text('Forecast after profitability'), findsOneWidget);
      expect(find.textContaining('decline'), findsNothing);
      expect(find.textContaining('Reinvest'), findsNothing);
    });
  });

  group('a save', () {
    test('made under the current schema keeps its horizon', () {
      // The control is a choice. Reopening it at ten would silently change
      // the figure the reader saved.
      final loaded = migrate(
        {'projection_years': 15, 'revenue_growth': 0.08},
        kSchemaVersion,
      );

      expect(loaded.assumptions['projection_years'], 15);
      expect(loaded.notes.where((n) => n.field == 'Forecast length'),
          isEmpty);
    });

    test('MADE UNDER v1 OR v2 LOSES IT, AND IS TOLD SO', () {
      // Their horizon came from a rule that no longer exists - five years
      // or ten depending on growth, which made the shape of the model
      // depend on the figure being modelled. That is not a reader's
      // choice, so it is dropped rather than honoured.
      for (final version in [1, 2]) {
        final loaded = migrate(
          {'projection_years': 5, 'revenue_growth': 0.08},
          version,
        );

        expect(loaded.assumptions.containsKey('projection_years'), isFalse,
            reason: 'v$version');
        final note = loaded.notes
            .firstWhere((n) => n.field == 'Forecast length');
        expect(note.detail, contains('5-year forecast'));
        expect(note.detail, contains('unless you lengthen it yourself'),
            reason: 'the old note said the model uses ten for every '
                'company, which stopped being true when the control '
                'came back');
      }
    });

    test('an old save already at ten says nothing', () {
      final loaded = migrate(
        {'projection_years': 10, 'revenue_growth': 0.08},
        1,
      );
      expect(loaded.notes.where((n) => n.field == 'Forecast length'),
          isEmpty);
    });
  });
}

void _ignore(int _) {}
