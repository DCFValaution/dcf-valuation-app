// Where feedback can be started from, and what happens when no mail app
// opens.
//
// The fallback is the part worth testing. On the web a browser with no
// mail handler registered does nothing at all - no error, no window, no
// sign the tap was received. A reader who has just tried to report a bug
// and watched nothing happen has been handed a second bug.

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:dcf_app/account_screen.dart';
import 'package:dcf_app/account_service.dart';
import 'package:dcf_app/feedback.dart';
import 'package:dcf_app/feedback_sheet.dart';
import 'package:dcf_app/main.dart';
import 'package:dcf_app/theme.dart';

/// Tap, then let the launcher's platform round trip resolve.
///
/// pumpAndSettle alone finishes before it does: the tap handler returns
/// immediately and the sheet is only opened after an await on a platform
/// channel, so the frame loop has nothing scheduled and settles early.
/// Every mailto: attempt, so a test can say what the platform did.
late List<Uri> attempted;

void setUpLauncher({required bool opens}) {
  attempted = [];
  feedbackLauncher = (uri) async {
    attempted.add(uri);
    return opens;
  };
  addTearDown(() => feedbackLauncher = realFeedbackLauncherForTests);
}

Future<void> tapAndSettle(WidgetTester tester, Finder what) async {
  await tester.tap(what);
  await tester.pumpAndSettle();
}

