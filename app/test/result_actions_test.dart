/// Keep and follow, where the figure is.
///
/// WHAT CAME BEFORE
/// ----------------
/// Both sat below the export button, six scroll gestures past the
/// number: past the explanation, the capital-returns box, the
/// sensitivity table, "Worth knowing", the disclaimer and the market
/// snapshot. By the time a reader reached them they had stopped looking
/// at the thing worth saving.
///
/// They are compact now, and they sit inside the result card - but NOT
/// directly under the number. The loudest caveat keeps that place, on
/// purpose: the screen already decided that somebody about to act on a
/// figure has to pass through its warning to reach the market price, and
/// putting Save above it would let them save a valuation before reading
/// what is wrong with it.
library;

import 'package:dcf_app/account_service.dart';
import 'package:dcf_app/main.dart';
import 'package:dcf_app/save_actions.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/user_data_store.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'accounts_test.dart' show fakeApi, valueTicker;

final watchButton = find.byKey(const Key('add-to-watchlist'));
final saveButton = find.byKey(const Key('save-valuation'));

FakeAccountService signedIn() => FakeAccountService(
      signedIn: const Account(uid: 'uid-1', email: 'a@example.com'));

FakeAccountService guest() => FakeAccountService(
      signedIn: const Account(uid: 'anon-1', isAnonymous: true));

Future<void> pumpActions(
  WidgetTester tester, {
  required AccountService accounts,
  required FakeUserDataStore store,
  String ticker = 'AAPL',
}) async {
  await tester.pumpWidget(MaterialApp(
    theme: buildLightTheme(),
    home: Scaffold(
      body: Center(
        child: SaveActions(
          ticker: ticker,
          companyName: 'Apple Inc.',
          assumptions: const {'operating_margin': 0.31},
          value: 194.99,
          accounts: accounts,
          storeFor: (_) => store,
        ),
      ),
    ),
  ));
  await tester.pumpAndSettle();
}

