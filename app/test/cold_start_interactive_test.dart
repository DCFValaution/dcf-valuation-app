// The app is usable while a sleeping server is still waking.
//
// The free-tier backend takes up to a minute to answer its first request. The
// launch ping that starts it waking must never hold the screen hostage: the
// search bar, the example tickers and everything else have to work at once,
// and only a valuation - the thing that genuinely needs the server - may wait.
//
// Every test here runs with a server that never answers /health at all, which
// is the worst case of a cold start: if anything on screen were waiting on the
// ping, it would wait forever.

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:dcf_app/main.dart';
import 'package:dcf_app/valuation_api.dart';

/// A backend that is asleep: /health never returns, and neither does a
/// valuation. Search answers at once, as it would from a server that is up.
class SleepingBackend {
  final List<String> paths = [];
  final Completer<http.Response> _health = Completer();

  bool get pinged => paths.contains('/health');

  ValuationApi api() => ValuationApi(
    baseUrl: 'http://test',
    client: MockClient((request) {
      paths.add(request.url.path);
      if (request.url.path == '/health') return _health.future;
      if (request.url.path == '/search') {
        return Future.value(
          http.Response(
            jsonEncode({
              'status': 'ok',
              'query': request.url.queryParameters['q'] ?? '',
              'results': [
                {
                  'ticker': 'AAPL',
                  'name': 'Apple Inc.',
                  'exchange': 'NASDAQ',
                  'type': 'Equity',
                },
              ],
            }),
            200,
            headers: const {'content-type': 'application/json'},
          ),
        );
      }
      // A valuation against a sleeping server: it has not answered yet.
      return Completer<http.Response>().future;
    }),
  );
}

/// A server whose /health answers at once but whose valuations still crawl.
///
/// The case the explanation used to miss entirely: the launch ping succeeds,
/// so the app believes the server is awake, and then the valuation takes
/// forty seconds anyway. Waking the instance is not the same as it being
/// quick, and a user watching a still screen deserves to be told either way.
class AwakeButSlowBackend {
  ValuationApi api() => ValuationApi(
    baseUrl: 'http://test',
    client: MockClient((request) {
      if (request.url.path == '/health') {
        return Future.value(http.Response('{"status":"ok"}', 200));
      }
      if (request.url.path == '/search') {
        return Future.value(
          http.Response('{"status":"ok","query":"","results":[]}', 200),
        );
      }
      return Completer<http.Response>().future;
    }),
  );
}

/// Run the clock past the app's longest request timeout.
///
/// Against a server that never answers, the app's requests are each waiting on
/// a 90-second timeout. Unmounting and advancing the clock lets those fire, so
/// a test ends with nothing pending - which is itself the point: nothing the
/// app does on launch outlives the screen.
Future<void> drain(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox());
  await tester.pump(const Duration(minutes: 3));
}

/// A server that is asleep and then answers, so the notice can be watched
/// both appearing and going away.
///
/// Built from the same fixture the other result tests use, so the answer
/// is a real one rather than a shape invented here.
class WakesUpBackend {
  WakesUpBackend(this.ticker, this.body);

  final String ticker;
  final Map<String, dynamic> body;
  final Completer<http.Response> _valuation = Completer();

  /// Make the NEXT valuation hang, so a second request can be watched in
  /// its first instants.
  bool _holdNext = false;
  void holdTheNextOne() => _holdNext = true;

  void answerNow() => _valuation.complete(
        http.Response(
          jsonEncode(body),
          200,
          headers: const {'content-type': 'application/json'},
        ),
      );

  ValuationApi api() => ValuationApi(
        baseUrl: 'http://test',
        client: MockClient((request) {
          if (request.url.path == '/health') {
            return Completer<http.Response>().future;
          }
          if (request.url.path == '/valuation/$ticker') {
            if (_holdNext) return Completer<http.Response>().future;
            return _valuation.future;
          }
          return Future.value(http.Response('{}', 404));
        }),
      );
}

