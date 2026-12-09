/// A spinner off to one side, and a screen that does not say it is slow.
///
/// WHAT WAS WRONG
/// --------------
/// Reported from a phone: on the Relative (market) tab the spinner and
/// "Finding comparable companies" sat LEFT of centre, and "Pricing
/// several companies can take a little while." was left-aligned under
/// them. The second line already had `textAlign: TextAlign.center` and it
/// could not help, which is the clue: it was centring text inside a box
/// that was itself off to one side. A Column centres its children within
/// its own width, and this Column was returned into a parent laid out
/// with `CrossAxisAlignment.start`, so it shrank to its widest line.
///
/// A PARENT THAT DOES NOT CENTRE is the whole test. Rendered inside a
/// `Center` the old code looks perfect, so every case here puts the view
/// in the layout the app puts it in - a stretched Column whose children
/// are aligned to the start - and measures the block against the box it
/// was given rather than against a pixel count.
///
/// The request has to be in flight for any of this to be on screen, so
/// the backend here answers LATE rather than at once. That is also what
/// makes the elapsed-time notice testable: a fixture that replies
/// immediately has no wait to put a notice on. Late rather than never,
/// because a request that is never answered leaves the api's own timeout
/// timer pending and the test binding fails the test for it - which is
/// fair, since a real one always ends one way or the other.
library;


import 'package:dcf_app/relative_controller.dart';
import 'package:dcf_app/relative_view.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/ticker_search.dart';
import 'package:dcf_app/valuation_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

/// Long enough to be the whole of the wait these tests measure in.
const _answersAfter = Duration(seconds: 30);

/// A backend that accepts the request and answers it much later.
ValuationApi _slow() => ValuationApi(
  baseUrl: 'http://test',
  client: MockClient((_) async {
    await Future<void>.delayed(_answersAfter);
    return http.Response('{}', 500);
  }),
);

/// The view in the layout the app gives it: full width, children aligned
/// to the start. Reproducing this is the point - under a `Center` the
/// unfixed code passes.
Widget _inTheAppsLayout(RelativeController controller) => MaterialApp(
  theme: buildLightTheme(),
  home: Scaffold(
    body: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        RelativeView(
          controller: controller,
          peerSearch: TickerSearchController(
            fetch: (_) async => const SearchResults([]),
          ),
        ),
      ],
    ),
  ),
);

/// The block's centre against the centre of the space it was given.
void expectCentred(WidgetTester tester, Finder inner, String what) {
  final block = tester.getRect(inner);
  final space = tester.getRect(find.byType(Scaffold));
  expect((block.center.dx - space.center.dx).abs(), lessThan(1.0),
      reason: '$what is centred at ${block.center.dx}, in a space whose '
          'centre is ${space.center.dx}');
}

Future<RelativeController> _loading(WidgetTester tester, Size size) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);

  final controller = RelativeController(api: _slow(), ticker: 'AAPL');
  controller.open();
  addTearDown(controller.dispose);
  await tester.pumpWidget(_inTheAppsLayout(controller));
  await tester.pump();

  expect(controller.loading, isTrue,
      reason: 'the view is not in its loading state, so nothing here is '
          'being measured');
  expect(find.byType(CircularProgressIndicator), findsOneWidget);
  return controller;
}

/// Let the request land, so nothing is left in flight at the end.
Future<void> settle(WidgetTester tester) async {
  await tester.pump(_answersAfter);
  await tester.pumpAndSettle();
}

void main() {
  group('the relative lens while it loads', () {
    testWidgets('the whole block is centred, not just its text', (
      tester,
    ) async {
      await _loading(tester, const Size(420, 1400));

      expectCentred(
          tester, find.byType(CircularProgressIndicator), 'the spinner');
      expectCentred(
          tester, find.text('Finding comparable companies'), 'the title');
      expectCentred(
        tester,
        find.text('Pricing several companies can take a little while.'),
        'the second line',
      );

      await settle(tester);
    });

    testWidgets('and at a wide width, where the bug was invisible', (
      tester,
    ) async {
      // Not a different bug: the block was left-aligned here too, there
      // was simply more empty space to its right to hide in.
      await _loading(tester, const Size(1400, 1200));

      expectCentred(
          tester, find.byType(CircularProgressIndicator), 'the spinner');

      await settle(tester);
    });

    testWidgets('after long enough it says why, and not before', (
      tester,
    ) async {
      await _loading(tester, const Size(420, 1400));

      final notice = find.byKey(const Key('relative-slow-notice'));
      expect(notice, findsNothing,
          reason: 'a notice about a slow wait shown immediately teaches a '
              'reader to expect slowness that is not there');

      // Just short of the threshold, then past it.
      await tester.pump(const Duration(seconds: 7));
      expect(notice, findsNothing);
      await tester.pump(const Duration(seconds: 2));
      expect(notice, findsOneWidget);
      expect(
        find.textContaining('each company is a separate request'),
        findsOneWidget,
        reason: 'the notice has to say something true about the cause, not '
            'only that it is slow',
      );

      expectCentred(tester, notice, 'the notice');

      await settle(tester);
    });
  });
}
