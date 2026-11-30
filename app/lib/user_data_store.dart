/// Everything a signed-in reader keeps: a watchlist and saved valuations.
///
/// The app talks to Firestore directly rather than through our backend, and
/// that is a performance decision with a measurement behind it. The free
/// Render instance stops when idle; waking it took 19.4 seconds. A
/// watchlist that waited on that would be unusable, and it does not need
/// to: the rows a reader saw last time are their own data, so they come
/// straight from Firestore and paint before anything else is touched.
///
/// The valuations behind those rows still come from the API, in the
/// background, shared across every reader by the day cache in
/// `watchlist.py`. So the screen is never empty and never wrong about
/// when it last heard anything.
///
/// WHAT IS STORED HERE IS THE READER'S OWN COPY
/// --------------------------------------------
/// `lastValue` is what this reader's device last saw, not a figure anyone
/// else is served and not a source of truth. Nobody else can read it - the
/// rules see to that - and nothing trusts it beyond "this is what the
/// screen said, and this is when".
library;

import 'dart:async';

import 'package:cloud_firestore/cloud_firestore.dart';

import 'saved_valuation.dart';

/// One line of the watchlist as the reader last saw it.
class WatchlistEntry {
  const WatchlistEntry({
    required this.ticker,
    this.name,
    this.lastValue,
    this.lastPrice,
    this.asOf,
    this.refused = false,
  });

  final String ticker;
  final String? name;

  /// What the screen said last time. Null for a company only just added,
  /// which renders as "not valued yet" rather than as a blank.
  final double? lastValue;
  final double? lastPrice;

  /// When. Shown beside the figures, because a number without its date is
  /// a claim about now that nobody checked.
  final DateTime? asOf;

  /// True when the company was refused a valuation. Kept so the row can
  /// say so immediately rather than showing an empty figure until the
  /// refresh lands and explains it.
  final bool refused;

  double? get upside => (lastValue != null && (lastPrice ?? 0) > 0)
      ? lastValue! / lastPrice! - 1
      : null;

  Map<String, Object?> toJson() => {
        if (name != null) 'name': name,
        if (lastValue != null) 'value': lastValue,
        if (lastPrice != null) 'price': lastPrice,
        if (asOf != null) 'as_of': asOf!.toUtc().toIso8601String(),
        if (refused) 'refused': true,
      };

  static WatchlistEntry fromJson(String ticker, Object? raw) {
    final map = raw is Map ? raw : const {};
    return WatchlistEntry(
      ticker: ticker,
      name: map['name'] as String?,
      lastValue: (map['value'] as num?)?.toDouble(),
      lastPrice: (map['price'] as num?)?.toDouble(),
      asOf: DateTime.tryParse('${map['as_of'] ?? ''}'),
      refused: map['refused'] == true,
    );
  }
}

/// A saved valuation, as the list shows it before it is opened.
class SavedRef {
  const SavedRef({
    required this.id,
    required this.name,
    required this.ticker,
    required this.schemaVersion,
    this.savedValue,
    this.updatedAt,
  });

  final String id;
  final String name;
  final String ticker;
  final int schemaVersion;

  /// The figure at the moment it was saved, kept for the comparison only.
  /// Opening a save recomputes from today's market data.
  final double? savedValue;
  final DateTime? updatedAt;

  bool get fromAnOlderModel => schemaVersion < kSchemaVersion;
  bool get fromANewerBuild => schemaVersion > kSchemaVersion;
}

/// Turn the stored watchlist document into rows.
///
/// A free function rather than a private method on the Firestore store,
/// because it is the only piece of real logic in the reading path and a
/// method reachable only through a live Firestore is a method no test
/// touches. Mutation testing found exactly that: breaking this was
/// invisible, because every watchlist test ran against the in-memory
/// store and never came near it.
List<WatchlistEntry> watchlistFromDocument(Map<String, dynamic>? data) {
  final doc = data ?? const {};
  final tickers = (doc['tickers'] as List?)?.whereType<String>().toList() ??
      const <String>[];
  final rows = (doc['rows'] as Map?) ?? const {};
  // Order comes from `tickers`, which is the reader's. `rows` is a map and
  // has no order of its own — and a ticker with no cached row still gets
  // an entry, so a company only just added shows as "not valued yet"
  // rather than vanishing until the first refresh lands.
  return [
    for (final ticker in tickers) WatchlistEntry.fromJson(ticker, rows[ticker]),
  ];
}

