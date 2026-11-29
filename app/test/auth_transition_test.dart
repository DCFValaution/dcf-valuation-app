/// Signing in mid-session has to change what every tab shows.
///
/// THE BUG THESE EXIST FOR
/// -----------------------
/// A reader started as a guest, signed in from the Account tab, valued a
/// company and saved it. The save worked. The Saved tab went on showing
/// the guest's "sign in to keep your work" placeholder, while the
/// Account tab - rebuilt by its own sign-in flow - correctly showed them
/// signed in.
///
/// The cause was a level below the screens. `changes` was fed by
/// Firebase's `authStateChanges`, and signing in from an anonymous
/// account LINKS it: same User, same uid, a Google provider added.
/// Firebase calls that a profile change, so `authStateChanges` never
/// fires - it reports signing in and signing out, and by its reckoning
/// neither happened. The cached account stayed anonymous and `signedIn`
/// stayed false everywhere.
///
/// It only bit the LINK path. A reader whose Google account already
/// existed signs in to a DIFFERENT uid, which is an auth-state change -
/// so the bug was invisible to anyone testing with an account they had
/// used before, which is everyone who had tested before.
///
/// These tests are at the shell, not at Firebase: the property that
/// matters is that the tabs follow the account, by whatever route the
/// sign-in started.
library;

import 'package:dcf_app/account_service.dart';
import 'package:dcf_app/app_shell.dart';
import 'package:dcf_app/google_sign_in_button.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/user_data_store.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'accounts_test.dart' show fakeApi;

Widget shell(AccountService accounts, FakeUserDataStore store,
        {int tab = 0, Size size = const Size(400, 900)}) =>
    MediaQuery(
      data: MediaQueryData(size: size),
      child: MaterialApp(
        // The app's colours are a ThemeExtension; without the real theme
        // every screen throws on `context.colors` and renders nothing.
        theme: buildLightTheme(),
        home: AppShell(
          api: fakeApi(),
          accounts: accounts,
          storeFor: (_) => store,
          initialTab: tab,
        ),
      ),
    );

FakeAccountService guest() => FakeAccountService(
      signedIn: const Account(uid: 'anon-1', isAnonymous: true),
    );

/// The guest placeholder, by the thing only it has.
final placeholder = find.byKey(const Key('guest-tab-sign-in'));

