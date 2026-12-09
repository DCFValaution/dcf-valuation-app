/// Content under the status bar, on a device that has one.
///
/// WHAT WAS WRONG
/// --------------
/// Reported from a real Android phone: on Watchlist, "Updated 6 Dec" was
/// drawn over the clock, and on Saved the first card sat under the status
/// icons - in portrait AND in landscape. Nowhere else in the app, because
/// every other screen already had an AppBar and an AppBar reserves the
/// inset as a side effect of existing. These two tabs had no Scaffold of
/// their own at all, so their content began at y=0.
///
/// WHY A TEST DID NOT CATCH IT
/// ---------------------------
/// Every widget test in this suite renders at a zero inset, which is a
/// device nobody owns. The whole bug lives in the difference, so these
/// tests set `padding.top` and nothing else: a screen that does the right
/// thing passes at any inset, and a screen that ignores it can only pass
/// at zero.
///
/// The fix is the AppBar rather than a bare SafeArea, because the report
/// asked for two things at once - the inset AND a page title - and on a
/// phone they are the same problem: once a reader has scrolled, the
/// bottom bar's label is the only thing naming the tab.
library;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:dcf_app/account_service.dart';
import 'package:dcf_app/app_shell.dart';
import 'package:dcf_app/guest_tab.dart';
import 'package:dcf_app/saves_screen.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/user_data_store.dart';
import 'package:dcf_app/watchlist_screen.dart';

import 'accounts_test.dart' show fakeApi;

/// A notch, roughly an Android status bar's worth.
const inset = EdgeInsets.only(top: 44);

/// A notch at the left, which is where it goes in landscape.
const landscape = EdgeInsets.only(left: 44, top: 24);

Widget onDevice(Widget child, {EdgeInsets padding = inset}) => MaterialApp(
  theme: buildDarkTheme(),
  home: MediaQuery(
    data: MediaQueryData(size: const Size(400, 800), padding: padding),
    child: child,
  ),
);

Future<FakeUserDataStore> withOneFollowed() async {
  final store = FakeUserDataStore();
  await store.addTicker('AAPL');
  return store;
}

