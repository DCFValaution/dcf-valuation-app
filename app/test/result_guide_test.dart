// The first-run guide to reading a valuation.
//
// It explains the result, not the app: getting started is already covered
// by the empty state, which has the feature rows and the TRY chips. What
// nothing covered was the moment a number first appears beside a price, a
// terminal-value bar, a WACC build-up and a row of sliders.
//
// Three things it must not do, each of which has its own test below:
//   - cost anybody a valuation (guests get three),
//   - appear over a refusal, where "how to read this" explains the wrong
//     thing,
//   - appear in the 167 widget tests that inject no state, which would
//     change what every one of them is looking at.

import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:dcf_app/main.dart';
import 'package:dcf_app/result_guide.dart';
import 'package:dcf_app/valuation_api.dart';

Map<String, dynamic> _case(String ticker) {
  final cases = (jsonDecode(
    File('test/fixtures/method_cases.json').readAsStringSync(),
  ) as List).cast<Map<String, dynamic>>();
  return cases.firstWhere((c) => c['ticker'] == ticker)['body']
      as Map<String, dynamic>;
}

ValuationApi _api(Map<String, dynamic> body, {String ticker = 'AAPL'}) {
  return ValuationApi(
    baseUrl: 'http://test',
    client: MockClient(
      (r) async => r.url.path == '/valuation/$ticker'
          ? http.Response(jsonEncode(body), 200)
          : http.Response('{"status":"ok","query":"","results":[]}', 200),
    ),
  );
}

Future<void> _value(WidgetTester tester, String ticker) async {
  await tester.enterText(find.byType(TextField), ticker);
  await tester.tap(find.widgetWithText(FilledButton, 'Value'));
  await tester.pump();
  await tester.pump();
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('it appears above the first valuation', (tester) async {
    final guide = FakeResultGuideState();
    await tester.pumpWidget(
      DcfApp(api: _api(_case('AAPL')), resultGuide: guide),
    );
    await tester.pumpAndSettle();

    // Not before: there is nothing to read yet.
    expect(find.byKey(const Key('result-guide')), findsNothing);

    await _value(tester, 'AAPL');
    expect(find.byKey(const Key('result-guide')), findsOneWidget);
  });

  testWidgets('dismissing it hides it and records the choice',
      (tester) async {
    final guide = FakeResultGuideState();
    await tester.pumpWidget(
      DcfApp(api: _api(_case('AAPL')), resultGuide: guide),
    );
    await tester.pumpAndSettle();
    await _value(tester, 'AAPL');

    await tester.ensureVisible(find.byKey(const Key('result-guide-dismiss')));
    await tester.tap(find.byKey(const Key('result-guide-dismiss')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('result-guide')), findsNothing);
    expect(guide.marks, 1, reason: 'the choice must outlive the session');
  });

  testWidgets('a reader who already dismissed it never sees it',
      (tester) async {
    final guide = FakeResultGuideState(dismissed: true);
    await tester.pumpWidget(
      DcfApp(api: _api(_case('AAPL')), resultGuide: guide),
    );
    await tester.pumpAndSettle();
    await _value(tester, 'AAPL');

    expect(find.byKey(const Key('result-guide')), findsNothing);
    expect(guide.marks, 0);
  });

  testWidgets('no injected state means no card at all', (tester) async {
    // The rule that keeps it out of every other widget test, and the
    // reason DcfApp.welcome works the same way.
    await tester.pumpWidget(DcfApp(api: _api(_case('AAPL'))));
    await tester.pumpAndSettle();
    await _value(tester, 'AAPL');

    expect(find.byType(ResultGuide), findsNothing);
  });

  testWidgets('it does not appear over a refusal', (tester) async {
    // "How to read this" above a card explaining why there is nothing to
    // read is an answer to a question nobody asked.
    final refusal = {
      'status': 'not_suitable',
      'ticker': 'XYZ',
      'reason': 'terminal_value_dominates',
      'message': 'Most of this valuation comes from the terminal value.',
    };
    final guide = FakeResultGuideState();
    await tester.pumpWidget(DcfApp(
      api: ValuationApi(
        baseUrl: 'http://test',
        client: MockClient((r) async => r.url.path == '/valuation/XYZ'
            ? http.Response(jsonEncode(refusal), 200)
            : http.Response('{"status":"ok","query":"","results":[]}', 200)),
      ),
      resultGuide: guide,
    ));
    await tester.pumpAndSettle();
    await _value(tester, 'XYZ');

    expect(find.byKey(const Key('result-guide')), findsNothing);
  });

  testWidgets('it can be re-opened after being dismissed', (tester) async {
    // Dismissing is final, so without a way back the only route to it
    // would be reinstalling the app.
    final guide = FakeResultGuideState(dismissed: true);
    await tester.pumpWidget(
      DcfApp(api: _api(_case('AAPL')), resultGuide: guide),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.byKey(const Key('empty-how-to-read')));
    await tester.tap(find.byKey(const Key('empty-how-to-read')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('result-guide-sheet')), findsOneWidget);
    // The sheet has nothing to dismiss - closing it is the way out.
    expect(find.byKey(const Key('result-guide-dismiss')), findsNothing);
  });

  testWidgets('the way back is there before anyone has dismissed anything',
      (tester) async {
    await tester.pumpWidget(DcfApp(api: _api(_case('AAPL'))));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('empty-how-to-read')), findsOneWidget);
  });

  testWidgets('showing it costs no valuation', (tester) async {
    // Guests get three. A walkthrough that valued a company to
    // demonstrate one would have spent a third of the allowance on
    // teaching.
    var valuations = 0;
    final guide = FakeResultGuideState();
    await tester.pumpWidget(DcfApp(
      api: ValuationApi(
        baseUrl: 'http://test',
        client: MockClient((r) async {
          if (r.url.path.startsWith('/valuation/')) valuations++;
          return r.url.path.startsWith('/valuation/')
              ? http.Response(jsonEncode(_case('AAPL')), 200)
              : http.Response('{"status":"ok","query":"","results":[]}', 200);
        }),
      ),
      resultGuide: guide,
    ));
    await tester.pumpAndSettle();
    expect(valuations, 0, reason: 'the card alone must value nothing');

    await tester.tap(find.byKey(const Key('empty-how-to-read')));
    await tester.pumpAndSettle();
    expect(valuations, 0, reason: 're-opening it must value nothing either');
  });

  group('the stored flag', () {
    // Storage can be unavailable: a private window, blocked site data, a
    // platform channel that is not ready yet.
    test('an unreadable store shows the card rather than hiding it',
        () async {
      // One card too many is recoverable. A first valuation with nothing
      // explaining it is the thing this exists to prevent.
      final state = ResultGuideState(prefs: ThrowingPrefs());
      expect(await state.dismissed(), isFalse);
    });

    test('a write that fails does not throw at the caller', () async {
      // The card is already gone by the time this runs; making the
      // reader see an error about storage would be telling them about a
      // problem that is not theirs.
      final state = ResultGuideState(prefs: ThrowingPrefs());
      await state.markDismissed();
    });
  });

  test('there are four points and each says something', () {
    expect(resultGuidePoints.length, 4);
    for (final (_, title, detail) in resultGuidePoints) {
      expect(title.trim(), isNotEmpty);
      expect(detail.trim(), isNotEmpty);
      expect(detail.trim().length, greaterThan(40),
          reason: 'a point too short to explain anything is decoration');
    }
  });
}

/// A store that is there and does not work, which is the case the wrapping
/// in ResultGuideState exists for.
class ThrowingPrefs implements SharedPreferencesAsync {
  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('storage unavailable');
}
