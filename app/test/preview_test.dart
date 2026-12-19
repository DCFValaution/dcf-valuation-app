// What a slider does, in whichever state the local engine is in.
//
// `dcf_engine.dart` had stopped matching the backend: it grew revenue at one
// flat rate where the backend ran a three-phase path, and read none of the
// eight further assumptions the backend had taken on. Every recorded parity
// case for AAPL diverged, by as much as 72%. A preview wrong by that much,
// visibly corrected a second later, is worse than waiting for the real
// figure, so the preview was switched off. The engine was brought back
// into step and it went on again - for twenty minutes, until a live drag
// showed it still being corrected, because the backend re-derives
// assumptions the device cannot. It is off, and stays off until after the
// Play Store launch. See `override_parity_test.dart` and PARKED.md.
//
// This file has now been rewritten for each of those turns, which is how a
// test file ends up asserting what an app used to do. So the figure tests
// branch on `kLocalEngineMatchesBackend`, the same constant the app reads,
// and assert whichever is true - the next turn costs no rewrite. The rest
// holds either way: at most one request is in flight, a release queued
// behind one is dropped when the company changes, and a reader working the
// sliders hard cannot outrun the backend's thirty-per-minute limit.

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:dcf_app/main.dart';
import 'package:dcf_app/dcf_engine.dart';
import 'package:dcf_app/valuation_api.dart';

import 'json_response.dart';

Map<String, dynamic> methodCase(String ticker) =>
    (jsonDecode(File('test/fixtures/method_cases.json').readAsStringSync())
                as List<dynamic>)
            .cast<Map<String, dynamic>>()
            .firstWhere((c) => c['ticker'] == ticker)['body']
        as Map<String, dynamic>;