void main() {
  group('the page title', () {
    testWidgets('Watchlist is named at the top of its own tab', (
      tester,
    ) async {
      await tester.pumpWidget(onDevice(
        WatchlistScreen(store: await withOneFollowed(), api: fakeApi()),
      ));
      await tester.pumpAndSettle();

      expect(find.text('Watchlist'), findsOneWidget);
    });

    testWidgets('Saved is named at the top of its own tab', (tester) async {
      await tester.pumpWidget(onDevice(SavesScreen(store: FakeUserDataStore())));
      await tester.pumpAndSettle();

      expect(find.text('Saved'), findsOneWidget);
    });

    testWidgets('a guest sees the tab name too, not only the pitch', (
      tester,
    ) async {
      // The guest stands in for the real screen, so it needs the real
      // screen's title. Without it, signing in would rename the page.
      await tester.pumpWidget(onDevice(GuestTab(
        accounts: FakeAccountService(),
        icon: Icons.visibility_outlined,
        pageTitle: 'Watchlist',
        title: 'Keep an eye on companies',
        body: 'Sign in to follow companies.',
      )));
      await tester.pumpAndSettle();

      expect(find.text('Watchlist'), findsOneWidget, reason: 'the page title');
      expect(find.text('Keep an eye on companies'), findsOneWidget,
          reason: 'and the headline inside it, which is a different string');
    });
  });

  group('nothing is drawn under the status bar', () {
    /// Every piece of text on screen starts below the inset.
    void expectClearOf(WidgetTester tester, double top) {
      final texts = find.byType(Text).evaluate();
      expect(texts, isNotEmpty, reason: 'nothing rendered to check');
      for (final element in texts) {
        final box = element.renderObject as RenderBox?;
        if (box == null || !box.hasSize || box.size.isEmpty) continue;
        final y = box.localToGlobal(Offset.zero).dy;
        final label = (element.widget as Text).data ?? '<rich>';
        expect(y, greaterThanOrEqualTo(top),
            reason: '"$label" is drawn at $y, inside the top inset of $top');
      }
    }

    testWidgets('the watchlist, with a row in it', (tester) async {
      // A row is the case that was reported: "Updated 6 Dec" over the
      // clock is a list row, not the empty state.
      await tester.pumpWidget(onDevice(
        WatchlistScreen(store: await withOneFollowed(), api: fakeApi()),
      ));
      await tester.pumpAndSettle();

      expectClearOf(tester, 44);
    });

    testWidgets('the watchlist, empty', (tester) async {
      await tester.pumpWidget(onDevice(
        WatchlistScreen(store: FakeUserDataStore(), api: fakeApi()),
      ));
      await tester.pumpAndSettle();

      expectClearOf(tester, 44);
    });

    testWidgets('Saved, empty', (tester) async {
      await tester.pumpWidget(onDevice(SavesScreen(store: FakeUserDataStore())));
      await tester.pumpAndSettle();

      expectClearOf(tester, 44);
    });

    testWidgets('Saved, with a save in it', (tester) async {
      final store = FakeUserDataStore();
      await store.putSave(
        name: 'AAPL — base case',
        ticker: 'AAPL',
        assumptions: const {'years_two_to_five_growth': 0.08},
        savedValue: 180.0,
      );
      await tester.pumpWidget(onDevice(SavesScreen(store: store)));
      await tester.pumpAndSettle();

      expectClearOf(tester, 44);
    });

    testWidgets('a guest tab', (tester) async {
      await tester.pumpWidget(onDevice(GuestTab(
        accounts: FakeAccountService(),
        icon: Icons.bookmark_border_rounded,
        pageTitle: 'Saved',
        title: 'Keep your valuations',
        body: 'Sign in to save a valuation.',
      )));
      await tester.pumpAndSettle();

      expectClearOf(tester, 44);
    });

    testWidgets('in landscape, where the notch is at the side', (
      tester,
    ) async {
      // Reported in landscape as well as portrait, and the insets are a
      // different shape there: a smaller top and a real left.
      await tester.pumpWidget(onDevice(
        WatchlistScreen(store: await withOneFollowed(), api: fakeApi()),
        padding: landscape,
      ));
      await tester.pumpAndSettle();

      expectClearOf(tester, 24);
    });
  });
  group('the shell is the backstop, not the fix', () {
    /// The shell at a width that draws the rail, with a home indicator.
    Widget shell({required Size size, required EdgeInsets padding}) =>
        MediaQuery(
          data: MediaQueryData(size: size, padding: padding),
          child: MaterialApp(
            theme: buildLightTheme(),
            home: AppShell(
              api: fakeApi(),
              accounts: FakeAccountService(
                signedIn: const Account(uid: 'uid-1', email: 'a@example.com'),
              ),
              storeFor: (_) => FakeUserDataStore(),
            ),
          ),
        );

    testWidgets('beside the rail the bottom and the side are reserved', (
      tester,
    ) async {
      // There is no bottom bar in the wide layout, so Flutter pads
      // nothing: the last row of a list would sit in the gesture area.
      // Below the breakpoint the NavigationBar does this itself, which
      // is why the SafeArea takes `bottom: rail` rather than `true`.
      // A left inset too: in landscape the notch is at one end of the
      // screen, and in the wide layout the rail is what sits there. No
      // tab's AppBar can help with that, because the rail is outside
      // every tab.
      await tester.pumpWidget(shell(
        size: const Size(1200, 800),
        padding: const EdgeInsets.only(left: 44, bottom: 34),
      ));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('side-rail')), findsOneWidget,
          reason: 'this test is about the wide layout');
      final area = tester.getRect(find.byType(AppShell));
      final rail = tester.getRect(find.byKey(const Key('side-rail')));
      expect(rail.bottom, lessThanOrEqualTo(area.bottom - 34),
          reason: 'the rail runs into the home indicator');
      expect(rail.left, greaterThanOrEqualTo(area.left + 44),
          reason: 'the rail is drawn into the side notch');
    });

    testWidgets('below the breakpoint the bottom bar still reaches the edge', (
      tester,
    ) async {
      // The fact that lets the SafeArea take `bottom: true` in both
      // layouts instead of a condition. Scaffold hands its body
      // EdgeInsets.zero at the bottom whenever it has a bottom bar, so
      // the SafeArea adds nothing here, and the bar pads inside itself
      // and reaches the physical edge. If that ever changed, `true`
      // would start showing as a gap above the bar and this fails.
      await tester.pumpWidget(shell(
        size: const Size(400, 800),
        padding: const EdgeInsets.only(bottom: 34),
      ));
      await tester.pumpAndSettle();

      final area = tester.getRect(find.byType(AppShell));
      final nav = find.byKey(const Key('bottom-nav'));
      expect(nav, findsOneWidget);
      expect(tester.getRect(nav).bottom, area.bottom,
          reason: 'the bar itself reaches the edge and pads inside');
    });
  });
}