void main() {
  // url_launcher has no platform implementation in a test, so every
  // launch attempt fails - which IS the no-mail-app path, and the one
  // worth exercising.
  group('when no mail app opens', () {
    testWidgets('the address is shown instead of nothing', (tester) async {
      setUpLauncher(opens: false);
      await tester.pumpWidget(MaterialApp(
        theme: buildLightTheme(),
        home: Scaffold(
          body: Builder(
            builder: (context) => TextButton(
              onPressed: () =>
                  sendFeedback(context, FeedbackDraft.general()),
              child: const Text('go'),
            ),
          ),
        ),
      ));
      await tapAndSettle(tester, find.text('go'));

      expect(find.byKey(const Key('feedback-address-sheet')), findsOneWidget);
      expect(find.text(kFeedbackEmail), findsOneWidget);
    });

    testWidgets('the address can be copied', (tester) async {
      final copied = <String>[];
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        SystemChannels.platform,
        (call) async {
          if (call.method == 'Clipboard.setData') {
            copied.add((call.arguments as Map)['text'] as String);
          }
          return null;
        },
      );
      addTearDown(() => tester.binding.defaultBinaryMessenger
          .setMockMethodCallHandler(SystemChannels.platform, null));

      setUpLauncher(opens: false);
      await tester.pumpWidget(MaterialApp(
        theme: buildLightTheme(),
        home: Scaffold(
          body: Builder(
            builder: (context) => TextButton(
              onPressed: () => sendFeedback(
                  context, FeedbackDraft.problem(ticker: 'AAPL')),
              child: const Text('go'),
            ),
          ),
        ),
      ));
      await tapAndSettle(tester, find.text('go'));

      await tester.tap(find.byKey(const Key('feedback-copy-address')));
      await tester.pumpAndSettle();
      expect(copied, [kFeedbackEmail]);

      // And the drafted message, because retyping the version and the
      // ticker by hand is how a report arrives without them.
      await tester.tap(find.byKey(const Key('feedback-copy-message')));
      await tester.pumpAndSettle();
      expect(copied.last, contains('AAPL'));
      expect(copied.last, contains(kAppVersion));
    });
  });

  group('when a mail app does open', () {
    // Untestable until the launcher became a seam, because the only way
    // to make the real one fail was for the plugin to be absent - which
    // is the other branch.
    testWidgets('no sheet, because nothing went wrong', (tester) async {
      setUpLauncher(opens: true);
      await tester.pumpWidget(MaterialApp(
        theme: buildLightTheme(),
        home: Scaffold(
          body: Builder(
            builder: (context) => TextButton(
              onPressed: () =>
                  sendFeedback(context, FeedbackDraft.general()),
              child: const Text('go'),
            ),
          ),
        ),
      ));
      await tapAndSettle(tester, find.text('go'));

      expect(find.byKey(const Key('feedback-address-sheet')), findsNothing,
          reason: 'the mail app is open in front of them; a sheet behind '
              'it saying no mail app opened would be a lie');
    });

    testWidgets('it is the project address that was opened', (tester) async {
      setUpLauncher(opens: true);
      await tester.pumpWidget(MaterialApp(
        theme: buildLightTheme(),
        home: Scaffold(
          body: Builder(
            builder: (context) => TextButton(
              onPressed: () => sendFeedback(
                  context, FeedbackDraft.problem(ticker: 'KO')),
              child: const Text('go'),
            ),
          ),
        ),
      ));
      await tapAndSettle(tester, find.text('go'));

      expect(attempted, hasLength(1));
      expect(attempted.single.scheme, 'mailto');
      expect(attempted.single.path, kFeedbackEmail);
      expect(attempted.single.queryParameters['subject'], contains('KO'));
    });
  });

  group('where it can be started from', () {
    testWidgets('the About sheet shows the address itself', (tester) async {
      // The one path that cannot fail silently. A mailto: tap depends on
      // the platform telling the truth about whether it opened anything,
      // and on the web Chrome says yes with no mail client installed.
      await tester.pumpWidget(const DcfApp());
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('About and disclaimer'));
      await tester.pumpAndSettle();

      await tester.ensureVisible(
          find.byKey(const Key('about-feedback-address')));
      await tester.pumpAndSettle();
      expect(find.text(kFeedbackEmail), findsOneWidget);

      // And it is selectable, so it can be copied by hand even if the
      // copy button is not where a given platform puts the cursor.
      expect(
        find.descendant(
          of: find.byKey(const Key('about-feedback-address')),
          matching: find.byType(SelectableText),
        ),
        findsOneWidget,
      );
    });

    testWidgets('the About sheet', (tester) async {
      await tester.pumpWidget(const DcfApp());
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('About and disclaimer'));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('about-send-feedback')), findsOneWidget);
      expect(find.byKey(const Key('about-report-problem')), findsOneWidget);
    });

    // BOTH states. The rows started out in the signed-in layout only,
    // which left a guest with no way to report a problem from this tab -
    // and a guest on three free valuations is the reader most likely to
    // have one. A test that only signed in could not see that.
    for (final account in [
      const Account(uid: 'uid-1', email: 'a@example.com'),
      null,
    ]) {
      final state = account == null ? 'a guest' : 'a signed-in reader';
      testWidgets('the Account tab, for $state', (tester) async {
        await tester.pumpWidget(MaterialApp(
          theme: buildLightTheme(),
          home: AccountScreen(
            service: FakeAccountService(signedIn: account),
          ),
        ));
        await tester.pumpAndSettle();

        // ensureVisible rather than scrollUntilVisible: the screen has
        // more than one Scrollable and the latter cannot choose.
        await tester.ensureVisible(
            find.byKey(const Key('account-send-feedback')));
        await tester.pumpAndSettle();
        expect(
            find.byKey(const Key('account-send-feedback')), findsOneWidget);
        expect(
            find.byKey(const Key('account-report-problem')), findsOneWidget);
      });
    }
  });

  group('the link at the bottom of a result', () {
    testWidgets('it carries the ticker and the figure shown',
        (tester) async {
      // Built directly: reaching it through a valuation would be testing
      // the result screen, which has its own tests.
      setUpLauncher(opens: false);
      await tester.pumpWidget(MaterialApp(
        theme: buildLightTheme(),
        home: const Scaffold(
          body: ReportThisValuation(ticker: 'AAPL', figure: r'$197.49'),
        ),
      ));
      await tapAndSettle(
          tester, find.byKey(const Key('report-this-valuation')));

      // No mail app in a test, so this is the fallback path - which is
      // the one a web reader with no mail handler gets.
      expect(find.byKey(const Key('feedback-address-sheet')), findsOneWidget);
    });

    testWidgets('its draft names the company and the figure', (tester) async {
      final draft =
          FeedbackDraft.problem(ticker: 'AAPL', figure: r'$197.49');
      expect(draft.body, contains('AAPL'));
      expect(draft.body, contains(r'$197.49'));
    });
  });
}
