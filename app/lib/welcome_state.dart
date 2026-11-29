import 'package:shared_preferences/shared_preferences.dart';

import 'release_log.dart';

/// Whether the welcome screen has been ANSWERED - not whether it has been
/// seen.
///
/// The distinction is the whole design. A reader who opens the app, starts
/// signing in and force-quits halfway has seen the screen and chosen
/// nothing; showing them the Value tab next launch would drop them into a
/// guest session they never agreed to. So the flag is set when they pick
/// an answer - signed in, or continued as a guest - and at no other point.
///
/// It is deliberately NOT inferred from whether an anonymous account
/// exists. That would conflate "has used the app" with "has chosen", and
/// anonymous sign-in is allowed to fail quietly, which would put the
/// welcome screen back in front of somebody who had already answered it.
///
/// Every read and write is wrapped. Storage can be unavailable - a private
/// window, blocked site data, a platform channel that is not ready - and
/// the answer to "I cannot tell" is to show the welcome screen, which is
/// the honest default for an app that does not know who it is talking to.
class WelcomeState {
  WelcomeState({SharedPreferencesAsync? prefs})
      : prefs = prefs ?? SharedPreferencesAsync();

  final SharedPreferencesAsync prefs;

  static const _key = 'welcome_answered';

  /// True when the reader has already made a choice.
  Future<bool> answered() async {
    try {
      return await prefs.getBool(_key) ?? false;
    } catch (e, stack) {
      logFailure('welcome state read', e, stack);
      // Showing it again is the recoverable mistake. Skipping it for
      // somebody who never answered is not.
      return false;
    }
  }

  /// Record that they chose - either way.
  Future<void> markAnswered() async {
    try {
      await prefs.setBool(_key, true);
      logStep('welcome', 'answered');
    } catch (e, stack) {
      // They still proceed. The cost of this failing is one extra
      // welcome screen next launch, which is not worth blocking a reader
      // who has already told us what they want.
      logFailure('welcome state write', e, stack);
    }
  }

  /// Signing out puts it back, so the next person on this device is asked
  /// rather than inheriting the last one's answer.
  Future<void> clear() async {
    try {
      await prefs.remove(_key);
      logStep('welcome', 'cleared on sign-out');
    } catch (e, stack) {
      logFailure('welcome state clear', e, stack);
    }
  }
}


/// In-memory, for tests and for the screenshot harness.
///
/// Lives beside the real one for the same reason `FakeAccountService`
/// lives beside `AccountService`: a test that has to reach into
/// shared_preferences to answer "has this been answered" is testing the
/// plugin, not the screen.
class FakeWelcomeState implements WelcomeState {
  FakeWelcomeState({bool answered = false}) : _answered = answered;  // ignore: prefer_initializing_formals

  @override
  SharedPreferencesAsync get prefs =>
      throw UnsupportedError('the fake stores nothing');

  bool _answered;

  /// What a test asserts on, so "they chose" is observable.
  int marks = 0;
  int clears = 0;

  @override
  Future<bool> answered() async => _answered;

  @override
  Future<void> markAnswered() async {
    _answered = true;
    marks++;
  }

  @override
  Future<void> clear() async {
    _answered = false;
    clears++;
  }
}