void main() {
  _placement();
  group('the labels name their destination', () {
    testWidgets('it is "Add to watchlist", not "Watch"', (tester) async {
      // The tab is called Watchlist. A button called "Watch" made the
      // reader translate between the verb and the place.
      await pumpActions(
          tester, accounts: guest(), store: FakeUserDataStore());

      expect(find.text('Add to watchlist'), findsOneWidget);
      expect(find.text('Watch'), findsNothing);
    });
  });

  group('following a company', () {
    testWidgets('says so once it is on the list', (tester) async {
      final store = FakeUserDataStore();
      await pumpActions(tester, accounts: signedIn(), store: store);
      expect(find.text('Add to watchlist'), findsOneWidget);

      await tester.tap(watchButton);
      await tester.pumpAndSettle();

      expect(find.text('On watchlist'), findsOneWidget,
          reason: 'the button has to report the state it just created');
      expect(store.calls, contains('addTicker:AAPL'));
    });

    testWidgets('TOGGLES OFF when pressed again', (tester) async {
      // Being on a watchlist is a state, not an event. The Watchlist tab
      // can already remove; a button here that could only ever add would
      // make this the one place the state was one-way.
      final store = FakeUserDataStore();
      await pumpActions(tester, accounts: signedIn(), store: store);

      await tester.tap(watchButton);
      await tester.pumpAndSettle();
      await tester.tap(watchButton);
      await tester.pumpAndSettle();

      expect(find.text('Add to watchlist'), findsOneWidget);
      expect(store.calls, contains('removeTicker:AAPL'));
    });

    testWidgets('reads the list rather than remembering its own taps',
        (tester) async {
      // Added from somewhere else - the watchlist screen, another
      // device - and this button still has to be right.
      final store = FakeUserDataStore();
      await store.addTicker('AAPL');
      await pumpActions(tester, accounts: signedIn(), store: store);

      expect(find.text('On watchlist'), findsOneWidget);
    });

    testWidgets('does not claim a company is on a list it cannot read',
        (tester) async {
      // A guest has no list. Showing "Add to watchlist" is right; the
      // point is that it must not flip to "On watchlist" once something
      // arrives, because nothing will.
      final store = FakeUserDataStore();
      await store.addTicker('AAPL');
      await pumpActions(tester, accounts: guest(), store: store);

      expect(find.text('Add to watchlist'), findsOneWidget);
      expect(store.calls, isNot(contains('watchlist')),
          reason: 'and it must not open a stream the rules would refuse');
    });
  });

  group('saving', () {
    testWidgets('confirms on the button, then goes back', (tester) async {
      final store = FakeUserDataStore();
      await pumpActions(tester, accounts: signedIn(), store: store);

      await tester.tap(saveButton);
      await tester.pumpAndSettle();
      // The name dialog, accepted as suggested.
      await tester.tap(find.byKey(const Key('save-confirm')));
      await tester.pumpAndSettle();

      expect(find.text('Saved'), findsOneWidget);

      // It is a confirmation, not a state: saving writes a NEW named
      // save each time, so there is no single "the save" to turn off and
      // a button reading "Saved" for ever would be describing something
      // it cannot identify.
      await tester.pump(const Duration(seconds: 4));
      await tester.pumpAndSettle();
      expect(find.text('Save'), findsOneWidget);
      expect(find.text('Saved'), findsNothing);
    });
  });

  group('a guest', () {
    testWidgets('is asked to sign in, and keeps the valuation on screen',
        (tester) async {
      final store = FakeUserDataStore();
      await pumpActions(tester, accounts: guest(), store: store);

      await tester.tap(saveButton);
      await tester.pumpAndSettle();

      expect(find.text('Save this valuation'), findsOneWidget);
      expect(find.byKey(const Key('sign-in-google')), findsOneWidget);
      expect(saveButton, findsOneWidget,
          reason: 'the sheet is over the result, not instead of it');
      expect(store.calls, isNot(contains('putSave')),
          reason: 'nothing is written for somebody who has not signed in');
    });

    testWidgets('the sheet does not promise what the app no longer does',
        (tester) async {
      // "Everything else in the app works without an account" predated
      // the three-valuation limit, and was being read at the exact
      // moment somebody decided whether to trust the app.
      await pumpActions(
          tester, accounts: guest(), store: FakeUserDataStore());
      await tester.tap(saveButton);
      await tester.pumpAndSettle();

      expect(find.textContaining('works without an account'), findsNothing);
      expect(find.textContaining('lifts the 3-valuation limit'),
          findsOneWidget);
    });
  });
}

/// WHERE the actions sit in the result, measured rather than asserted.
///
/// "Under the figure" was the instruction and the first attempt missed
/// it: `_SuccessCard` is not the figure, it is the figure plus the
/// explanation, the caveats, the sensitivity table, "Worth knowing" and
/// the disclaimer - so putting them under the card left them almost
/// exactly where they had been. These compare positions, which is the
/// only way to state "above that, below this" so it cannot drift.
void _placement() {
  group('where they sit', () {
    testWidgets('above the explanation, and far above the sensitivity table',
        (tester) async {
      await tester.pumpWidget(DcfApp(
        api: fakeApi(),
        accounts: signedIn(),
        storeFor: (_) => FakeUserDataStore(),
        path: '/',
      ));
      await tester.pump();
      await valueTicker(tester, 'AAPL');
      await tester.pumpAndSettle();

      expect(saveButton, findsOneWidget,
          reason: 'fixture sanity: the result rendered');
      final save = tester.getTopLeft(saveButton).dy;
      // The eyebrow, not the figure itself: the fixture's number is not
      // this test's business and would make it fail when the fixture is
      // regenerated.
      final figure =
          tester.getTopLeft(find.text('INTRINSIC VALUE PER SHARE').first).dy;

      expect(save, greaterThan(figure),
          reason: 'they belong under the number, not above it');

      // The explanation is the first thing that used to come between the
      // figure and these buttons.
      final explanation =
          tester.getTopLeft(find.textContaining('is the output of').first).dy;
      expect(save, lessThan(explanation),
          reason: 'they were below the explanation, the capital-returns '
              'box, the sensitivity table, the disclaimer and the market '
              'snapshot - six scroll gestures from the figure');
    });
  });
}
