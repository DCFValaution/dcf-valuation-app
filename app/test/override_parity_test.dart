// What a slider does, which the parity suite does not check.
//
// `dcf_engine_test.dart` takes an override, sends it to the backend,
// records the assumption set that comes back, and feeds that same set to
// this engine. Both sides start from the backend's own derived values and
// agree to the ninth decimal. They always will: it is the same numbers
// going into the same arithmetic twice.
//
// A slider does something else. The app holds the assumptions from the
// *previous* response, changes the one that was dragged, and runs the
// engine over the result. It cannot re-derive anything, because deriving
// needs the company's financials and all the app has is a response.
//
// That is fine until one assumption is derived from another. It is, and
// this is the file that says so with numbers: `terminal_roic` is halfway
// from the return a company earns now to its cost of capital, so moving
// WACC moves it too - at the backend. The preview leaves it where it was.
//
// Found on 19 December 2026 by the app's own correction notice, twenty
// minutes after the preview was turned on, on a live drag of MSFT's WACC:
// the preview showed $304.22 and the full calculation gave $307.24.

import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:flutter_test/flutter_test.dart';

import 'package:dcf_app/dcf_engine.dart';
import 'package:dcf_app/valuation_api.dart';

/// What the preview would show for a case: the assumptions the app was
/// holding, with the dragged one changed, run through the engine.
double previewValue(Map<String, dynamic> c) {
  final before = (c['assumptions_before'] as Map<String, dynamic>)
      .map((k, v) => MapEntry(k, (v as num).toDouble()));
  final overrides = (c['overrides'] as Map<String, dynamic>)
      .map((k, v) => MapEntry(k, (v as num).toDouble()));
  final base = BaseYearData.fromJson(c['base_year'] as Map<String, dynamic>);
  return runDcf(
    base,
    DcfAssumptions.fromMap({...before, ...overrides}),
  ).intrinsicValuePerShare;
}

double relativeGap(double a, double b) =>
    (a - b).abs() / math.max(1.0, b.abs());

void main() {
  late List<Map<String, dynamic>> cases;

  setUpAll(() {
    final f = File('test/fixtures/override_parity_cases.json');
    expect(f.existsSync(), isTrue,
        reason: 'Run tools/generate_override_parity_fixtures.py with the '
            'backend up.');
    cases = ((jsonDecode(f.readAsStringSync()) as Map<String, dynamic>)['cases']
            as List<dynamic>)
        .cast<Map<String, dynamic>>();
    expect(cases, isNotEmpty);
  });

  group('a dragged lever that derives nothing else', () {
    test('previews exactly', () {
      // Most sliders are like this, which is why the gap was easy to
      // miss: the preview is right far more often than it is wrong.
      final checked = <String>[];
      for (final c in cases) {
        if ((c['derived_that_moved'] as Map<String, dynamic>).isNotEmpty) {
          continue;
        }
        final want = (c['backend_value'] as num).toDouble();
        expect(
          relativeGap(previewValue(c), want),
          lessThan(1e-9),
          reason: '${c['label']}: nothing else moved at the backend, so the '
              'preview has no excuse',
        );
        checked.add(c['label'] as String);
      }
      expect(checked, isNotEmpty,
          reason: 'at least one recorded lever derives nothing else, or this '
              'test is checking nothing');
    });
  });

  group('a dragged lever that the backend derives something else from', () {
    test('cannot be previewed, and these are the numbers', () {
      // Not an aspiration. While this is true, kLocalEngineMatchesBackend
      // has to be false, and the test below enforces that.
      final diverging = cases.where(
        (c) => (c['derived_that_moved'] as Map<String, dynamic>).isNotEmpty,
      );
      expect(diverging, isNotEmpty,
          reason: 'the defect is recorded; if the backend stopped deriving '
              'one assumption from another this fixture would need '
              're-capturing and the preview could be reconsidered');

      for (final c in diverging) {
        final want = (c['backend_value'] as num).toDouble();
        final got = previewValue(c);
        expect(
          relativeGap(got, want),
          greaterThan(1e-6),
          reason: '${c['label']}: this case is recorded as one the preview '
              'gets wrong, and it did not. Re-capture the fixture; the '
              'model may have changed under it.',
        );
      }
    });

    test('and names which assumption the app could not re-derive', () {
      // So the next person reads a mechanism rather than a mismatch.
      final moved = <String>{};
      for (final c in cases) {
        moved.addAll((c['derived_that_moved'] as Map<String, dynamic>).keys);
      }
      expect(moved, contains('terminal_roic'),
          reason: 'halfway from the return earned now to the cost of '
              'capital, so WACC and the tax rate both move it');
    });
  });

  test('the preview stays off while any recorded case diverges', () {
    // The gate. Turning kLocalEngineMatchesBackend on again needs this
    // fixture to be green on every case, which needs the app to be able
    // to re-derive what the backend derives - or the backend to send the
    // re-derived set for a candidate override before the drag ends.
    // Neither exists today.
    final anyDiverges = cases.any(
      (c) =>
          relativeGap(previewValue(c), (c['backend_value'] as num).toDouble()) >
          1e-6,
    );
    if (anyDiverges) {
      expect(
        kLocalEngineMatchesBackend,
        isFalse,
        reason: 'A recorded drag previews a figure the backend then '
            'corrects, so the preview must stay off. See the constant in '
            'valuation_api.dart and PARKED.md.',
      );
    }
  });
}
