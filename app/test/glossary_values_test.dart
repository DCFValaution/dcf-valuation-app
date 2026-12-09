/// The tokens have to be filled WHERE THE READER TAPS, not where the
/// values happen to live.
///
/// WHAT WAS WRONG
/// --------------
/// `GlossaryValues` was provided inside `_SuccessCard`, so the scope
/// covered the headline card and nothing else. Every ⓘ below it - on the
/// assumption sliders, in the Advanced panel, on the sensitivity heading -
/// fell back to the empty map and opened a sheet reading
///
///   "Currently {terminal_roic}, which starts from the return the
///    company earns today..."
///
/// in front of a reader. The entries were right, the values existed, and
/// the two were in different subtrees.
///
/// WHY THE DRIFT TESTS MISSED IT
/// -----------------------------
/// `glossary_drift_test` checks each entry's tokens against
/// `kSuppliedTokens`, which is a hand-maintained constant, and
/// `glossary_sheet_test` passes a complete map to `showGlossarySheet`
/// itself. Both ask "is this token one the app knows how to fill?"
/// Neither asks "does the widget the reader actually taps have the
/// values?" - which is the only question that was ever in doubt.
///
/// So this pumps the real screen, values a real fixture and taps the real
/// labels. No map is passed in: whatever the sheet shows is whatever
/// production would show.
library;

import 'package:dcf_app/app_shell.dart';
import 'package:dcf_app/account_service.dart';
import 'package:dcf_app/glossary.dart';
import 'package:dcf_app/speculative_screen.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/user_data_store.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'accounts_test.dart' show fakeApi, valueTicker;
import 'speculative_test.dart' show Backend;

Widget _app() => MediaQuery(
      data: const MediaQueryData(size: Size(420, 1400)),
      child: MaterialApp(
        theme: buildLightTheme(),
        home: AppShell(
          api: fakeApi(),
          accounts: FakeAccountService(),
          storeFor: (_) => FakeUserDataStore(),
        ),
      ),
    );

/// Open the entry behind [term]'s mark and return everything the sheet
/// shows a reader.
Future<String> openFromLabel(WidgetTester tester, String term) async {
  final tap = find.byKey(Key('glossary-tap-$term'));
  await tester.scrollUntilVisible(tap, 200,
      scrollable: find.byType(Scrollable).first);
  await tester.pumpAndSettle();
  await tester.tap(tap, warnIfMissed: false);
  await tester.pumpAndSettle();

  // Everything inside the sheet's own scroll view - prose, "In this app"
  // and the maths box alike - because a token can hide in any of them.
  final body = find.ancestor(
    of: find.byKey(const Key('glossary-term')),
    matching: find.byType(SingleChildScrollView),
  );
  expect(body, findsOneWidget, reason: 'no sheet opened for "$term"');
  return tester
      .widgetList<Text>(find.descendant(of: body, matching: find.byType(Text)))
      .map((t) => t.data ?? '')
      .join('\n');
}

void main() {
  testWidgets('A SLIDER\'S OWN ⓘ FILLS ITS TOKENS', (tester) async {
    await tester.pumpWidget(_app());
    await tester.pumpAndSettle();
    await valueTicker(tester, 'AAPL');
    await tester.pumpAndSettle();

    final text = await openFromLabel(tester, 'WACC (discount rate)');

    expect(text, isNot(contains('{')),
        reason: 'the sheet behind the discount-rate slider shows a literal '
            'token to a reader: "$text"');
    expect(text, contains('%'),
        reason: 'the entry quotes this company\'s own rate; if no percentage '
            'reached it, the scope did not either');
  });

  testWidgets('and so does the headline card, which always worked',
      (tester) async {
    // The control. The headline sheet was inside the scope all along, so
    // a failure here means something broader than the scope is wrong and
    // the test above is pointing at the wrong thing.
    await tester.pumpWidget(_app());
    await tester.pumpAndSettle();
    await valueTicker(tester, 'AAPL');
    await tester.pumpAndSettle();

    final text = await openFromLabel(tester, 'Intrinsic value per share');
    expect(text, isNot(contains('{')));
  });

  // A PUSHED ROUTE IS NOT INSIDE THE SCOPE THAT PUSHED IT. Routes are
  // siblings under the Navigator, so the valuation's values stop at its
  // own route and each of these screens has to carry its own. Both were
  // shipped without one.
  testWidgets('the speculative screen fills its own tokens', (tester) async {
    await tester.pumpWidget(MaterialApp(
      theme: buildLightTheme(),
      home: SpeculativeScreen(
        api: Backend().api(),
        ticker: 'RIVN',
        companyName: 'Rivian Automotive',
      ),
    ));
    await tester.pumpAndSettle();

    for (final term in [
      'Years to profitability',
      'Target operating margin',
      // Was 'Discount rate', and that was the shadowing: this slider is
      // labelled "Discount rate" and the alias map sent the label to the
      // ordinary entry, so the entry written for THIS rate - the only
      // place {speculative_wacc_floor} is quoted - opened nowhere. The
      // row now names the entry it means.
      'Speculative discount rate',
    ]) {
      final text = await openFromLabel(tester, term);
      expect(text, isNot(contains('{')),
          reason: '"$term" on the speculative screen shows a literal token: '
              '"$text"');
      // Dismiss by the scrim, the way a reader does, so the next term
      // opens against the screen rather than on top of this sheet.
      await tester.tapAt(const Offset(5, 5));
      await tester.pumpAndSettle();
    }
  });

  testWidgets('THE DIVIDEND MODEL’S RATE IS NOT CALLED WACC',
      (tester) async {
    // The row labelled "Cost of equity (discount rate)" had no entry of
    // any kind and rendered as dead text; it now opens the general
    // `Discount rate` entry, which quotes {wacc}. The dividend model
    // names that assumption `cost_of_equity`, so without the fallback
    // the one sheet this change exists to give a reader opens with a
    // literal brace in it.
    await tester.pumpWidget(_app());
    await tester.pumpAndSettle();
    await valueTicker(tester, 'JPM');
    await tester.pumpAndSettle();

    final text = await openFromLabel(tester, 'Discount rate');

    expect(text, isNot(contains('{')),
        reason: 'the dividend model’s discount rate shows a literal '
            'token: "$text"');
    expect(text, contains('10.7%'),
        reason: 'the fixture’s cost of equity is 10.70%; a different '
            'figure means the token resolved to something else');
  });

  test('the speculative floor matches the backend that enforces it', () {
    // Pinned here and in test_speculative_floor_pin.py, which reads this
    // constant out of the Dart source. The figure is quoted to a reader
    // as a rule the backend applies, so the two drifting apart would make
    // the sheet state something untrue with no symptom anywhere else.
    expect(kSpeculativeWaccFloor, 0.10,
        reason: 'MIN_SPECULATIVE_WACC in speculative_assumptions.py:55');
  });
}