void main() {
  testWidgets('the notice goes the moment the result arrives', (
    tester,
  ) async {
    // The explicit ask: it "should disappear the moment the result
    // arrives". Nothing asserted that before - the notice lives inside
    // the loading skeleton, so it SHOULD go when the skeleton does, but
    // "should by construction" is how a notice ends up stranded over a
    // result after someone moves it one widget up.
    final cases = jsonDecode(
            File('test/fixtures/method_fit_cases.json').readAsStringSync())
        as Map<String, dynamic>;
    final body = cases['aapl']['body'] as Map<String, dynamic>;
    final ticker =
        (body['company'] as Map<String, dynamic>)['ticker'] as String;
    final server = WakesUpBackend(ticker, body);

    await tester.pumpWidget(DcfApp(api: server.api()));
    await tester.pump();
    await tester.enterText(find.byType(TextField), ticker);
    await tester.tap(find.widgetWithText(FilledButton, 'Value'));
    await tester.pump();
    await tester.pump(
      ValuationApi.wakingThreshold + const Duration(seconds: 1),
    );
    expect(find.textContaining('Waking up the server'), findsOneWidget,
        reason: 'the notice is not up, so its going away proves nothing');

    server.answerNow();
    await tester.pumpAndSettle();

    expect(find.textContaining('Waking up the server'), findsNothing);
    expect(find.textContaining('taking longer than usual'), findsNothing);

    await drain(tester);
  });

  testWidgets('and does not come straight back on the next valuation', (
    tester,
  ) async {
    // The assertion above cannot fail. The notice is rendered INSIDE the
    // loading skeleton, so when the result replaces the skeleton the
    // notice goes with it whether or not the state behind it was cleared
    // - a mutation that made _endWaitingFeedback do nothing survived it.
    //
    // This is where not clearing shows: the next valuation starts with
    // the flag still set, so the notice appears at once rather than
    // after the threshold, accusing a server that has just answered.
    final cases = jsonDecode(
            File('test/fixtures/method_fit_cases.json').readAsStringSync())
        as Map<String, dynamic>;
    final body = cases['aapl']['body'] as Map<String, dynamic>;
    final ticker =
        (body['company'] as Map<String, dynamic>)['ticker'] as String;
    final server = WakesUpBackend(ticker, body);

    await tester.pumpWidget(DcfApp(api: server.api()));
    await tester.pump();
    await tester.enterText(find.byType(TextField), ticker);
    await tester.tap(find.widgetWithText(FilledButton, 'Value'));
    await tester.pump();
    await tester.pump(
      ValuationApi.wakingThreshold + const Duration(seconds: 1),
    );
    server.answerNow();
    await tester.pumpAndSettle();

    // Back to the search screen and value it again. The second request
    // hangs, so the only thing that could put a notice on screen in the
    // first instants is a flag left over from the first wait.
    server.holdTheNextOne();
    await tester.tap(find.byKey(const Key('home-back')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), ticker);
    await tester.tap(find.widgetWithText(FilledButton, 'Value'));
    await tester.pump();

    expect(find.textContaining('Waking up the server'), findsNothing,
        reason: 'the notice is left over from the previous valuation');
    expect(find.textContaining('taking longer than usual'), findsNothing);

    await drain(tester);
  });

  testWidgets('a slow valuation is explained even when the server answered', (
    tester,
  ) async {
    // This is the regression. The notice used to be suppressed the moment
    // the ping came back, which meant the one case that most needed
    // explaining - a long wait against a server we had just confirmed was
    // up - was the one case that got nothing.
    final server = AwakeButSlowBackend();
    await tester.pumpWidget(DcfApp(api: server.api()));
    await tester.pump();
    await tester.pump();

    await tester.enterText(find.byType(TextField), 'AAPL');
    await tester.tap(find.widgetWithText(FilledButton, 'Value'));
    await tester.pump();
    await tester.pump(
      ValuationApi.wakingThreshold + const Duration(seconds: 1),
    );

    expect(
      find.textContaining('taking longer than usual'),
      findsOneWidget,
      reason: 'the wait is real whatever the ping said',
    );
    // And it does not claim the server is asleep, because we know it is not.
    expect(find.textContaining('Waking up the server'), findsNothing);

    await drain(tester);
  });

  testWidgets('the wake-up ping goes out without anyone tapping anything', (
    tester,
  ) async {
    final server = SleepingBackend();
    await tester.pumpWidget(DcfApp(api: server.api()));
    await tester.pump();

    expect(server.pinged, isTrue);

    await drain(tester);
  });

  testWidgets('the search bar takes text while the ping is unanswered', (
    tester,
  ) async {
    final server = SleepingBackend();
    await tester.pumpWidget(DcfApp(api: server.api()));
    await tester.pump();

    await tester.tap(find.byType(TextField));
    await tester.enterText(find.byType(TextField), 'AAPL');
    await tester.pump();

    expect(find.text('AAPL'), findsWidgets);
    final field = tester.widget<TextField>(find.byType(TextField));
    expect(field.enabled, isNot(false));

    await drain(tester);
  });

  testWidgets('search answers while the ping is still unanswered', (
    tester,
  ) async {
    final server = SleepingBackend();
    await tester.pumpWidget(DcfApp(api: server.api()));
    await tester.pump();

    await tester.enterText(find.byType(TextField), 'app');
    // Past the search debounce.
    await tester.pump(const Duration(milliseconds: 600));
    await tester.pump();

    expect(server.paths, contains('/search'));
    expect(find.text('Apple Inc.'), findsOneWidget);

    await drain(tester);
  });

  testWidgets('the Value button is live immediately', (tester) async {
    final server = SleepingBackend();
    await tester.pumpWidget(DcfApp(api: server.api()));
    await tester.pump();

    final button = tester.widget<FilledButton>(
      find.widgetWithText(FilledButton, 'Value'),
    );
    expect(button.onPressed, isNotNull);

    // Starting a valuation is the one thing allowed to wait on the server,
    // and it can be started straight away.
    await tester.enterText(find.byType(TextField), 'MSFT');
    await tester.tap(find.widgetWithText(FilledButton, 'Value'));
    await tester.pump();

    expect(server.paths.any((p) => p.startsWith('/valuation/')), isTrue);

    await drain(tester);
  });

  testWidgets('only a valuation waits, and says the server is waking', (
    tester,
  ) async {
    final server = SleepingBackend();
    await tester.pumpWidget(DcfApp(api: server.api()));
    await tester.pump();

    await tester.enterText(find.byType(TextField), 'AAPL');
    await tester.tap(find.widgetWithText(FilledButton, 'Value'));
    await tester.pump();
    // Past the threshold at which a slow answer is explained as a cold start.
    await tester.pump(
      ValuationApi.wakingThreshold + const Duration(seconds: 1),
    );

    expect(find.textContaining('Waking up the server'), findsOneWidget);
    expect(find.textContaining('up to a minute'), findsOneWidget);

    await drain(tester);
  });

  testWidgets('the explanation waits for the wait to be long', (tester) async {
    // A warning about a minute-long wait attached to a two-second one
    // teaches the user to expect a slowness that is not there.
    final server = SleepingBackend();
    await tester.pumpWidget(DcfApp(api: server.api()));
    await tester.pump();

    await tester.enterText(find.byType(TextField), 'AAPL');
    await tester.tap(find.widgetWithText(FilledButton, 'Value'));
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));

    expect(find.textContaining('up to a minute'), findsNothing);
    expect(
      find.text('Valuing AAPL'),
      findsOneWidget,
      reason: 'the skeleton says what it is doing without the alarm',
    );

    await drain(tester);
  });

  // The case the iPhone was actually hitting. A valuation against a sleeping
  // instance waits up to 90 seconds, and for all of it the search bar used to
  // be disabled: no focus, no keyboard, no typing. The rest of the screen -
  // the info button among it - went on answering taps, so the app looked
  // alive and the search bar looked broken.
  group('while a valuation is waiting on a sleeping server', () {
    Future<void> startValuation(WidgetTester tester) async {
      await tester.enterText(find.byType(TextField), 'AAPL');
      await tester.tap(find.widgetWithText(FilledButton, 'Value'));
      await tester.pump();
      // Well past the point where the wait looks like a freeze.
      await tester.pump(const Duration(seconds: 30));
    }

    testWidgets('the field still accepts focus and typing', (tester) async {
      final server = SleepingBackend();
      await tester.pumpWidget(DcfApp(api: server.api()));
      await tester.pump();
      await startValuation(tester);

      final field = tester.widget<TextField>(find.byType(TextField));
      expect(field.enabled, isNot(false));

      await tester.tap(find.byType(TextField));
      await tester.enterText(find.byType(TextField), 'MSFT');
      await tester.pump();
      expect(find.text('MSFT'), findsWidgets);

      await drain(tester);
    });

    testWidgets('Value stays pressable, and the later company wins', (
      tester,
    ) async {
      final server = SleepingBackend();
      await tester.pumpWidget(DcfApp(api: server.api()));
      await tester.pump();
      await startValuation(tester);

      final button = tester.widget<FilledButton>(
        find.widgetWithText(FilledButton, 'Value'),
      );
      expect(button.onPressed, isNotNull);

      await tester.enterText(find.byType(TextField), 'MSFT');
      await tester.tap(find.widgetWithText(FilledButton, 'Value'));
      await tester.pump();

      expect(server.paths, contains('/valuation/MSFT'));

      await drain(tester);
    });

    testWidgets('typing still brings up suggestions', (tester) async {
      final server = SleepingBackend();
      await tester.pumpWidget(DcfApp(api: server.api()));
      await tester.pump();
      await startValuation(tester);

      await tester.enterText(find.byType(TextField), 'app');
      await tester.pump(const Duration(milliseconds: 600));
      await tester.pump();

      expect(find.text('Apple Inc.'), findsOneWidget);

      await drain(tester);
    });

    testWidgets('a company picked from the list is valued, not ignored', (
      tester,
    ) async {
      final server = SleepingBackend();
      await tester.pumpWidget(DcfApp(api: server.api()));
      await tester.pump();

      await tester.enterText(find.byType(TextField), 'MSFT');
      await tester.tap(find.widgetWithText(FilledButton, 'Value'));
      await tester.pump();
      await tester.pump(const Duration(seconds: 30));

      await tester.enterText(find.byType(TextField), 'app');
      await tester.pump(const Duration(milliseconds: 600));
      await tester.pump();
      await tester.tap(find.text('Apple Inc.'));
      await tester.pump();

      expect(server.paths, contains('/valuation/AAPL'));

      await drain(tester);
    });
  });
}
