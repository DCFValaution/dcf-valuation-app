/// Four destinations, and what each one owes a reader who has no account.
///
/// WHAT CAME BEFORE
/// ----------------
/// One button in the top-right corner that branched: the account screen
/// if you had no account, a pushed "Yours" screen with two tabs if you
/// did. The reasoning written beside it was that "Account for somebody
/// with no account is a page about nothing, and a watchlist for somebody
/// with no watchlist is the same page with a different title."
///
/// That is a fair objection to a BLANK tab, and these tests are the
/// answer to it: a guest tab explains what signing in buys, which is the
/// only way a guest finds out those features exist at all.
///
/// The properties that matter, in order of what a reader would notice:
///
///   1. switching tabs does not throw away a valuation in progress;
///   2. a guest sees an explanation, never an empty list or an error;
///   3. a guest opens no Firestore stream, because the rules would
///      refuse it and there is nothing to show;
///   4. the free-valuations pill is on the Value tab and nowhere else;
///   5. wide windows get a rail, narrow ones a bar.
library;

import 'package:dcf_app/account_service.dart';
import 'package:dcf_app/free_valuations.dart';
import 'package:dcf_app/app_shell.dart';
import 'package:dcf_app/layout.dart';
import 'package:dcf_app/main.dart' show ValuationScreen;
import 'package:dcf_app/theme.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:dcf_app/user_data_store.dart';

import 'accounts_test.dart' show fakeApi;

/// Tap a destination by its label, whichever navigation is on screen.
Future<void> go(WidgetTester tester, String label) async {
  final rail = find.byKey(const Key('side-rail'));
  final nav =
      rail.evaluate().isNotEmpty ? rail : find.byKey(const Key('bottom-nav'));
  await tester.tap(find.descendant(of: nav, matching: find.text(label)));
  await tester.pumpAndSettle();
}

Widget app({
  AccountService? accounts,
  FakeUserDataStore? store,
  Size size = const Size(400, 900),
}) {
  return MediaQuery(
    data: MediaQueryData(size: size),
    child: MaterialApp(
      theme: buildLightTheme(),
      home: AppShell(
        api: fakeApi(),
        accounts: accounts ?? FakeAccountService(),
        // ALWAYS a store, as production now always has one. Passing
        // null used to make the guest tabs appear for that reason
        // rather than because the reader was a guest - so these tests
        // were green for the wrong reason, which is how the shipped
        // bug got past them.
        storeFor: (_) => store ?? FakeUserDataStore(),
      ),
    ),
  );
}

AccountService signedIn() => FakeAccountService(
      signedIn: const Account(uid: 'uid-1', email: 'a@example.com'),
    );

AccountService guest() => FakeAccountService(
      signedIn: const Account(uid: 'anon-1', isAnonymous: true),
    );

