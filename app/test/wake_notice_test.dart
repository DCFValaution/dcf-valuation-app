// What a reader is told while a sleeping server wakes up.
//
// Measured on production, one sample each: a free instance that has been
// idle takes 37.4 seconds to its first byte on /health - an endpoint that
// touches nothing upstream, so that is pure process boot. Warm, the same
// call is 0.27s and a valuation is 2.7-3.6s. A first valuation after a
// quiet spell is therefore about 40 seconds, which is what "up to a
// minute" is covering, conservatively.
//
// TWO CAUSES, ONE SYMPTOM. A cold start and a rate-limited peer fetch
// both look like "slow". The Relative tab prices up to six companies
// against a source that throttles, so several seconds there is NORMAL and
// blaming the server would be wrong most of the time - which is why its
// notice said what it said. But when nothing has answered yet this
// session, the cold start is the better explanation and the reader is
// owed the one that is true.

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:dcf_app/relative_controller.dart';
import 'package:dcf_app/relative_view.dart';
import 'package:dcf_app/ticker_search.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/valuation_api.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

/// A backend that accepts the request and answers long after these tests
/// have finished looking, so the view stays in its loading state. Copied
/// in spirit from loading_centred_test.dart, which measures the same
/// screen.
const _answersAfter = Duration(seconds: 90);

ValuationApi _never() => ValuationApi(
      baseUrl: 'http://test',
      client: MockClient((_) async {
        await Future<void>.delayed(_answersAfter);
        return http.Response('{}', 500);
      }),
    );

/// The view in its loading state, with the request still in flight.
///
/// `drain` must be called before the test ends: flutter_test fails a test
/// that leaves a timer pending, and the deliberately slow backend is one.
Future<RelativeController> _loading(
  WidgetTester tester, {
  required bool serverAwake,
  required Duration waitFor,
}) async {
  final controller = RelativeController(api: _never(), ticker: 'MSFT');
  controller.open();
  addTearDown(controller.dispose);
  await tester.pumpWidget(MaterialApp(
    theme: buildLightTheme(),
    home: Scaffold(
      body: RelativeView(
        controller: controller,
        peerSearch: TickerSearchController(
          fetch: (_) async => const SearchResults([]),
        ),
        serverAwake: serverAwake,
      ),
    ),
  ));
  await tester.pump();
  expect(controller.loading, isTrue,
      reason: 'the view is not loading, so nothing here is being measured');
  await tester.pump(waitFor);
  return controller;
}

/// Let the request land, so nothing is left in flight.
Future<void> drain(WidgetTester tester) async {
  await tester.pump(_answersAfter);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('a woken server gets the rate-limit explanation',
      (tester) async {
    await _loading(tester,
        serverAwake: true, waitFor: const Duration(seconds: 9));

    expect(find.byKey(const Key('relative-slow-notice')), findsOneWidget);
    expect(find.byKey(const Key('relative-waking-notice')), findsNothing);
    await drain(tester);
  });

  testWidgets('a server that has not answered gets the cold-start one',
      (tester) async {
    await _loading(tester,
        serverAwake: false, waitFor: const Duration(seconds: 5));

    expect(find.byKey(const Key('relative-waking-notice')), findsOneWidget);
    expect(find.byKey(const Key('relative-slow-notice')), findsNothing);
    expect(find.textContaining('up to a minute'), findsOneWidget);
    await drain(tester);
  });

  testWidgets('at five seconds a warm server says nothing yet',
      (tester) async {
    // The other half of the pair above: six throttled requests are
    // simply slow, and there is nothing to apologise for yet.
    await _loading(tester,
        serverAwake: true, waitFor: const Duration(seconds: 5));
    expect(find.byKey(const Key('relative-slow-notice')), findsNothing);
    expect(find.byKey(const Key('relative-waking-notice')), findsNothing);
    await drain(tester);
  });

  for (final awake in [true, false]) {
    testWidgets('neither notice is there immediately (awake: $awake)',
        (tester) async {
      // A screen that says "this is slow" the instant it opens has told
      // the reader nothing and worried them anyway.
      await _loading(tester,
          serverAwake: awake,
          waitFor: const Duration(milliseconds: 500));
      expect(find.byKey(const Key('relative-slow-notice')), findsNothing);
      expect(find.byKey(const Key('relative-waking-notice')), findsNothing);
      await drain(tester);
    });
  }

  test('the two thresholds, and which is shorter', () {
    expect(RelativeLoadingTimings.wakingAfter.inSeconds, 4);
    expect(RelativeLoadingTimings.slowAfter.inSeconds, 8);
    expect(RelativeLoadingTimings.wakingAfter,
        lessThan(RelativeLoadingTimings.slowAfter));
  });

  test('the Value tab speaks sooner than five seconds', () {
    // The ask was "longer than about five seconds"; it was already four,
    // and four is inside that.
    expect(ValuationApi.wakingThreshold.inSeconds, lessThanOrEqualTo(5));
  });
}
