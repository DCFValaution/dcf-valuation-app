/// The watchlist against the shape it is really stored in.
///
/// WHY A SECOND STORE DOUBLE
/// -------------------------
/// `FakeUserDataStore` keeps tickers in a list and rows in a separate
/// map, so a row survives anything that does not touch that map. The
/// real store keeps ONE document - `{tickers: [...], rows: {...}}` - and
/// every write rebuilds it. Those are different enough that a bug in the
/// document shape cannot be caught by the convenient double, and one
/// was: a company put back by Undo came back on the live site as a bare
/// "MSFT" with dashes where its figures had been, while the document
/// itself was right, and a page reload showed them.
///
/// So [_DocumentStore] below holds exactly one map and runs the REAL
/// transforms over it - `watchlistAfterRemove`, `watchlistAfterRestore`,
/// `watchlistAfterCache` - reading back through `watchlistFromDocument`,
/// which is what the screen reads through. Nothing here reimplements
/// them.
library;

import 'dart:async';

import 'package:dcf_app/removal.dart';
import 'package:dcf_app/saved_valuation.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/user_data_store.dart';
import 'package:dcf_app/valuation_api.dart';
import 'package:dcf_app/watchlist_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

/// One document, the real transforms, and a round trip through JSON -
/// the three things the in-memory double skips.
class _DocumentStore implements UserDataStore {
  _DocumentStore(this.doc);

  Map<String, dynamic> doc;
  final _changes = StreamController<List<WatchlistEntry>>.broadcast();

  /// How long a write takes to come back, as Firestore's would.
  Duration writeDelay = Duration.zero;

  List<String> get tickers =>
      (doc['tickers'] as List?)?.cast<String>() ?? const [];
  Map<String, Object?> get rows =>
      Map<String, Object?>.from((doc['rows'] as Map?) ?? const {});

  Future<void> _write(Map<String, Object?> next) async {
    doc = Map<String, dynamic>.from(next);
    _changes.add(watchlistFromDocument(doc));
    if (writeDelay != Duration.zero) await Future.delayed(writeDelay);
  }

  @override
  Stream<List<WatchlistEntry>> watchlist() async* {
    yield watchlistFromDocument(doc);
    yield* _changes.stream;
  }

  @override
  Future<void> addTicker(String t) async {
    final next = watchlistAfterAdd(doc, t);
    if (next != null) await _write(next);
  }

  @override
  Future<void> removeTicker(String t) => _write(watchlistAfterRemove(doc, t));

  @override
  Future<void> restoreTicker(WatchlistEntry e, {int? at}) =>
      _write(watchlistAfterRestore(doc, e, at));

  @override
  Future<void> cacheRows(List<WatchlistEntry> fresh) async {
    if (fresh.isEmpty) return;
    await _write(watchlistAfterCache(doc, fresh));
  }

  @override
  Stream<List<SavedRef>> saves() => const Stream.empty();
  @override
  Future<Map<String, Object?>?> rawSave(String id) async => null;
  @override
  Future<void> restoreSave(String id, Map<String, Object?> raw) async {}
  @override
  Future<void> deleteSave(String id) async {}
  @override
  Future<void> renameSave(String id, String name) async {}
  @override
  Future<LoadedSave> openSave(String id) async => throw UnimplementedError();
  @override
  Future<String> putSave({
    String? id,
    required String name,
    required String ticker,
    required Map<String, double> assumptions,
    double? savedValue,
  }) async =>
      'x';
}

/// The watchlist endpoint, answering when it is told to.
///
/// A cold Render instance took 19.4 seconds to wake when that was
/// measured, and the undo bar is up for six. So the interesting case is
/// not "the refresh failed", it is "the reader undid something while a
/// refresh was still in the air".
class _SlowApi extends http.BaseClient {
  _SlowApi(this.body, {this.delay = Duration.zero, this.fail = false});

