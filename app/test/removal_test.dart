/// Removing a row, and getting it back.
///
/// WHAT CAME BEFORE
/// ----------------
/// The two tabs disagreed in opposite directions. A watchlist row could
/// only be swiped away - no visible control, so on a desktop browser it
/// could not be removed at all - with no confirmation and no way back. A
/// save could only be deleted through a menu behind a confirmation
/// dialog, and could not be swiped. One asked permission for everything,
/// the other asked for nothing, and neither could be undone.
///
/// The tests below are about the two things that make undo real rather
/// than decorative: that the record comes back AS IT WAS - its figure,
/// its position, its schema version - and that the bar offering it
/// appears at all, which is the part that silently did not work when the
/// messenger was looked up after the row had gone.
library;

import 'package:dcf_app/removal.dart';
import 'package:dcf_app/save_actions.dart';
import 'package:dcf_app/saves_screen.dart';
import 'package:dcf_app/account_service.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/user_data_store.dart';
import 'package:dcf_app/valuation_api.dart';
import 'package:dcf_app/watchlist_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

/// The watchlist asks the API for today's figures the moment it has rows.
///
/// Answered at once, and refused. A client that never answers leaves the
/// API's own 90-second timeout pending when the tree is torn down, which
/// fails every test in the file for a reason that has nothing to do with
/// removal. Refusing is the state the screen was built for anyway: the
/// seeded rows stay on screen under "Showing what you last saw", which is
/// what these tests read.
class _NeverAnswers extends http.BaseClient {
  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async =>
      http.StreamedResponse(const Stream<List<int>>.empty(), 503);
}

/// Let the undo bar time out.
///
/// It holds a six-second timer, and a timer still pending when the tree
/// is disposed is a test failure - the same check that catches a widget
/// leaking one in the app.
Future<void> letTheBarGo(WidgetTester tester) async {
  await tester.pump(kUndoWindow + const Duration(seconds: 1));
  await tester.pumpAndSettle();
}

final undoBar = find.byKey(const Key('undo-removal'));
final undoButton = find.widgetWithText(SnackBarAction, 'Undo');

Future<FakeUserDataStore> seededWatchlist() async {
  final store = FakeUserDataStore();
  await store.addTicker('AAPL');
  await store.addTicker('MSFT');
  await store.addTicker('KO');
  await store.cacheRows([
    const WatchlistEntry(
      ticker: 'AAPL',
      name: 'Apple Inc.',
      lastValue: 194.99,
      lastPrice: 231.40,
    ),
    const WatchlistEntry(
      ticker: 'MSFT',
      name: 'Microsoft Corporation',
      lastValue: 468.12,
      lastPrice: 429.80,
    ),
    const WatchlistEntry(
      ticker: 'KO',
      name: 'The Coca-Cola Company',
      lastValue: 61.05,
      lastPrice: 70.22,
    ),
  ]);
  // The seeding itself calls addTicker. Tests below read `calls` to tell
  // putting back apart from adding again, and would be reading the
  // fixture rather than the screen.
  store.calls.clear();
  return store;
}

