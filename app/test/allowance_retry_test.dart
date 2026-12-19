/// Asking again when the first ask hit a sleeping server.
///
/// WHAT WAS WRONG
/// --------------
/// The pill was missing for about four minutes after a fresh install. The
/// launch `GET /allowance` reached a Render instance that had gone to
/// sleep, the request failed, `refreshAllowance` swallows failures by
/// design - and NOTHING asked again until the reader happened to return
/// to the Value tab. So a guest who had just been promised three free
/// valuations on the welcome screen was shown nothing at all, on the one
/// launch where that promise is still on screen.
///
/// Not Android-specific, and not a bug in the pill: measured by
/// force-stopping the app against a warm server, where the pill appeared
/// in twelve seconds.
///
/// WHY THESE TESTS NEED A FAKE NETWORK, NOT A FAKE API
/// --------------------------------------------------
/// Every other widget test injects `api:`, which replaces the API client
/// and with it the `AuthedClient` that reads the allowance off response
/// headers. Nothing reports an allowance in those tests, so the pill has
/// never appeared in one. These pump the real thing and fake only the
/// socket, through `DcfApp.httpClient` - so the signing decorator, the
/// header parsing, the listener, the schedule and the header all run.
library;

import 'dart:convert';
import 'dart:io';

import 'package:dcf_app/account_service.dart';
import 'package:dcf_app/main.dart';
import 'package:dcf_app/user_data_store.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'json_response.dart';

/// What a metered guest's response carries.
const Map<String, String> _allowanceHeaders = {
  'content-type': 'application/json',
  'x-plan': 'anonymous',
  'x-valuations-window': 'lifetime',
  'x-valuations-limit': '3',
  'x-valuations-remaining': '3',
};

final Map<String, dynamic> _cases = jsonDecode(
  File('test/fixtures/relative_cases.json').readAsStringSync(),
) as Map<String, dynamic>;

/// A backend that can be asleep for its first few allowance requests.
///
/// `asleep` is mutable so a test can wake it between attempts, which is
/// the actual sequence being protected: the instance that failed at
/// launch is the same instance that answers a minute later.
class FakeServer {
  FakeServer({this.asleep = 0, this.headersEverywhere = false});

  /// How many `/allowance` requests fail before one succeeds.
  int asleep;

  /// Whether responses OTHER than `/allowance` carry the headers too,
  /// which is true of the real server on every metered endpoint.
  bool headersEverywhere;

  /// Every `/allowance` request made, failed ones included.
  int asks = 0;

  http.Client get client => MockClient((request) async {
        final path = request.url.path;
        if (path == '/allowance') {
          asks++;
          if (asks <= asleep) {
            // What a sleeping instance behind a proxy actually does.
            throw http.ClientException('connection closed', request.url);
          }
          return http.Response('{}', 200, headers: _allowanceHeaders);
        }
        final headers = headersEverywhere
            ? _allowanceHeaders
            : const {'content-type': 'application/json'};
        if (path.startsWith('/valuation/') && !path.endsWith('/relative')) {
          final name = 'valuation_${path.split('/')[2]}';
          if (_cases.containsKey(name)) {
            return jsonResponse(
              _cases[name]['body'],
              _cases[name]['status_code'] as int,
              headers,
            );
          }
        }
        return http.Response(
          '{"status":"ok","query":"","results":[]}',
          200,
          headers: headers,
        );
      });
}

final Finder checking = find.byKey(const Key('allowance-checking-pill'));
final Finder pill = find.byKey(const Key('free-count-pill'));

/// Pump the app and let the launch requests resolve.
Future<FakeServer> launch(
  WidgetTester tester, {
  int asleep = 0,
  bool headersEverywhere = false,
  AccountService? accounts,
}) async {
  final server = FakeServer(asleep: asleep, headersEverywhere: headersEverywhere);
  await tester.pumpWidget(DcfApp(
    httpClient: server.client,
    accounts: accounts,
    // In memory, because a signed-in account otherwise builds the
    // Firestore store and the sibling tabs reach for a Firebase app
    // this test has not started.
    storeFor: (_) => FakeUserDataStore(),
    path: '/',
  ));
  // The post-frame callback, then the two requests it starts.
  await tester.pump();
  await tester.pump();
  return server;
}

/// Background the app and bring it back, through every state in between -
/// the binding rejects an illegal transition.
Future<void> resume(WidgetTester tester) async {
  for (final state in [
    AppLifecycleState.inactive,
    AppLifecycleState.hidden,
    AppLifecycleState.paused,
    AppLifecycleState.hidden,
    AppLifecycleState.inactive,
    AppLifecycleState.resumed,
  ]) {
    tester.binding.handleAppLifecycleStateChanged(state);
  }
  await tester.pump();
  await tester.pump();
}