  /// A different answer per call, for the sequences where what the first
  /// request returns decides whether a second one ever happens.
  /// One answer and one delay per call. The sequence that matters needs
  /// the FIRST refresh - the one the screen makes on opening - to come
  /// back at once, so that the slow one is the refresh the removal
  /// started, which is the request still in the air when Undo is pressed.
  _SlowApi.scripted(this.bodies, {this.delays = const []})
      : body = '',
        delay = Duration.zero,
        fail = false;

  List<String> bodies = const [];
  List<Duration> delays = const [];
  final String body;
  final Duration delay;
  final bool fail;
  int calls = 0;
  final List<String> asked = [];

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    calls++;
    asked.add(request.url.queryParameters['tickers'] ?? '');
    final wait = delays.isEmpty
        ? delay
        : delays[calls - 1 < delays.length ? calls - 1 : delays.length - 1];
    if (wait != Duration.zero) await Future.delayed(wait);
    if (fail) return http.StreamedResponse(const Stream.empty(), 503);
    final answer = bodies.isEmpty
        ? body
        : bodies[calls - 1 < bodies.length ? calls - 1 : bodies.length - 1];
    return http.StreamedResponse(
      Stream.value(answer.codeUnits),
      200,
      headers: const {'content-type': 'application/json'},
    );
  }
}

String payload(List<(String, String, double, double)> rows) =>
    '{"rows":[${rows.map((r) => '{"ticker":"${r.$1}","name":"${r.$2}",'
        '"intrinsic_value_per_share":${r.$3},"current_price":${r.$4}}').join(',')}]}';

final threeCompanies = payload([
  ('AAPL', 'Apple Inc.', 194.99, 231.40),
  ('MSFT', 'Microsoft Corporation', 468.12, 429.80),
  ('KO', 'The Coca-Cola Company', 61.05, 70.22),
]);

/// A document as the screen would have left it: three companies, each
/// with the figures and the date of the last refresh.
Map<String, dynamic> seeded() {
  final asOf = DateTime.utc(2026, 11, 29, 16).toIso8601String();
  return {
    'tickers': ['AAPL', 'MSFT', 'KO'],
    'rows': {
      'AAPL': {
        'name': 'Apple Inc.',
        'value': 194.99,
        'price': 231.40,
        'as_of': asOf,
      },
      'MSFT': {
        'name': 'Microsoft Corporation',
        'value': 468.12,
        'price': 429.80,
        'as_of': asOf,
      },
      'KO': {
        'name': 'The Coca-Cola Company',
        'value': 61.05,
        'price': 70.22,
        'as_of': asOf,
      },
    },
  };
}

Future<void> _pump(
  WidgetTester tester,
  _DocumentStore store,
  http.Client client,
) async {
  await tester.pumpWidget(MaterialApp(
    theme: buildLightTheme(),
    home: Scaffold(
      body: WatchlistScreen(
        store: store,
        api: ValuationApi(client: client),
      ),
    ),
  ));
  await tester.pumpAndSettle();
}

