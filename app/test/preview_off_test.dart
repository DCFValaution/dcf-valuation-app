// The local DCF preview is off, and the sliders still behave.
//
// `dcf_engine.dart` stopped matching the backend: it grows revenue at one
// flat rate where the backend runs a three-phase path, and reads none of the
// eight further assumptions the backend now takes. Every recorded parity case
// for AAPL diverges, by as much as 72%. A preview wrong by that much, visibly
// corrected a second later, is worse than waiting for the real figure.
//
// So these tests pin the behaviour that replaced it: nothing is computed on
// the device, the figure on screen is always one the backend sent, the screen
// says so while a request is out, and a reader working the sliders hard
// cannot outrun the backend's thirty-per-minute limit.

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:dcf_app/main.dart';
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

  group('nothing is computed on the device', () {
    testWidgets('a moved slider leaves the figure where the backend put it', (
      tester,
    ) async {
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
      tester.widget<Slider>(s).onChanged!(0.123);
      await tester.pump();

      expect(
        find.textContaining(headline),
        findsWidgets,
        reason: 'mid-drag the figure is still the backend one, unmoved',
      );
      expect(
        find.textContaining('Live preview'),
        findsNothing,
        reason: 'nothing on screen claims a figure this app worked out',
      );
    });

    testWidgets('and says the figure has not caught up', (tester) async {
      await tester.pumpWidget(DcfApp(api: backend()));
      await value(tester, 'AAPL');

      final s = sliderFor('wacc');
      await tester.ensureVisible(s);
      tester.widget<Slider>(s).onChanged!(0.123);
      await tester.pump();

      expect(find.textContaining('not yet updated'), findsOneWidget);
    });

    testWidgets('a parsed DCF reports no local preview', (tester) async {
      final parsed = ValuationSuccess.fromJson(methodCase('AAPL'));
      expect(parsed.method, ValuationMethod.dcf);
      expect(parsed.baseYear, isNotNull,
          reason: 'the base year is still carried; it is just not used here');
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