/// What the watchlist document becomes when [ticker] is removed.
///
/// WHY THESE ARE FREE FUNCTIONS, like [watchlistFromDocument]
/// ----------------------------------------------------------
/// They used to be the bodies of transactions, reachable only through a
/// live Firestore, so no test ran them: every watchlist test drove the
/// in-memory store, which keeps rows in a separate map and is more
/// forgiving than the document ever is. A whole class of bug - one that
/// only exists in the shape of the stored document - had nowhere to be
/// caught. Out here they are ordinary functions over a map, and a test
/// can put a document through remove-then-restore and read the result
/// back with [watchlistFromDocument], which is what the screen does.
///
/// `rows` IS REBUILT WHOLE AND WRITTEN WITHOUT MERGE, and that is the
/// fix for a real bug rather than a style. Firestore's `merge: true`
/// writes leaf paths: it adds and overwrites keys and can never delete
/// one. Removing a company therefore left its cached row in the document
/// for ever - invisible, because nothing lists `rows` except by ticker,
/// and growing for as long as the account lives.
Map<String, Object?> watchlistAfterRemove(
    Map<String, dynamic>? data, String ticker) {
  final doc = data ?? const {};
  final clean = ticker.trim().toUpperCase();
  final current = (doc['tickers'] as List?)?.cast<String>() ?? const <String>[];
  final rows = Map<String, Object?>.from((doc['rows'] as Map?) ?? const {})
    ..remove(clean);
  return {
    'tickers': current.where((t) => t != clean).toList(),
    'rows': rows,
  };
}

/// What the document becomes when [entry] is put back at [at].
Map<String, Object?> watchlistAfterRestore(
    Map<String, dynamic>? data, WatchlistEntry entry, int? at) {
  final doc = data ?? const {};
  final clean = entry.ticker.trim().toUpperCase();
  final current = (doc['tickers'] as List?)?.cast<String>() ?? const <String>[];
  final rows = Map<String, Object?>.from((doc['rows'] as Map?) ?? const {})
    ..[clean] = entry.toJson();
  return {
    'tickers': _putBack(current, clean, at),
    'rows': rows,
  };
}

/// What the document becomes when [ticker] is added.
Map<String, Object?>? watchlistAfterAdd(
    Map<String, dynamic>? data, String ticker) {
  final doc = data ?? const {};
  final clean = ticker.trim().toUpperCase();
  if (clean.isEmpty) return null;
  final current = (doc['tickers'] as List?)?.cast<String>() ?? const <String>[];
  if (current.contains(clean)) return null;
  return {
    'tickers': [...current, clean],
    'rows': Map<String, Object?>.from((doc['rows'] as Map?) ?? const {}),
  };
}

/// What the document becomes when today's figures arrive.
///
/// The incoming rows REPLACE the cached ones for the tickers they cover
/// and leave the rest alone, so a refresh that could only price some of
/// the list does not blank the others.
///
/// This is the one watchlist write where `merge: true` says exactly the
/// right thing - overwrite these keys, touch nothing else - so the store
/// still uses a merged write and this function describes its result for
/// anything reading the document directly.
Map<String, Object?> watchlistAfterCache(
    Map<String, dynamic>? data, List<WatchlistEntry> fresh) {
  final doc = data ?? const {};
  final rows = Map<String, Object?>.from((doc['rows'] as Map?) ?? const {});
  for (final r in fresh) {
    rows[r.ticker] = r.toJson();
  }
  return {
    'tickers': (doc['tickers'] as List?)?.cast<String>() ?? const <String>[],
    'rows': rows,
  };
}

/// Put [ticker] back at [at], or on the end when that index no longer
/// exists - the list may have changed while the undo bar was up.
List<String> _putBack(List<String> current, String ticker, int? at) {
  if (current.contains(ticker)) return current;
  final out = [...current];
  if (at != null && at >= 0 && at <= out.length) {
    out.insert(at, ticker);
  } else {
    out.add(ticker);
  }
  return out;
}

abstract class UserDataStore {
  /// The watchlist, and every change to it.
  Stream<List<WatchlistEntry>> watchlist();

  Future<void> addTicker(String ticker);
  Future<void> removeTicker(String ticker);

