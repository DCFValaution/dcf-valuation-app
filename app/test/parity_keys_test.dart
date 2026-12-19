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
import 'dart:math' as math;

import 'package:flutter_test/flutter_test.dart';

import 'package:dcf_app/dcf_engine.dart';
import 'package:dcf_app/valuation_api.dart';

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
      terminalReinvestment: true,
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

    test('and the reinvestment flag, stated rather than inferred', () {
      // This used to check for `terminal_roic`, because the engine read
      // that key's presence as the answer to a different question. The
      // backend now records `terminal_reinvestment` itself, so the thing
      // to pin is the flag. If it stops arriving, the engine reads absent
      // as off, turns the perpetuity back into the old formula, and every
      // figure moves. Better to fail here.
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
        final a = c['assumptions'] as Map<String, dynamic>;
        expect(
          a.keys,
          contains('terminal_reinvestment'),
          reason: '${c['label']} states whether the perpetuity reinvests',
        );
        expect(
          (a['terminal_reinvestment'] as num) != 0,
          isTrue,
          reason:
              '${c['label']}: every DCF the backend builds reinvests, so a '
              'fresh recording saying otherwise means the model changed',
        );
      }
    });

    test('the widget fixture reproduces too, not just the parity one', () {
      // Two fixtures record a backend response, and only one of them was
      // being checked. `method_cases.json` is what nearly every widget
      // test renders, and the preview runs the engine over it - so when it
      // went stale by one key the app previewed 220.10 against a recorded
      // 197.78 and no parity test could see it, because parity reads the
      // other file.
      //
      // Reproducing the recorded figure from the recorded assumptions is
      // the whole check: it fails if either the fixture or the engine
      // falls behind the model.
      final cases =
          jsonDecode(File('test/fixtures/method_cases.json').readAsStringSync())
              as List<dynamic>;
      // A refusal carries method "dcf" as well - it is a DCF that was
      // declined - so the discriminator is whether there is a valuation to
      // reproduce, not which model was chosen.
      final dcf = cases.cast<Map<String, dynamic>>().where((c) {
        final body = c['body'] as Map<String, dynamic>;
        return body['method'] == 'dcf' &&
            body['code'] == null &&
            body['base_year'] != null;
      });
      expect(dcf, isNotEmpty, reason: 'a DCF case is recorded');
      for (final c in dcf) {
        final body = c['body'] as Map<String, dynamic>;
        final parsed = ValuationSuccess.fromJson(body);
        expect(parsed.baseYear, isNotNull);
        final m = {
          for (final a in parsed.assumptions) a.name: a.value,
        };
        final ours = runDcf(parsed.baseYear!, DcfAssumptions.fromMap(m));
        final want = parsed.intrinsicValuePerShare;
        final scale = math.max(1.0, want.abs());
        expect(
          (ours.intrinsicValuePerShare - want).abs() / scale,
          lessThan(1e-9),
          reason:
              '${c['ticker']}: the engine makes ${ours.intrinsicValuePerShare} '
              'of the assumptions this fixture records, and the fixture '
              'records $want. Re-run tools/generate_method_fixtures.py.',
        );
      }
    });

    test('the frozen cases predate the flag, and must stay that way', () {
      // The November recordings carry neither key. That is not a gap to
      // fill: a backend that sent no flag built the perpetuity from the
      // last forecast year's cash flow, and the engine reads absence as
      // exactly that. Writing the flag into them by hand would change
      // which formula they are a recording of, and they would stop
      // reproducing - or worse, reproduce the wrong thing.
      final fixture =
          jsonDecode(
                File('test/fixtures/parity_cases.json').readAsStringSync(),
              )
              as Map<String, dynamic>;
      final frozen = (fixture['cases'] as List<dynamic>)
          .cast<Map<String, dynamic>>()
          .where((c) => c['frozen'] == true);
      expect(frozen, isNotEmpty, reason: 'the old branch is still covered');
      for (final c in frozen) {
        expect(
          (c['assumptions'] as Map<String, dynamic>).keys,
          isNot(contains('terminal_reinvestment')),
          reason: '${c['label']} is a recording of the older formula',
        );
      }
    });
  });
}
