// The guard that was missing, and whose absence let the engine drift.
//
// `dcf_engine.dart` is a port of `dcf.py`. The parity suite checks that the
// two agree on recorded cases - but only on the cases, and only as recorded.
// When the backend grew a three-phase growth path and eight further
// assumptions, three things happened and none of them failed:
//
//   - the engine did not grow the fields, because nothing asked it to,
//   - the parity fixture was not re-captured, so it went on reproducing a
//     model the backend had stopped using,
//   - and the preview, which runs this engine on every drag frame, began
//     showing figures up to 72% away from what the release confirmed.
//
// The parity suite could not catch any of it. It compares arithmetic, and
// the arithmetic agreed - on inputs from 2026 that no longer described the
// model. What was needed was a check one level up: does this engine still
// know about every assumption the backend sends?
//
// That is what this file is. It fails the day the API adds a lever the Dart
// side cannot read, which is the day the preview would otherwise start
// quietly diverging again.

import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:dcf_app/dcf_engine.dart';

/// Every assumption name in the recorded parity cases.
Set<String> recordedAssumptionNames() {
  final fixture =
      jsonDecode(
            File('test/fixtures/parity_cases.json').readAsStringSync(),
          )
          as Map<String, dynamic>;
  final names = <String>{};
  for (final raw in fixture['cases'] as List<dynamic>) {
    final c = raw as Map<String, dynamic>;
    // Frozen cases are old recordings kept for a branch that cannot be
    // captured today. They are allowed to be missing newer keys; they are
    // not allowed to carry keys this engine has never heard of, so they
    // are read for this check like any other.
    names.addAll((c['assumptions'] as Map<String, dynamic>).keys);
  }
  return names;
}

void main() {
  group('the engine knows every assumption the backend sends', () {
    /// Names the engine reads, taken from the engine rather than listed
    /// here, so the two cannot drift apart in this file either.
    Set<String> enginesOwnNames() => const DcfAssumptions(
      revenueGrowth: 0.05,
      operatingMargin: 0.2,
      taxRate: 0.21,
      daPct: 0.03,
      capexPct: 0.03,
      capexTerminalPct: 0.03,
      nwcPct: 0.01,
      wacc: 0.09,
      terminalGrowth: 0.02,
      yearOneGrowth: 0.1,
      yearsTwoToFiveGrowth: 0.08,
      marginalTaxRate: 0.25,
      daTerminalPct: 0.02,
      terminalRoic: 0.15,
    ).toMap().keys.toSet();

    /// Sent by the backend, and deliberately not read by the engine.
    ///
    /// Each one needs a reason, because "the engine ignores it" is exactly
    /// the state this file exists to make visible.
    const notTheEngines = <String, String>{
      'equity_risk_premium':
          'an input to the discount rate, which arrives already computed '
              'as wacc; the engine does not rebuild the WACC',
      'risk_free_rate':
          'likewise an input to wacc, and to the terminal growth ceiling, '
              'both of which arrive computed',
    };

    test('every recorded name is read, or listed with a reason', () {
      final unread = recordedAssumptionNames()
          .difference(enginesOwnNames())
          .difference(notTheEngines.keys.toSet())
          .toList()
        ..sort();

      expect(
        unread,
        isEmpty,
        reason:
            'The backend is sending assumptions this engine does not read, '
            'so a slider preview would compute a different model from the '
            'one the release confirms. Either read them in dcf_engine.dart '
            'or add them to notTheEngines with the reason they are safe to '
            'ignore. Unread: $unread',
      );
    });

    test('the reasons stay attached to names still being sent', () {
      // An entry that no longer describes anything is a stale excuse, and
      // the next person would read it as current.
      final recorded = recordedAssumptionNames();
      for (final name in notTheEngines.keys) {
        expect(
          recorded,
          contains(name),
          reason:
              '$name is excused here but no longer sent; drop the entry '
              'rather than leaving a reason for something that is gone',
        );
      }
    });
  });

  group('the fixture is a current recording', () {
    test('it carries the staged growth the backend has run since Dec 2026', () {
      // The specific staleness that caused this: a fixture recorded before
      // three_phase_growth existed cannot fail on it, however wrong the
      // engine is. If this ever stops holding, the fixture has been rolled
      // back or regenerated against something that is not production.
      final names = recordedAssumptionNames();
      expect(names, contains('year_one_growth'));
      expect(names, contains('years_two_to_five_growth'));
      expect(names, contains('terminal_roic'));
    });

    test('and the reinvestment signal the engine infers from', () {
      // terminal_reinvestment is not sent as a lever - every DCF the
      // backend builds has it on - so the engine infers it from the
      // presence of terminal_roic. If that key stops arriving, the
      // inference silently turns the perpetuity back into the old formula
      // and every figure moves. Better to fail here.
      final fixture =
          jsonDecode(
                File('test/fixtures/parity_cases.json').readAsStringSync(),
              )
              as Map<String, dynamic>;
      final fresh = (fixture['cases'] as List<dynamic>)
          .cast<Map<String, dynamic>>()
          .where((c) => c['frozen'] != true);
      expect(fresh, isNotEmpty, reason: 'something was captured fresh');
      for (final c in fresh) {
        expect(
          (c['assumptions'] as Map<String, dynamic>).keys,
          contains('terminal_roic'),
          reason: '${c['label']} carries the signal the engine reads',
        );
      }
    });
  });
}
