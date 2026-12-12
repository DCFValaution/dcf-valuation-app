import 'dart:async';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'account_screen.dart';
import 'account_service.dart';
import 'guest_tab.dart';
import 'layout.dart';
import 'main.dart' show ValuationScreen;
import 'result_guide.dart';
import 'saves_screen.dart';
import 'user_data_store.dart';
import 'saved_valuation.dart';
import 'valuation_api.dart';
import 'valuation_requests.dart';
import 'watchlist_screen.dart';

/// The four destinations, and the frame around them.
///
/// WHY A STACK AND NOT A PAGE VIEW
/// -------------------------------
/// `IndexedStack` keeps every tab alive. That is the requirement, not an
/// implementation detail: the Value tab can hold a request in flight, a
/// result, an opened assumptions panel and a scroll position, and a
/// reader who checks their watchlist mid-valuation must come back to it
/// rather than to an empty search box. A `PageView` or a swapped `body`
/// would rebuild it.
///
/// WHAT A GUEST DOES NOT GET BUILT
/// -------------------------------
/// Keeping tabs alive means building all four at once, and two of them
/// subscribe to Firestore. A signed-out reader has no documents and the
/// rules would refuse the read, so the shell builds [GuestTab] in their
/// place - the explanation IS the signed-out state, and it means no
/// stream is ever opened that cannot succeed.
class AppShell extends StatefulWidget {
  const AppShell({
    super.key,
    this.api,
    this.accounts,
    required this.storeFor,
    this.initialTab = 0,
    this.httpClient,
    this.resultGuide,
  });

  /// Passed straight through to the Value tab. Null means no first-run
  /// card; see `ValuationScreen.resultGuide`.
  final ResultGuideState? resultGuide;

  /// The client under the signing decorator, passed straight through to
  /// the Value tab. See `DcfApp.httpClient`.
  final http.Client? httpClient;

  /// Which destination to open on.
  ///
  /// Zero in the app - valuing is what people come for. The screenshot
  /// harness sets it so each tab is one URL rather than a URL and a tap,
  /// and a test can start where it means to without tapping its way
  /// there first.
  final int initialTab;

  final ValuationApi? api;

  /// Null when Firebase did not start. Treated as signed out throughout,
  /// because valuing a company is the product and needs no account.
  final AccountService? accounts;

  /// Builds the store for a signed-in account.
  ///
  /// NOT nullable, and that is the fix for a bug rather than a style.
  /// It used to be, and the tab builders read `storeFor == null` as part
  /// of "is this reader a guest" - so when the app composed the shell
  /// WITHOUT one, every installation got the guest placeholder on
  /// Watchlist and Saved whether they were signed in or not, for ever,
  /// through refreshes. Every test passed because every test injects a
  /// store.
  ///
  /// Having a way to build a store is not a fact about the reader. The
  /// type now says so: there is no shell without one, and the guest
  /// decision has nothing left to read but the account.
  final UserDataStore Function(Account) storeFor;

  @override
  State<AppShell> createState() => _AppShellState();
}

class _AppShellState extends State<AppShell> {
  late int _index = widget.initialTab.clamp(0, _destinations.length - 1);

  /// The doorbell the other tabs ring. Owned here because the shell is
  /// what knows both that a company was asked for and which tab shows it.
  final _requests = ValuationRequests();

  /// Held so it can be cancelled; an un-cancelled listener on a
  /// broadcast stream outlives the widget and calls setState on a
  /// dead State.
  StreamSubscription<Account?>? _watch;

  /// Ask the Value tab for a company, then go and watch it happen.
  ///
  /// The order matters: the request is made first so the valuation is
  /// already in flight when the tab appears, which is the difference
  /// between arriving at a loading state and arriving at an empty box
  /// that fills a frame later.
  /// Moving between destinations, from either navigation.
  void _select(int i) {
    setState(() => _index = i);
    // Coming back to Value asks the server what the allowance is now.
    // It may have changed somewhere this screen cannot see - a sign-in
    // on the Account tab, or another device - and the read costs
    // nothing: GET /allowance counts no valuation.
    if (i == 0) _requests.refreshAllowance();
  }

  void _showValue(void Function() request) {
    request();
    setState(() => _index = 0);
  }

  static const _destinations = [
    (icon: Icons.search_rounded, label: 'Value'),
    (icon: Icons.visibility_outlined, label: 'Watchlist'),
    (icon: Icons.bookmark_border_rounded, label: 'Saved'),
    (icon: Icons.account_circle_outlined, label: 'Account'),
  ];

  AccountService? get _accounts => widget.accounts;

  bool get _signedIn => _accounts?.signedIn ?? false;

  @override
  void initState() {
    super.initState();
    // Signing in or out changes which widget belongs in two of the four
    // tabs, and it can happen from any of them - the gate, a guest tab,
    // the account screen. Listening here is what makes the other tabs
    // correct by the time the reader reaches them.
    _watch = _accounts?.changes.listen((_) {
      if (mounted) setState(() {});
    });
  }

