// The gap parity cannot see: a field the engine reads and the app never
// sends it.
//
// `parity_keys_test.dart` checks the other direction - that the engine
// reads every assumption the backend sends. It reads the recorded
// fixture, and the fixture records the response's `assumptions` array,
// which holds numbers only. Two fields the engine reads are words, so
// they travel outside that array and no fixture can catch them:
//
//   growth_decline_pattern  - the shape of years six to ten
//   fade_pattern            - the shape of the older single-rate fade
//
// Both are settable in the Advanced panel. Both are sent to the backend
// from `_fadePattern`. Neither came back through `fromMap`, so the
// preview computed a straight line while the release confirmed a curve -
// for exactly the reader who had gone looking for the control.
//
// There is no fixture to assert against here, so this reads the source.

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:dcf_app/dcf_engine.dart';

/// The `DcfAssumptions.fromMap(` call the preview is built from.
String previewCallSite() {
  final text = File('lib/main.dart').readAsStringSync();
  final start = text.indexOf('DcfAssumptions.fromMap(');
  expect(start, isNot(-1),
      reason: 'the preview builds its assumptions somewhere in main.dart');
  // To the end of the statement, which is the first `);` after it.
  final end = text.indexOf(');', start);
  expect(end, isNot(-1));
  return text.substring(start, end + 2);
}

void main() {
  group('the patterns reach the engine', () {
    test('the preview passes both of them', () {
      final call = previewCallSite();
      expect(
        call,
        contains('growthDeclinePattern:'),
        reason: 'without it the preview fades in a straight line however '
            'the reader set the control',
      );
      expect(
        call,
        contains('fadePattern:'),
        reason: 'likewise for the older fade, which the panel also sets',
      );
    });

    test('and passes the screen\'s own choice, not a constant', () {
      final call = previewCallSite();
      expect(
        call,
        contains('growthDeclinePattern: _fadePattern'),
        reason: 'hard-coding linear here would pass the test above and '
            'change nothing',
      );
      expect(call, contains('fadePattern: _fadePattern'));
    });

    test('the field is load-bearing, so getting it wrong moves the figure',
        () {
      // The guard on the guard. If the shape made no difference to the
      // arithmetic, the tests above would be ceremony.
      const base = DcfAssumptions(
        revenueGrowth: 0.05,
        operatingMargin: 0.20,
        taxRate: 0.21,
        daPct: 0.03,
        capexPct: 0.03,
        nwcPct: 0.01,
        wacc: 0.09,
        terminalGrowth: 0.02,
        projectionYears: 10,
        yearOneGrowth: 0.12,
        yearsTwoToFiveGrowth: 0.09,
      );
      final straight = growthPath(base);
      final curved = growthPath(
        const DcfAssumptions(
          revenueGrowth: 0.05,
          operatingMargin: 0.20,
          taxRate: 0.21,
          daPct: 0.03,
          capexPct: 0.03,
          nwcPct: 0.01,
          wacc: 0.09,
          terminalGrowth: 0.02,
          projectionYears: 10,
          yearOneGrowth: 0.12,
          yearsTwoToFiveGrowth: 0.09,
          growthDeclinePattern: fadeExponential,
        ),
      );
      expect(straight, isNot(equals(curved)),
          reason: 'the decline shape changes the forecast, so passing the '
              'wrong one shows the wrong figure');
    });

    test('a round trip through copyWith keeps both', () {
      const a = DcfAssumptions(
        revenueGrowth: 0.05,
        operatingMargin: 0.20,
        taxRate: 0.21,
        daPct: 0.03,
        capexPct: 0.03,
        nwcPct: 0.01,
        wacc: 0.09,
        terminalGrowth: 0.02,
        growthDeclinePattern: fadeExponential,
        fadePattern: fadeExponential,
      );
      final moved = a.copyWith(const {'wacc': 0.10});
      expect(moved.growthDeclinePattern, fadeExponential);
      expect(moved.fadePattern, fadeExponential);
    });
  });
}