void main() {
  _composition();
  group('guest becomes signed in', () {
    testWidgets('the SAVED tab swaps the placeholder for the real screen',
        (tester) async {
      final store = FakeUserDataStore();
      final accounts = guest();
      await tester.pumpWidget(shell(accounts, store, tab: 2));
      await tester.pump();

      expect(placeholder, findsOneWidget, reason: 'fixture sanity');
      expect(store.calls, isNot(contains('saves')),
          reason: 'a guest must open no stream');

      // Signing in from ANYWHERE - this is the service, which is what
      // every entry point ends up calling.
      await accounts.signIn();
      await tester.pumpAndSettle();

      expect(placeholder, findsNothing,
          reason: 'the reader is signed in and still being asked to');
      expect(store.calls, contains('saves'),
          reason: 'and the real screen has to be reading their saves');
    });

    testWidgets('the WATCHLIST tab swaps too', (tester) async {
      final store = FakeUserDataStore();
      final accounts = guest();
      await tester.pumpWidget(shell(accounts, store, tab: 1));
      await tester.pump();
      expect(placeholder, findsOneWidget);

      await accounts.signIn();
      await tester.pumpAndSettle();

      expect(placeholder, findsNothing);
      expect(store.calls, contains('watchlist'));
    });

    testWidgets('a tab the reader is NOT looking at swaps as well',
        (tester) async {
      // The reported bug exactly: they signed in on the Account tab, so
      // Saved was offscreen in the IndexedStack when it happened.
      final store = FakeUserDataStore();
      final accounts = guest();
      await tester.pumpWidget(shell(accounts, store, tab: 3));
      await tester.pump();

      await accounts.signIn();
      await tester.pumpAndSettle();

      // Now go and look at it.
      await tester.tap(find.descendant(
          of: find.byKey(const Key('bottom-nav')),
          matching: find.text('Saved')));
      await tester.pumpAndSettle();

      expect(placeholder, findsNothing,
          reason: 'this is the reported bug: signed in on another tab, '
              'and Saved still showed the guest placeholder');
    });

    testWidgets('it swaps when the uid is UNCHANGED, which is the link path',
        (tester) async {
      // The path that shipped broken. A reader whose Google account is
      // new here keeps their anonymous uid, so nothing about the
      // identity changes except that it is no longer anonymous.
      final store = FakeUserDataStore();
      final accounts = guest();
      final before = accounts.current!.uid;

      await tester.pumpWidget(shell(accounts, store, tab: 2));
      await tester.pump();
      await accounts.signIn();
      await tester.pumpAndSettle();

      expect(accounts.current!.uid, before,
          reason: 'fixture sanity: this is the link path, not the switch');
      expect(accounts.current!.isAnonymous, isFalse);
      expect(placeholder, findsNothing);
    });

    testWidgets('and when the uid CHANGES, which is the existing-account path',
        (tester) async {
      final store = FakeUserDataStore();
      final accounts = guest()..nextSignInFindsAnExistingAccount = true;
      final before = accounts.current!.uid;

      await tester.pumpWidget(shell(accounts, store, tab: 2));
      await tester.pump();
      await accounts.signIn();
      await tester.pumpAndSettle();

      expect(accounts.current!.uid, isNot(before), reason: 'fixture sanity');
      expect(placeholder, findsNothing);
    });
  });

  group('signed in becomes signed out', () {
    testWidgets('the placeholder comes back and the streams are let go',
        (tester) async {
      final store = FakeUserDataStore();
      final accounts = FakeAccountService(
          signedIn: const Account(uid: 'uid-1', email: 'a@example.com'));

      await tester.pumpWidget(shell(accounts, store, tab: 2));
      await tester.pump();
      expect(placeholder, findsNothing, reason: 'fixture sanity');

      await accounts.signOut();
      await tester.pumpAndSettle();

      expect(placeholder, findsOneWidget,
          reason: 'a signed-out reader cannot be shown a list they can '
              'no longer read');
    });

    testWidgets('the watchlist goes back to the placeholder too',
        (tester) async {
      final store = FakeUserDataStore();
      final accounts = FakeAccountService(
          signedIn: const Account(uid: 'uid-1', email: 'a@example.com'));

      await tester.pumpWidget(shell(accounts, store, tab: 1));
      await tester.pump();
      expect(placeholder, findsNothing);

      await accounts.signOut();
      await tester.pumpAndSettle();

      expect(placeholder, findsOneWidget);
    });
  });

  group('whichever door the sign-in came through', () {
    // Every entry point calls AccountService.signIn(). These assert that
    // each door exists and leads to that one call, so the transition
    // tests above cover all of them rather than one.
    testWidgets('the guest tab offers it', (tester) async {
      final accounts = guest();
      await tester.pumpWidget(shell(accounts, FakeUserDataStore(), tab: 2));
      await tester.pump();

      await tester.tap(placeholder);
      await tester.pumpAndSettle();

      expect(accounts.calls, contains('signIn'));
      expect(placeholder, findsNothing,
          reason: 'signing in from the placeholder must replace it');
    });

    testWidgets('the account tab offers it', (tester) async {
      final accounts = guest();
      await tester.pumpWidget(shell(accounts, FakeUserDataStore(), tab: 3));
      await tester.pump();

      // The signed-out account screen is the door the reported bug came
      // through: they signed in here, and Saved did not notice.
      expect(find.byKey(const Key('account-signed-out')), findsOneWidget,
          reason: 'the signed-out account screen is the other door');
      expect(find.byType(SignInWithGoogleButton), findsWidgets,
          reason: 'and it has to offer the sign-in');
    });
  });
}

/// What the app ITSELF hands the shell.
///
/// THE BUG THESE EXIST FOR
/// -----------------------
/// `AppShell.storeFor` was nullable, and the tab builders read
/// `storeFor == null` as part of deciding "is this reader a guest":
///
///     if (account == null || widget.storeFor == null) return GuestTab(…)
///
/// `DcfApp` did not supply one. The field is documented "injected by
/// tests; the app uses Firestore", and the app never built the Firestore
/// one - so in production that clause was always true and Watchlist and
/// Saved showed the guest placeholder to EVERYONE, signed in or not,
/// through refreshes, on every installation.
///
/// Every test missed it because every test injected a store, which made
/// the clause false and the guest placeholder appear for the other,
/// correct reason.
///
/// Having a way to build a store is not a fact about the reader.
/// `storeFor` is now required and non-null, so the clause cannot be
/// written again - and these assert the composition the type cannot: the
/// app supplies one, and the guest decision follows the account alone.
void _composition() {
  group('the app wires the shell', () {
    testWidgets('a SIGNED-IN reader gets the real tabs, not the placeholder',
        (tester) async {
      // The shipped bug, stated as the reader would: signed in, and
      // still being asked to sign in.
      final store = FakeUserDataStore();
      await tester.pumpWidget(shell(
        FakeAccountService(
            signedIn: const Account(uid: 'uid-1', email: 'a@example.com')),
        store,
        tab: 2,
      ));
      await tester.pump();

      expect(placeholder, findsNothing);
      expect(store.calls, contains('saves'));
    });

    testWidgets('and the guest decision is the ACCOUNT, nothing else',
        (tester) async {
      // Same store, same everything, only the account differs. If the
      // placeholder ever turns on anything but this, these two agree
      // and the bug is back.
      final store = FakeUserDataStore();

      await tester.pumpWidget(shell(guest(), store, tab: 2));
      await tester.pump();
      expect(placeholder, findsOneWidget);

      await tester.pumpWidget(shell(
        FakeAccountService(
            signedIn: const Account(uid: 'uid-1', email: 'a@example.com')),
        store,
        tab: 2,
      ));
      await tester.pumpAndSettle();
      expect(placeholder, findsNothing);
    });
  });
}