void main() {
  group('the document survives a round trip', () {
    test('removing REALLY removes the cached row', () {
      // Firestore's `merge: true` writes leaf paths: it adds and
      // overwrites keys and can never delete one, so the old merged write
      // left every removed company's row in the document for ever.
      final after = watchlistAfterRemove(seeded(), 'MSFT');
      expect((after['tickers'] as List), ['AAPL', 'KO']);
      expect((after['rows'] as Map).containsKey('MSFT'), isFalse,
          reason: 'the row goes with the ticker, or it accumulates');
    });

    test('restoring puts the figures back, in position', () {
      final removed = watchlistAfterRemove(seeded(), 'MSFT');
      final entry =
          watchlistFromDocument(seeded()).firstWhere((r) => r.ticker == 'MSFT');
      final back =
          watchlistAfterRestore(Map<String, dynamic>.from(removed), entry, 1);

      final rows = watchlistFromDocument(Map<String, dynamic>.from(back));
      expect(rows.map((r) => r.ticker), ['AAPL', 'MSFT', 'KO']);
      final msft = rows[1];
      expect(msft.name, 'Microsoft Corporation');
      expect(msft.lastValue, 468.12);
      expect(msft.lastPrice, 429.80);
      expect(msft.asOf, isNotNull,
          reason: 'without the date the status line reads "Not valued yet"');
    });

    test('a partial refresh does not blank the rest', () {
      final after = watchlistAfterCache(seeded(), [
        const WatchlistEntry(
            ticker: 'AAPL', name: 'Apple Inc.', lastValue: 1, lastPrice: 2),
      ]);
      final rows = watchlistFromDocument(Map<String, dynamic>.from(after));
      expect(rows.firstWhere((r) => r.ticker == 'KO').lastValue, 61.05);
    });
  });

  group('undo while a refresh is in the air', () {
    testWidgets('THE RESTORED ROW SHOWS ITS FIGURES AT ONCE', (tester) async {
      // The live bug. Removing starts a refresh for the SHORTER list;
      // against a cold instance that request is still out when the undo
      // bar is pressed six seconds later.
      final store = _DocumentStore(seeded());
      final api = _SlowApi(threeCompanies, delay: const Duration(seconds: 12));
      await _pump(tester, store, api);
      expect(find.text('MSFT'), findsOneWidget);

      await tester.tap(find.byKey(const Key('remove-MSFT')));
      await tester.pumpAndSettle();
      expect(find.text('MSFT'), findsNothing);

      await tester.tap(find.widgetWithText(SnackBarAction, 'Undo'));
      await tester.pumpAndSettle();

      expect(find.text('MSFT'), findsOneWidget);
      expect(find.text('\$468.12'), findsOneWidget,
          reason: 'it came back bare on the live site - name gone, dashes '
              'for the figures - until the page was reloaded');
      expect(find.text('\$429.80'), findsOneWidget);
      expect(find.text('Not valued yet'), findsNothing,
          reason: 'the rows carry their dates, so the line cannot say this');

      await tester.pump(const Duration(seconds: 15));
      await tester.pumpAndSettle();
    });

    testWidgets('AND THE COMPANY PUT BACK IS ASKED ABOUT', (tester) async {
      // _maybeRefresh gives up while a refresh is running, and only runs
      // from `build`. So whether the restored company ever gets priced
      // rests on another stream event arriving afterwards to trigger a
      // rebuild - and the thing that usually provides one is the refresh
      // writing its results.
      //
      // Here the first refresh returns NOTHING, which is what a backend
      // that knows none of the tickers does. cacheRows writes nothing, no
      // event arrives, no rebuild happens, and without the catch-up the
      // company put back is never asked about at all: it keeps the figure
      // it had, beside rows that moved on, with nothing saying why.
      final store = _DocumentStore(seeded());
      final api = _SlowApi.scripted(
        // open (answers at once), then the removal's refresh (slow, and
        // it prices nothing), then whatever is asked for next.
        [threeCompanies, '{"rows":[]}', threeCompanies],
        delays: const [
          Duration.zero,
          Duration(seconds: 12),
          Duration.zero,
        ],
      );
      await _pump(tester, store, api);

      await tester.tap(find.byKey(const Key('remove-MSFT')));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(SnackBarAction, 'Undo'));
      await tester.pumpAndSettle();

      await tester.pump(const Duration(seconds: 15));
      await tester.pumpAndSettle();
      await tester.pump(const Duration(seconds: 15));
      await tester.pumpAndSettle();

      expect(api.calls, greaterThan(2),
          reason: 'the list changed while the removal refresh was in the air');
      expect(api.asked.last.split(',')..sort(), ['AAPL', 'KO', 'MSFT'],
          reason: 'the last thing it asked for has to be the list on screen');
    });
  });

  group('the only company on the list', () {
    // The reported case, and it is not the same path as a row among
    // others: removing the last one empties the list, and the builder
    // returns the empty state WITHOUT calling _maybeRefresh - so
    // _lastRefreshed still names the company that just went, and the
    // screen has no record of showing nothing.
    Map<String, dynamic> justMsft() => {
          'tickers': ['MSFT'],
          'rows': {
            'MSFT': {
              'name': 'Microsoft Corporation',
              'value': 468.12,
              'price': 429.80,
              'as_of': DateTime.utc(2026, 11, 29, 16).toIso8601String(),
            },
          },
        };

    testWidgets('comes back with its figures, not bare', (tester) async {
      final store = _DocumentStore(justMsft());
      final api = _SlowApi(threeCompanies);
      await _pump(tester, store, api);
      expect(find.text('\$468.12'), findsOneWidget);

      await tester.tap(find.byKey(const Key('remove-MSFT')));
      await tester.pumpAndSettle();
      expect(find.text('Nothing on your watchlist yet'), findsOneWidget);

      await tester.tap(find.widgetWithText(SnackBarAction, 'Undo'));
      await tester.pumpAndSettle();

      expect(find.text('MSFT'), findsOneWidget);
      expect(find.text('Microsoft Corporation'), findsOneWidget,
          reason: 'it came back as a bare MSFT on the live site');
      expect(find.text('\$468.12'), findsOneWidget);
      expect(find.text('\$429.80'), findsOneWidget);
      expect(find.text('Not valued yet'), findsNothing,
          reason: 'one row with no date is the whole list with no date');
      expect(find.text('—'), findsNothing);

      await tester.pump(kUndoWindow + const Duration(seconds: 1));
      await tester.pumpAndSettle();
    });

    testWidgets('and the same when the refresh is still in the air',
        (tester) async {
      final store = _DocumentStore(justMsft());
      final api = _SlowApi.scripted(
        [threeCompanies, '{"rows":[]}'],
        delays: const [Duration.zero, Duration(seconds: 12)],
      );
      await _pump(tester, store, api);

      await tester.tap(find.byKey(const Key('remove-MSFT')));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(SnackBarAction, 'Undo'));
      await tester.pumpAndSettle();

      expect(find.text('\$468.12'), findsOneWidget);
      expect(find.text('Not valued yet'), findsNothing);

      await tester.pump(const Duration(seconds: 15));
      await tester.pumpAndSettle();
    });
  });

  group('an empty watchlist', () {
    testWidgets('shows the WATCHLIST icon, not the Saved one', (tester) async {
      // It used to show the bookmark, which is the Saved tab's mark - so
      // the one screen whose whole job is to say which empty list you are
      // looking at was showing the other list's icon.
      await _pump(
        tester,
        _DocumentStore({'tickers': <String>[], 'rows': {}}),
        _SlowApi(threeCompanies),
      );

      expect(find.text('Nothing on your watchlist yet'), findsOneWidget);
      expect(find.byIcon(Icons.visibility_outlined), findsOneWidget,
          reason: 'the eye, which is what the tab itself uses');
      expect(find.byIcon(Icons.bookmark_border_rounded), findsNothing);
    });
  });

  group('a refresh that fails', () {
    testWidgets('SAYS SO AND OFFERS A RETRY', (tester) async {
      // Never "Not valued yet", which describes a company nobody has
      // valued rather than a request that did not come back.
      final store = _DocumentStore({
        'tickers': ['AAPL'],
        'rows': {}
      });
      final api = _SlowApi(threeCompanies, fail: true);
      await _pump(tester, store, api);
      await tester.pumpAndSettle();

      expect(find.text('Not valued yet'), findsNothing);
      expect(find.textContaining("Couldn't update"), findsOneWidget);
      expect(find.byKey(const Key('watchlist-retry')), findsOneWidget);
    });

    testWidgets('and the retry really asks again', (tester) async {
      final store = _DocumentStore({
        'tickers': ['AAPL'],
        'rows': {}
      });
      final api = _SlowApi(threeCompanies, fail: true);
      await _pump(tester, store, api);
      await tester.pumpAndSettle();
      final before = api.calls;

      await tester.tap(find.byKey(const Key('watchlist-retry')));
      await tester.pumpAndSettle();

      expect(api.calls, greaterThan(before));
    });
  });
}