Future<void> pumpWatchlist(WidgetTester tester, UserDataStore store) async {
  await tester.pumpWidget(
    MaterialApp(
      theme: buildLightTheme(),
      home: Scaffold(
        body: WatchlistScreen(
          store: store,
          api: ValuationApi(client: _NeverAnswers()),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> pumpSaves(WidgetTester tester, UserDataStore store) async {
  await tester.pumpWidget(
    MaterialApp(
      theme: buildLightTheme(),
      home: Scaffold(body: SavesScreen(store: store)),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  group('the watchlist', () {
    testWidgets('has a control that does not need a finger', (tester) async {
      // Swipe was the whole story, and there is no swipe on the desktop
      // browser this app is mostly read in: those rows could not be
      // removed at all.
      final store = await seededWatchlist();
      await pumpWatchlist(tester, store);

      expect(find.byKey(const Key('remove-MSFT')), findsOneWidget);

      await tester.tap(find.byKey(const Key('remove-MSFT')));
      await tester.pumpAndSettle();

      expect(find.text('MSFT'), findsNothing);
      expect(store.calls, contains('removeTicker:MSFT'));
      await letTheBarGo(tester);
    });

    testWidgets('offers it back instead of asking first', (tester) async {
      final store = await seededWatchlist();
      await pumpWatchlist(tester, store);

      await tester.tap(find.byKey(const Key('remove-MSFT')));
      await tester.pumpAndSettle();

      // No dialog anywhere in the flow: the row is already gone.
      expect(find.byType(AlertDialog), findsNothing);
      expect(
        undoBar,
        findsOneWidget,
        reason: 'the bar is looked up through a messenger captured '
            'BEFORE the write - after it, the row and its context are '
            'gone and the bar silently never appears',
      );
      expect(find.text('MSFT removed from your watchlist.'), findsOneWidget);
      await letTheBarGo(tester);
    });

    testWidgets('UNDO BRINGS THE FIGURE BACK, not just the ticker', (
      tester,
    ) async {
      // The point of the whole restoreTicker method. Removing drops the
      // cached row with the ticker, so an undo that merely added it again
      // would hand back a company reading "—" until a refresh landed -
      // 19.4 seconds against a cold instance when that was measured.
      final store = await seededWatchlist();
      await pumpWatchlist(tester, store);

      await tester.tap(find.byKey(const Key('remove-MSFT')));
      await tester.pumpAndSettle();
      await tester.tap(undoButton);
      await tester.pumpAndSettle();

      expect(find.text('MSFT'), findsOneWidget);
      expect(
        find.text('\$468.12'),
        findsOneWidget,
        reason: 'the row they were looking at, not a blank one',
      );
      expect(find.text('\$429.80'), findsOneWidget);
      expect(store.calls, contains('restoreTicker:MSFT'));
      expect(
        store.calls,
        isNot(contains('addTicker:MSFT')),
        reason: 'adding again is a different thing from putting back',
      );
      await letTheBarGo(tester);
    });

    testWidgets('undo puts it back WHERE IT WAS', (tester) async {
      // Appending means a row removed by accident from the middle of a
      // long list reappears at the bottom of it, which is not the list
      // the reader had.
      final store = await seededWatchlist();
      await pumpWatchlist(tester, store);

      await tester.tap(find.byKey(const Key('remove-MSFT')));
      await tester.pumpAndSettle();
      await tester.tap(undoButton);
      await tester.pumpAndSettle();

      final msft = tester.getTopLeft(find.text('MSFT')).dy;
      final ko = tester.getTopLeft(find.text('KO')).dy;
      expect(
        msft,
        lessThan(ko),
        reason: 'it was the second of three and belongs there again',
      );
      await letTheBarGo(tester);
    });

    testWidgets('THE BAR SURVIVES REMOVING THE LAST ROW', (tester) async {
      // The ordering bug, and the case that exposes it.
      //
      // A real write goes to Firestore and back; the stream it feeds
      // delivers the new list first and repaints the screen. For a row
      // in the middle of a list that is harmless - the list's elements
      // are recycled by index, so the context a handler captured is
      // still mounted, now showing a different company. Remove the LAST
      // row and there is nothing to recycle into: the list is replaced
      // by the empty state and every row context with it. Looking the
      // messenger up after the write then finds a dead context and the
      // bar silently never appears - removal looking exactly as it did
      // before, with no undo and no error. The screen resolves the
      // messenger BEFORE the write for this reason.
      final store = FakeUserDataStore();
      await store.addTicker('AAPL');
      await store.cacheRows([
        const WatchlistEntry(
          ticker: 'AAPL',
          name: 'Apple Inc.',
          lastValue: 194.99,
          lastPrice: 231.40,
        ),
      ]);
      store.writeDelay = const Duration(milliseconds: 300);
      await pumpWatchlist(tester, store);

      await tester.tap(find.byKey(const Key('remove-AAPL')));
      await tester.pumpAndSettle();
      expect(
        find.text('Nothing on your watchlist yet'),
        findsOneWidget,
        reason: 'the row goes on the stream event, before the write has '
            'come back - which is the whole problem',
      );

      // Now let the write return, which is when the bar is asked for.
      await tester.pump(const Duration(milliseconds: 400));
      await tester.pumpAndSettle();
      expect(undoBar, findsOneWidget);
      await letTheBarGo(tester);
    });

    testWidgets('still swipes away, where there is a finger', (tester) async {
      final store = await seededWatchlist();
      await pumpWatchlist(tester, store);

      await tester.drag(
        find.byKey(const Key('dismiss-MSFT')),
        const Offset(-600, 0),
      );
      await tester.pumpAndSettle();

      expect(find.text('MSFT'), findsNothing);
      expect(
        undoBar,
        findsOneWidget,
        reason: 'a swipe is the same removal and gets the same undo',
      );
      await letTheBarGo(tester);
    });
  });

  group('saved valuations', () {
    testWidgets('delete no longer asks, and can be undone', (tester) async {
      final store = FakeUserDataStore();
      final id = await store.putSave(
        name: 'Apple, lower growth',
        ticker: 'AAPL',
        assumptions: const {'revenue_growth': 0.04},
        savedValue: 182.40,
      );
      await pumpSaves(tester, store);

      await tester.tap(find.byKey(Key('save-menu-$id')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Delete'));
      await tester.pumpAndSettle();

      expect(
        find.byKey(const Key('save-delete-confirm')),
        findsNothing,
        reason: 'the dialog taxed every deliberate delete two taps',
      );
      expect(find.text('Apple, lower growth'), findsNothing);
      expect(undoBar, findsOneWidget);
      await letTheBarGo(tester);
    });

    testWidgets('UNDO DOES NOT RESTAMP THE SCHEMA VERSION', (tester) async {
      // The sharp edge. `putSave` stamps the current version on every
      // write, so undoing through it would hand back a save marked as
      // today's shape - dropping the "saved under an older model" badge
      // from a save the reader never opened and never accepted. Same
      // reason renaming does not go through putSave.
      final store = FakeUserDataStore();
      final id = await store.putSave(
        name: 'An old one',
        ticker: 'AAPL',
        assumptions: const {'revenue_growth': 0.04},
        savedValue: 182.40,
      );
      // Age it, through the same restore path the app uses.
      final fresh = (await store.rawSave(id))!;
      await store.restoreSave(id, {...fresh, 'schema_version': 2});
      store.calls.clear();

      await pumpSaves(tester, store);
      expect(
        find.byKey(Key('save-badge-$id')),
        findsOneWidget,
        reason: 'fixture sanity: it is marked as an older model',
      );

      await tester.tap(find.byKey(Key('save-menu-$id')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Delete'));
      await tester.pumpAndSettle();
      await tester.tap(undoButton);
      await tester.pumpAndSettle();

      expect(
        (await store.rawSave(id))!['schema_version'],
        2,
        reason: 'it came back as it was, not as it would be written '
            'today',
      );
      expect(
        find.byKey(Key('save-badge-$id')),
        findsOneWidget,
        reason: 'and the badge the reader has not dismissed is still '
            'on it',
      );
      expect(store.calls, isNot(contains('putSave')));
      await letTheBarGo(tester);
    });

    testWidgets('swipes away too, which it never used to', (tester) async {
      final store = FakeUserDataStore();
      final id = await store.putSave(
        name: 'Apple, lower growth',
        ticker: 'AAPL',
        assumptions: const {'revenue_growth': 0.04},
        savedValue: 182.40,
      );
      await pumpSaves(tester, store);

      await tester.drag(
        find.byKey(Key('dismiss-save-$id')),
        const Offset(-600, 0),
      );
      await tester.pumpAndSettle();

      expect(find.text('Apple, lower growth'), findsNothing);
      expect(undoBar, findsOneWidget);
      await letTheBarGo(tester);
    });
  });

  group('the rest of the app keeps up', () {
    testWidgets('removing from the tab turns the valuation button back', (
      tester,
    ) async {
      // Two screens, one store. The button on the valuation reads the
      // list rather than remembering its own taps, and this is the case
      // that proves it: the change comes from somewhere the button never
      // hears about directly.
      final store = await seededWatchlist();
      await tester.pumpWidget(
        MaterialApp(
          theme: buildLightTheme(),
          home: Scaffold(
            body: Column(
              children: [
                SaveActions(
                  ticker: 'MSFT',
                  companyName: 'Microsoft Corporation',
                  assumptions: const {'operating_margin': 0.42},
                  value: 468.12,
                  accounts: FakeAccountService(
                    signedIn: const Account(
                      uid: 'uid-1',
                      email: 'a@example.com',
                    ),
                  ),
                  storeFor: (_) => store,
                ),
                Expanded(
                  child: WatchlistScreen(
                    store: store,
                    api: ValuationApi(client: _NeverAnswers()),
                  ),
                ),
              ],
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.text('On watchlist'),
        findsOneWidget,
        reason: 'fixture sanity: MSFT is on the seeded list',
      );

      await tester.tap(find.byKey(const Key('remove-MSFT')));
      await tester.pumpAndSettle();

      expect(find.text('Add to watchlist'), findsOneWidget);
      expect(find.text('On watchlist'), findsNothing);
      await letTheBarGo(tester);
    });
  });
}