void main() {
  group('a warm server', () {
    testWidgets('shows the count and never says it is checking',
        (tester) async {
      // The other half of the retry. "Checking free valuations..." in
      // front of every reader to cover a request that takes 200ms would
      // be the cure costing more than the disease.
      final server = await launch(tester);

      expect(pill, findsOneWidget);
      expect(find.text('3 free valuations left'), findsOneWidget);
      expect(checking, findsNothing);
      expect(server.asks, 1, reason: 'one ask answered it');
    });

    testWidgets('says nothing before the first ask comes back',
        (tester) async {
      final server = FakeServer();
      await tester.pumpWidget(DcfApp(
        httpClient: server.client,
        accounts: null,
        path: '/',
      ));
      // The post-frame callback has not run yet: nothing has been asked,
      // so there is nothing honest to say.
      expect(checking, findsNothing);
      expect(pill, findsNothing);

      await tester.pump();
      await tester.pump();
      expect(pill, findsOneWidget);
    });
  });

  group('a sleeping server', () {
    testWidgets('STANDS SOMETHING IN THE PILL\'S PLACE', (tester) async {
      final server = await launch(tester, asleep: 1);

      expect(server.asks, 1);
      expect(checking, findsOneWidget,
          reason: 'an empty header after a welcome screen promising three '
              'free valuations reads as the promise being withdrawn');
      expect(find.text('Checking free valuations…'), findsOneWidget);
      expect(pill, findsNothing);
    });

    testWidgets('ASKS AGAIN AFTER FIVE SECONDS', (tester) async {
      final server = await launch(tester, asleep: 1);

      await tester.pump(const Duration(seconds: 4));
      expect(server.asks, 1, reason: 'not yet');

      await tester.pump(const Duration(seconds: 1));
      await tester.pump();
      expect(server.asks, 2);
      expect(pill, findsOneWidget);
      expect(find.text('3 free valuations left'), findsOneWidget);
      expect(checking, findsNothing);
    });

    testWidgets('asks at 5s, 15s, 30s and 60s, and then stops',
        (tester) async {
      // Four retries and no more. After a minute the instance is either
      // awake or the network is not there, and neither is fixed by more
      // requests.
      final server = await launch(tester, asleep: 99);
      expect(server.asks, 1);

      for (final (delay, expected) in const [
        (Duration(seconds: 5), 2),
        (Duration(seconds: 15), 3),
        (Duration(seconds: 30), 4),
        (Duration(seconds: 60), 5),
      ]) {
        await tester.pump(delay);
        await tester.pump();
        expect(server.asks, expected, reason: 'after $delay');
      }

      await tester.pump(const Duration(minutes: 5));
      await tester.pump();
      expect(server.asks, 5, reason: 'the schedule is finished');
      expect(checking, findsNothing,
          reason: 'nothing is being checked any more, so saying so would '
              'be a lie that never resolves');
      expect(pill, findsNothing);
    });

    testWidgets('and the whole wait is usable', (tester) async {
      // The placeholder is not a spinner and blocks nothing: a reader can
      // value a company while the count is still unknown. The server
      // decides the refusal, not the app - so an unknown count must
      // never be read as "none left".
      await launch(tester, asleep: 99);

      expect(checking, findsOneWidget);
      expect(find.widgetWithText(FilledButton, 'Value'), findsOneWidget);
      expect(find.byKey(const Key('free-valuations-used-up')), findsNothing);
    });
  });

  group('what stops the retry', () {
    testWidgets('ANY RESPONSE CARRYING THE HEADERS', (tester) async {
      // The headers are on every metered response. A reader who has just
      // valued a company has been told the number, and the header must
      // not still say the app is checking - nor must a scheduled ask
      // keep firing behind it.
      final server =
          await launch(tester, asleep: 99, headersEverywhere: false);
      expect(checking, findsOneWidget);

      server.headersEverywhere = true;
      await tester.enterText(find.byType(TextField).first, 'AAPL');
      await tester.tap(find.widgetWithText(FilledButton, 'Value'));
      await tester.pump();
      await tester.pump();

      expect(pill, findsOneWidget);
      expect(checking, findsNothing);

      final asksWhenAnswered = server.asks;
      await tester.pump(const Duration(minutes: 5));
      await tester.pump();
      expect(server.asks, asksWhenAnswered,
          reason: 'the question was answered, so the schedule stops');
    });

    testWidgets('being signed in - there is no count to stand in for',
        (tester) async {
      // An unmetered reader has no pill. Telling them the app is
      // counting their free valuations would be inventing a limit the
      // server never mentioned.
      final server = await launch(
        tester,
        asleep: 99,
        accounts: FakeAccountService(
          signedIn: const Account(uid: 'u1', email: 'a@b.test'),
        ),
      );

      expect(checking, findsNothing);
      expect(pill, findsNothing);
      expect(server.asks, greaterThan(0), reason: 'it still asks');

      await tester.pump(const Duration(minutes: 5));
      await tester.pump();
    });
  });

  group('coming back to the app', () {
    testWidgets('ASKS AGAIN AFTER THE SCHEDULE HAS RUN OUT', (tester) async {
      // A phone put down while the instance woke up comes back to a
      // schedule that has given up, and coming back is the one moment
      // the reader is certainly looking at the header.
      final server = await launch(tester, asleep: 99);
      await tester.pump(const Duration(minutes: 5));
      await tester.pump();
      expect(server.asks, 5);
      expect(checking, findsNothing);

      server.asleep = 0;
      await resume(tester);

      expect(server.asks, 6);
      expect(pill, findsOneWidget);
      expect(find.text('3 free valuations left'), findsOneWidget);
    });

    testWidgets('does not ask again once it has an answer', (tester) async {
      final server = await launch(tester);
      expect(server.asks, 1);

      await resume(tester);

      expect(server.asks, 1,
          reason: 'the count is known; resuming is not a reason to spend a '
              'request re-asking');
      expect(pill, findsOneWidget);
    });
  });
}