  /// Put a removed company back the way it was, figure included.
  ///
  /// Deliberately not [addTicker]: removing drops the cached row along
  /// with the ticker, so adding the ticker again would restore a company
  /// with no figure beside it - "Not valued yet" - until a refresh
  /// landed, which took 19.4 seconds against a cold instance when it was
  /// measured. Undo has to give the reader back the row they were looking
  /// at, in one write, so the list does not flicker through a blank state
  /// on the way.
  ///
  /// [at] is where it sat. Undo that appends puts a row removed by
  /// accident from the middle of a list at the bottom of it, which is not
  /// the list the reader had.
  Future<void> restoreTicker(WatchlistEntry entry, {int? at});

  /// Store what the screen now says, so the next open paints instantly.
  Future<void> cacheRows(List<WatchlistEntry> rows);

  Stream<List<SavedRef>> saves();

  /// Write a save. `id` null creates one.
  Future<String> putSave({
    String? id,
    required String name,
    required String ticker,
    required Map<String, double> assumptions,
    double? savedValue,
  });

  /// Read a save back, migrated into today's shape and labelled.
  Future<LoadedSave> openSave(String id);

  /// Change only the name.
  ///
  /// Deliberately not `putSave` with the old assumptions read back and
  /// written again: that would stamp the current schema version onto a
  /// save the reader has not reopened, quietly claiming they accepted a
  /// shape they have never seen. Renaming is not accepting.
  Future<void> renameSave(String id, String name);

  /// The stored document, exactly as it is, for putting back.
  ///
  /// Read before a delete so the delete can be undone. Deliberately raw:
  /// a save restored through [putSave] would be stamped with today's
  /// schema version, claiming the reader had accepted a shape they have
  /// never seen - the same reason [renameSave] exists. Undo returns a
  /// save to what it was, not to what it would be if written today.
  Future<Map<String, Object?>?> rawSave(String id);

  /// Put a document back exactly as [rawSave] handed it over.
  Future<void> restoreSave(String id, Map<String, Object?> raw);

  Future<void> deleteSave(String id);
}

// ---------------------------------------------------------------------------
// Firestore
// ---------------------------------------------------------------------------

class FirestoreUserDataStore implements UserDataStore {
  FirestoreUserDataStore({required this.uid, FirebaseFirestore? firestore})
      : _injected = firestore;

  final String uid;

  /// Looked up on FIRST USE, not in the constructor.
  ///
  /// Constructing a store is not using one, and reaching for
  /// `FirebaseFirestore.instance` eagerly meant it could not be built at
  /// all without a live Firebase. That made the app's real composition
  /// untestable: a test could never pump `DcfApp` as `main()` builds it,
  /// so the one bug that lived in the composition - the shell being
  /// handed no store factory and reading that as "this reader is a
  /// guest" - had nowhere it could have been caught.
  final FirebaseFirestore? _injected;

  FirebaseFirestore get _db => _injected ?? FirebaseFirestore.instance;

  DocumentReference<Map<String, dynamic>> get _root => _db.doc('users/$uid');

  /// ONE document, not one per ticker.
  ///
  /// Firestore bills per document read. A ten-company watchlist opened
  /// three times a day is thirty reads per reader per day as a collection
  /// and three as a single document; at a thousand readers that is the
  /// difference between brushing the free daily quota and using six per
  /// cent of it.
  DocumentReference<Map<String, dynamic>> get _watchlistDoc =>
      _root.collection('lists').doc('watchlist');

  CollectionReference<Map<String, dynamic>> get _saves =>
      _root.collection('saves');

  @override
  Stream<List<WatchlistEntry>> watchlist() =>
      _watchlistDoc.snapshots().map((snap) => watchlistFromDocument(snap.data()));

  @override
  Future<void> addTicker(String ticker) async {
    await _db.runTransaction((tx) async {
      final snap = await tx.get(_watchlistDoc);
      final next = watchlistAfterAdd(snap.data(), ticker);
      if (next == null) return;
      tx.set(_watchlistDoc, _stamped(next));
    });
  }

  @override
  Future<void> removeTicker(String ticker) async {
    await _db.runTransaction((tx) async {
      final snap = await tx.get(_watchlistDoc);
      tx.set(_watchlistDoc, _stamped(watchlistAfterRemove(snap.data(), ticker)));
    });
  }

  @override
  Future<void> restoreTicker(WatchlistEntry entry, {int? at}) async {
    if (entry.ticker.trim().isEmpty) return;
    await _db.runTransaction((tx) async {
      final snap = await tx.get(_watchlistDoc);
      tx.set(
          _watchlistDoc, _stamped(watchlistAfterRestore(snap.data(), entry, at)));
    });
  }

