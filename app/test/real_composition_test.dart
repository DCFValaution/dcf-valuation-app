/// The app as `main()` actually builds it, with nothing injected.
///
/// THE BUG THIS EXISTS FOR
/// -----------------------
/// `AppShell.storeFor` was nullable and the tab builders read its
/// absence as "this reader is a guest". `DcfApp` did not supply one, so
/// in production Watchlist and Saved showed the guest placeholder to
/// everyone, signed in or not, through refreshes, on every installation
/// and on Android too - there is one entry point for all platforms.
///
/// EVERY test missed it, including the ones written for the guest tabs,
/// because every test injected a store. Injecting one made the clause
/// false, so the placeholder appeared for the other, correct reason and
/// the tests were green for something they were not testing.
///
/// So this file injects NOTHING that production does not. It pumps
/// `DcfApp` the way `main()` does and asks what a signed-in reader is
/// shown. The real store is a FirestoreUserDataStore, which cannot talk
/// to Firebase here - and does not need to. The question is which WIDGET
/// the shell chose, which is decided before anything is read.
library;

import 'package:dcf_app/account_service.dart';
import 'package:dcf_app/guest_tab.dart';
import 'package:dcf_app/main.dart';
import 'package:dcf_app/saves_screen.dart';
import 'package:dcf_app/watchlist_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'accounts_test.dart' show fakeApi;

/// Firestore throws when it is reached without a Firebase app. That is
/// expected and is not what is under test, so it is collected and
/// ignored rather than failing the run.
void _ignoreFirebaseErrors() {
  final previous = FlutterError.onError;
  FlutterError.onError = (details) {
    final text = details.exception.toString();
    if (text.contains('Firebase') || text.contains('firebase')) return;
    previous?.call(details);
  };
  addTearDown(() => FlutterError.onError = previous);
}

Widget asMainBuildsIt(AccountService accounts) => DcfApp(
      // The API is faked because a test must not call the network. The
      // STORE is not: that is the thing this file exists to leave alone.
      api: fakeApi(),
      accounts: accounts,
      path: '/',
    );

void main() {
  testWidgets('a signed-in reader is NOT shown the guest placeholder',
      (tester) async {
    _ignoreFirebaseErrors();

    await tester.pumpWidget(asMainBuildsIt(FakeAccountService(
        signedIn: const Account(uid: 'uid-1', email: 'a@example.com'))));
    await tester.pump();

    // skipOffstage: false, because the shell keeps all four tabs alive
    // and only the selected one is painted. The question here is which
    // widget the shell CHOSE, which it decides for all four at once.
    expect(find.byType(GuestTab, skipOffstage: false), findsNothing,
        reason: 'signed in, and still being asked to sign in - this is '
            'the bug, and no test with an injected store can see it');
    expect(find.byType(SavesScreen, skipOffstage: false), findsOneWidget);
    expect(
        find.byType(WatchlistScreen, skipOffstage: false), findsOneWidget);
  });

  testWidgets('a guest IS shown it, for the right reason', (tester) async {
    _ignoreFirebaseErrors();

    await tester.pumpWidget(asMainBuildsIt(FakeAccountService(
        signedIn: const Account(uid: 'anon-1', isAnonymous: true))));
    await tester.pump();

    expect(find.byType(GuestTab, skipOffstage: false), findsNWidgets(2),
        reason: 'both Watchlist and Saved');
    expect(find.byType(SavesScreen, skipOffstage: false), findsNothing,
        reason: 'a guest must not open a stream the rules would refuse');
  });
}