void main() {
  group('the four destinations', () {
    testWidgets('all four are offered', (tester) async {
      await tester.pumpWidget(app(accounts: guest()));
      await tester.pump();

      for (final label in ['Value', 'Watchlist', 'Saved', 'Account']) {
        expect(find.text(label), findsWidgets, reason: label);
      }
    });

    testWidgets('a valuation in progress survives a trip to another tab',
        (tester) async {
      // The property IndexedStack is here for. A reader who checks their
      // watchlist mid-valuation must come back to the valuation, not to
      // an empty search box.
      await tester.pumpWidget(app(accounts: guest()));
      await tester.pump();

      await tester.enterText(find.byType(TextField).first, 'MSFT');
      await tester.pump();

      await go(tester, 'Watchlist');
      await go(tester, 'Value');

      expect(find.text('MSFT'), findsWidgets,
          reason: 'the typed ticker was thrown away by switching tabs');
    });
  });

  group('a guest', () {
    testWidgets('is told what the watchlist is for, not shown an empty one',
        (tester) async {
      await tester.pumpWidget(app(accounts: guest()));
      await tester.pump();
      await go(tester, 'Watchlist');

      expect(find.text('Keep an eye on companies'), findsOneWidget);
      expect(find.byKey(const Key('guest-tab-sign-in')), findsOneWidget);
    });

    testWidgets('is told what saving is for', (tester) async {
      await tester.pumpWidget(app(accounts: guest()));
      await tester.pump();
      await go(tester, 'Saved');

      expect(find.text('Keep your valuations'), findsOneWidget);
      expect(find.byKey(const Key('guest-tab-sign-in')), findsOneWidget);
    });

    testWidgets('is told the offer costs nothing', (tester) async {
      // Signing in from here keeps the anonymous uid and its counter,
      // and it is free. Saying so is the difference between an
      // invitation and a risk.
      await tester.pumpWidget(app(accounts: guest()));
      await tester.pump();
      await go(tester, 'Saved');

      expect(find.text('Signing in is free.'), findsOneWidget);
    });

    testWidgets('OPENS NO STREAM, because the rules would refuse it',
        (tester) async {
      // Keeping tabs alive means building all four at once. If the real
      // screens were built for a guest they would subscribe to documents
      // that do not exist and cannot be read.
      final store = FakeUserDataStore();
      await tester.pumpWidget(app(accounts: guest(), store: store));
      await tester.pump();
      await go(tester, 'Watchlist');
      await go(tester, 'Saved');

      expect(store.calls, isNot(contains('watchlist')));
      expect(store.calls, isNot(contains('saves')));
    });
  });

  group('signed in', () {
    testWidgets('the real watchlist is built', (tester) async {
      final store = FakeUserDataStore();
      await tester.pumpWidget(app(accounts: signedIn(), store: store));
      await tester.pump();
      await go(tester, 'Watchlist');

      expect(find.text('Keep an eye on companies'), findsNothing,
          reason: 'the guest explanation has no business here');
      expect(store.calls, contains('watchlist'));
    });
  });

  group('opening a company from another tab', () {
    testWidgets('a watchlist row lands on the Value tab, valued',
        (tester) async {
      // The round trip the redesign had to rebuild. Watchlist and Saved
      // used to be pushed on top of the valuation screen and reached
      // straight into its private state; as siblings they cannot, and
      // the first symptom of getting this wrong was a tap that did
      // nothing at all.
      final store = FakeUserDataStore();
      await store.addTicker('AAPL');
      await tester.pumpWidget(app(accounts: signedIn(), store: store));
      await tester.pump();

      await go(tester, 'Watchlist');
      await tester.tap(find.text('AAPL').first);
      await tester.pumpAndSettle();

      expect(selectedTab(tester), 0,
          reason: 'the reader has to be looking at the tab that answers');
      expect(find.text('Apple Inc.'), findsWidgets,
          reason: 'and the company has to be valued, not just opened');
    });

    testWidgets('a save lands on the Value tab, revalued', (tester) async {
      final store = FakeUserDataStore();
      await store.putSave(
        name: 'A saved model',
        ticker: 'AAPL',
        assumptions: const {'operating_margin': 0.42},
        savedValue: 180.0,
      );
      final sent = <String>[];
      await tester.pumpWidget(MediaQuery(
        data: const MediaQueryData(size: Size(400, 900)),
        child: MaterialApp(
          theme: buildLightTheme(),
          home: AppShell(
            api: fakeApi(recordTo: sent),
            accounts: signedIn(),
            storeFor: (_) => store,
          ),
        ),
      ));
      await tester.pump();

      await go(tester, 'Saved');
      await tester.tap(find.text('A saved model'));
      await tester.pumpAndSettle();

      expect(selectedTab(tester), 0);
      expect(find.text('Apple Inc.'), findsWidgets);
      // The saved assumptions have to REACH the backend, or the figure
      // on screen is the derived one wearing the name of a save.
      expect(sent.join(' | '), contains('operating_margin'));
    });
  });

  group('the free-valuations pill', () {
    testWidgets('is not on Watchlist or Saved', (tester) async {
      // It is a limit on VALUING. Anywhere else it reads as account
      // state, which it is not.
      await tester.pumpWidget(app(accounts: guest()));
      await tester.pump();

      // By widget, not by words: the guest tabs say "your free
      // valuations stay as they are", which is a promise about the
      // allowance and not a display of it.
      await go(tester, 'Watchlist');
      expect(find.byType(FreeCountPill), findsNothing);

      await go(tester, 'Saved');
      expect(find.byType(FreeCountPill), findsNothing);
    });
  });

  group('crossing the breakpoint', () {
    testWidgets('does not throw away what the tabs were showing',
        (tester) async {
      // Returning a different Scaffold per width gave the IndexedStack a
      // new position in a new tree, so Flutter discarded all four tabs
      // and rebuilt them. Resizing a browser window lost the valuation
      // on screen, and the allowance the pill was showing went with it.
      await tester.pumpWidget(
          app(accounts: guest(), size: const Size(400, 900)));
      await tester.pump();
      expect(find.byKey(const Key('bottom-nav')), findsOneWidget);

      await tester.enterText(find.byType(TextField).first, 'MSFT');
      await tester.pump();
      final valueTab = tester.state(find.byType(ValuationScreen));

      await tester.pumpWidget(
          app(accounts: guest(), size: const Size(900, 900)));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('side-rail')), findsOneWidget,
          reason: 'fixture sanity: the width really did cross over');
      expect(tester.state(find.byType(ValuationScreen)), same(valueTab),
          reason: 'the Value tab was rebuilt from scratch, losing its '
              'result, its scroll position and its allowance');
      expect(find.text('MSFT'), findsWidgets);
    });
  });

  group('width', () {
    testWidgets('a phone gets the bar', (tester) async {
      await tester.pumpWidget(
          app(accounts: guest(), size: const Size(kRailBreakpoint - 1, 900)));
      await tester.pump();

      expect(find.byKey(const Key('bottom-nav')), findsOneWidget);
      expect(find.byKey(const Key('side-rail')), findsNothing);
    });

    testWidgets('a wide window gets the rail', (tester) async {
      await tester.pumpWidget(
          app(accounts: guest(), size: const Size(kRailBreakpoint, 900)));
      await tester.pump();

      expect(find.byKey(const Key('side-rail')), findsOneWidget);
      expect(find.byKey(const Key('bottom-nav')), findsNothing);
    });

    testWidgets('the breakpoint is one number, not two', (tester) async {
      // A breakpoint written out twice is one that will eventually
      // disagree with itself.
      expect(usesRail(kRailBreakpoint - 0.01), isFalse);
      expect(usesRail(kRailBreakpoint), isTrue);
    });
  });

  group('when Firebase did not start', () {
    testWidgets('there is no navigation, and valuing still works',
        (tester) async {
      await tester.pumpWidget(MaterialApp(
        theme: buildLightTheme(),
        home: AppShell(
          api: fakeApi(),
          accounts: null,
          storeFor: (_) => FakeUserDataStore(),
        ),
      ));
      await tester.pump();

      expect(find.byKey(const Key('bottom-nav')), findsNothing);
      expect(find.byKey(const Key('side-rail')), findsNothing);
      expect(find.widgetWithText(FilledButton, 'Value'), findsOneWidget);
    });
  });
}

/// Which destination the navigation currently shows as selected.
int selectedTab(WidgetTester tester) {
  final rail = find.byKey(const Key('side-rail'));
  if (rail.evaluate().isNotEmpty) {
    return tester.widget<NavigationRail>(rail).selectedIndex ?? 0;
  }
  return tester
      .widget<NavigationBar>(find.byKey(const Key('bottom-nav')))
      .selectedIndex;
}