  /// Every watchlist write carries its date, and none of them merge.
  ///
  /// See [watchlistAfterRemove]: a merged write cannot delete a key, so
  /// the whole document is written each time and the transforms above are
  /// responsible for carrying forward what should survive.
  Map<String, Object?> _stamped(Map<String, Object?> doc) => {
        ...doc,
        'updated_at': FieldValue.serverTimestamp(),
      };

  @override
  Future<void> cacheRows(List<WatchlistEntry> rows) async {
    if (rows.isEmpty) return;
    await _watchlistDoc.set({
      'rows': {for (final r in rows) r.ticker: r.toJson()},
      'updated_at': FieldValue.serverTimestamp(),
    }, SetOptions(merge: true));
  }

  @override
  Stream<List<SavedRef>> saves() => _saves
      .orderBy('updated_at', descending: true)
      .snapshots()
      .map((q) => q.docs.map(_readSave).toList());

  static SavedRef _readSave(QueryDocumentSnapshot<Map<String, dynamic>> d) {
    final data = d.data();
    return SavedRef(
      id: d.id,
      name: '${data['name'] ?? d.id}',
      ticker: '${data['ticker'] ?? ''}',
      schemaVersion: (data['schema_version'] as num?)?.toInt() ?? 1,
      savedValue: (data['saved_value'] as num?)?.toDouble(),
      updatedAt: (data['updated_at'] as Timestamp?)?.toDate(),
    );
  }

  @override
  Future<String> putSave({
    String? id,
    required String name,
    required String ticker,
    required Map<String, double> assumptions,
    double? savedValue,
  }) async {
    final doc = id == null ? _saves.doc() : _saves.doc(id);
    final existing = id == null ? null : await doc.get();
    await doc.set({
      'name': name,
      'ticker': ticker.toUpperCase(),
      // Stamped on write, always. The rules refuse a save without it
      // rather than leaving a migration to guess which shape it has.
      'schema_version': kSchemaVersion,
      'assumptions': assumptions,
      'saved_value': savedValue,
      'created_at': existing?.data()?['created_at'] ??
          FieldValue.serverTimestamp(),
      'updated_at': FieldValue.serverTimestamp(),
    });
    return doc.id;
  }

  @override
  Future<Map<String, Object?>?> rawSave(String id) async {
    final snap = await _saves.doc(id).get();
    final data = snap.data();
    return data == null ? null : Map<String, Object?>.from(data);
  }

  @override
  Future<void> restoreSave(String id, Map<String, Object?> raw) =>
      _saves.doc(id).set(raw);

  @override
  Future<LoadedSave> openSave(String id) async {
    final snap = await _saves.doc(id).get();
    final data = snap.data() ?? const {};
    final stored = Map<String, Object?>.from(
        (data['assumptions'] as Map?) ?? const {});
    final version = (data['schema_version'] as num?)?.toInt() ?? 1;
    // Migrated in memory. The stored document is NOT rewritten here:
    // accepting the new shape is the reader's act, which happens when
    // they save again.
    return migrate(stored, version);
  }

  @override
  Future<void> renameSave(String id, String name) => _saves.doc(id).set({
        'name': name,
        'updated_at': FieldValue.serverTimestamp(),
      }, SetOptions(merge: true));

  @override
  Future<void> deleteSave(String id) => _saves.doc(id).delete();
}

// ---------------------------------------------------------------------------
// In memory, for tests and for a build with no Firebase
// ---------------------------------------------------------------------------

class FakeUserDataStore implements UserDataStore {
  final _tickers = <String>[];
  final _rows = <String, WatchlistEntry>{};
  final _saves = <String, Map<String, Object?>>{};
  final _watchlistChanges = StreamController<List<WatchlistEntry>>.broadcast();
  final _saveChanges = StreamController<List<SavedRef>>.broadcast();
  int _nextId = 1;

  /// Every call, in order, so a test can prove what the screen asked for.
  final List<String> calls = [];

  /// How long a write takes to come back.
  ///
  /// Zero is convenient and dishonest. A real write goes to Firestore and
  /// back, and the stream it feeds delivers the NEW list - repainting the
  /// screen, and disposing the row that was removed - long before the
  /// write's own future completes. With no delay the two land in the same
  /// microtask and a removed row's BuildContext is still mounted
  /// afterwards, so a screen that looked something up through it AFTER
  /// the write passed every test and did nothing in the app. Set this to
  /// model the gap.
  Duration writeDelay = Duration.zero;

  Future<void> _settle() => writeDelay == Duration.zero
      ? Future.value()
      : Future.delayed(writeDelay);