void main() {
  late List<http.Request> requests;

  /// A backend that answers at once, unless [hold] is set - then every POST
  /// waits on it, which is how a request is kept "in flight".
  Completer<void>? hold;

  ValuationApi backend() => ValuationApi(
    baseUrl: 'http://test',
    client: MockClient((request) async {
      requests.add(request);
      if (request.method == 'POST' && hold != null) await hold!.future;
      final path = request.url.path;
      if (path == '/valuation') {
        final ticker = (jsonDecode(request.body) as Map)['ticker'] as String;
        return jsonResponse(methodCase(ticker), 200);
      }
      if (path.startsWith('/valuation/')) {
        return jsonResponse(methodCase(path.split('/').last), 200);
      }
      return jsonResponse({'code': 'not_found'}, 404);
    }),
  );

  setUp(() {
    requests = [];
    hold = null;
  });

  Future<void> value(WidgetTester tester, String ticker) async {
    await tester.enterText(find.byType(TextField), ticker);
    await tester.tap(find.widgetWithText(FilledButton, 'Value'));
    await tester.pump();
    await tester.pump();
  }

  Finder sliderFor(String name) => find.descendant(
    of: find
        .ancestor(
          of: find.byKey(ValueKey('exact-$name')),
          matching: find.byType(Column),
        )
        .first,
    matching: find.byType(Slider),
  );

  /// Move a slider and let go of it, as a finger does.
  Future<void> dragAndRelease(
    WidgetTester tester,
    String name,
    double to,
  ) async {
    final s = sliderFor(name);
    await tester.ensureVisible(s);
    tester.widget<Slider>(s).onChanged!(to);
    await tester.pump();
    tester.widget<Slider>(s).onChangeEnd!(to);
    await tester.pump();
  }

  int postCount() => requests.where((r) => r.method == 'POST').length;

  // Both states are asserted here, chosen by the same constant the app
  // reads, because this file has now been right about both of them. The
  // preview was switched off when the engine had fallen behind the model
  // and back on when it caught up, and a test file that only knew one of
  // those had to be rewritten each time - which is how a test ends up
  // asserting what the app used to do.
  group('what a mid-drag figure is', () {
    testWidgets('it moves under the finger, or it does not', (tester) async {
      await tester.pumpWidget(DcfApp(api: backend()));
      await value(tester, 'AAPL');

      final shown =
          (methodCase('AAPL')['intrinsic_value_per_share'] as num).toDouble();
      final headline = shown.toStringAsFixed(2);
      expect(
        find.textContaining(headline),
        findsWidgets,
        reason: 'the backend figure is on screen to begin with',
      );

      final s = sliderFor('wacc');
      await tester.ensureVisible(s);
      // Well away from the derived WACC, so the figure has to move if
      // anything is computing it.
      tester.widget<Slider>(s).onChanged!(0.123);
      await tester.pump();

      if (kLocalEngineMatchesBackend) {
        // Asserting the backend's figure is *gone* would be wrong, and
        // quietly so: the same number is a cell in the recorded
        // sensitivity grid, which does not move during a drag. What the
        // headline became is the thing to check, so it is computed here
        // from the same engine the app uses.
        final body = methodCase('AAPL');
        final parsed = ValuationSuccess.fromJson(body);
        final previewed = runDcf(
          parsed.baseYear!,
          DcfAssumptions.fromMap({
            for (final a in parsed.assumptions) a.name: a.value,
            'wacc': 0.123,
          }),
        ).intrinsicValuePerShare;
        expect(
          previewed,
          isNot(closeTo(shown, 0.005)),
          reason: 'the drag has to move the figure or this test proves '
              'nothing about previewing',
        );
        expect(
          find.textContaining(previewed.toStringAsFixed(2)),
          findsWidgets,
          reason: 'the device recomputed as the slider moved, and that is '
              'the figure the reader is looking at',
        );
      } else {
        expect(
          find.textContaining(headline),
          findsWidgets,
          reason: 'mid-drag the figure is still the backend one, unmoved',
        );
      }
    });

    testWidgets('and what the app says about it', (tester) async {
      await tester.pumpWidget(DcfApp(api: backend()));
      await value(tester, 'AAPL');

      final s = sliderFor('wacc');
      await tester.ensureVisible(s);
      tester.widget<Slider>(s).onChanged!(0.123);
      await tester.pump();

      if (kLocalEngineMatchesBackend) {
        expect(
          find.textContaining('not yet updated'),
          findsNothing,
          reason: 'it has updated; saying otherwise would be the false '
              'half of the old copy, back again',
        );
      } else {
        expect(find.textContaining('not yet updated'), findsOneWidget);
      }
    });

    testWidgets('a parsed DCF agrees with the constant', (tester) async {
      final parsed = ValuationSuccess.fromJson(methodCase('AAPL'));
      expect(parsed.method, ValuationMethod.dcf);
      expect(parsed.baseYear, isNotNull,
          reason: 'the base year is what the local engine works from');
      expect(parsed.supportsLocalPreview, kLocalEngineMatchesBackend);
    });

    testWidgets('the dividend model never previews, either way', (
      tester,
    ) async {
      // Unconditional: there is no Dart dividend engine at all, so this
      // one does not move with the constant. It is here because the two
      // were conflated once - the DCF being switched off was described as
      // "like the DDM", and when the DCF came back it would have been
      // easy to bring this with it.
      final ddm = methodCase('JPM');
      final parsed = ValuationSuccess.fromJson(ddm);
      expect(parsed.method, ValuationMethod.ddm);
      expect(parsed.supportsLocalPreview, isFalse);
    });
  });

  group('while the backend is answering', () {
    testWidgets('the chip says it is updating, not confirming', (tester) async {
      hold = Completer<void>();
      await tester.pumpWidget(DcfApp(api: backend()));
      await value(tester, 'AAPL');

      await dragAndRelease(tester, 'wacc', 0.123);
      await tester.pump(const Duration(milliseconds: 400));
      await tester.pump();

      expect(find.text('Updating…'), findsOneWidget);
      expect(
        find.text('Confirming…'),
        findsNothing,
        reason: 'there is no local figure to confirm against',
      );

      hold!.complete();
      await tester.pumpAndSettle();
    });

    testWidgets('a release waits for the request already out', (tester) async {
      hold = Completer<void>();
      await tester.pumpWidget(DcfApp(api: backend()));
      await value(tester, 'AAPL');

      await dragAndRelease(tester, 'wacc', 0.11);
      await tester.pump(const Duration(milliseconds: 400));
      expect(postCount(), 1, reason: 'the first release is on the wire');

      for (final v in [0.12, 0.13, 0.14]) {
        await dragAndRelease(tester, 'wacc', v);
        await tester.pump(const Duration(milliseconds: 400));
      }
      expect(
        postCount(),
        1,
        reason: 'none of the three opened a second connection',
      );

      hold!.complete();
      await tester.pumpAndSettle();

      expect(
        postCount(),
        2,
        reason: 'one further request serves all three, carrying the position '
            'the reader actually left - not one request each',
      );
      final last = jsonDecode(requests.last.body) as Map<String, dynamic>;
      expect((last['overrides'] as Map)['wacc'], 0.14);
    });

    testWidgets('a queued release is dropped when the company changes', (
      tester,
    ) async {
      // Otherwise the queue outlives what it was queued for: the reader
      // drags AAPL, releases twice, gives up and values something else, and
      // the second release - still waiting its turn - fires against whatever
      // is on screen by then. A request nobody asked for, carrying one
      // company's slider positions to another.
      hold = Completer<void>();
      await tester.pumpWidget(DcfApp(api: backend()));
      await value(tester, 'AAPL');

      await dragAndRelease(tester, 'wacc', 0.11);
      await tester.pump(const Duration(milliseconds: 400));
      await dragAndRelease(tester, 'wacc', 0.12);
      await tester.pump(const Duration(milliseconds: 400));
      expect(postCount(), 1, reason: 'the second release is queued');

      await value(tester, 'JPM');
      hold!.complete();
      await tester.pumpAndSettle();

      // Counted over every request for the new company, not only POSTs: a
      // queued release that outlives its company arrives with no overrides
      // left to send, so the api client sends it as a GET and a POST-only
      // count would not see it at all.
      expect(
        requests.where((r) => r.url.path.endsWith('/JPM')).length,
        1,
        reason: 'the queued release belonged to AAPL and died with it',
      );
    });

    testWidgets('and a reader who waits still gets a request each time', (
      tester,
    ) async {
      await tester.pumpWidget(DcfApp(api: backend()));
      await value(tester, 'AAPL');

      for (final v in [0.11, 0.12, 0.13]) {
        await dragAndRelease(tester, 'wacc', v);
        await tester.pump(const Duration(milliseconds: 400));
        await tester.pumpAndSettle();
      }
      expect(
        postCount(),
        3,
        reason: 'the gate must not swallow releases that had their turn',
      );
    });
  });
}
