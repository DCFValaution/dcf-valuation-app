/// The first launch, and the one thing it must never cost.
///
/// The welcome screen asks a reader to choose before they have seen the
/// app work. Three properties follow from that, and the third is the one
/// with teeth:
///
///   1. it is shown once, not every launch;
///   2. "once" means ONCE ANSWERED, not once displayed - a reader who
///      force-quits mid sign-in has chosen nothing;
///   3. choosing badly costs nothing. A cancelled or failed sign-in
///      leaves the anonymous account and its free valuations exactly as
///      they were, because signing in from here is the SAME call the
///      rest of the app makes and that call was fixed to keep them.
library;

import 'package:dcf_app/account_service.dart';
import 'package:dcf_app/main.dart';
import 'package:dcf_app/welcome_screen.dart';
import 'package:dcf_app/user_data_store.dart';
import 'package:dcf_app/welcome_state.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'accounts_test.dart' show fakeApi;

/// DcfApp builds its own MaterialApp, so it is pumped directly.
Widget appWith(WelcomeState welcome, AccountService accounts) => DcfApp(
      api: fakeApi(),
      accounts: accounts,
      // The app's own default builds a FirestoreUserDataStore, which
      // needs a live Firebase. A test that signs in would construct one
      // the moment the Saved tab is built.
      storeFor: (_) => FakeUserDataStore(),
      welcome: welcome,
      path: '/',
    );

/// Scroll to a control before tapping it.
///
/// The welcome screen is taller than the 800x600 test window - which is
/// shorter than any phone it will actually run on - so the buttons at the
/// bottom have to be brought into view first.
Future<void> tapWelcome(WidgetTester tester, String key) async {
  final f = find.byKey(Key(key));
  await tester.ensureVisible(f);
  await tester.pumpAndSettle();
  await tester.tap(f);
  await tester.pumpAndSettle();
}

FakeAccountService guest() => FakeAccountService(
      signedIn: const Account(uid: 'anon-1', isAnonymous: true),
    );

void main() {
  group('the first launch', () {
    testWidgets('asks', (tester) async {
      await tester.pumpWidget(appWith(FakeWelcomeState(), guest()));
      await tester.pumpAndSettle();

      expect(find.byType(WelcomeScreen), findsOneWidget);
      expect(find.byKey(const Key('welcome-sign-in')), findsOneWidget);
      expect(find.byKey(const Key('welcome-guest')), findsOneWidget);
    });

    testWidgets('says what the app does and what it is not', (tester) async {
      await tester.pumpWidget(appWith(FakeWelcomeState(), guest()));
      await tester.pumpAndSettle();

      expect(find.textContaining('filings'), findsWidgets);
      expect(find.textContaining('not investment advice'), findsWidgets);
    });

    testWidgets('tells a guest what they get', (tester) async {
      await tester.pumpWidget(appWith(FakeWelcomeState(), guest()));
      await tester.pumpAndSettle();

      expect(find.text('Guests get three free valuations.'), findsOneWidget);
    });
  });

  group('once answered', () {
    testWidgets('continuing as a guest records it and moves on',
        (tester) async {
      final welcome = FakeWelcomeState();
      await tester.pumpWidget(appWith(welcome, guest()));
      await tester.pumpAndSettle();

      await tapWelcome(tester, 'welcome-guest');

      expect(welcome.marks, 1);
      expect(find.byType(WelcomeScreen), findsNothing);
      // The 800x600 test window is above the rail breakpoint, so the
      // navigation that appears is the rail. Which one it is does not
      // matter here; that the app is behind the welcome screen does.
      expect(find.byKey(const Key('side-rail')), findsOneWidget);
    });

    testWidgets('a later launch goes straight in', (tester) async {
      await tester.pumpWidget(
          appWith(FakeWelcomeState(answered: true), guest()));
      await tester.pumpAndSettle();

      expect(find.byType(WelcomeScreen), findsNothing);
    });
  });

  group('a sign-in that does not finish', () {
    testWidgets('records NOTHING, so the next launch asks again',
        (tester) async {
      // The force-quit case. Seen is not answered.
      final welcome = FakeWelcomeState();
      final accounts = guest()..failNextSignIn = 'Google turned it down.';
      await tester.pumpWidget(appWith(welcome, accounts));
      await tester.pumpAndSettle();

      await tapWelcome(tester, 'welcome-sign-in');

      expect(welcome.marks, 0, reason: 'they have not chosen anything yet');
      expect(find.byType(WelcomeScreen), findsOneWidget);
    });

    testWidgets('KEEPS THE ANONYMOUS ACCOUNT AND ITS ALLOWANCE',
        (tester) async {
      // The property the whole screen is judged on. A failed sign-in
      // from here must not hand anybody a fresh three valuations, and
      // must not take the ones they have.
      final accounts = guest();
      final before = accounts.current!.uid;
      accounts.failNextSignIn = 'Google turned it down.';

      await tester.pumpWidget(appWith(FakeWelcomeState(), accounts));
      await tester.pumpAndSettle();
      await tapWelcome(tester, 'welcome-sign-in');

      expect(accounts.current!.uid, before);
      expect(accounts.current!.isAnonymous, isTrue);
    });

    testWidgets('says so, and leaves the guest door open', (tester) async {
      final accounts = guest()..failNextSignIn = 'Google turned it down.';
      await tester.pumpWidget(appWith(FakeWelcomeState(), accounts));
      await tester.pumpAndSettle();

      await tapWelcome(tester, 'welcome-sign-in');

      expect(find.textContaining('Google turned it down.'), findsOneWidget);
      expect(find.byKey(const Key('welcome-guest')), findsOneWidget,
          reason: 'a failed sign-in is not a dead end');
    });

    testWidgets('cancelling is not dressed up as a failure', (tester) async {
      final accounts = guest()..failNextSignIn = cancelled;
      await tester.pumpWidget(appWith(FakeWelcomeState(), accounts));
      await tester.pumpAndSettle();

      await tapWelcome(tester, 'welcome-sign-in');

      expect(find.textContaining('did not finish'), findsNothing);
      expect(find.byType(WelcomeScreen), findsOneWidget);
    });

    testWidgets('whatever is thrown, the button comes back', (tester) async {
      // The spinner-that-cannot-stop shape, which has shipped here once
      // before from a non-AccountError escaping a handler.
      final accounts = guest()..throwNextSignIn = StateError('boom');
      await tester.pumpWidget(appWith(FakeWelcomeState(), accounts));
      await tester.pumpAndSettle();

      await tapWelcome(tester, 'welcome-sign-in');

      expect(find.byType(WelcomeScreen), findsOneWidget);
      expect(find.textContaining('did not finish'), findsOneWidget);
    });
  });

  group('signing out', () {
    testWidgets('puts the welcome screen back for the next person',
        (tester) async {
      // A shared device must not hand the next reader the last one's
      // answer, or their account screen.
      final welcome = FakeWelcomeState(answered: true);
      final accounts = FakeAccountService(
          signedIn: const Account(uid: 'uid-1', email: 'a@example.com'));

      await tester.pumpWidget(appWith(welcome, accounts));
      await tester.pumpAndSettle();
      expect(find.byType(WelcomeScreen), findsNothing);

      await accounts.signOut();
      await tester.pumpAndSettle();

      expect(welcome.clears, 1);
      expect(find.byType(WelcomeScreen), findsOneWidget);
    });
  });
}