  void _emit() {
    _watchlistChanges.add(
      [for (final t in _tickers) _rows[t] ?? WatchlistEntry(ticker: t)],
    );
    _saveChanges.add([
      for (final e in _saves.entries)
        SavedRef(
          id: e.key,
          name: '${e.value['name']}',
          ticker: '${e.value['ticker']}',
          schemaVersion: e.value['schema_version'] as int,
          savedValue: e.value['saved_value'] as double?,
        ),
    ]);
  }

  @override
  Stream<List<WatchlistEntry>> watchlist() async* {
    calls.add('watchlist');
    yield [for (final t in _tickers) _rows[t] ?? WatchlistEntry(ticker: t)];
    yield* _watchlistChanges.stream;
  }

  @override
  Future<void> addTicker(String ticker) async {
    calls.add('addTicker:$ticker');
    final clean = ticker.trim().toUpperCase();
    if (clean.isEmpty || _tickers.contains(clean)) return;
    _tickers.add(clean);
    _emit();
  }

  @override
  Future<void> removeTicker(String ticker) async {
    calls.add('removeTicker:$ticker');
    _tickers.remove(ticker.trim().toUpperCase());
    _rows.remove(ticker.trim().toUpperCase());
    _emit();
    await _settle();
  }

  @override
  Future<void> restoreTicker(WatchlistEntry entry, {int? at}) async {
    calls.add('restoreTicker:${entry.ticker}');
    final clean = entry.ticker.trim().toUpperCase();
    if (clean.isEmpty) return;
    final put = _putBack(_tickers, clean, at);
    _tickers
      ..clear()
      ..addAll(put);
    _rows[clean] = entry;
    _emit();
  }

  @override
  Future<void> cacheRows(List<WatchlistEntry> rows) async {
    calls.add('cacheRows:${rows.length}');
    for (final r in rows) {
      _rows[r.ticker] = r;
    }
    _emit();
  }

  @override
  Stream<List<SavedRef>> saves() async* {
    calls.add('saves');
    yield [
      for (final e in _saves.entries)
        SavedRef(
          id: e.key,
          name: '${e.value['name']}',
          ticker: '${e.value['ticker']}',
          schemaVersion: e.value['schema_version'] as int,
          savedValue: e.value['saved_value'] as double?,
        ),
    ];
    yield* _saveChanges.stream;
  }

  @override
  Future<String> putSave({
    String? id,
    required String name,
    required String ticker,
    required Map<String, double> assumptions,
    double? savedValue,
  }) async {
    calls.add('putSave:$ticker');
    final key = id ?? 's${_nextId++}';
    _saves[key] = {
      'name': name,
      'ticker': ticker.toUpperCase(),
      'schema_version': kSchemaVersion,
      'assumptions': assumptions,
      'saved_value': savedValue,
    };
    _emit();
    return key;
  }

  /// Plant a save written under an older model, which no screen can do.
  void seedOldSave(String id, Map<String, Object?> assumptions, int version,
      {String name = 'An old save', String ticker = 'NVDA'}) {
    _saves[id] = {
      'name': name,
      'ticker': ticker,
      'schema_version': version,
      'assumptions': assumptions,
      'saved_value': null,
    };
    _emit();
  }

  @override
  Future<LoadedSave> openSave(String id) async {
    calls.add('openSave:$id');
    final doc = _saves[id];
    if (doc == null) return migrate(const {}, kSchemaVersion);
    return migrate(
      Map<String, Object?>.from(doc['assumptions'] as Map),
      doc['schema_version'] as int,
    );
  }

  @override
  Future<void> renameSave(String id, String name) async {
    calls.add('renameSave:$id');
    final doc = _saves[id];
    if (doc == null) return;
    doc['name'] = name;
    _emit();
  }

  @override
  Future<void> deleteSave(String id) async {
    calls.add('deleteSave:$id');
    _saves.remove(id);
    _emit();
    await _settle();
  }

  @override
  Future<Map<String, Object?>?> rawSave(String id) async {
    calls.add('rawSave:$id');
    final doc = _saves[id];
    return doc == null ? null : Map<String, Object?>.from(doc);
  }

  @override
  Future<void> restoreSave(String id, Map<String, Object?> raw) async {
    calls.add('restoreSave:$id');
    _saves[id] = Map<String, Object?>.from(raw);
    _emit();
  }

  void dispose() {
    _watchlistChanges.close();
    _saveChanges.close();
  }
}