  Widget _watchlistTab() {
    final account = _signedIn ? _accounts!.current : null;
    if (account == null) {
      return GuestTab(
        accounts: _accounts ?? FakeAccountService(),
        icon: Icons.visibility_outlined,
        pageTitle: 'Watchlist',
        title: 'Keep an eye on companies',
        body: 'Sign in to follow companies and see what has changed since '
            'you last valued them.',
      );
    }
    return WatchlistScreen(
      store: widget.storeFor(account),
      api: widget.api ?? ValuationApi(),
      onOpenCompany: (ticker) =>
          _showValue(() => _requests.openCompany(ticker)),
    );
  }

  Widget _savedTab() {
    final account = _signedIn ? _accounts!.current : null;
    if (account == null) {
      return GuestTab(
        accounts: _accounts ?? FakeAccountService(),
        icon: Icons.bookmark_border_rounded,
        pageTitle: 'Saved',
        title: 'Keep your valuations',
        body: 'Sign in to save a valuation with the assumptions you set, '
            'and come back to it later.',
      );
    }
    return SavesScreen(
      store: widget.storeFor(account),
      onOpen: (SavedRef ref, LoadedSave loaded) =>
          _showValue(() => _requests.openSave(ref, loaded)),
    );
  }

  @override
  void dispose() {
    _watch?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    // Firebase did not start. Watchlist, Saved and Account are all about
    // having an account, and this build cannot offer one - so there are
    // no destinations to move between and no navigation to draw. The old
    // account button followed the same rule: a control that opens a page
    // about a feature the build cannot offer is worse than no control.
    if (widget.accounts == null) {
      return ValuationScreen(
        api: widget.api,
        httpClient: widget.httpClient,
        accounts: null,
        storeFor: widget.storeFor,
        resultGuide: widget.resultGuide,
      );
    }

    final rail = usesRailOf(context);

    final body = IndexedStack(
      index: _index,
      children: [
        ValuationScreen(
          api: widget.api,
          httpClient: widget.httpClient,
          accounts: widget.accounts,
          storeFor: widget.storeFor,
          resultGuide: widget.resultGuide,
          requests: _requests,
          // The gate offers "see your saved work" when a reader runs out
          // of free valuations. It is a tab now, so it switches rather
          // than pushing a second copy of a destination.
          onOpenSaved: () => setState(() => _index = 2),
        ),
        _watchlistTab(),
        _savedTab(),
        AccountScreen(service: _accounts ?? FakeAccountService()),
      ],
    );

    // ONE TREE FOR BOTH WIDTHS, and this is not tidiness.
    //
    // Returning a different Scaffold per width meant that crossing 600px
    // gave the IndexedStack a new position in a new tree, so Flutter
    // discarded all four tabs and rebuilt them. A reader who resized a
    // browser window lost the valuation they were looking at, and the
    // allowance the pill was showing went with it - observed as "the
    // pill vanished", which is the symptom that found this.
    //
    // So the shape never changes: three children in the Row, the
    // ConstrainedBox always present, and only what fills them differs.
    return Scaffold(
      // THE BACKSTOP, not the fix. Every tab carries its own AppBar and
      // that is what reserves the status bar; this is here for the
      // bottom and the sides.
      //
      // `bottom: true` in both layouts, and the reason is measured
      // rather than assumed. This read `bottom: rail` first, on the
      // belief that padding the body below the breakpoint would be the
      // inset twice, as a gap above the NavigationBar. It would not:
      // Scaffold hands its body EdgeInsets.zero at the bottom whenever
      // it has a bottom bar, and the full inset when it has none.
      //
      //     WITH a bottom bar, body sees:    EdgeInsets.zero
      //     WITHOUT a bottom bar, body sees: bottom 34.0
      //
      // So `true` is a no-op in the narrow layout and the whole of the
      // protection in the wide one, where there is no bottom bar at all
      // and the last row of a list would otherwise sit under the gesture
      // area. `rail` would have been a condition that read as a
      // behaviour difference and was not one. Pinned by a test.
      //
      // Left and right stay on for landscape, where the notch is at one
      // end of the screen rather than the top - which is the orientation
      // the overlap was reported in as well as portrait.
      body: SafeArea(
        top: false,
        child: Row(
          children: [
            if (rail)
              NavigationRail(
                key: const Key('side-rail'),
                selectedIndex: _index,
                onDestinationSelected: _select,
                labelType: NavigationRailLabelType.all,
                destinations: [
                  for (final d in _destinations)
                    NavigationRailDestination(
                      icon: Icon(d.icon),
                      label: Text(d.label),
                    ),
                ],
              )
            else
              const SizedBox.shrink(),
            if (rail)
              const VerticalDivider(width: 1, thickness: 1)
            else
              const SizedBox.shrink(),
            Expanded(
              child: Align(
                alignment: Alignment.topCenter,
                child: ConstrainedBox(
                  // Capped beside the rail; uncapped below the breakpoint,
                  // where the window is already narrower than the cap and
                  // the constraint would only exist to be inert.
                  constraints: BoxConstraints(
                    maxWidth: rail ? kContentMaxWidth : double.infinity,
                  ),
                  child: body,
                ),
              ),
            ),
          ],
        ),
      ),
      bottomNavigationBar: rail
          ? null
          : NavigationBar(
              key: const Key('bottom-nav'),
              selectedIndex: _index,
              onDestinationSelected: _select,
              destinations: [
                for (final d in _destinations)
                  NavigationDestination(icon: Icon(d.icon), label: d.label),
              ],
            ),
    );
  }
}
