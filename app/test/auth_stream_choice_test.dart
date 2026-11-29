/// WHICH Firebase stream the account service listens to.
///
/// This is one line of production code and it is tested on its own,
/// because it is the whole of a bug that shipped and because no test
/// above it can see the difference.
///
/// THE BUG
/// -------
/// Signing in from the anonymous account LINKS it: same User, same uid,
/// a Google provider added. Firebase calls that a profile change, so
/// `authStateChanges` does not fire - it reports signing in and signing
/// out, and by its reckoning neither happened. The cached account stayed
/// anonymous, `signedIn` stayed false everywhere, and the Watchlist and
/// Saved tabs went on showing a signed-in reader the guest placeholder.
///
/// WHY IT IS TESTED HERE AND NOT AT THE SHELL
/// ------------------------------------------
/// The shell tests use `FakeAccountService`, which emits on its own
/// `signIn()` whichever path it takes. They therefore pass with the bug
/// present: they prove the shell reacts when the service speaks, and the
/// bug was that the service said nothing. A test that cannot fail for
/// the reason you wrote it is not covering that reason.
///
/// So this one hands the service two separate streams and asks which it
/// actually listens to.
library;

import 'dart:async';

import 'package:dcf_app/account_service.dart';
import 'package:dcf_app/firebase_account_service.dart';
import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart' as fb;
import 'package:flutter_test/flutter_test.dart';

/// A User with only the three fields the service reads.
class _User implements fb.User {
  _User({required this.uid, this.email, this.isAnonymous = false});

  @override
  final String uid;
  @override
  final String? email;
  @override
  final bool isAnonymous;

  @override
  dynamic noSuchMethod(Invocation invocation) => null;
}

/// A FirebaseAuth whose two streams are separate, so a test can emit on
/// one and see whether anybody was listening to it.
class _Auth implements fb.FirebaseAuth {
  final authState = StreamController<fb.User?>.broadcast();
  final user = StreamController<fb.User?>.broadcast();

  @override
  Stream<fb.User?> authStateChanges() => authState.stream;

  @override
  Stream<fb.User?> userChanges() => user.stream;

  @override
  fb.User? get currentUser => null;

  @override
  dynamic noSuchMethod(Invocation invocation) => null;
}

/// Never used: the service only touches Firestore when something writes,
/// and nothing here does. It exists so the constructor does not reach
/// for FirebaseFirestore.instance, which needs a live Firebase.
class _Db implements FirebaseFirestore {
  @override
  dynamic noSuchMethod(Invocation invocation) => null;
}

void main() {
  _tokenRefresh();
  late _Auth auth;
  late FirebaseAccountService service;

  setUp(() {
    auth = _Auth();
    service = FirebaseAccountService(auth: auth, firestore: _Db());
  });

  test('a linked account reaches the app', () async {
    // The exact shape of the bug: the uid never changes, so nothing an
    // auth-state stream reports has happened. Only `userChanges` carries
    // it.
    final seen = <Account?>[];
    service.changes.listen(seen.add);

    auth.user.add(_User(uid: 'anon-1', isAnonymous: true));
    await pumpEventQueue();
    expect(seen.last!.isAnonymous, isTrue, reason: 'fixture sanity');

    auth.user.add(_User(uid: 'anon-1', email: 'a@example.com'));
    await pumpEventQueue();

    expect(seen.last!.uid, 'anon-1',
        reason: 'linking keeps the uid, which is the point of linking');
    expect(seen.last!.isAnonymous, isFalse);
    expect(service.signedIn, isTrue,
        reason: 'this is what every screen asks, and it answered false '
            'for a reader who was signed in');
  });

  test('nothing is listening to authStateChanges on its own', () async {
    // Not style. `authStateChanges` is silent for the link, so a service
    // listening to it is a service that misses the sign-in that matters
    // most - the first one a reader ever makes.
    final seen = <Account?>[];
    service.changes.listen(seen.add);

    auth.authState.add(_User(uid: 'anon-1', isAnonymous: true));
    await pumpEventQueue();

    expect(seen, isEmpty,
        reason: 'listening to authStateChanges would miss a link, which '
            'is how a signed-in reader was shown the guest placeholder');
  });

  test('signing out still comes through', () async {
    // userChanges is a superset, so the ordinary transitions are not
    // traded away for the link.
    final seen = <Account?>[];
    service.changes.listen(seen.add);

    auth.user.add(_User(uid: 'uid-1', email: 'a@example.com'));
    await pumpEventQueue();
    expect(service.signedIn, isTrue);

    auth.user.add(null);
    await pumpEventQueue();

    expect(seen.last, isNull);
    expect(service.signedIn, isFalse);
  });
}

/// `userChanges` is a superset in BOTH directions.
///
/// It carries the link, which is why it is used - and it also fires on
/// every ID-token refresh, which Firebase does roughly hourly, for ever,
/// in the background. Those carry no news: the uid, the email and the
/// anonymity are all unchanged.
///
/// Letting them through would rebuild the shell every hour. Rebuilding
/// hands Watchlist and Saved a newly constructed store, so their
/// StreamBuilders would see a different stream and resubscribe to
/// Firestore - on every installation, hourly, for nothing - and the
/// allowance would be refetched on the same schedule.
void _tokenRefresh() {
  group('an ID-token refresh', () {
    late _Auth auth;
    late FirebaseAccountService service;

    setUp(() {
      auth = _Auth();
      service = FirebaseAccountService(auth: auth, firestore: _Db());
    });

    test('reaches nobody, because nothing about the account changed',
        () async {
      final seen = <Account?>[];
      service.changes.listen(seen.add);

      auth.user.add(_User(uid: 'uid-1', email: 'a@example.com'));
      await pumpEventQueue();
      expect(seen, hasLength(1), reason: 'fixture sanity: the sign-in');

      // Three hours of refreshes. Same user, same everything.
      for (var i = 0; i < 3; i++) {
        auth.user.add(_User(uid: 'uid-1', email: 'a@example.com'));
        await pumpEventQueue();
      }

      expect(seen, hasLength(1),
          reason: 'every one of these would have rebuilt the shell and '
              'resubscribed Watchlist and Saved to Firestore');
    });

    test('does not hide a real change that follows it', () async {
      // distinct() compares with the LAST emitted value, so a refresh
      // must not swallow the sign-out after it.
      final seen = <Account?>[];
      service.changes.listen(seen.add);

      auth.user.add(_User(uid: 'anon-1', isAnonymous: true));
      await pumpEventQueue();
      auth.user.add(_User(uid: 'anon-1', isAnonymous: true));
      await pumpEventQueue();
      auth.user.add(_User(uid: 'anon-1', email: 'a@example.com'));
      await pumpEventQueue();

      expect(seen, hasLength(2),
          reason: 'the refresh is dropped and the link is not');
      expect(seen.last!.isAnonymous, isFalse);
      expect(service.signedIn, isTrue);
    });

    test('a changed email IS news, because the account screen shows it',
        () async {
      final seen = <Account?>[];
      service.changes.listen(seen.add);

      auth.user.add(_User(uid: 'uid-1', email: 'a@example.com'));
      await pumpEventQueue();
      auth.user.add(_User(uid: 'uid-1', email: 'b@example.com'));
      await pumpEventQueue();

      expect(seen, hasLength(2));
      expect(seen.last!.email, 'b@example.com');
    });
  });
}
