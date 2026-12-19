import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'advanced_panel.dart';
import 'assumption_sliders.dart';
import 'dcf_engine.dart';
import 'export_button.dart';
import 'formatting.dart';
import 'glossary.dart';
import 'glossary_sheet.dart';
import 'free_valuations.dart';
import 'sign_in_sheet.dart';
import 'hypothetical_screen.dart';
import 'feedback.dart';
import 'feedback_sheet.dart';
import 'legal_documents.dart';
import 'legal_page.dart';
import 'relative_controller.dart';
import 'result_guide.dart';
import 'relative_view.dart';
import 'ui.dart';
import 'search_dropdown.dart';
import 'sensitivity_table.dart';
import 'speculative_screen.dart';
import 'package:firebase_app_check/firebase_app_check.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:flutter/foundation.dart' show kDebugMode;
import 'package:http/http.dart' as http;

import 'account_service.dart';
import 'app_shell.dart';
import 'allowance.dart';
import 'app_check_config.dart';
import 'delete_account_page.dart';
import 'firebase_account_service.dart';
import 'firebase_emulator.dart';
import 'firebase_options.dart';
import 'loading_states.dart';
import 'save_actions.dart';
import 'user_data_store.dart';
import 'valuation_gate.dart';
import 'welcome_screen.dart';
import 'welcome_state.dart';

import 'delete_account_route.dart';
import 'theme.dart';
import 'ticker_search.dart';
import 'valuation_api.dart';
import 'wacc_build_up.dart';
import 'valuation_requests.dart';

/// Which analysis of a valued company is on screen.
enum _Lens { intrinsic, relative }

/// The last year that holds the full starting rate when the fade is first
/// switched on. Matches the backend's own default, so turning the fade on
/// without touching the slider asks for the same shape the backend would.
const int _defaultFadeStartYear = 3;

/// Chooses between the intrinsic valuation and the relative view.
///
/// The labels carry the distinction: "Intrinsic value" against "Relative
/// (market)", so the second can never be taken for another intrinsic figure.
class _LensSwitcher extends StatelessWidget {
  const _LensSwitcher({required this.lens, required this.onChanged});

  final _Lens lens;
  final ValueChanged<_Lens> onChanged;

  @override
  Widget build(BuildContext context) {
    // The labels are the part that has to survive: they name which question
    // the figure answers, and a label broken across three lines is unreadable
    // in exactly the place a reader most needs to know what they are looking
    // at. On a compact phone two segments, two icons and this much text do
    // not fit, so the icons give way first - they are decorative here, and
    // the words carry the whole meaning.
    return LayoutBuilder(
      builder: (context, constraints) {
        final roomForIcons = constraints.maxWidth >= 420;
        return SizedBox(
          width: double.infinity,
          child: SegmentedButton<_Lens>(
            key: const Key('lens-switcher'),
            showSelectedIcon: false,
            style: const ButtonStyle(
              // The selected segment's fill moves rather than jumping. It is
              // the one place a tab's state change is worth showing: the two
              // lenses answer different questions, and a hard cut makes the
              // switch read as a reload rather than as a change of view.
              animationDuration: AppMotion.select,
              // The default horizontal padding is generous enough to force a
              // wrap on its own at this width.
              padding: WidgetStatePropertyAll(
                EdgeInsets.symmetric(horizontal: AppSpacing.sm),
              ),
            ),
            segments: [
              // Deliberately not capped to one line. Capping would stop the
              // wrap but clip the label instead, and a reader with large
              // text turned on would get "Relative (mark". Wrapping is the
              // safe failure; the icon and padding above are what buy the
              // room to avoid it.
              ButtonSegment(
                value: _Lens.intrinsic,
                icon: roomForIcons
                    ? const Icon(Icons.functions_rounded, size: 18)
                    : null,
                label: const Text(
                  'Intrinsic value',
                  textAlign: TextAlign.center,
                ),
              ),
              ButtonSegment(
                value: _Lens.relative,
                icon: roomForIcons
                    ? const Icon(Icons.compare_arrows_rounded, size: 18)
                    : null,
                label: const Text(
                  'Relative (market)',
                  textAlign: TextAlign.center,
                ),
              ),
            ],
            selected: {lens},
            onSelectionChanged: (s) => onChanged(s.first),
          ),
        );
      },
    );
  }
}

/// Where the figure on screen came from.
enum ValueStatus {
  /// Straight from the backend.
  confirmed,

  /// Computed locally while dragging; not yet checked against the backend.
  preview,

  /// The assumptions have been moved but the figure has not caught up yet.
  ///
  /// Only the DCF has a local engine to preview with. For a dividend discount
  /// model the displayed number still belongs to the previous assumptions
  /// until the backend answers, and saying so is better than letting a stale
  /// figure sit silently under a moved slider.
  stale,

  /// A background confirmation request is in flight.
  confirming,

  /// The backend disagreed with the local preview and its value replaced it.
  corrected,
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  // Firebase is started before the first frame, but the app does not
  // depend on it starting: a failure here leaves `service` null, every
  // screen signed out, and valuing a company - which is the product -
  // entirely unaffected. An app that will not open because an optional
  // account system could not reach Google would be a worse app than one
  // with no accounts at all.
  AccountService? service;
  try {
    await Firebase.initializeApp(
      options: DefaultFirebaseOptions.currentPlatform,
    );
    await connectToEmulators();

    // App Check before anything is asked of Firebase, so the first
    // request already carries an attestation.
    //
    // Never fatal. A device that cannot attest - an emulator, a debug
    // build whose token is not registered, a Play Integrity hiccup -
    // still gets the whole app. It arrives at the backend unattested
    // instead, which costs it nothing until App Check enforcement is
    // turned on, and the order of that rollout is in PLAY_RELEASE.md.
    // On the web with no site key there is nothing to activate, and
    // asking anyway is worse than not asking. `providerWeb: null` READS
    // like "skip the web provider" and is not: the plugin null-checks it
    // and throws, the catch below swallows it, and App Check is left half
    // initialised - so every later getToken() throws too and Firebase Auth
    // logs a warning on each call. Observed in production, where the
    // console filled with them.
    //
    // Skipping the call outright is what this constant's documentation has
    // claimed all along.
    if (!kAppCheckConfigured) {
      logStep('app-check', 'skipped: the web build has no site key');
    } else {
      try {
        await FirebaseAppCheck.instance.activate(
          // Play Integrity in a shipped build; the debug provider in a
          // debug one, whose token has to be registered by hand in the
          // Firebase console. See PLAY_RELEASE.md.
          providerAndroid: kDebugMode
              ? const AndroidDebugProvider()
              : const AndroidPlayIntegrityProvider(),
          providerWeb: kRecaptchaSiteKey.isEmpty
              ? null
              : ReCaptchaEnterpriseProvider(kRecaptchaSiteKey),
        );
        logStep('app-check', 'activated');
      } catch (error, stack) {
        logFailure('App Check did not activate', error, stack);
      }
    }

    final accounts = FirebaseAccountService();
    // Every installation gets an anonymous account before the first
    // screen. This is what lets the free allowance be counted per
    // installation on the server rather than per IP address - and an
    // address is shared by a household, an office or a campus.
    await accounts.ensureSignedIn();
    service = accounts;
  } catch (error, stack) {
    // logFailure, NOT debugPrint: debugPrint is stripped from release, so
    // in the build that reaches readers the ONLY evidence that accounts
    // are dead was a snackbar saying "signing in is unavailable" - which
    // names no cause and cannot be acted on by anyone.
    //
    // The error this hides is worth the line. A missing native plugin
    // reads as "Unable to establish connection on channel", which says
    // nothing about Firebase to anyone who has not seen it before.
    logFailure('Firebase did not start; running signed out', error, stack);
  }
  // The welcome gate is composed in HERE and only here. DcfApp treats a
  // null welcome state as "no gate", so this line is the whole of what
  // makes the first run ask anything - and a test asserts it is present.
  runApp(DcfApp(
    accounts: service,
    welcome: WelcomeState(),
    resultGuide: ResultGuideState(),
  ));
}

class DcfApp extends StatelessWidget {
  const DcfApp({
    super.key,
    this.api,
    this.path,
    this.accounts,
    this.storeFor,
    this.welcome,
    this.httpClient,
    this.resultGuide,
  });

  /// Passed to [ValuationScreen]. Null means no card; see that field.
  final ResultGuideState? resultGuide;

  /// Injected by tests; the app builds its own.
  final ValuationApi? api;

  /// The client UNDERNEATH the signing decorator.
  ///
  /// A test that injects [api] gets an API client with no [AuthedClient]
  /// around it, so nothing reads the allowance off a response and the
  /// pill never appears - which is why the pill had no test until the
  /// retry needed one. This seam fakes the NETWORK instead and leaves
  /// every layer above it real: the signing, the header reading, the
  /// listener, the retry.
  final http.Client? httpClient;

  /// Whether the welcome screen has been answered.
  ///
  /// NULL MEANS NO WELCOME GATE, and that is deliberate. `main()` composes
  /// one in; a test that pumps this app to reach a screen is testing the
  /// screen, and making every one of those tests answer a first-run
  /// question first would be noise in 167 places. The gate itself has its
  /// own tests, which inject a [FakeWelcomeState] and exercise both
  /// sides.
  final WelcomeState? welcome;

  /// The path the app was opened at. Null means "ask the browser", which
  /// is what the real app does; a test passes one rather than arranging a
  /// URL it cannot control.
  final String? path;

  /// Signing in, and everything stored behind it. Null when Firebase did
  /// not start, which every screen treats as "signed out" rather than as
  /// an error: the app works without an account by design.
  final AccountService? accounts;

  /// Builds the store for a signed-in account. Injected by tests; the app
  /// uses Firestore.
  final UserDataStore Function(Account)? storeFor;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Intrinsic',
      debugShowCheckedModeBanner: false,
      theme: buildLightTheme(),
      darkTheme: buildDarkTheme(),
      // Follows the device setting; both themes are designed, neither is a
      // tinted afterthought of the other.
      themeMode: ThemeMode.system,
      home: _home(),
    );
  }

  /// The deletion page when the URL asks for it, the app otherwise.
  ///
  /// Google Play requires a way to ask for deletion from OUTSIDE the app,
  /// and `render.yaml` already rewrites every path to index.html, so this
  /// route costs no new service and no DNS. `path` is injected by tests;
  /// in the app it is the address bar, which on Android is always "/".
  Widget _home() {
    final here = path ?? Uri.base.path;
    if (isDeleteRoute(here)) {
      return DeleteAccountRoute(service: accounts);
    }
    // /privacy and /terms, which Play requires as working URLs and which
    // until now rendered this screen: the static host rewrites every path
    // to index.html, so they returned HTTP 200 with the Value tab behind
    // it and any check looking for a 200 was satisfied.
    final legal = legalRouteFor(here);
    if (legal != null) {
      return LegalPage(document: legal);
    }
    // The default is HERE, not inside the shell, and never absent.
    //
    // `storeFor` is documented as "injected by tests; the app uses
    // Firestore" - and the app was not supplying the Firestore one, so
    // the shell received null and read that as "this reader is a guest".
    // Watchlist and Saved showed the placeholder to everybody, signed in
    // or not, through refreshes, on every installation.
    final app = AppShell(
      api: api,
      httpClient: httpClient,
      accounts: accounts,
      resultGuide: resultGuide,
      storeFor: storeFor ??
          (account) => FirestoreUserDataStore(uid: account.uid),
    );
    if (welcome == null) return app;
    return WelcomeGate(welcome: welcome!, accounts: accounts, child: app);
  }
}

/// Shows the welcome screen until it has been ANSWERED, then never again.
///
/// Separated from both screens so neither has to know about the flag.
/// The welcome screen reports a choice; this decides what that means.
///
/// While the answer is being read there is no spinner. The read is a
/// local key lookup, and a flash of loading chrome on every cold start
/// costs more than the millisecond it covers - so the gate shows nothing
/// until it knows, which on a real device is one frame.
class WelcomeGate extends StatefulWidget {
  const WelcomeGate({
    super.key,
    required this.child,
    required this.welcome,
    this.accounts,
  });

  final Widget child;
  final WelcomeState welcome;
  final AccountService? accounts;

  @override
  State<WelcomeGate> createState() => _WelcomeGateState();
}

class _WelcomeGateState extends State<WelcomeGate> {
  WelcomeState get _welcome => widget.welcome;
  bool? _answered;
  StreamSubscription<Account?>? _watch;
  bool _wasSignedIn = false;

  @override
  void initState() {
    super.initState();
    _welcome.answered().then((v) {
      if (mounted) setState(() => _answered = v);
    });

    // Signing out puts the welcome screen back, so the next person on
    // this device is asked rather than inheriting the last one's answer.
    //
    // Detected as a transition - signed in, then not - rather than from
    // the sign-out button, because the button is three screens away and
    // threading the flag down to it would put this decision somewhere
    // nobody reading the gate would find it. Losing a Google session is
    // the only way that transition happens in this app; an anonymous
    // account appearing or disappearing never sets `signedIn`.
    _wasSignedIn = widget.accounts?.signedIn ?? false;
    _watch = widget.accounts?.changes.listen((_) async {
      final now = widget.accounts?.signedIn ?? false;
      final signedOut = _wasSignedIn && !now;
      _wasSignedIn = now;
      if (!signedOut) return;
      await _welcome.clear();
      if (mounted) setState(() => _answered = false);
    });
  }

  @override
  void dispose() {
    _watch?.cancel();
    super.dispose();
  }

  Future<void> _record() async {
    // Written when they CHOOSE, not when they are shown the screen. A
    // reader who force-quits mid sign-in has chosen nothing and should be
    // asked again rather than dropped into a guest session.
    await _welcome.markAnswered();
    if (mounted) setState(() => _answered = true);
  }

  @override
  Widget build(BuildContext context) {
    if (_answered == null) return const SizedBox.shrink();
    if (_answered!) return widget.child;
    return WelcomeScreen(
      accounts: widget.accounts ?? FakeAccountService(),
      onAnswered: _record,
    );
  }
}

class ValuationScreen extends StatefulWidget {
  const ValuationScreen({
    super.key,
    this.api,
    this.accounts,
    this.storeFor,
    this.onOpenSaved,
    this.requests,
    this.httpClient,
    this.resultGuide,
  });

  /// Whether the "how to read this" card has been dismissed.
  ///
  /// NULL MEANS NO CARD, for the same reason null means no welcome gate
  /// in [DcfApp.welcome]: a test that pumps this screen is testing the
  /// screen, and quietly putting a first-run card above the figures in
  /// every one of those tests would change what 167 of them are looking
  /// at. `main()` composes one in; the card's own tests inject a
  /// [FakeResultGuideState] and exercise both sides.
  final ResultGuideState? resultGuide;

  /// The client under the signing decorator. See [DcfApp.httpClient].
  final http.Client? httpClient;

  /// How Watchlist and Saved ask this tab to value something. Supplied by
  /// [AppShell]; null when this screen is rendered on its own, where
  /// there are no sibling tabs to be asked by.
  final ValuationRequests? requests;

  /// Switches the shell to the Saved tab. Supplied by [AppShell]; null in
  /// a test that renders this screen on its own, where there is no shell
  /// to switch and the gate simply omits the button.
  final VoidCallback? onOpenSaved;

  final ValuationApi? api;

  /// Signing in, and everything behind it. Null when Firebase did not
  /// start, which the whole screen treats as "signed out" rather than as
  /// an error: valuing a company is the product and needs no account.
  final AccountService? accounts;

  /// Builds the store for a signed-in account. Injected so a test can
  /// hand back an in-memory one without Firebase.
  final UserDataStore Function(Account)? storeFor;

  @override
  State<ValuationScreen> createState() => _ValuationScreenState();
}

class _ValuationScreenState extends State<ValuationScreen>
    with WidgetsBindingObserver {
  final _controller = TextEditingController();
  /// Every request signed, and every response read for the allowance.
  ///
  /// The decorator is why this is one line rather than fifteen: the API
  /// client calls out from a dozen places, and threading two headers
  /// through all of them would be a dozen chances to miss one. The one
  /// missed would go out unattributed and spend the per-address cap
  /// instead of the reader's own allowance.
  late final ValuationApi _api = widget.api ??
      ValuationApi(
        client: AuthedClient(
          widget.httpClient ?? http.Client(),
          tokens: widget.accounts?.tokens,
          onAllowance: _onAllowance,
        ),
      );

  /// Null until the stored flag has been read, and null forever where no
  /// state was injected. The card is withheld while it is null rather
  /// than shown: a card that appears a frame after the figures and then
  /// vanishes again is worse than one that never came.
  bool? _guideDismissed;

  /// What the server last said about the free allowance, or null if it has
  /// not said anything yet. NEVER computed here - see allowance.dart.
  Allowance? _allowance;

  /// Watches for a sign-in or sign-out, which changes the allowance.
  StreamSubscription<Account?>? _accountWatch;

  void _onAllowance(Allowance allowance) {
    // ANY response carrying the headers answers the question, so the
    // retry stops HERE rather than only when the /allowance request it
    // scheduled is the one that lands. A valuation, a search, a saved
    // list - the server sets the headers on all of them, and a reader
    // who has already been told the number must not be told the app is
    // still checking.
    _cancelAllowanceRetry();
    if (!mounted || _allowance == allowance) return;
    setState(() => _allowance = allowance);
  }

  // --- Asking again when the first ask failed --------------------------
  //
  // The launch GET /allowance can hit a Render instance that has gone to
  // sleep, and a cold start takes the better part of a minute. It failed
  // silently and NOTHING asked again until the reader returned to the
  // Value tab, so a guest who has just been promised three free
  // valuations was shown nothing at all for minutes - on a fresh install,
  // which is the one launch where the promise is still on screen.
  //
  // Backoff rather than a fixed interval: the first ask is cheap and
  // likely to be the one a brief hiccup needs, and after a minute the
  // instance is either awake or the network is not there, neither of
  // which more requests fix.
  static const List<Duration> _allowanceRetries = [
    Duration(seconds: 5),
    Duration(seconds: 15),
    Duration(seconds: 30),
    Duration(seconds: 60),
  ];

  Timer? _allowanceRetryTimer;

  /// How many of [_allowanceRetries] have been spent.
  int _allowanceRetry = 0;

  /// Whether the first ask has come back at all. The placeholder waits
  /// for this: on a warm server the answer arrives in well under a
  /// second, and flashing "Checking..." in front of every reader to
  /// cover it would be the cure costing more than the disease.
  bool _allowanceAsked = false;

  /// Whether the schedule is finished - answered, or out of tries.
  bool _allowanceSettled = false;

  /// Whether to stand something in the pill's place.
  ///
  /// Guests only. A signed-in reader on an unmetered plan has no pill to
  /// stand in for, and telling them the app is counting their free
  /// valuations would be inventing a limit the server never mentioned.
  bool get _checkingAllowance =>
      _allowanceAsked &&
      !_allowanceSettled &&
      _allowance == null &&
      !(widget.accounts?.signedIn ?? false);

  void _cancelAllowanceRetry() {
    _allowanceRetryTimer?.cancel();
    _allowanceRetryTimer = null;
    _allowanceSettled = true;
  }

  /// Ask, and keep asking on the schedule until something answers.
  Future<void> _askAllowance() async {
    await _api.refreshAllowance();
    if (!mounted) return;
    final answered = _allowance != null;
    if (!answered && _allowanceRetry >= _allowanceRetries.length) {
      // Out of tries. Stop saying it is being checked, because it is not.
      _allowanceSettled = true;
    }
    setState(() => _allowanceAsked = true);
    if (answered || _allowanceSettled) return;
    _allowanceRetryTimer =
        Timer(_allowanceRetries[_allowanceRetry++], _askAllowance);
  }

  /// Start the schedule over, from the first delay.
  void _probeAllowance() {
    if (_allowance != null) return;
    _allowanceRetryTimer?.cancel();
    _allowanceRetryTimer = null;
    _allowanceRetry = 0;
    _allowanceSettled = false;
    _askAllowance();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // A phone that was put down while the server woke up comes back to a
    // schedule that has run out. Coming back to the app is also the one
    // moment the reader is certainly looking at the header.
    if (state == AppLifecycleState.resumed) _probeAllowance();
  }

  /// Debounces and caches company search, so typing a name costs one request
  /// per pause rather than one per keystroke.
  late final TickerSearchController _search = TickerSearchController(
    fetch: _api.search,
  );

  ValuationResult? _result;
  bool _loading = false;

  /// Which valuation request is the current one. A request that finishes
  /// after a newer one started is stale, and its answer is dropped.
  int _valueSeq = 0;

  /// True once a request has been running long enough that a cold start is
  /// the likely explanation, so the spinner can say so.
  ///
  /// The free tier sleeps after about fifteen minutes idle and takes roughly
  /// a minute to wake. Without this the user watches an unexplained spinner
  /// for a minute and concludes the app is broken - the wait is the same
  /// either way, but only one of them is legible.
  bool _wakingServer = false;
  Timer? _wakingTimer;

  /// Set while the launch ping is still in flight, so a valuation started
  /// immediately after opening the app explains itself too.
  bool _serverAwake = false;

  /// The ticker the displayed result belongs to, so the header cannot drift
  /// out of sync with the text field while the user types a new one.
  String _resultTicker = '';

  /// The backend's own assumption values for the current ticker, captured
  /// from the un-overridden run. The baseline "reset" returns to and that
  /// "changed" is measured against.
  Map<String, double> _derived = {};
  Map<String, String> _sources = {};

  /// What each row was derived at on the first response for this company,
  /// before anything was dragged.
  ///
  /// [_derived] cannot answer that any more. It is the baseline the
  /// backend most recently computed, and `_syncDerivedRows` moves it:
  /// hold the WACC higher and the long-run return on capital is derived
  /// higher with it. This map is left alone for the life of the result,
  /// so a row the reader never touched can still say what it used to be.
  Map<String, double> _firstDerived = {};

  /// Current slider positions.
  Map<String, double> _slider = {};

  /// Intrinsic value from the un-overridden run, kept so the effect of moving
  /// the sliders is visible rather than having to be remembered.
  double? _baselineValue;

  /// What a reopened save was worth on the day it was saved.
  ///
  /// Cleared on any fresh valuation, because it belongs to one save and
  /// would otherwise be shown beside a figure it has nothing to do with -
  /// the same mistake the Advanced panel's old fade toggle made.
  double? _savedAtValue;

  /// True while re-valuing with overrides, as opposed to a fresh search.
  bool _revaluing = false;

  /// True while the workbook is being built and downloaded.
  bool _exporting = false;

  // --- Local preview -------------------------------------------------------

  /// The complete assumption set from the backend, including the ones without
  /// sliders. The local engine needs all nine, not just the four on screen.
  Map<String, double> _fullAssumptions = {};

  /// Equity risk premium, carried only so the honesty note can be rebuilt.
  double? _equityRiskPremium;

  /// ...and the month it was published, which the same sentence names.
  String? _equityRiskPremiumAsOf;

  /// The line under the capex slider describing where the glide ends.
  ///
  /// Null where there is no anchor to glide to. The wording itself, and
  /// the threshold below which the glide is not worth mentioning, are in
  /// [capexGlideNote] beside the panel's other note-builders.
  Widget? _capexFadeNote() {
    final start = _slider['capex_pct'] ?? _fullAssumptions['capex_pct'];
    final anchor = _fullAssumptions['capex_terminal_pct'];
    if (start == null || anchor == null) return null;
    final text = capexGlideNote(
      start: start,
      anchor: anchor,
      years: (_fullAssumptions['projection_years'] ??
              kDefaultProjectionYears)
          .round(),
    );
    return text == null ? null : _CapexFadeNote(text: text);
  }

  /// Locally computed result shown while dragging. Null when the displayed
  /// figure is the backend's own.
  DcfResult? _preview;

  ValueStatus _status = ValueStatus.confirmed;

  /// Set when the backend's answer differed from the local preview.
  String? _correctionNote;

  // --- Relative view -------------------------------------------------------

  _Lens _lens = _Lens.intrinsic;

  /// The relative view and its peer edits, for the company on screen. Made on
  /// first opening and discarded with the company, so edits never carry over.
  RelativeController? _relativeController;

  /// Search for adding peers. Separate from the ticker field's own search, so
  /// the two dropdowns never open each other, but kept for the screen's
  /// lifetime so its cache survives closing and reopening the sheet.
  late final TickerSearchController _peerSearch = TickerSearchController(
    fetch: _api.search,
  );

  /// Debounces confirmation, and lets a stale response be discarded when the
  /// user has dragged again since it was sent.
  Timer? _confirmTimer;
  int _confirmSeq = 0;

  /// True while a confirmation request is on the wire.
  bool _confirming = false;

  /// A release that arrived while one was in flight, waiting its turn.
  bool _confirmQueued = false;

  /// How far the local engine may differ from the backend before the figure
  /// is treated as wrong rather than as floating-point noise. A tenth of a
  /// cent per share is far below anything displayed.
  static const double _tolerance = 0.001;

  @override
  void initState() {
    super.initState();
    // After the first frame, not during it: on a phone the first frame is
    // still downloading and compiling the engine, and the ping's connection to
    // a second origin has no business competing with that. Nothing ever waits
    // on this - it is fire-and-forget, and the screen is fully usable while a
    // sleeping server takes a minute to answer it.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _pingServer();
      // The allowance, BEFORE the first valuation.
      //
      // It used to arrive only on the headers of a metered response - a
      // valuation - so the first number a reader ever saw was the one
      // after they had spent one. The welcome screen promises three and
      // the pill's first appearance said two, and a relaunch showed
      // nothing at all. GET /allowance counts nothing, so asking costs
      // them none of it.
      //
      // Retried on a backoff, because a cold instance answers neither
      // quickly nor at all - see _askAllowance.
      _probeAllowance();
      _readGuideFlag();
    });
    WidgetsBinding.instance.addObserver(this);

    // Signing in or out changes the plan, and therefore the allowance.
    // The server knows immediately; without this the pill would keep
    // showing the old plan's number until the next valuation.
    _accountWatch = widget.accounts?.changes.listen((_) {
      if (!mounted) return;
      // Rebuild AS WELL AS refresh. The allowance refresh only repaints
      // if the NUMBER changed, and signing in changes more than the
      // number: the gate, the last-free and used-up cards and the
      // sign-in affordances all read `signedIn` when they build.
      setState(() {});
      _api.refreshAllowance();
    });

    widget.requests?.attach(
      onCompany: (ticker) {
        _controller.text = ticker;
        _submit();
      },
      // The assumptions go on the sliders and the company is REVALUED
      // against today's market data. A save is kept for the comparison,
      // so recalling the stored figure would answer the wrong question.
      onSave: (ref, loaded) {
        _controller.text = ref.ticker;
        _pendingSavedAssumptions = loaded.assumptions;
        _savedAtValue = ref.savedValue;
        _submit();
      },
      onRefreshAllowance: _api.refreshAllowance,
    );
  }

  /// Start waking the server as soon as the app is on screen.
  ///
  /// `/health` touches no upstream service, so this costs the backend
  /// essentially nothing, and the spin-up then overlaps with the user typing
  /// a ticker rather than being paid for in full by their first valuation.
  /// Failure is deliberately silent: the real request will report anything
  /// genuinely wrong, and an error about a ping the user never asked for
  /// would be noise.
  ///
  /// Never awaited by anything that draws or handles input. Only a valuation
  /// consults [_serverAwake], and only to decide whether a slow answer should
  /// be explained as the server waking up.
  Future<void> _pingServer() async {
    final awake = await _api.wakeUp();
    if (!mounted) return;
    setState(() => _serverAwake = awake);
  }

  /// Start the timer that explains a long wait as a cold start.
  void _beginWaitingFeedback() {
    _wakingTimer?.cancel();
    _wakingServer = false;
    _wakingTimer = Timer(ValuationApi.wakingThreshold, () {
      if (mounted) setState(() => _wakingServer = true);
    });
  }

  /// Belt and braces, and known to be: no test can tell whether this runs.
  ///
  /// Making the whole method a no-op survives the suite, and it survives
  /// it correctly. [_beginWaitingFeedback] opens every valuation by
  /// cancelling the timer and clearing the flag, [dispose] cancels it as
  /// well, and the notice is only ever rendered inside the loading
  /// skeleton - so a flag left set has nowhere to show itself. The
  /// mutation is equivalent, not an untested path.
  ///
  /// Keep it anyway: it means a result on screen never has a timer still
  /// running behind it, which is cheap to guarantee here and tedious to
  /// reason about at each new call site. Don't write a test that pretends
  /// to cover it.
  void _endWaitingFeedback() {
    _wakingTimer?.cancel();
    _wakingTimer = null;
    _wakingServer = false;
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _allowanceRetryTimer?.cancel();
    _accountWatch?.cancel();
    widget.requests?.detach();
    _confirmTimer?.cancel();
    _wakingTimer?.cancel();
    _search.dispose();
    _peerSearch.dispose();
    _relativeController?.dispose();
    _controller.dispose();
    _api.dispose();
    super.dispose();
  }

  /// The backend result currently held, if the last outcome was a success.
  ValuationSuccess? get _success =>
      _result is ValuationSuccess ? _result as ValuationSuccess : null;

  // Displayed figures: the local preview when one exists, otherwise the
  // backend's. Keeping this in one place stops the headline number and the
  // note disagreeing about which source they came from.
  double? get _displayIntrinsic =>
      _preview?.intrinsicValuePerShare ?? _success?.intrinsicValuePerShare;

  double? get _displayUpside =>
      _preview?.upsideDownside ?? _success?.upsideDownside;

  String get _displayNote {
    final success = _success;
    if (success == null) return '';
    if (_preview == null) return success.note;

    // Rebuilt locally so the sentence's figures move with the slider.
    return buildHonestyNote(
      intrinsicValuePerShare: _preview!.intrinsicValuePerShare,
      companyName: success.companyName,
      wacc: _slider['wacc'] ?? _fullAssumptions['wacc'] ?? 0,
      terminalGrowth:
          _slider['terminal_growth'] ??
          _fullAssumptions['terminal_growth'] ??
          0,
      equityRiskPremium: _equityRiskPremium,
      equityRiskPremiumAsOf: _equityRiskPremiumAsOf,
      // Without this the exchange-rate sentence was in the note on first
      // load and gone the instant a reader moved a slider - on exactly the
      // companies whose figure depends on a rate they cannot see.
      fxClause: success.fxClause,
    );
  }

  /// Which levers apply, which depends on the model that produced the figure.
  List<AdjustableAssumption> get _specs =>
      _specsFor(_success?.method, _success?.assumptions);

  /// The levers for this method, with any company-specific bounds applied.
  ///
  /// Terminal growth's ceiling is the company's own risk-free rate held
  /// below its own WACC, so the backend sends the range and the control
  /// takes it. Everything else keeps the bounds that belong to the
  /// quantity, and a response that sends none - an older backend - leaves
  /// every slider exactly as it was.
  static List<AdjustableAssumption> _specsFor(
    ValuationMethod? method, [
    List<Assumption>? assumptions,
  ]) {
    final base = method == ValuationMethod.ddm ? kDdmAdjustable : kAdjustable;
    if (assumptions == null || assumptions.isEmpty) return base;

    final bounds = {
      for (final a in assumptions)
        if (a.minValue != null || a.maxValue != null) a.name: a,
    };
    if (bounds.isEmpty) return base;

    return [
      for (final spec in base)
        if (bounds[spec.name] case final a?)
          spec.withBounds(min: a.minValue, max: a.maxValue)
        else
          spec,
    ];
  }

  /// Mirrors the slider panel's own check, so the export button and the
  /// warning agree about when the inputs are unusable.
  bool get _growthExceedsDiscountRate =>
      growthExceedsDiscountRate(_slider, _specs);

  // The Advanced section. Collapsed and off on arrival: a user who never
  // opens it sees exactly the screen that existed before it did.
  bool _advancedOpen = false;

  /// How the forecast pays for growth. The capital-spending path is the
  /// default; the sales-to-capital rule is offered because for a company
  /// mid-build-out it is the more defensible of the two, and withheld as a
  /// default because it rests on invested capital from the balance sheet -
  /// the figure buybacks make unreliable.
  String _reinvestmentMethod = kReinvestmentCapexPath;

  /// The optional claim that the margin goes somewhere else, and where.
  ///
  /// Off until the reader switches it on, because the margin from the
  /// filings is the one figure in the model that came from the company
  /// rather than from a judgement about the company. The target seeds at
  /// that same margin, so switching it on changes nothing until the slider
  /// is moved: the reader starts from where the company actually is.
  bool _marginTargetEnabled = false;
  double? _marginTarget;
  int _marginConvergenceYear = 5;

  double get _marginTargetValue =>
      _marginTarget ??
      _slider['operating_margin'] ??
      _derived['operating_margin'] ??
      0.0;
  bool _fadeEnabled = false;
  int _fadeStartYear = _defaultFadeStartYear;
  String _fadePattern = fadeLinear;

  /// Put the fade back to off.
  ///
  /// Called wherever a figure is produced without the fade's overrides. The
  /// panel describes what built the number above it, so leaving the toggle on
  /// over an unfaded figure would make the panel assert something the figure
  /// does not support - and the growth path's own caption, which promises the
  /// final year matches the terminal rate, would be false.
  ///
  /// Only the stored state needs clearing. The growth path is read from the
  /// result itself, and the fade's overrides are derived from [_fadeEnabled],
  /// so both follow from this.
  ///
  /// Must be called from inside a setState.
  void _clearFade() {
    _fadeEnabled = false;
    _fadeStartYear = _defaultFadeStartYear;
    _fadePattern = fadeLinear;
    // The reinvestment method is the override the fade used to be, and it
    // carries the same obligation: the panel describes what built the
    // number above it, so a method left selected over a figure computed
    // without it would make the panel assert something the figure does not
    // support.
    _reinvestmentMethod = kReinvestmentCapexPath;
    _savedAtValue = null;
    // Same obligation again: a target margin left switched on over a figure
    // computed without it would have the panel assert a claim the number
    // does not carry.
    _marginTargetEnabled = false;
    _marginTarget = null;
    _marginConvergenceYear = 5;
  }

  /// The growth rate the backend applied in each projected year.
  ///
  /// Read from the confirmed result rather than recomputed here, so what the
  /// panel lists is what the valuation above it was actually built from.
  List<double> get _growthPath => _success?.growthPath ?? const [];

  /// The fade's own overrides, kept apart from the sliders' because one of
  /// them names a shape rather than carrying a number.
  Map<String, double> get _fadeOverrides => _fadeEnabled
      ? {'fade_enabled': 1, 'fade_start_year': _fadeStartYear.toDouble()}
      : const {};

  Map<String, String> get _fadeTextOverrides => {
    // Only what differs from the derived model is sent. The decline's shape
    // is structural now, so the straight line is not an override and saying
    // so on every request would put a user's name on the model's own
    // choice - which is the distinction the whole provenance channel
    // exists to keep.
    if (_fadePattern != fadeLinear) 'growth_decline_pattern': _fadePattern,
    if (_fadeEnabled) 'fade_pattern': _fadePattern,
    if (_reinvestmentMethod != kReinvestmentCapexPath)
      'reinvestment_method': _reinvestmentMethod,
  };

  Map<String, double> get _activeOverrides {
    final out = <String, double>{};
    for (final spec in _specs) {
      final derived = _derived[spec.name];
      final current = _slider[spec.name];
      if (derived == null || current == null) continue;
      if ((derived - current).abs() > 0.00005) out[spec.name] = current;
    }
    out.addAll(_fadeOverrides);
    // The horizon is an Advanced control, so it is not in `_specs` and the
    // loop above never sees it. Added here for the same reason the fade
    // and the margin target are: this map is what goes to the backend AND
    // what a save stores, so anything missing from it is an override the
    // figure used and the save forgot.
    if (_projectionYears != kDefaultProjectionYears) {
      out['projection_years'] = _projectionYears.toDouble();
    }
    if (_marginTargetEnabled) {
      out['target_operating_margin'] = _marginTargetValue;
      out['margin_convergence_year'] = _marginConvergenceYear.toDouble();
    }
    return out;
  }

  /// A fresh search: clears any slider state, since assumptions belong to the
  /// company they were derived from.
  Future<void> _submit() async {
    final ticker = _controller.text.trim().toUpperCase();

    // The field takes company names now, so "BANK OF AMERICA" can reach this
    // button. Sent as a ticker it would come back "not found" - accurate, and
    // useless when the company is sitting in the dropdown. Point at the list
    // rather than guessing which result was meant.
    if (ticker.isNotEmpty && !looksLikeTicker(ticker)) {
      final hasResults = _search.results.isNotEmpty;
      _showMessage(
        hasResults
            ? 'Pick a company from the list to value it.'
            : 'Type a ticker such as AAPL, or type a company name and pick it '
                  'from the list.',
      );
      return;
    }

    _search.dismiss(currentText: _controller.text);
    // Unfocus the field itself, not the page's scope. Unfocusing the scope
    // hides the keyboard but leaves the field as the scope's remembered
    // child, so the next route to close - the disclaimer, the add-peer
    // sheet, the speculative screen - hands focus straight back to it and
    // the keyboard springs up over whatever the user was reading.
    FocusManager.instance.primaryFocus?.unfocus();
    setState(() {
      _loading = true;
      _result = null;
      _resultTicker = ticker;
      _derived = {};
      _sources = {};
      _slider = {};
      _firstDerived = {};
      // The fade is an override of the previous company's model, and this
      // request does not carry it. Clearing it here keeps the panel honest:
      // the next figure is the backend's own default, and the panel says so.
      _clearFade();
      _baselineValue = null;
      _preview = null;
      _fullAssumptions = {};
      _equityRiskPremium = null;
      _correctionNote = null;
      _status = ValueStatus.confirmed;
      // A new company starts on its intrinsic value, with no relative view
      // carried over from the last one.
      _lens = _Lens.intrinsic;
      _relativeController?.dispose();
      _relativeController = null;
    });
    _confirmTimer?.cancel();
    _confirmSeq++;
    _confirmQueued = false;
    // A request already running is not cancellable, but its answer can be
    // discarded: the company the user asked for last is the one they get.
    final seq = ++_valueSeq;
    _beginWaitingFeedback();

    final result = await _api.value(ticker);
    // Superseded by a later submission - leave that one's waiting state and
    // its eventual answer alone.
    if (!mounted || seq != _valueSeq) return;

    _endWaitingFeedback();
    setState(() {
      _result = result;
      _loading = false;
      _serverAwake = result is! ValuationFailure;
      if (result is ValuationSuccess) {
        // Every assumption, including those without sliders, so the local
        // engine has the complete set to work from.
        _fullAssumptions = {
          for (final a in result.assumptions) a.name: a.value,
        };
        _equityRiskPremium = result.assumption('equity_risk_premium')?.value;
        _equityRiskPremiumAsOf = result.assumption('equity_risk_premium')?.asOf;
        final specs = _specsFor(result.method, result.assumptions);
        _derived = {
          for (final spec in specs)
            if (result.assumption(spec.name) != null)
              spec.name: result.assumption(spec.name)!.value,
        };
        _sources = {
          for (final spec in specs)
            if (result.assumption(spec.name) != null)
              // The label, not the token: "derived (capped at 25%)" rather
              // than "derived (clamped)", which named the mechanism and
              // not the bound.
              spec.name: result.assumption(spec.name)!.sourceLabel,
        };
        _slider = Map.of(_derived);
        // Taken once, here, and not touched again until the next company
        // or the next search. A copy, not the same map: `_derived` is
        // written to on every confirmed response.
        _firstDerived = Map.of(_derived);
        _baselineValue = result.intrinsicValuePerShare;
        // A save being reopened: its assumptions go on now, because the
        // sliders they belong to have only just come into existence.
        _applyPendingSave();
      }
    });
  }

  /// Whether anything is on screen that Back could return from.
  ///
  /// A valuation in flight counts: the wait is the result, and abandoning it
  /// is exactly what someone who changed their mind wants Back to do.
  bool get _hasResult =>
      _result != null || _loading || _resultTicker.isNotEmpty;

  /// Discard the current result and return to the empty home screen.
  ///
  /// The same state the next valuation would clear anyway, cleared now, plus
  /// the ticker itself - the point of going home is a field ready for a new
  /// search rather than the last company still sitting in it. A request still
  /// in flight is superseded rather than cancelled, the way a second Value
  /// press supersedes the first: its answer arrives to a screen that no
  /// longer wants it, and is dropped.
  void _goHome() {
    FocusManager.instance.primaryFocus?.unfocus();
    _confirmTimer?.cancel();
    _confirmSeq++;
    _confirmQueued = false;
    _valueSeq++;
    _endWaitingFeedback();
    _search.dismiss(currentText: '');
    _controller.clear();
    setState(() {
      _loading = false;
      _result = null;
      _resultTicker = '';
      _derived = {};
      _sources = {};
      _slider = {};
      _firstDerived = {};
      _clearFade();
      _baselineValue = null;
      _preview = null;
      _fullAssumptions = {};
      _equityRiskPremium = null;
      _correctionNote = null;
      _status = ValueStatus.confirmed;
      _revaluing = false;
      _exporting = false;
      // Home is the intrinsic lens, whichever one the result was left on.
      _lens = _Lens.intrinsic;
      _relativeController?.dispose();
      _relativeController = null;
    });
  }

  /// Switch lens. The relative view is fetched the first time it is opened
  /// for this company and kept, so switching back and forth costs nothing -
  /// it prices several companies, and should not be asked to twice.
  void _selectLens(_Lens lens) {
    setState(() {
      _lens = lens;
      if (lens == _Lens.relative && _resultTicker.isNotEmpty) {
        _relativeController ??= RelativeController(
          api: _api,
          ticker: _resultTicker,
        );
      }
    });
    if (lens == _Lens.relative) _relativeController?.open();
  }

  /// The user asked, explicitly, to see a speculative estimate past a refusal.
  ///
  /// A separate route rather than a change to this screen's state: the refusal
  /// underneath stays exactly as it was, so Back always returns to it, and
  /// nothing speculative can leak into a valuation shown here later.
  void _openSpeculative(ValuationNotSuitable refusal) {
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => SpeculativeScreen(
          api: _api,
          ticker: refusal.ticker.isNotEmpty ? refusal.ticker : _resultTicker,
          companyName: refusal.companyName,
        ),
      ),
    );
  }

  /// The user asked to set their own assumptions past a refusal that had no
  /// other step after it.
  ///
  /// Reached only when the backend says so, which it does for a company
  /// refused for outspending its profits rather than for losing money -
  /// Tesla's case. The speculative tier does not serve those, so this screen
  /// used to be unreachable and the refusal was a dead end.
  ///
  /// The starting values come from the backend, never from here, so the app
  /// cannot quietly begin somewhere friendlier than it intended.
  void _openHypothetical(ValuationNotSuitable refusal) {
    final placeholders = refusal.hypotheticalPlaceholders;
    if (placeholders == null) return;
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => HypotheticalScreen(
          api: _api,
          ticker: refusal.ticker.isNotEmpty ? refusal.ticker : _resultTicker,
          companyName: refusal.companyName,
          placeholders: placeholders,
          framing: refusal.hypotheticalFraming,
        ),
      ),
    );
  }

  /// A company was picked from the dropdown: fill in its ticker and value it.
  void _selectSearchResult(CompanySearchResult result) {
    _controller.value = TextEditingValue(
      text: result.ticker,
      selection: TextSelection.collapsed(offset: result.ticker.length),
    );
    // Before submitting, so writing the ticker does not reopen the dropdown
    // with a search for the ticker just chosen.
    _search.dismiss(currentText: result.ticker);
    _submit();
  }

  /// Recompute locally as the slider moves. No network, no await - this runs
  /// on every drag frame, so it has to be cheap and synchronous.
  void _onSliderChanged(String name, double value) {
    final success = _success;
    if (success == null) return;

    setState(() {
      _slider[name] = value;
      _correctionNote = null;

      // No local engine for the dividend discount model, so there is nothing
      // to preview with: hold the backend's figure, mark it as belonging to
      // the old assumptions, and let the confirmation round trip produce the
      // new one.
      if (!success.supportsLocalPreview) {
        _preview = null;
        _status = ValueStatus.stale;
        return;
      }

      // Both patterns come from this screen's own state, not from the
      // response: neither is in the assumptions array, because neither is
      // a number. The engine reads both, so leaving them out previewed a
      // straight line for a reader who had asked for a curve.
      final assumptions = DcfAssumptions.fromMap(
        {..._fullAssumptions, ..._slider},
        growthDeclinePattern: _fadePattern,
        fadePattern: _fadePattern,
      );
      try {
        _preview = runDcf(success.baseYear!, assumptions);
        _status = ValueStatus.preview;
      } on DcfInputError {
        // Terminal growth has crossed WACC. The slider panel explains it;
        // hold the last good figure rather than showing a broken one.
        _preview = null;
        _status = ValueStatus.preview;
      }
    });
  }

  /// The drag has ended: ask the backend to confirm what we computed.
  ///
  /// Debounced, because releasing and grabbing another slider in quick
  /// succession would otherwise fire a request per gesture.
  /// Value a company the reader picked rather than typed.
  ///
  /// Goes through the same path as the button, so the field shows what is
  /// being valued and Back behaves the same way.
  void _valueTicker(String ticker) {
    _controller.text = ticker;
    _submit();
  }

  /// The store for a signed-in account.
  ///
  /// Injected in tests; in the app it is Firestore, which the reader's
  /// device talks to directly. That is the measurement behind the whole
  /// design: waking the free Render instance took 19.4 seconds, and a
  /// watchlist that waited on it would be a spinner rather than a screen.
  UserDataStore _storeFor(Account account) =>
      widget.storeFor?.call(account) ??
      FirestoreUserDataStore(uid: account.uid);

  /// A save's assumptions, waiting for the valuation they belong to.
  ///
  /// They cannot be applied before `_submit()`, which resets the sliders
  /// to the derived model - as it must, since it is also how a fresh
  /// company is valued. So they are held here and applied in
  /// `_applyPendingSave`, once the sliders exist to hold them.
  Map<String, double>? _pendingSavedAssumptions;

  /// Put a save's assumptions onto the sliders, once there are sliders.
  ///
  /// Only the ones this build still has a control for. A migrated save can
  /// carry a name that no longer exists, and sending it would make the
  /// backend refuse the whole valuation - the save would look broken when
  /// it is merely old.
  void _applyPendingSave() {
    final saved = _pendingSavedAssumptions;
    if (saved == null || _derived.isEmpty) return;
    _pendingSavedAssumptions = null;

    var applied = false;
    for (final entry in saved.entries) {
      if (_specs.any((s) => s.name == entry.key)) {
        _slider[entry.key] = entry.value;
        applied = true;
      }
    }
    // The horizon is not one of `_specs`, so the loop above skips it and a
    // save that carried one reopened at ten with nothing said. It is the
    // one override a reader cannot spot from the figure alone - every
    // other difference shows up on a slider they can see.
    final years = saved['projection_years'];
    if (years != null && years.round() != _projectionYears) {
      _slider['projection_years'] = years;
      applied = true;
    }
    // Confirm with the backend, exactly as releasing a slider does: the
    // local engine's preview is not the figure this screen promises.
    if (applied) _confirmNow();
  }

  /// The forecast horizon: the reader's, then the backend's, then ten.
  ///
  /// It stopped being a control when it became ten years for every
  /// company, and the lookup went to the full assumption set because
  /// `_derived` - built from the slider specs - no longer carried it. It
  /// is a control again, in the Advanced panel and lengthen-only, so the
  /// reader's own value comes first again. The fallback chain stays: a
  /// reader who never opens the panel sees exactly what they saw before.
  int get _projectionYears => (_slider['projection_years'] ??
          _fullAssumptions['projection_years'] ??
          kDefaultProjectionYears)
      .round();

  /// A longer forecast, which is the only direction on offer.
  ///
  /// Routed through the ordinary slider path so it behaves like every
  /// other override - held locally, marked as the reader's, confirmed by
  /// a round trip - rather than becoming a second way of changing an
  /// assumption with its own rules.
  void _onProjectionYearsChanged(int years) {
    if (years == _projectionYears) return;
    _onSliderChanged('projection_years', years.toDouble());
  }

  void _onReinvestmentChanged(String method) {
    setState(() => _reinvestmentMethod = method);
    _confirmNow();
  }

  void _onMarginTargetEnabledChanged(bool on) {
    setState(() {
      _marginTargetEnabled = on;
      // Seeded at the company's own margin, so switching it on is not
      // itself a claim - it only opens the question.
      if (on) _marginTarget ??= _marginTargetValue;
    });
    _confirmNow();
  }

  void _onMarginTargetChanged(double value) {
    setState(() => _marginTarget = value);
  }

  void _onMarginConvergenceYearChanged(int year) {
    if (year == _marginConvergenceYear) return;
    setState(() => _marginConvergenceYear = year);
  }

  void _onFadeChanged(bool value) {
    setState(() {
      _fadeEnabled = value;
      // Keep the start year inside the horizon whenever the fade is switched
      // on, so a horizon shortened earlier cannot leave it stranded.
      final maximum = _projectionYears > 1 ? _projectionYears - 1 : 1;
      if (_fadeStartYear > maximum) _fadeStartYear = maximum;
    });
    _confirmNow();
  }

  void _onFadeStartYearChanged(int value) {
    if (value == _fadeStartYear) return;
    setState(() => _fadeStartYear = value);
    _onSliderChangeEnd();
  }

  void _onFadePatternChanged(String value) {
    if (value == _fadePattern) return;
    setState(() => _fadePattern = value);
    _confirmNow();
  }

  /// A change the local engine could preview, but which changes the shape of
  /// the model rather than one number - so it is sent at once rather than
  /// waiting out the drag timer.
  void _confirmNow() {
    _confirmTimer?.cancel();
    _confirm();
  }

  void _onSliderChangeEnd() {
    _confirmTimer?.cancel();
    _confirmTimer = Timer(const Duration(milliseconds: 350), _confirm);
  }

  /// Ask the backend for the figure under the assumptions now on screen.
  ///
  /// At most one request is on the wire at a time. A release that lands
  /// while one is in flight waits for it and is then served, so a reader
  /// working the sliders hard sends one request per round trip rather than
  /// one per release. Without that cap, the only thing between a fast drag
  /// and the backend's thirty-per-minute limit is the 350ms debounce, and a
  /// 429 halfway through reads as the app breaking rather than as a limit.
  ///
  /// Only the last queued release is served: the ones behind it describe
  /// slider positions the reader has already left.
  Future<void> _confirm() async {
    if (_confirming) {
      _confirmQueued = true;
      if (mounted) setState(() => _status = ValueStatus.confirming);
      return;
    }
    _confirming = true;
    try {
      await _confirmRequest();
    } finally {
      _confirming = false;
    }
    if (_confirmQueued && mounted) {
      _confirmQueued = false;
      await _confirm();
    }
  }

  /// Bring the assumption rows back into step with the response that
  /// produced the figure on screen.
  ///
  /// Without this a row can state a number the valuation did not use.
  /// Dragging MSFT's WACC from 9.52% to 11.50% moves the long-run return
  /// on capital from 18.37% to 19.36%, because the backend derives it as
  /// halfway from the return the company earns now to its cost of
  /// capital. Take the same lever down to 6% instead and perpetual growth
  /// comes with it, from 4.20% to 3.00%, because its ceiling is the WACC
  /// less three points. The figure above the rows was built with the new
  /// values; the rows went on showing the old ones, and said `derived`
  /// while doing it. The
  /// glossary sheet and the WACC build-up read the response directly, so
  /// they had the new figure all along - the row disagreed with the sheet
  /// that explains it.
  ///
  /// **Only the rows the backend derived.** A row the reader overrode
  /// keeps the baseline it already had, because that baseline does two
  /// jobs at once: it is what `was 9.52%` compares against, and it is what
  /// `_activeOverrides` diffs against to decide what to send. The response
  /// carries the override's own value under that name, so copying it in
  /// would make baseline and slider equal - the mark would vanish, the
  /// next confirm would send nothing, and the figure would quietly revert
  /// to the underived one.
  ///
  /// Which rows those are is answered twice over, and deliberately. The
  /// backend labels an override `override`, and [sent] is what this app
  /// asked for. Either is enough to leave a row alone, because the cost of
  /// being wrong is one-sided: skipping a row that could have been
  /// refreshed leaves it as it was, while refreshing one the reader is
  /// holding throws their figure away and puts the derived one back under
  /// it, with nothing on screen to say so. A backend that stopped labelling
  /// overrides would do exactly that - and did, against a stub that answers
  /// every request with the same body.
  ///
  /// Of the two, [sent] is the one that does the work: the backend can
  /// only label what it was given, so [sent] is always the larger set and
  /// `isOverridden` can never be the only thing standing between a row and
  /// being overwritten. Deleting it passes every test and always will -
  /// recorded here rather than covered by a test that could only assert
  /// that two agreeing checks agree. It stays because the cost above is
  /// one-sided, and because the day the two disagree is the day something
  /// has gone wrong with what this app thinks it sent.
  ///
  /// A re-derived row is written to the baseline **and** the slider, and
  /// equal on purpose: equal is what keeps it out of `_activeOverrides`,
  /// so the backend keeps deriving it on the next drag. Writing only the
  /// slider would pin a value the reader never chose, and the lever would
  /// stop following the one it is derived from.
  void _syncDerivedRows(
    ValuationSuccess result,
    Map<String, double> sent,
  ) {
    // Every assumption, sliders or not: this is what the response used.
    _fullAssumptions = {for (final a in result.assumptions) a.name: a.value};
    _equityRiskPremium = result.assumption('equity_risk_premium')?.value;
    _equityRiskPremiumAsOf = result.assumption('equity_risk_premium')?.asOf;
    for (final spec in _specs) {
      final a = result.assumption(spec.name);
      if (a == null || a.isOverridden || sent.containsKey(spec.name)) {
        continue;
      }
      _derived[spec.name] = a.value;
      // The label travels with the value, or a row can carry last
      // response's bound beside this response's number.
      _sources[spec.name] = a.sourceLabel;
      _slider[spec.name] = a.value;
    }
  }

  /// Check the backend's figure and show it. One request, no gate.
  Future<void> _confirmRequest() async {
    final success = _success;
    if (success == null || _resultTicker.isEmpty) return;

    final overrides = Map<String, double>.of(_activeOverrides);
    final seq = ++_confirmSeq;
    final localValue = _preview?.intrinsicValuePerShare;

    setState(() => _status = ValueStatus.confirming);

    final result = await _api.value(
      _resultTicker,
      overrides: overrides,
      textOverrides: _fadeTextOverrides,
    );
    // A later drag has already superseded this request.
    if (!mounted || seq != _confirmSeq) return;

    setState(() {
      if (result is ValuationSuccess) {
        final backendValue = result.intrinsicValuePerShare;
        final diverged =
            localValue != null &&
            (backendValue - localValue).abs() > _tolerance;

        _result = result;
        _preview = null; // the backend's figure is now the displayed one
        // Set before the sync below, which reads `_specs` off it.
        // `overrides` is what this very response was asked for, rather
        // than what the sliders say now, which can already have moved on.
        _syncDerivedRows(result, overrides);
        _status = diverged ? ValueStatus.corrected : ValueStatus.confirmed;
        _correctionNote = diverged
            ? 'The quick preview showed \$${localValue.toStringAsFixed(2)}, but '
                  'the full calculation gives \$${backendValue.toStringAsFixed(2)}. '
                  'Showing the full calculation.'
            : null;
      } else {
        // A refusal or error under these assumptions - surface it as the
        // result, since it is the backend's real answer.
        _result = result;
        _preview = null;
        _status = ValueStatus.confirmed;
      }
    });
  }

  /// Download the workbook for the current ticker and hand it to the platform
  /// share sheet.
  ///
  /// The overrides sent are the current slider positions, so the spreadsheet
  /// matches what is on screen - including changes that are still only a local
  /// preview, since the backend rebuilds the model from those same inputs.
  Future<void> _exportExcel() async {
    if (_exporting || _resultTicker.isEmpty) return;
    setState(() => _exporting = true);
    await runExport(
      fetch: () => _api.downloadExcel(
        _resultTicker,
        overrides: _activeOverrides,
        textOverrides: _fadeTextOverrides,
      ),
      ticker: _resultTicker,
      showMessage: _showMessage,
      onDone: () {
        if (mounted) setState(() => _exporting = false);
      },
    );
  }

  /// The relative view's own workbook: a peer comparison, not a model.
  Future<void> _exportRelative() async {
    if (_exporting || _resultTicker.isEmpty) return;
    setState(() => _exporting = true);
    await runExport(
      // The peers the figure on screen was actually computed from - the
      // applied edits, not the ones still staged in the panel.
      fetch: () => _api.downloadRelativeExcel(
        _resultTicker,
        addPeers: _relativeController?.applied.added ?? const [],
        removePeers: _relativeController?.applied.removed.toList() ?? const [],
      ),
      ticker: _resultTicker,
      showMessage: _showMessage,
      onDone: () {
        if (mounted) setState(() => _exporting = false);
      },
    );
  }

  void _showMessage(String text, {bool isError = false}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        SnackBar(
          content: Text(text),
          backgroundColor: isError ? const Color(0xFFB3261E) : null,
          duration: Duration(seconds: isError ? 6 : 3),
        ),
      );
  }

  /// Back to the backend's own assumptions.
  Future<void> _reset() async {
    if (_revaluing || _resultTicker.isEmpty) return;
    _confirmTimer?.cancel();
    final seq = ++_confirmSeq;

    setState(() {
      _slider = Map.of(_derived);
      // Reset means the backend's own assumptions, and the fade is an
      // override like any other - it is dropped from the request below, so
      // it has to be dropped from the panel too.
      _clearFade();
      _preview = null;
      _correctionNote = null;
      _revaluing = true;
      _status = ValueStatus.confirming;
    });

    final result = await _api.value(_resultTicker);
    if (!mounted || seq != _confirmSeq) return;

    setState(() {
      _revaluing = false;
      _result = result;
      // Reset needs this more than a release does, not less. `_slider` was
      // just set from the baseline map, and that map holds whatever the
      // last response re-derived - 19.36% for a long-run return on capital
      // that this underived run puts back at 18.37%. Without the sync the
      // rows would come back from Reset carrying the overridden run's
      // derivations beside the underived run's figure, which is the thing
      // Reset exists to undo.
      //
      // No overrides: that is what Reset means, and it is why the request
      // above is a plain valuation. Passing `_activeOverrides` here would
      // behave identically - the sliders were set back to the baseline at
      // the top of this method, so nothing in `_specs` differs from it any
      // more - and that mutant cannot be killed. The empty map is written
      // out because it says what Reset means rather than relying on the
      // earlier assignment to have made it true.
      if (result is ValuationSuccess) _syncDerivedRows(result, const {});
      _status = ValueStatus.confirmed;
    });
  }

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;

    // Android's back button and gesture, and the browser's back button, all
    // arrive here as a pop of this route. With a result on screen that must
    // return home rather than leave the app - on the web it would otherwise
    // navigate away from the page entirely. With nothing on screen the pop is
    // allowed through, so Back from the home screen still exits, or leaves the
    // site, as it always did.
    //
    // A pushed sub-page - the speculative screen, the hypothetical - is a
    // route above this one, so its own Back is handled by its own route and
    // never reaches here. Those still return to the refusal underneath.
    return PopScope(
      canPop: !_hasResult,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _goHome();
      },
      child: Scaffold(
        appBar: AppBar(
          // The rule belongs under the SEARCH FIELD on this screen, not
          // under the bar: the field is pinned below the bar and outside
          // the scroll view, so it is the field that content passes
          // beneath. See [ScrolledUnderDivider]. Every other screen's
          // header IS its bar, and keeps the theme's default.
          scrolledUnderElevation: 0,
          titleSpacing: _hasResult ? 0 : AppSpacing.xl,
          // Styled as the sub-pages' back arrow, because it does the same
          // thing: leaves what is on screen for what came before it. Absent on
          // the home screen, where there is nothing to go back from - and an
          // arrow that led nowhere would be a lie.
          leading: _hasResult
              ? IconButton(
                  key: const Key('home-back'),
                  icon: const Icon(Icons.arrow_back_rounded),
                  tooltip: 'Back to search',
                  onPressed: _goHome,
                )
              : null,
          title: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              const BrandMark(size: 26),
              const SizedBox(width: AppSpacing.md),
              // On the narrowest phones the back arrow, the brand mark and
              // the info action together leave the title less room than the
              // word needs.
              const Flexible(
                child: Text(
                  'Intrinsic',
                  overflow: TextOverflow.fade,
                  softWrap: false,
                ),
              ),
            ],
          ),
          actions: [
            // Unobtrusive by design: a hairline pill at label weight, not
            // a badge and not a colour that asks to be dealt with. It is
            // a courtesy, and it is absent entirely for a reader who is
            // not metered or whose count the server could not read.
            if (_allowance?.showCount ?? false)
              // Flexible, because at 320dp with the system text at 1.6x
              // "3 free valuations left" is thirteen pixels wider than
              // the header has. That shipped: no test could see it,
              // because every widget test injects an API client with no
              // AuthedClient around it and so never has an allowance to
              // show. Flexible is the whole fix: the title beside it is
              // already a Flexible that fades, so the room comes out of
              // "Intrinsic" and the pill keeps its natural width and its
              // single line at every scale a phone offers.
              Flexible(
                child: Padding(
                  padding: const EdgeInsets.only(right: AppSpacing.xs),
                  child: Center(child: FreeCountPill(allowance: _allowance!)),
                ),
              )
            // Nothing is worse than nothing here: the welcome screen has
            // just promised three free valuations and the header was
            // empty, which reads as the promise being withdrawn rather
            // than as a server still waking up.
            else if (_checkingAllowance)
              // Flexible for the same reason the count is, and more so:
              // this is a sentence where that is four words, and without
              // it the header overflows by eighteen pixels on a 360dp
              // phone with the system text at 1.6x.
              const Flexible(
                child: Padding(
                  padding: EdgeInsets.only(right: AppSpacing.xs),
                  child: Center(child: AllowanceCheckingPill()),
                ),
              ),
            // NO ACCOUNT BUTTON. Account is a destination in the shell's
            // navigation now, and a second route to it from here would
            // make the same page reachable two ways with no way to tell
            // which one you came by - and would put a control on the
            // Value tab that has nothing to do with valuing.
            //
            // The pill above stays, because it IS about valuing: it is a
            // limit on the action this tab performs, and it would mean
            // nothing on Watchlist or Saved.
            // Always reachable, including before the first valuation - the
            // disclaimer should not depend on having searched something.
            IconButton(
              icon: const Icon(Icons.info_outline_rounded),
              tooltip: 'About and disclaimer',
              onPressed: () => showDisclaimerSheet(context),
            ),
            const SizedBox(width: AppSpacing.sm),
          ],
        ),
        body: SafeArea(
          top: false,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              ScrolledUnderDivider(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(
                    AppSpacing.xl,
                    AppSpacing.sm,
                    AppSpacing.xl,
                    AppSpacing.lg,
                  ),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.center,
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _controller,
                          textCapitalization: TextCapitalization.characters,
                          textInputAction: TextInputAction.go,
                          autocorrect: false,
                          // Never disabled. A valuation can take a minute and a
                          // half against a sleeping free-tier instance, and a
                          // field that refuses focus and the keyboard for that
                          // long is indistinguishable from a frozen app - which
                          // is exactly how it read on an iPhone, where the rest
                          // of the screen went on answering taps.
                          style: context.text.titleMedium?.copyWith(
                            letterSpacing: 0.6,
                            fontFeatures: const [],
                          ),
                          inputFormatters: [
                            UpperCaseFormatter(),
                            // Company names as well as tickers: spaces, and the
                            // punctuation in names like AT&T and Moody's.
                            FilteringTextInputFormatter.allow(
                              RegExp(r"[A-Za-z0-9.\-&', ]"),
                            ),
                            LengthLimitingTextInputFormatter(50),
                          ],
                          decoration: InputDecoration(
                            hintText: 'Ticker or company name',
                            prefixIcon: Icon(
                              Icons.search_rounded,
                              size: 20,
                              color: colors.textSecondary,
                            ),
                            prefixIconConstraints: const BoxConstraints(
                              minWidth: 44,
                              minHeight: 24,
                            ),
                          ),
                          // Fires for typing only, not for the ticker a selection
                          // writes in - which is what keeps a pick from searching
                          // for itself.
                          onChanged: _search.onQueryChanged,
                          onTapOutside: (_) {
                            FocusManager.instance.primaryFocus?.unfocus();
                            _search.dismiss(currentText: _controller.text);
                          },
                          onSubmitted: (_) => _submit(),
                        ),
                      ),
                      const SizedBox(width: AppSpacing.md),
                      // Part of the search, not outside it: otherwise pressing
                      // Value closes the dropdown before the press is handled, and
                      // a company name submitted by mistake would be told to pick
                      // from a list that had just disappeared.
                      TextFieldTapRegion(
                        child: SizedBox(
                          height: 54,
                          // The press is answered the instant the finger
                          // lands, which is what separates a control that
                          // feels native from one that feels like a page.
                          child: PressFeedback(
                            child: FilledButton(
                              onPressed: _submit,
                              child: const Text('Value'),
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
              // The last one, and only the last one. Above the result
              // area rather than inside it, so it is visible on the home
              // screen BEFORE the valuation that will use it up - which
              // is the only moment at which saying so is any use.
              if ((_allowance?.onLastOne ?? false) && !_hasResult)
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    AppSpacing.xl,
                    0,
                    AppSpacing.xl,
                    AppSpacing.lg,
                  ),
                  child: LastFreeValuationCard(
                    onSignIn: widget.accounts == null ? null : _signInNow,
                  ),
                ),
              // None left. Reachable at LAUNCH now that the count is read
              // before the first valuation, which is the point: a reader
              // who opens the app with none left used to find out by
              // being turned down.
              if ((_allowance?.isUsedUp ?? false) && !_hasResult)
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    AppSpacing.xl,
                    0,
                    AppSpacing.xl,
                    AppSpacing.lg,
                  ),
                  child: FreeValuationsUsedUpCard(
                    limit: _allowance?.limit,
                    onSignIn: widget.accounts == null ? null : _signInNow,
                  ),
                ),
              Expanded(
                // The dropdown floats over the result rather than pushing it
                // down, so opening it does not shift what is already on screen.
                child: Stack(
                  children: [
                    Positioned.fill(child: _buildResultArea()),
                    Positioned(
                      left: AppSpacing.xl,
                      right: AppSpacing.xl,
                      top: 0,
                      child: ListenableBuilder(
                        listenable: _search,
                        builder: (context, _) => _search.isOpen
                            // Taps on the dropdown belong to the field, so
                            // choosing a result is not read as tapping away.
                            ? TextFieldTapRegion(
                                child: SearchDropdown(
                                  controller: _search,
                                  onSelected: _selectSearchResult,
                                ),
                              )
                            : const SizedBox.shrink(),
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  /// Sign in from the "one left" card, without waiting for the gate.
  ///
  /// The same sheet the rest of the app uses, so there is one sign-in
  /// path and one set of failure messages rather than two.
  Future<void> _signInNow() async {
    await requireAccount(
      context,
      widget.accounts,
      reason: 'Signing in lifts the free limit — and keeps your watchlist '
          'and saved valuations.',
    );
  }

  /// Reads the stored flag once. Nothing waits on it: until it answers,
  /// [_guideDismissed] is null and the card is withheld.
  Future<void> _readGuideFlag() async {
    final guide = widget.resultGuide;
    if (guide == null) return;   // no state, no card - see the field.
    final dismissed = await guide.dismissed();
    if (!mounted) return;
    setState(() => _guideDismissed = dismissed);
  }

  /// Hides the card immediately and records it in the background.
  ///
  /// In that order deliberately: a reader who taps "Got it" has told us
  /// what they want, and making them watch a storage write before the
  /// card goes is making them wait on something that is not their
  /// problem. If the write fails they see it once more next launch,
  /// which is the cheap end of getting this wrong.
  void _dismissGuide() {
    setState(() => _guideDismissed = true);
    widget.resultGuide?.markDismissed();
  }

  Widget _buildResultArea() {
    if (_loading) {
      // The shape of the answer, drawn flat, rather than a spinner in the
      // middle of an empty screen.
      //
      // The heading does not change while the user waits: swapping it part
      // way through makes the screen look like it restarted. What arrives
      // instead is a note underneath, and only once the wait has run long
      // enough for the user to wonder.
      //
      // This used to be suppressed whenever the launch ping had answered,
      // which turned out to be exactly backwards: the ping waking the server
      // does not make the valuation itself quick, so the one case that most
      // needed explaining - a slow first valuation against a server we had
      // just poked - was the case that got no explanation at all. Elapsed
      // time is the honest trigger. What differs is only how much we are
      // entitled to claim about the cause.
      return ResultSkeleton(
        caption: 'Valuing $_resultTicker',
        detail: 'Reading filings and deriving assumptions',
        notice: !_wakingServer
            ? null
            : _serverAwake
            ? 'This one is taking longer than usual — still working.'
            : 'Waking up the server — the first valuation after a while '
                  'can take up to a minute. Later ones are quick.',
      );
    }

    final result = _result;
    if (result == null) {
      return _EmptyState(onTry: _valueTicker);
    }

    // The backend's outcomes are distinct by design; render each on its own
    // terms rather than collapsing them into "worked" and "didn't".
    //
    // Keyed by ticker and outcome so the entrance plays when an answer
    // arrives and not when a slider drag rebuilds this subtree. All three
    // outcomes are wrapped, so a refusal arrives the same way a valuation
    // does rather than being the one that still snaps.
    return EntranceTransition(
      key: ValueKey('$_resultTicker|${result.runtimeType}'),
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(
          AppSpacing.xl,
          0,
          AppSpacing.xl,
          AppSpacing.xxxl,
        ),
        child: switch (result) {
          // ABOVE EVERYTHING THE READER CAN TAP, not around the card.
          //
          // The scope used to sit inside `_SuccessCard`, which covered
          // the headline and nothing below it - so every mark on a
          // slider, in the Advanced panel and on the sensitivity heading
          // fell back to the empty map and opened a sheet reading
          // "Currently {terminal_roic}". The entries were right and the
          // values existed; they were in different subtrees.
          ValuationSuccess() => GlossaryValues(
            values: _glossaryValues(result),
            details: _glossaryDetails(result),
            child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // Two lenses on the same company. The intrinsic one is the
              // default and is left exactly as it was; the relative one is a
              // separate, market-based second opinion, fetched only on request.
              _LensSwitcher(lens: _lens, onChanged: _selectLens),
              const SizedBox(height: AppSpacing.xl),
              // The switcher itself stays put; what slides is the content
              // under it, in the direction the user moved.
              LensTransition(
                child: (_lens == _Lens.relative && _relativeController != null)
                    ? KeyedSubtree(
                        key: LensTransition.relativeKey,
                        child: RelativeView(
                          controller: _relativeController!,
                          peerSearch: _peerSearch,
                          // So a cold start on this tab is explained as
                          // one, rather than as the rate limit it is not.
                          serverAwake: _serverAwake,
                          intrinsicAdjusted: _activeOverrides.isNotEmpty,
                          // Passed unconditionally: the peer comparison arrives after
                          // this build, and notifies the view rather than this screen,
                          // so a decision made here would be made before there is an
                          // outcome to decide on - and never revisited. The view shows
                          // it only where a figure actually stood up.
                          footer: ExportButton(
                            busy: _exporting,
                            caption:
                                'A spreadsheet of the peer comparison: every '
                                'multiple, the medians, and who the peers are.',
                            onPressed: _exportRelative,
                          ),
                        ),
                      )
                    : KeyedSubtree(
                        key: LensTransition.intrinsicKey,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            // Above the figures it describes, and only on
                            // a valuation that worked: "how to read this"
                            // over a refusal explains the wrong thing.
                            if (_guideDismissed == false) ...[
                              ResultGuide(onDismiss: _dismissGuide),
                              const SizedBox(height: AppSpacing.xl),
                            ],
                            _SuccessCard(
                              result: result,
                              intrinsicValue:
                                  _displayIntrinsic ??
                                  result.intrinsicValuePerShare,
                              upsideDownside:
                                  _displayUpside ?? result.upsideDownside,
                              note: _displayNote,
                              status: _status,
                              // Only meaningful once something has actually been changed.
                              savedAtValue: _savedAtValue,
                              baselineValue: (_activeOverrides.isEmpty)
                                  ? null
                                  : _baselineValue,
                              correctionNote: _correctionNote,
                              // Passed in rather than built there: the
                              // card knows about a figure, not about who
                              // is signed in.
                              actions: SaveActions(
                                ticker: result.ticker,
                                companyName: result.companyName,
                                assumptions: _activeOverrides,
                                value: result.intrinsicValuePerShare,
                                accounts: widget.accounts,
                                storeFor: _storeFor,
                                busy: _revaluing,
                              ),
                            ),
                            // Market multiples, under the figure they are
                            // not part of. Both the DCF and the dividend
                            // model carry one; the relative lens does not,
                            // because that screen is already market
                            // multiples and a second panel of them would
                            // blur the one distinction it exists to draw.
                            if (result.snapshot != null) ...[
                              const SizedBox(height: AppSpacing.xl),
                              MarketSnapshotCard(snapshot: result.snapshot!),
                            ],
                            // Both methods have a workbook of their own now: a discounted
                            // cash flow model, or the dividend model for the companies
                            // valued on their dividends. The backend decides which to build
                            // from the same report this screen is showing, so the button
                            // does not need to know which it will get.
                            const SizedBox(height: AppSpacing.xl),
                            ExportButton(
                              busy: _exporting,
                              // Terminal growth at or above the discount rate - WACC for a
                              // DCF, the cost of equity for a DDM - would make the backend
                              // refuse; do not offer an export that cannot succeed.
                              blocked: _growthExceedsDiscountRate,
                              blockedReason: 'Set terminal growth below the discount rate before exporting.',
                              overrideCount: _activeOverrides.length,
                              onPressed: _exportExcel,
                            ),
                            // Advanced overrides: the shape of the model rather than its
                            // numbers. The standard DCF only - the dividend, speculative,
                            // hypothetical and relative models each have their own horizon
                            // and no growth path to fade.
                            if (result.method == ValuationMethod.dcf) ...[
                              const SizedBox(height: AppSpacing.xxl),
                              AdvancedPanel(
                                expanded: _advancedOpen,
                                onExpandedChanged: (v) =>
                                    setState(() => _advancedOpen = v),
                                fadeEnabled: _fadeEnabled,
                                onFadeChanged: _onFadeChanged,
                                fadeStartYear: _fadeStartYear,
                                onStartYearChanged: _onFadeStartYearChanged,
                                fadePattern: _fadePattern,
                                onPatternChanged: _onFadePatternChanged,
                                projectionYears: _projectionYears,
                                growthPath: _growthPath,
                                busy: _revaluing,
                                declineFellBack:
                                    _success?.declineFellBack ?? false,
                                currentRoic: _success?.currentRoic,
                                wacc: _success?.referenceWacc ?? 0.0,
                                reinvestmentMethod: _reinvestmentMethod,
                                marginTargetEnabled: _marginTargetEnabled,
                                onMarginTargetEnabledChanged:
                                    _onMarginTargetEnabledChanged,
                                marginTarget: _marginTargetValue,
                                onMarginTargetChanged: _onMarginTargetChanged,
                                marginConvergenceYear: _marginConvergenceYear,
                                onMarginConvergenceYearChanged:
                                    _onMarginConvergenceYearChanged,
                                onMarginChangeEnd: _confirmNow,
                                onReinvestmentChanged: _onReinvestmentChanged,
                                onProjectionYearsChanged:
                                    _onProjectionYearsChanged,
                                onProjectionYearsChangeEnd: _confirmNow,
                              ),
                            ],
                            if (_derived.isNotEmpty) ...[
                              const SizedBox(height: AppSpacing.xxl),
                              AssumptionSliders(
                                specs: _specs,
                                derived: _derived,
                                current: _slider,
                                sources: _sources,
                                firstDerived: _firstDerived,
                                busy: _revaluing,
                                onChanged: _onSliderChanged,
                                onChangeEnd: _onSliderChangeEnd,
                                onReset: _reset,
                                statusLine: _StatusLine(status: _status),
                                // So the rows that name the forecast's
                                // last year name the one this reader
                                // actually set, rather than repeating the
                                // ten that used to be every company's.
                                finalYear: _projectionYears,
                                // Under the row that causes the confusion,
                                // rather than in a general caveat area: the
                                // user is looking at the growth slider at
                                // the moment the figure moves the wrong way.
                                noteFor: (name) {
                                  if (name == 'revenue_growth' &&
                                      result.growthCostNote != null) {
                                    return _GrowthCostNote(
                                      text: result.growthCostNote!,
                                    );
                                  }
                                  // The number on the capex row is only the
                                  // first year of a glide. A reader seeing
                                  // 33.9% is entitled to know the forecast
                                  // does not hold it there.
                                  if (name == 'capex_pct') {
                                    return _capexFadeNote();
                                  }
                                  return null;
                                },
                                // INSIDE the rate's own card, folded
                                // shut. The discount rate is the
                                // assumption the answer is most
                                // sensitive to and the one a reader could
                                // do least with: the slider said 9.57%
                                // and nothing on any screen connected
                                // that to this company.
                                //
                                // A footer rather than a note after the
                                // card, because it is not commentary
                                // about the row - it is where the row's
                                // own number came from.
                                //
                                // Both names, because the DDM path calls
                                // the same control `cost_of_equity` - and
                                // on that path the panel shows the equity
                                // side only, which is correct: there are
                                // no weights in a dividend valuation.
                                footerFor: (name) {
                                  if (name == 'wacc' ||
                                      name == 'cost_of_equity') {
                                    return WaccBuildUp(
                                      inputs: result.waccInputs,
                                      figures: result.waccBuildUp,
                                    );
                                  }
                                  return null;
                                },
                              ),
                            ],
                            // At the very bottom, after the sliders and
                            // the panel: a reader reports a problem once
                            // they have looked at everything, and a
                            // complaint button above the figures invites
                            // one before there is anything to complain
                            // about. Carries the ticker and the figure as
                            // displayed, and nothing about the reader.
                            const SizedBox(height: AppSpacing.xxl),
                            ReportThisValuation(
                              ticker: _resultTicker,
                              // As displayed, symbol and all. "What the
                              // reader saw" is the fact worth sending,
                              // not a number re-derived here that could
                              // round differently from the one on
                              // screen, so this matches the format
                              // _SuccessCard._money uses for the
                              // headline figure.
                              figure: '\$${(_displayIntrinsic ?? result.intrinsicValuePerShare).toStringAsFixed(2)}',
                            ),
                          ],
                        ),
                      ),
              ),
            ],
          ),
          ),
          ValuationNotSuitable() => _NotSuitableCard(
            result: result,
            onShowSpeculative: result.speculativeEstimateAvailable
                ? () => _openSpeculative(result)
                : null,
            onShowHypothetical:
                result.hypotheticalAvailable &&
                    result.hypotheticalPlaceholders != null
                ? () => _openHypothetical(result)
                : null,
          ),
          // Not a failure: nothing went wrong, there is a next step, and
          // the next step is free. Drawing it as a red box with "try
          // again" would be advice to repeat the one thing that cannot
          // work.
          ValuationGated() => ValuationGateView(
            gated: result,
            service: widget.accounts,
            onSignedIn: _submit,
            // Only to somebody who can HAVE saved work. An anonymous
            // installation cannot keep a save - the rules refuse it - so
            // the button would lead to an empty screen.
            // Switches the shell to the Saved tab rather than pushing a
            // copy of it. Only offered to somebody who can HAVE saved
            // work: an anonymous installation cannot keep a save - the
            // rules refuse it - so the button would lead to an empty
            // screen.
            onOpenSaved: (widget.accounts?.signedIn ?? false)
                ? widget.onOpenSaved
                : null,
            onBack: _goHome,
          ),

          ValuationFailure() => _FailureCard(result: result),
        },
      ),
    );
  }
}

/// Keeps the field visually uppercase as the user types, so "aapl" reads as
/// the ticker it will actually be sent as.
class UpperCaseFormatter extends TextInputFormatter {
  @override
  TextEditingValue formatEditUpdate(
    TextEditingValue oldValue,
    TextEditingValue newValue,
  ) {
    return newValue.copyWith(text: newValue.text.toUpperCase());
  }
}

/// The app's mark: a rising line with a marked endpoint.
///
/// Drawn rather than shipped as an asset so it stays crisp at any size and
/// picks up the accent colour of whichever theme is active.
/// First-run state: explains what the app does before any search, rather than
/// leaving an empty screen with a lone icon.
class _EmptyState extends StatelessWidget {
  const _EmptyState({this.onTry});

  /// Values the company a TRY chip names. Null leaves the chips inert,
  /// which is what they always were.
  final ValueChanged<String>? onTry;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;

    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.xl,
        AppSpacing.sm,
        AppSpacing.xl,
        AppSpacing.xxxl,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: 60,
            height: 60,
            decoration: BoxDecoration(
              color: colors.accentSurface,
              borderRadius: BorderRadius.circular(AppRadius.control + 4),
            ),
            child: const Center(child: BrandMark(size: 32)),
          ),
          const SizedBox(height: AppSpacing.xl),
          Text('Value any listed company', style: context.text.headlineMedium),
          const SizedBox(height: AppSpacing.sm),
          Text(
            'A discounted cash flow model built from the company’s own '
            'filings — not from anyone’s opinion of it.',
            style: context.text.bodyMedium?.copyWith(
              color: colors.textSecondary,
            ),
          ),
          const SizedBox(height: AppSpacing.xxl),
          const _FeatureRow(
            icon: Icons.auto_graph_rounded,
            title: 'Assumptions from the filings',
            detail:
                'Growth, margin, tax and WACC derived per company, '
                'each labelled with where it came from.',
          ),
          const _FeatureRow(
            icon: Icons.tune_rounded,
            title: 'Adjust and see it move',
            // It does still move - on release, not during the drag. The
            // earlier wording promised the drag itself. See
            // kLocalEngineMatchesBackend.
            detail: 'Drag any assumption and let go, and the valuation is '
                'worked out again.',
          ),
          const _FeatureRow(
            icon: Icons.grid_on_rounded,
            title: 'Export a live model',
            detail: 'A spreadsheet of real formulas you can keep arguing with.',
          ),
          const SizedBox(height: AppSpacing.xxl),
          Text('TRY', style: context.text.labelMedium),
          const SizedBox(height: AppSpacing.md),
          Wrap(
            spacing: AppSpacing.sm,
            runSpacing: AppSpacing.sm,
            children: [
              for (final ticker in const ['AAPL', 'MSFT', 'NVDA', 'GOOGL'])
                _TickerHint(ticker, onTap: onTry),
            ],
          ),
          const SizedBox(height: AppSpacing.xxl),
          // The way back to the card, for a reader who dismissed it and
          // then wanted it. Dismissing is meant to be final, so without
          // this the only route back is reinstalling the app. This screen
          // is the host because it is the one between valuations:
          // wherever they go next, they were just here.
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              key: const Key('empty-how-to-read'),
              onPressed: () => showResultGuideSheet(context),
              icon: const Icon(Icons.help_outline_rounded, size: 18),
              label: const Text('How to read a valuation'),
            ),
          ),
          const SizedBox(height: AppSpacing.md),
          // Present before the first valuation too, so the framing is set
          // before anyone sees a number rather than after.
          const DisclaimerLine(),
        ],
      ),
    );
  }
}

class _FeatureRow extends StatelessWidget {
  const _FeatureRow({
    required this.icon,
    required this.title,
    required this.detail,
  });

  final IconData icon;
  final String title;
  final String detail;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;

    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.xl),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 19, color: context.scheme.primary),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title, style: context.text.titleSmall),
                const SizedBox(height: 2),
                Text(
                  detail,
                  style: context.text.bodySmall?.copyWith(
                    color: colors.textSecondary,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// A worked example, not a control - tapping is deliberately not wired up, so
/// this pass stays styling only.
/// One of the suggestions under TRY.
///
/// It values the company. It did not until 2026-11-24: it was a Container
/// with a rounded border and no gesture detector, which looked exactly
/// like a chip and did nothing on every platform since it was written.
/// An affordance that lies is worse than a missing one, because the
/// reader concludes the app is broken rather than that the thing is
/// decoration.
class _TickerHint extends StatelessWidget {
  const _TickerHint(this.ticker, {this.onTap});

  final String ticker;
  final ValueChanged<String>? onTap;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;

    return Material(
      color: context.scheme.surface,
      borderRadius: BorderRadius.circular(AppRadius.chip),
      child: InkWell(
        key: Key('try-$ticker'),
        onTap: onTap == null ? null : () => onTap!(ticker),
        borderRadius: BorderRadius.circular(AppRadius.chip),
        child: Container(
          // 44 high, because it is a touch target on a phone and was
          // previously sized only by its text.
          // NO `alignment` HERE, and that is the whole fix.
          //
          // A Container with an alignment expands to fill bounded
          // constraints rather than hugging its child, and a Wrap offers
          // its full width. So these were four full-width bars stacked
          // vertically - on a phone as well, where it was easy to read as
          // a deliberate list, and obvious only on a wide window.
          //
          // The Row does the centring the alignment used to, and hugs.
          constraints: const BoxConstraints(minHeight: 44),
          padding: const EdgeInsets.symmetric(
            horizontal: AppSpacing.lg,
            vertical: AppSpacing.sm,
          ),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(AppRadius.chip),
            border: Border.all(color: colors.hairline),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                ticker,
                style: context.text.labelSmall?.copyWith(
                  color: colors.textSecondary,
                  letterSpacing: 1.0,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Downloads the backend-built workbook.
///
/// Shown only alongside a successful valuation: the not-suitable and error
/// cards never render it, so there is no button offering to export something
/// that does not exist.

/// Distinguishes a live local preview from a backend-confirmed figure.
///
/// Without this the user cannot tell whether the number they are looking at
/// has been checked, which matters when the whole point of the backend is to
/// be the authority.
class _StatusLine extends StatelessWidget {
  const _StatusLine({required this.status});

  final ValueStatus status;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;

    final (IconData icon, String text, Color fg, Color bg) = switch (status) {
      ValueStatus.confirmed => (
        Icons.verified_rounded,
        'Confirmed by the full calculation',
        colors.positive,
        colors.positiveSurface,
      ),
      ValueStatus.preview => (
        Icons.bolt_rounded,
        'Live preview · on device',
        colors.caution,
        colors.cautionSurface,
      ),
      ValueStatus.stale => (
        Icons.pending_outlined,
        'Figure not yet updated · release to recalculate',
        colors.caution,
        colors.cautionSurface,
      ),
      ValueStatus.confirming => (
        Icons.sync_rounded,
        // Not "Confirming": with no local preview there is nothing to
        // confirm against. The figure on screen belongs to the previous
        // slider positions until this request answers.
        'Updating…',
        colors.textSecondary,
        context.scheme.surfaceContainerHighest,
      ),
      ValueStatus.corrected => (
        Icons.published_with_changes_rounded,
        'Updated to the full calculation',
        colors.negative,
        colors.negativeSurface,
      ),
    };

    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.md,
          vertical: 6,
        ),
        decoration: BoxDecoration(
          color: bg,
          borderRadius: BorderRadius.circular(AppRadius.chip),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (status == ValueStatus.confirming)
              SizedBox(
                width: 12,
                height: 12,
                child: CircularProgressIndicator(strokeWidth: 1.8, color: fg),
              )
            else
              Icon(icon, size: 14, color: fg),
            const SizedBox(width: AppSpacing.sm),
            // Wraps rather than running off the edge: the longest of these
            // ("Figure not yet updated · release to recalculate") does not
            // fit a compact phone on one line.
            Flexible(
              child: Text(
                text,
                style: context.text.labelSmall?.copyWith(
                  color: fg,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// The live figures the glossary fills its sentences from.
///
/// Formatted exactly as the screen formats them, because an explanation
/// that says 9.56% beside a figure reading 9.6% invites the reader to
/// wonder which is right - so the formatting lives in one place that
/// every screen showing these marks shares.
/// Each assumption's own sentence, by name, from the same response.
///
/// From the assumption rows only. The WACC build-up renders its own four
/// - beta, the risk-free rate, the equity risk premium, the cost of debt
/// - in `wacc_build_up.dart`, and showing them twice in two registers
/// would be two answers to one question.
///
/// Built from `result` beside `_glossaryValues(result)` and handed to
/// the same scope, so a figure and the sentence under it are always the
/// same valuation's. Anything that reads one reads the other.
Map<String, String> _glossaryDetails(ValuationSuccess result) => {
  for (final a in result.assumptions)
    if (a.detail.trim().isNotEmpty) a.name: a.detail,
};

Map<String, String> _glossaryValues(ValuationSuccess result) =>
    glossaryValuesFor(
      // From the assumptions the response actually carries, by name, so a
      // value renamed upstream shows an empty token rather than a wrong
      // number - and the drift tests catch the empty one.
      {
        'projection_years': kDefaultProjectionYears.toDouble(),
        for (final x in result.assumptions) x.name: x.value,
      },
      currentPrice: result.currentPrice,
      // The share beyond the forecast, read from the caveat that already
      // reports it, so the sheet and the bar cannot disagree about it.
      tvShare: result.caveats
          .map((c) => c.tvShare)
          .firstWhere((v) => v != null, orElse: () => null),
    );

class _SuccessCard extends StatelessWidget {
  const _SuccessCard({
    required this.result,
    required this.intrinsicValue,
    required this.upsideDownside,
    required this.note,
    required this.status,
    this.baselineValue,
    this.savedAtValue,
    this.correctionNote,
    this.actions,
  });

  /// Keep and follow, shown under the figure and its loudest caveat.
  ///
  /// A slot rather than something built here: this card knows about a
  /// figure, not about who is signed in or where their saves live.
  final Widget? actions;

  final ValuationSuccess result;

  /// The table describes [result]; the headline may be a local preview of
  /// other assumptions, or awaiting confirmation of them.
  bool get _sensitivityStale =>
      status != ValueStatus.confirmed && status != ValueStatus.corrected;

  /// Displayed figures, which may come from the local preview rather than
  /// from [result].
  final double intrinsicValue;

  /// Null when there is no share price to compare the valuation with. The
  /// valuation itself is unaffected, so the card shows it and drops only
  /// the comparison - with a line saying why, from the backend's own
  /// caveats rather than invented here.
  final double? upsideDownside;
  final String note;
  final ValueStatus status;

  /// The value before any overrides. Non-null only when overrides are active,
  /// so the effect of the sliders is visible instead of remembered.
  final double? baselineValue;

  /// What a reopened save was worth when it was saved, or null.
  final double? savedAtValue;

  /// Set when the backend overruled the local preview.
  final String? correctionNote;

  String _money(double? v) =>
      v == null ? 'unavailable' : '\$${v.toStringAsFixed(2)}';

  // Hand-rolled here once, and it rendered "+-0.0%": negative zero takes
  // the positive branch of a >= 0 test and then prints its own minus sign.
  String _percent(double fraction) => signedPercent(fraction);

  // NO GlossaryValues HERE. The scope is provided above this card, around
  // the whole result, because the marks a reader taps are mostly BELOW
  // it - on the sliders and in the Advanced panel - and a scope that
  // stops at the card's edge leaves those showing raw tokens.
  @override
  Widget build(BuildContext context) => Builder(builder: _build);

  Widget _build(BuildContext context) {
    final colors = context.colors;
    final comparable = upsideDownside != null;
    final up = (upsideDownside ?? 0) > 0;
    // Neutral where there is nothing to compare: a green badge on a missing
    // comparison would read as good news.
    final accent = !comparable
        ? colors.textSecondary
        : (up ? colors.positive : colors.negative);
    final accentSurface = !comparable
        ? colors.accentSurface
        : (up ? colors.positiveSurface : colors.negativeSurface);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          result.companyName,
          style: context.text.headlineMedium,
          maxLines: 2,
        ),
        const SizedBox(height: AppSpacing.xs),
        Row(
          children: [
            Text(
              result.ticker,
              style: context.text.labelSmall?.copyWith(
                color: colors.textSecondary,
                letterSpacing: 1.0,
                fontWeight: FontWeight.w700,
              ),
            ),
            // No sector reported: the ticker stands alone, with no separator.
            if (result.displaySector case final sector?) ...[
              const SizedBox(width: AppSpacing.sm),
              Container(
                key: const Key('sector-separator'),
                width: 3,
                height: 3,
                decoration: BoxDecoration(
                  color: colors.textSecondary,
                  shape: BoxShape.circle,
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              Flexible(
                child: Text(
                  sector,
                  style: context.text.bodySmall?.copyWith(
                    color: colors.textSecondary,
                  ),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ],
          ],
        ),
        const SizedBox(height: AppSpacing.lg),
        // Which model produced the figure below. Not decoration: a dividend
        // model and a cash flow model answer different questions, and someone
        // reading the number is entitled to know which one they are reading.
        _MethodBadge(method: result.method),
        const SizedBox(height: AppSpacing.xl),

        // --- Hero -----------------------------------------------------------
        AppCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Eyebrow('INTRINSIC VALUE PER SHARE',
                  term: 'Intrinsic value per share'),
              const SizedBox(height: AppSpacing.md),
              // No implicit animation on the number itself: it must track
              // the finger exactly, and a tween would lag behind the drag.
              Text(_money(intrinsicValue), style: context.text.displayLarge),
              if (baselineValue != null) ...[
                const SizedBox(height: AppSpacing.md),
                BaselineDelta(
                  baseline: baselineValue!,
                  current: intrinsicValue,
                  savedAt: savedAtValue,
                ),
              ],
              const SizedBox(height: AppSpacing.xl),
              Divider(color: colors.hairline, height: 1),
              const SizedBox(height: AppSpacing.xl),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: _Metric(
                      label: 'Market price',
                      term: 'Market price',
                      value: _money(result.currentPrice),
                      footnote: result.priceAsOfText,
                    ),
                  ),
                  Container(width: 1, height: 40, color: colors.hairline),
                  const SizedBox(width: AppSpacing.xl),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        // All three wordings open the same entry: what
                        // the reader is asking is what this percentage is
                        // measured against, and the answer does not change
                        // with the sign or with whether the comparison
                        // stood up.
                        Eyebrow(
                          !comparable
                              ? 'VS MARKET PRICE'
                              : (up ? 'IMPLIED UPSIDE' : 'IMPLIED DOWNSIDE'),
                          term: 'Implied upside / downside',
                        ),
                        const SizedBox(height: AppSpacing.sm),
                        // Colour, an arrow and an explicit sign all carry
                        // the same meaning, so none of them is load-bearing
                        // on its own.
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: AppSpacing.md,
                            vertical: 6,
                          ),
                          decoration: BoxDecoration(
                            color: accentSurface,
                            borderRadius: BorderRadius.circular(AppRadius.chip),
                          ),
                          child: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              // An arrow is a direction, and with no price
                              // there is no direction - so it becomes a
                              // dash rather than pointing somewhere.
                              Icon(
                                !comparable
                                    ? Icons.remove_rounded
                                    : (up
                                          ? Icons.arrow_upward_rounded
                                          : Icons.arrow_downward_rounded),
                                size: 15,
                                color: accent,
                              ),
                              const SizedBox(width: AppSpacing.xs),
                              // A large percentage - a speculative figure
                              // can run to four digits - must shrink the
                              // badge rather than widen it past its half of
                              // the row.
                              Flexible(
                                child: Text(
                                  upsideDownside == null
                                      ? 'n/a'
                                      : _percent(upsideDownside!),
                                  style: context.text.titleSmall?.copyWith(
                                    color: accent,
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),

        // Everything the model wants to say about its own figure, in the
        // order it decided. The loudest one sits here, under the number,
        // where someone about to act on it has to pass through it to reach
        // the market price. The rest fold away behind a count.
        if (_loudCaveats(result).isNotEmpty) ...[
          const SizedBox(height: AppSpacing.md),
          _CaveatHeader(caveats: _loudCaveats(result)),
        ] else if (result.methodFitWarnings.isNotEmpty) ...[
          // An older backend that sends no severities.
          const SizedBox(height: AppSpacing.md),
          _MethodFitWarning(warnings: result.methodFitWarnings),
        ],

        // AFTER the caveats, deliberately.
        //
        // The loudest caveat sits directly under the number so that
        // somebody about to act on the figure passes through it. Putting
        // keep-and-follow above that would let them save a valuation
        // before reading the warning attached to it - which is the one
        // ordering this screen already decided it did not want.
        if (actions != null) ...[
          const SizedBox(height: AppSpacing.lg),
          actions!,
        ],

        // An update to the figure, not a loss: amber for "notice this", so
        // red keeps meaning downside.
        if (correctionNote != null) ...[
          const SizedBox(height: AppSpacing.md),
          Callout(
            icon: Icons.published_with_changes_rounded,
            text: correctionNote!,
            tone: Tone.caution,
          ),
        ],

        // What the dividend projection starts from, standing where the DCF's
        // revenue and cash flow would be. A dividend model has no base year of
        // filings to show; showing the dividend instead is what makes the
        // figure checkable.
        if (result.dividendBasis != null) ...[
          const SizedBox(height: AppSpacing.xl),
          _DividendBasisCard(
            basis: result.dividendBasis!,
            whyNotDcf: result.whyNotDcf,
          ),
        ],

        const SizedBox(height: AppSpacing.xl),
        // The caveat travels with the number, by design - and its figures are
        // rebuilt locally so they move with the sliders.
        if (note.isNotEmpty)
          Container(
            padding: const EdgeInsets.all(AppSpacing.lg),
            decoration: BoxDecoration(
              color: context.scheme.surfaceContainerHighest,
              borderRadius: BorderRadius.circular(AppRadius.control),
            ),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(
                  Icons.info_outline_rounded,
                  size: 17,
                  color: colors.textSecondary,
                ),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Text(
                    note,
                    style: context.text.bodySmall?.copyWith(
                      color: colors.textSecondary,
                    ),
                  ),
                ),
              ],
            ),
          ),

        // Does the business earn more on its capital than that capital
        // costs? Sits immediately under the note that names the WACC, so the
        // comparison lands where the reader has just met the number it is
        // being compared with.
        //
        // Drawn only when the backend sent one. It omits the figure wherever
        // it would mislead - a bank on the dividend path, a loss-maker, any
        // refusal - so there is no condition to re-litigate here.
        if (result.capitalReturns != null) ...[
          const SizedBox(height: AppSpacing.md),
          CapitalReturnsLine(returns: result.capitalReturns!),
        ],

        // The table the note above points to. Drawn only when the backend
        // sent one worth drawing.
        if (result.sensitivity != null) ...[
          const SizedBox(height: AppSpacing.lg),
          SensitivityTable(
            grid: result.sensitivity!,
            formatValue: _money,
            title: 'How sensitive is this figure?',
            explanation:
                'Each cell is the value per share if these two '
                'assumptions were different. None of them is more correct '
                'than its neighbours.',
            stale: _sensitivityStale,
          ),
        ],

        // Only the quiet tier remains down here: things that qualify an
        // input rather than the answer, including the base-year notes that
        // were never shown at all. Everything louder has moved up to the
        // figure it is about.
        if (_quietCaveats(result).isNotEmpty) ...[
          const SizedBox(height: AppSpacing.md),
          NoteList(
            title: 'Worth knowing',
            quiet: true,
            notes: [for (final c in _quietCaveats(result)) c.text],
          ),
        ] else if (result.caveats.isEmpty && result.warnings.isNotEmpty) ...[
          const SizedBox(height: AppSpacing.md),
          NoteList(title: 'Keep in mind', notes: result.warnings),
        ],

        // Sits directly under the figure, where someone about to act on it
        // will actually read it - not buried in a settings screen they will
        // never open.
        const SizedBox(height: AppSpacing.lg),
        const DisclaimerLine(),
      ],
    );
  }
}

/// Doubts about whether the method fits this company at all.
///
/// Deliberately not one of the "Worth knowing" bullets. Those are the quiet
/// tier - caveats about an assumption, growth capped or a tax credit
/// ignored - and a reader can
/// weigh them against the figure. This says the figure itself may not
/// describe the company, which qualifies the implied upside or downside too,
/// so it sits under the figure with a heading of its own and amber rather
/// than red: a warning to read, not a loss.
/// Caveats that belong beside the figure: everything but the quiet tier.
List<Caveat> _loudCaveats(ValuationSuccess r) => [
  for (final c in r.caveats)
    if (c.severity != Severity.info) c,
];

/// Caveats that qualify an input rather than the answer.
List<Caveat> _quietCaveats(ValuationSuccess r) => [
  for (final c in r.caveats)
    if (c.severity == Severity.info) c,
];

/// The badge, the one-line qualifier, and whatever else the loudest caveat
/// has to show.
///
/// One qualifier only. A reader who meets three sentences between the
/// figure and the price reads none of them, so the rest fold behind a
/// count and open on a tap. The backend decides the order; this only
/// renders it.
class _CaveatHeader extends StatefulWidget {
  const _CaveatHeader({required this.caveats});

  final List<Caveat> caveats;

  @override
  State<_CaveatHeader> createState() => _CaveatHeaderState();
}

class _CaveatHeaderState extends State<_CaveatHeader> {
  bool _expanded = false;

  static String _badgeText(Caveat c) => switch (c.kind) {
    'terminal_value_over_100' => 'Rests on one assumption',
    'terminal_value_high' => 'Leans on the perpetuity',
    'dividends_only' => 'Misses most cash returned',
    'negative_equity' => 'A measure of distress',
    'method_fit' => 'The method may not fit',
    // Both directions of the clamp: held down for a company growing faster
    // than the model will project, held up for one going backwards.
    'growth_clamped' => 'Growth rate overridden',
    'growth_below_terminal' => 'Growth below the perpetuity',
    // The discount rate is built on the risk-free rate, so a stored one
    // is a caveat about the figure and not about an input the reader
    // chose. Named for what it is rather than for the mechanism.
    'risk_free_fallback' => 'Interest rate not live',
    // The whole discount rate, not one term of it: the figure is this
    // company's cash flows at somebody else's cost of capital.
    'wacc_default' => 'Generic discount rate',
    'cost_of_equity_default' => 'Generic discount rate',
    'beta_default' => 'Market average stands in',
    'beta_industry' => 'Beta from the industry',
    // The starting point, not an assumption: a year-old base year makes
    // every figure built on it a year old too.
    'annual_base' => 'Figures up to a year old',
    // The price, which is not an input to the valuation at all - only to
    // the comparison with it. Both of these were added with their warnings
    // and arrived here one release late, falling through to the catch-all.
    'price_unavailable' => 'No market price to compare',
    'price_last_known' => 'Price from an earlier session',
    // Two published figures that expire. Both already carried a date; the
    // date reached nobody until these.
    'erp_stale' => 'Risk premium out of date',
    'long_run_growth_stale' => 'Growth estimate out of date',
    _ => 'Read with care',
  };

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final top = widget.caveats.first;
    final rest = widget.caveats.skip(1).toList();
    final serious = top.severity == Severity.serious;
    final ink = serious ? colors.negative : colors.caution;
    final surface = serious ? colors.negativeSurface : colors.cautionSurface;
    final icon = serious
        ? Icons.error_outline_rounded
        : Icons.warning_amber_rounded;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // The badge names the doubt in three words, for the reader who is
        // scanning rather than reading.
        Container(
          padding: const EdgeInsets.symmetric(
            horizontal: AppSpacing.sm,
            vertical: 4,
          ),
          decoration: BoxDecoration(
            color: surface,
            borderRadius: BorderRadius.circular(AppRadius.chip),
            border: Border.all(color: ink.withValues(alpha: 0.35)),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(icon, size: 13, color: ink),
              const SizedBox(width: AppSpacing.xs),
              Text(
                _badgeText(top).toUpperCase(),
                style: context.text.labelSmall?.copyWith(
                  color: ink,
                  fontWeight: FontWeight.w700,
                  letterSpacing: 0.5,
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: AppSpacing.sm),

        // The qualifier: one sentence, in the tier's colour, between the
        // figure and the price.
        Text(
          top.headline,
          style: context.text.bodyMedium?.copyWith(color: ink, height: 1.45),
        ),

        if (top.isTerminalValue) ...[
          const SizedBox(height: AppSpacing.sm),
          _TerminalValueBar(caveat: top, ink: ink),
        ],

        const SizedBox(height: AppSpacing.sm),
        Callout(tone: serious ? Tone.negative : Tone.caution, text: top.text),

        if (rest.isNotEmpty) ...[
          const SizedBox(height: AppSpacing.sm),
          // Folded rather than dropped: the count says how much is behind
          // it, so nobody has to guess whether it is worth opening.
          InkWell(
            onTap: () => setState(() => _expanded = !_expanded),
            borderRadius: BorderRadius.circular(AppRadius.chip),
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    _expanded
                        ? Icons.expand_less_rounded
                        : Icons.expand_more_rounded,
                    size: 18,
                    color: colors.textSecondary,
                  ),
                  const SizedBox(width: AppSpacing.xs),
                  Text(
                    _expanded
                        ? 'Show less'
                        : '+${rest.length} more '
                              '${rest.length == 1 ? "caveat" : "caveats"}',
                    style: context.text.labelMedium?.copyWith(
                      color: colors.textSecondary,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ],
              ),
            ),
          ),
          if (_expanded)
            for (final c in rest) ...[
              const SizedBox(height: AppSpacing.sm),
              Callout(
                tone: c.severity == Severity.serious
                    ? Tone.negative
                    : Tone.caution,
                text: c.text,
              ),
            ],
        ],
      ],
    );
  }
}

/// Where the value came from: the explicitly forecast years against the
/// perpetuity beyond them.
///
/// Drawn rather than described because the point is a proportion, and a
/// proportion is the one thing a sentence conveys badly.
///
/// It carries a NAME but no number. The qualifier above and the callout
/// below both give the percentage, and a third copy under a bar is the
/// figure shouting - but naming the thing is not repeating the figure,
/// and without a name the bar was a picture of something unnamed with the
/// entry explaining it unreachable from anywhere in the app. The name is
/// the glossary handle, in the words the rest of the screen uses.
///
/// Where the forecast years are worth less than nothing there is no
/// proportion to draw - the terminal value is more than the whole - so the
/// bar fills completely in the serious colour. That is the honest picture
/// rather than a segment of negative width.
class _TerminalValueBar extends StatelessWidget {
  const _TerminalValueBar({required this.caveat, required this.ink});

  final Caveat caveat;
  final Color ink;

  static const double _height = 10;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // Quiet, and above the bar rather than below it: a reader meets
        // the name before the picture, and the callout under the bar
        // keeps its own line.
        GlossaryLabel(
          term: 'Value after the forecast',
          style: context.text.labelSmall?.copyWith(
            color: context.colors.textSecondary,
          ),
        ),
        const SizedBox(height: 4),
        _bar(context),
      ],
    );
  }

  Widget _bar(BuildContext context) {
    final colors = context.colors;
    final share = caveat.tvShare ?? 0;
    final forecast = 1.0 - share;
    final terminalPercent = (share * 100).round();
    final forecastPercent = (forecast * 100).round();

    return Semantics(
      // SPOKEN IN THE SAME WORDS AS THE TEXT AROUND IT.
      //
      // This said "the terminal value is N per cent of enterprise value".
      // Both terms name parts of a model rather than anything about the
      // company, and this is the one surface where a reader cannot skim
      // past them to the picture: it is what a screen reader says instead
      // of the bar. The sighted reader stopped being shown that
      // vocabulary when the refusal and the caveat above were rewritten;
      // this is the same sentence for everybody else.
      label: forecast <= 0
          ? 'The forecast years are worth less than nothing, so everything '
                'beyond them comes to more than the whole company is worth.'
          : 'The forecast years are $forecastPercent per cent of what the '
                'company is worth, and everything beyond them '
                '$terminalPercent per cent.',
      child: ClipRRect(
        borderRadius: BorderRadius.circular(_height / 2),
        child: SizedBox(
          height: _height,
          width: double.infinity,
          child: forecast <= 0
              ? ColoredBox(color: ink)
              : Row(
                  // Without this the row centres its children, which hands
                  // each segment a loose height and a ColoredBox with no
                  // child of its own then collapses to nothing. The bar was
                  // drawing its divider and neither of its two halves.
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Expanded(
                      flex: (forecast * 1000).round().clamp(1, 1000),
                      child: ColoredBox(color: colors.textSecondary),
                    ),
                    // A hairline between the two, so they read as two
                    // quantities rather than one bar that changes colour.
                    Container(width: 2, color: context.scheme.surface),
                    Expanded(
                      flex: (share * 1000).round().clamp(1, 1000),
                      child: ColoredBox(color: ink),
                    ),
                  ],
                ),
        ),
      ),
    );
  }
}

class _MethodFitWarning extends StatelessWidget {
  const _MethodFitWarning({required this.warnings});

  final List<String> warnings;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Container(
      key: const Key('method-fit-warning'),
      width: double.infinity,
      padding: const EdgeInsets.all(AppSpacing.lg),
      decoration: BoxDecoration(
        color: colors.cautionSurface,
        borderRadius: BorderRadius.circular(AppRadius.card),
        border: Border.all(
          color: colors.caution.withValues(alpha: 0.55),
          width: 1.5,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                Icons.warning_amber_rounded,
                size: 20,
                color: colors.caution,
              ),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: Text(
                  'This model may not fit this company',
                  style: context.text.titleSmall?.copyWith(
                    color: colors.caution,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
            ],
          ),
          for (final warning in warnings) ...[
            const SizedBox(height: AppSpacing.sm),
            Text(
              warning,
              style: context.text.bodySmall?.copyWith(
                color: context.scheme.onSurface,
                height: 1.45,
              ),
            ),
          ],
        ],
      ),
    );
  }
}

/// Names the model that produced the figure above it.
///
/// Small and quiet, but always present - including for the DCF, so that the
/// DDM's badge cannot be read as an exception or a warning. Two methods, both
/// labelled, neither presented as the default.
class _MethodBadge extends StatelessWidget {
  const _MethodBadge({required this.method});

  final ValuationMethod method;

  @override
  Widget build(BuildContext context) {
    return Pill(
      icon: method == ValuationMethod.ddm
          ? Icons.payments_outlined
          : Icons.waterfall_chart_rounded,
      label: 'Valued with a ${method.label}',
      // The badge is the only place either method is named on screen, so
      // it is the only possible door to the entry explaining it. It said
      // the words already and opened nothing.
      term: method == ValuationMethod.ddm
          ? 'Dividend discount model'
          : 'Discounted cash flow',
    );
  }
}

/// The dividend a dividend discount model projects from, and why that model
/// was used at all.
///
/// The DCF shows a base year of revenue, debt and shares; this is its
/// counterpart. Without it the DDM's figure would arrive with nothing to check
/// it against.
class _DividendBasisCard extends StatelessWidget {
  const _DividendBasisCard({required this.basis, required this.whyNotDcf});

  final DividendBasis basis;
  final String whyNotDcf;

  static String _money(double v) => '\$${v.toStringAsFixed(2)}';
  static String _pct(double f) => percent(f);

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;

    // Only what the backend actually reported: a payout ratio or return on
    // equity it could not derive is left out rather than shown as zero.
    final facts = <(String, String)>[
      ('Annual dividend', _money(basis.currentAnnualDividend)),
      ('Dividend yield', _pct(basis.dividendYield)),
      if (basis.payoutRatio != null) ('Payout ratio', _pct(basis.payoutRatio!)),
      if (basis.returnOnEquity != null)
        ('Return on equity', _pct(basis.returnOnEquity!)),
    ];

    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Eyebrow('DIVIDEND BASIS'),
          const SizedBox(height: AppSpacing.lg),
          Wrap(
            spacing: AppSpacing.xxl,
            runSpacing: AppSpacing.lg,
            children: [
              for (final (label, value) in facts)
                _Metric(label: label.toUpperCase(), value: value),
            ],
          ),
          if (basis.detail.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.lg),
            Text(
              basis.detail,
              style: context.text.bodySmall?.copyWith(
                color: colors.textSecondary,
              ),
            ),
          ],
          if (whyNotDcf.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.lg),
            Divider(color: colors.hairline, height: 1),
            const SizedBox(height: AppSpacing.lg),
            Text(
              whyNotDcf,
              style: context.text.bodySmall?.copyWith(
                color: colors.textSecondary,
              ),
            ),
          ],
        ],
      ),
    );
  }
}

/// The short form of the disclaimer, shown beneath every valuation.
///
/// Deliberately quiet - secondary text, no icon, no tinted box. A warning
/// styled like an error is one people learn to dismiss; this needs to be
/// read once and remembered, and it sits next to the number it qualifies.
/// Tapping opens the full text.
/// What happens to what the user types.
///
/// THIS TEXT WAS FALSE FOR MONTHS AND THAT IS THE POINT OF THE TEST
/// BESIDE IT. It was written before accounts existed and said, in order:
/// no accounts, no sign-in, no database, nothing recorded, no email
/// address to send to, and "because we store nothing, there is nothing to
/// export, correct or delete". Every one of those became untrue the day
/// sign-in shipped - there is Firebase Auth, a Firestore document per
/// account, a watchlist, saved valuations and an email address on the
/// account screen - and the app went on showing it. PRIVACY.md was kept
/// current; this was not, and nothing compared the two.
///
/// `test/privacy_claims_test.dart` now fails on the specific sentences
/// that were wrong, so the particular way this rotted cannot happen
/// again in the same words.
///
/// Written to be true rather than reassuring. The gstatic paragraph is the
/// one most apps leave out - the web build really does fetch its engine and
/// its font from Google, and Google really does see an IP address when it
/// does. Omitting that would make the rest of the page less trustworthy,
/// not more.
///
/// Google is named and the market data provider is not, which looks
/// inconsistent and is not. The user's own browser connects to Google, so
/// who that is, is a fact about them. The statements are fetched by this
/// server, so the provider never sees the user at all - naming it would
/// tell them nothing about their own privacy, and the app does not name it
/// anywhere else a person reads.
Future<void> showPrivacySheet(BuildContext context) => _legalSheet(
  context,
  title: 'Privacy',
  paragraphs: const [
    'You can value up to three companies without an account. Changing the '
        'assumptions and exporting a spreadsheet never need one either. '
        'After those three, carrying on needs a Google sign-in, which is '
        'free.',
    'Intrinsic is intended for adults (18 and over).',
    'If you do not sign in, the app still creates an anonymous account for '
        'your installation, which is how the free allowance is counted. It '
        'holds no name and no email address.',
    'If you do sign in with Google, we keep the account identifier Google '
        'gives us and your email address, so the account screen can show '
        'whose account it is and your saved work can be found again. We do '
        'not receive your password, and we do not ask for your name, photo '
        'or contacts.',
    'What we store is what you asked us to keep: the companies on your '
        'watchlist, the valuations you saved, and your free valuation '
        'count. Valuing a company is not itself recorded — the ticker is '
        'used to fetch that company’s filings and is not kept.',
    'You can delete your account and everything in it from the Account '
        'tab, or at intrinsic-web.onrender.com/delete. Deletion is '
        'immediate and is not reversible.',
    'Feedback and problem reports are whatever you choose to type. The app '
        'can open your own mail app with a message already started, '
        'containing the app version, whether you are on Android or the '
        'web, and for a problem report the ticker and figure on your '
        'screen. Nothing else, and nothing is sent unless you press send.',
    'No analytics. No advertising or tracking of any kind. No marketing '
        'emails. Your data is never used to train any AI model.',
    'The app keeps your sign-in session and two settings on your own '
        'device — whether you have seen the welcome screen, and whether '
        'you have dismissed the card explaining how to read a result. On '
        'the web those live in the browser’s storage for this site. '
        'None of it is sent to us.',
    'The Android app attests that it is genuine, using Google Play '
        'Integrity, because the free allowance would otherwise be trivial '
        'to take at scale. It reports on the app and the device, not on '
        'you. The web version does not do this yet.',
    'Company financials come from a third-party market data provider; we '
        'request them from our own server, so your device never contacts '
        'them and they never see you. The web version loads its '
        'graphics engine and the Roboto font from Google’s content '
        'network, which means Google’s servers see your IP address when '
        'the page loads, as they would for any site using those files. They '
        'set no cookies.',
    'Signing in uses Firebase, which is Google. The app and its server run '
        'on Render. Like any web host, Render keeps standard server logs, '
        'which include IP addresses.',
    'The full policy, including what the Play data-safety form says, is at '
        'intrinsic-web.onrender.com/privacy.',
  ],
);

/// What is and is not being promised.
///
/// This used to justify its own omissions in a doc comment: "no liability
/// caps, no indemnities and no governing-law clause: enterprise machinery
/// on a free app with no accounts is noise". The app has accounts now,
/// and that reasoning retired with them. The full terms at /terms carry
/// the liability and governing-law clauses; this sheet stays the short,
/// readable form, because the rest of that sentence was right - noise in
/// a legal document is where the important sentence goes to hide.
Future<void> showTermsSheet(BuildContext context) => _legalSheet(
  context,
  title: 'Terms of use',
  paragraphs: const [
    'Intrinsic is free, provided as-is, with no warranty of any kind.',
    'The valuations are educational estimates produced by a model from '
        'assumptions you can change. They are not investment advice, not a '
        'recommendation, and not an offer to buy or sell anything. They may '
        'be wrong — because the model is a simplification, because the '
        'assumptions are arguable, or because the underlying market data is '
        'delayed, incomplete or incorrect.',
    'You are responsible for any decision you make. Do your own research '
        'and consider speaking to a licensed financial professional.',
    'Intrinsic is intended for adults (18 and over).',
    'Please don’t attempt to disrupt the service or overload it with '
        'automated requests. There are rate limits; they are there to keep '
        'it working for everyone.',
    'The service may change or stop at any time. It is free today; if paid '
        'plans are introduced, anything free now will not silently start '
        'costing money — you will be told in the app first.',
    'To the fullest extent the law allows, we are not liable for any loss '
        'arising from using Intrinsic, including investment losses. '
        'Liability that cannot lawfully be excluded is not excluded.',
    'These terms are governed by the laws of Singapore. If your own '
        'consumer law gives you rights that a clause like that cannot take '
        'away, those rights still apply.',
    'The full terms are at intrinsic-web.onrender.com/terms.',
  ],
);

Future<void> _legalSheet(
  BuildContext context, {
  required String title,
  required List<String> paragraphs,
}) {
  return showModalBottomSheet<void>(
    context: context,
    showDragHandle: true,
    isScrollControlled: true,
    builder: (context) => SafeArea(
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(
          AppSpacing.xxl,
          0,
          AppSpacing.xxl,
          AppSpacing.xxl,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              title,
              style: context.text.titleLarge?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: AppSpacing.lg),
            for (final p in paragraphs) _DisclaimerParagraph(p),
          ],
        ),
      ),
    ),
  );
}

/// Why this company is worth less the faster it grows.
///
/// Toned as information rather than warning. Nothing is wrong - the model is
/// describing a business that has to spend more to grow than growing earns
/// it - and a red banner would say the opposite of what the words do.
/// Quieter than the growth-cost note beside it: that one explains a figure
/// moving the wrong way, this one just says what the forecast does next.
class _CapexFadeNote extends StatelessWidget {
  const _CapexFadeNote({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Padding(
      padding: const EdgeInsets.only(top: AppSpacing.sm),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.timeline_rounded, size: 15, color: colors.textSecondary),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Text(
              text,
              style: context.text.labelSmall?.copyWith(
                color: colors.textSecondary,
                height: 1.45,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _GrowthCostNote extends StatelessWidget {
  const _GrowthCostNote({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Padding(
      padding: const EdgeInsets.only(top: AppSpacing.md),
      child: Container(
        padding: const EdgeInsets.all(AppSpacing.lg),
        decoration: BoxDecoration(
          color: context.scheme.surfaceContainerHighest,
          borderRadius: BorderRadius.circular(AppRadius.control),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(
              Icons.trending_down_rounded,
              size: 18,
              color: colors.textSecondary,
            ),
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: Text(
                text,
                style: context.text.bodySmall?.copyWith(
                  color: colors.textSecondary,
                  height: 1.5,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _DisclaimerParagraph extends StatelessWidget {
  const _DisclaimerParagraph(this.text);

  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.lg),
      child: Text(
        text,
        style: context.text.bodyMedium?.copyWith(
          color: context.colors.textSecondary,
          height: 1.5,
        ),
      ),
    );
  }
}

/// Shows how far the current figure has moved from the backend's own,
/// so the sliders' effect is legible at a glance.
/// How today's figure compares with the derived model, and - for a
/// reopened save - with what it was worth when it was saved.
///
/// Public so it can be tested directly. It is pure presentation: give it
/// three numbers and it says what they mean.
class BaselineDelta extends StatelessWidget {
  const BaselineDelta({
    super.key,
    required this.baseline,
    required this.current,
    this.savedAt,
  });

  final double baseline;
  final double current;

  /// What this save was worth on the day it was saved, when the figure on
  /// screen came from reopening one.
  ///
  /// A different comparison from `baseline`, and both are wanted: the
  /// baseline says "your assumptions against the model's", this says
  /// "what has happened since". Null for an ordinary valuation, which has
  /// no such day.
  final double? savedAt;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final diff = current - baseline;
    final pct = baseline == 0 ? 0.0 : diff / baseline * 100;
    final up = diff >= 0;
    final colour = up ? colors.positive : colors.negative;
    final sign = up ? '+' : '-';

    return Row(
      children: [
        Icon(
          up ? Icons.north_east_rounded : Icons.south_east_rounded,
          size: 14,
          color: colour,
        ),
        const SizedBox(width: AppSpacing.xs),
        Flexible(
          child: RichText(
            overflow: TextOverflow.ellipsis,
            text: TextSpan(
              style: context.text.bodySmall,
              children: [
                TextSpan(
                  text:
                      '$sign\$${diff.abs().toStringAsFixed(2)} '
                      '($sign${fixed(pct.abs(), 1)}%)',
                  style: context.text.bodySmall?.copyWith(
                    color: colour,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                TextSpan(
                  text: '  vs derived \$${baseline.toStringAsFixed(2)}',
                  style: context.text.bodySmall?.copyWith(
                    color: colors.textSecondary,
                  ),
                ),
                if (savedAt != null)
                  TextSpan(
                    text: '  ·  saved at '
                        '\$${savedAt!.toStringAsFixed(2)}',
                    style: context.text.bodySmall?.copyWith(
                      color: colors.textSecondary,
                    ),
                  ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

class _Metric extends StatelessWidget {
  const _Metric({
    required this.label,
    required this.value,
    this.footnote,
    this.term,
  });

  final String label;
  final String value;

  /// The glossary entry this metric's label opens, where it names one.
  ///
  /// The market price was the reason this exists: the label was plain
  /// text, so the entry written for it could not be opened anywhere -
  /// while the figure beside it, the intrinsic value, had a handle from
  /// the start. The two sit side by side under one rule, and only one of
  /// them could be asked about.
  final String? term;

  /// A quieter line under the figure, for something the figure cannot say
  /// about itself. The share price uses it for the date it closed on:
  /// prices are cached until the next market close, so without a date a
  /// Friday close reads as Sunday's price.
  final String? footnote;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Eyebrow(label.toUpperCase(), term: term),
        const SizedBox(height: AppSpacing.sm),
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 6),
          child: Text(value, style: context.text.titleSmall),
        ),
        if (footnote != null && footnote!.isNotEmpty)
          Text(
            footnote!,
            style: context.text.bodySmall?.copyWith(
              color: colors.textSecondary,
            ),
          ),
      ],
    );
  }
}

class _NotSuitableCard extends StatelessWidget {
  const _NotSuitableCard({
    required this.result,
    this.onShowSpeculative,
    this.onShowHypothetical,
  });

  final ValuationNotSuitable result;

  /// Opens the speculative estimate. Offered only when the backend says one
  /// exists for this refusal - a company refused only for losing money - and
  /// never for any other.
  final VoidCallback? onShowSpeculative;

  /// Opens the hypothetical. Offered only where the backend says this
  /// refusal has no step after it - a company refused for outspending its
  /// profits rather than for losing money, which has no speculative tier
  /// and whose screen used to end the conversation.
  final VoidCallback? onShowHypothetical;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (result.companyName.isNotEmpty) ...[
          Text(
            result.companyName,
            style: context.text.headlineMedium,
            maxLines: 2,
          ),
          const SizedBox(height: AppSpacing.xs),
          Text(
            result.ticker,
            style: context.text.labelSmall?.copyWith(
              color: colors.textSecondary,
              letterSpacing: 1.0,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: AppSpacing.xl),
        ],
        Card(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              // A calm header band rather than a red alert: this is a
              // considered answer, not a failure.
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.xl,
                  vertical: AppSpacing.lg,
                ),
                decoration: BoxDecoration(
                  color: colors.cautionSurface,
                  borderRadius: const BorderRadius.vertical(
                    top: Radius.circular(AppRadius.card - 1),
                  ),
                ),
                child: Row(
                  children: [
                    Icon(Icons.info_rounded, size: 19, color: colors.caution),
                    const SizedBox(width: AppSpacing.md),
                    Expanded(
                      child: Text(
                        'A standard valuation isn’t the right tool here',
                        style: context.text.titleSmall?.copyWith(
                          color: colors.caution,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.all(AppSpacing.xl),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      tidyBackendMessage(result.message),
                      style: context.text.bodyMedium,
                    ),
                    if (result.reasons.isNotEmpty) ...[
                      const SizedBox(height: AppSpacing.xl),
                      ...result.reasons.map(
                        (reason) => Padding(
                          padding: const EdgeInsets.only(bottom: AppSpacing.md),
                          child: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Container(
                                margin: const EdgeInsets.only(top: 7),
                                width: 5,
                                height: 5,
                                decoration: BoxDecoration(
                                  color: colors.caution,
                                  shape: BoxShape.circle,
                                ),
                              ),
                              const SizedBox(width: AppSpacing.md),
                              Expanded(
                                child: Text(
                                  tidyBackendMessage(reason),
                                  style: context.text.bodySmall?.copyWith(
                                    color: colors.textSecondary,
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ],
          ),
        ),

        // The backend's own message, above, already says that no intrinsic
        // value is reported deliberately and why - and it says it with the
        // company's name in it. A second line here said the same thing again
        // in weaker words, which read as insistence rather than explanation.

        // The opt-in. Below the refusal, visually quieter than it, and framed
        // as what it is before anyone taps: the refusal remains the answer,
        // and this is a deliberate step past it. Both conditions are checked
        // so a callback wired by mistake still cannot offer it without the
        // backend's say-so.
        if (result.speculativeEstimateAvailable &&
            onShowSpeculative != null) ...[
          const SizedBox(height: AppSpacing.xxl),
          Divider(color: colors.hairline, height: 1),
          const SizedBox(height: AppSpacing.lg),
          Text(
            'A speculative estimate can be built by assuming a path to '
            'profitability. It is not a valuation, and it can be far off.',
            style: context.text.bodySmall?.copyWith(
              color: colors.textSecondary,
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
          TextButton.icon(
            key: const Key('speculative-opt-in'),
            onPressed: onShowSpeculative,
            icon: const Icon(Icons.science_outlined, size: 18),
            label: const Text('Show a speculative estimate anyway'),
            style: TextButton.styleFrom(
              foregroundColor: colors.textSecondary,
              padding: EdgeInsets.zero,
            ),
          ),
        ],

        // The other opt-in, for a refusal with no speculative tier behind
        // it. Same shape and the same quietness, because it is the same
        // kind of step: the refusal is still the answer.
        if (result.hypotheticalAvailable && onShowHypothetical != null) ...[
          const SizedBox(height: AppSpacing.xxl),
          Divider(color: colors.hairline, height: 1),
          const SizedBox(height: AppSpacing.lg),
          Text(
            // "Nothing in it comes from its accounts" was written for the
            // loss-maker's screen, which starts from zero. The screen this
            // opens starts from the company's own current figures, so that
            // sentence would be false about the very first thing the reader
            // sees. What is true on both routes is that the figure is theirs
            // and is not a valuation.
            result.hypotheticalFraming == kFramingWhatWouldHaveToBeTrue
                ? 'The model won’t put a value on this company. You can ask '
                      'the other question instead: what would have to be true '
                      'about its growth, margins and investment for it to be '
                      'worth something? That is arithmetic on your '
                      'assumptions, starting from the company’s own figures. '
                      'It is not a valuation.'
                : 'You can set your own assumptions and see what they would '
                      'imply. That is arithmetic on your figures, not a '
                      'valuation of this company, and nothing in it comes '
                      'from its accounts.',
            style: context.text.bodySmall?.copyWith(
              color: colors.textSecondary,
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
          TextButton.icon(
            key: const Key('hypothetical-opt-in'),
            onPressed: onShowHypothetical,
            icon: const Icon(Icons.tune_outlined, size: 18),
            label: const Text('Set my own assumptions instead'),
            style: TextButton.styleFrom(
              foregroundColor: colors.textSecondary,
              padding: EdgeInsets.zero,
            ),
          ),
        ],
      ],
    );
  }
}

class _FailureCard extends StatelessWidget {
  const _FailureCard({required this.result});

  final ValuationFailure result;

  /// Tone per failure: a typo and an outage deserve different weight, so
  /// the neutral cases are not dressed up in alarm colours.
  ({IconData icon, String title, bool severe}) get _presentation =>
      switch (result.kind) {
        ValuationFailureKind.tickerNotFound => (
          icon: Icons.travel_explore_rounded,
          title: 'No match for that ticker',
          severe: false,
        ),
        ValuationFailureKind.rateLimited => (
          icon: Icons.schedule_rounded,
          title: 'Too many requests',
          severe: false,
        ),
        // Nothing the user typed was wrong: the listing itself cannot be
        // valued, so it is not a "check the request" problem.
        ValuationFailureKind.unsupportedListing => (
          icon: Icons.currency_exchange_rounded,
          title: 'This listing can’t be valued',
          severe: false,
        ),
        ValuationFailureKind.backendUnreachable => (
          icon: Icons.cloud_off_rounded,
          // "Backend" is our word, not the user's.
          title: 'Can’t reach the server',
          severe: true,
        ),
        ValuationFailureKind.upstreamError => (
          icon: Icons.report_gmailerrorred_rounded,
          title: 'Market data unavailable',
          severe: true,
        ),
        ValuationFailureKind.badRequest => (
          icon: Icons.edit_note_rounded,
          title: 'Check the request',
          severe: false,
        ),
        ValuationFailureKind.unexpected => (
          icon: Icons.help_outline_rounded,
          title: 'Unexpected problem',
          severe: true,
        ),
      };

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final p = _presentation;
    final accent = p.severe ? colors.negative : colors.textSecondary;
    final iconSurface = p.severe
        ? colors.negativeSurface
        : context.scheme.surfaceContainerHighest;

    // The backend writes for a terminal; reflow it, and lift any trailing URL
    // out so it does not wrap mid-word through the paragraph.
    final (body, url) = splitTrailingUrl(tidyBackendMessage(result.message));

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.xl),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Container(
                  width: 38,
                  height: 38,
                  decoration: BoxDecoration(
                    color: iconSurface,
                    borderRadius: BorderRadius.circular(AppRadius.control - 2),
                  ),
                  child: Icon(p.icon, size: 20, color: accent),
                ),
                const SizedBox(width: AppSpacing.lg),
                Expanded(child: Text(p.title, style: context.text.titleMedium)),
              ],
            ),
            const SizedBox(height: AppSpacing.lg),
            Text(
              body,
              style: context.text.bodySmall?.copyWith(
                color: colors.textSecondary,
              ),
            ),
            if (url != null) ...[
              const SizedBox(height: AppSpacing.md),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.md,
                  vertical: AppSpacing.sm,
                ),
                decoration: BoxDecoration(
                  color: context.scheme.surfaceContainerHighest,
                  borderRadius: BorderRadius.circular(AppSpacing.sm),
                ),
                child: Text(
                  url,
                  style: context.text.labelSmall?.copyWith(
                    color: context.scheme.primary,
                    height: 1.4,
                  ),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class DisclaimerLine extends StatelessWidget {
  const DisclaimerLine({super.key});

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return InkWell(
      onTap: () => showDisclaimerSheet(context),
      borderRadius: BorderRadius.circular(AppRadius.control),
      child: Padding(
        padding: const EdgeInsets.symmetric(
          vertical: AppSpacing.sm,
          horizontal: AppSpacing.xs,
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              child: Text(
                'Educational estimate, not investment advice. '
                'Do your own research or speak to a licensed professional.',
                style: context.text.labelSmall?.copyWith(
                  color: colors.textSecondary,
                  height: 1.45,
                ),
              ),
            ),
            const SizedBox(width: AppSpacing.sm),
            Icon(
              Icons.chevron_right_rounded,
              size: 16,
              color: colors.textSecondary,
            ),
          ],
        ),
      ),
    );
  }
}

/// The full disclaimer, as a bottom sheet.
///
/// Reachable from the header on every screen and from the line under each
/// valuation, so it is never more than one tap away.

Future<void> showDisclaimerSheet(BuildContext context) {
  final colors = context.colors;
  return showModalBottomSheet<void>(
    context: context,
    showDragHandle: true,
    isScrollControlled: true,
    builder: (context) => SafeArea(
      child: SingleChildScrollView(
        // The text is long enough to overflow a short viewport - a small
        // phone in landscape, or a device with a large font scale - and an
        // unscrollable sheet would simply cut the disclaimer off.
        padding: const EdgeInsets.fromLTRB(
          AppSpacing.xxl,
          0,
          AppSpacing.xxl,
          AppSpacing.xxl,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'About these valuations',
              style: context.text.titleLarge?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: AppSpacing.lg),
            _DisclaimerParagraph(
              'Every figure here is an educational estimate produced by a '
              'discounted cash flow model from assumptions you can change. '
              'It is not investment advice, a recommendation, or an offer to '
              'buy or sell anything.',
            ),
            _DisclaimerParagraph(
              'The model derives its assumptions from the company’s own '
              'published financials, but a valuation is only ever as good as '
              'those assumptions. Move a slider and the answer moves with it '
              '— often a great deal. Treat the output as one view among '
              'many, not a fact about the company.',
            ),
            _DisclaimerParagraph(
              'Market data comes from a third party and may be delayed, '
              'incomplete or wrong. Nothing here has been reviewed by a '
              'financial adviser.',
            ),
            // Attribution, not a courtesy. The ECB permits free use of its
            // published rates on the condition that it is cited as the
            // source wherever they are reproduced, so this paragraph is
            // part of what makes the exchange rates usable at all. The US
            // Treasury asks for nothing and is named for symmetry — a
            // reader deserves to know which figures come from an
            // institution and which from an aggregator.
            _DisclaimerParagraph(
              'Interest rates come from the US Treasury’s daily par yield '
              'curve, and exchange rates from the European Central Bank’s '
              'euro foreign exchange reference rates. Rates between two '
              'currencies that are not the euro are cross-rates calculated '
              'from two ECB quotes rather than figures the ECB published. '
              'The equity risk premium and the industry betas are Aswath '
              'Damodaran’s published data, used with his permission.',
            ),
            _DisclaimerParagraph(
              'Do your own research, and consider speaking to a licensed '
              'financial professional before making any investment decision. '
              'You are responsible for what you do with these numbers.',
            ),
            const SizedBox(height: AppSpacing.md),
            Container(
              padding: const EdgeInsets.all(AppSpacing.lg),
              decoration: BoxDecoration(
                color: context.scheme.surfaceContainerHighest,
                borderRadius: BorderRadius.circular(AppRadius.control),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(
                    Icons.school_outlined,
                    size: 18,
                    color: colors.textSecondary,
                  ),
                  const SizedBox(width: AppSpacing.md),
                  Expanded(
                    child: Text(
                      'Built to make the mechanics of a DCF visible and '
                      'arguable — that is the point of it.',
                      style: context.text.bodySmall?.copyWith(
                        color: colors.textSecondary,
                      ),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: AppSpacing.lg),
            // The two documents a free, account-less app actually owes its
            // users: what happens to what they type, and what they are and
            // are not being promised. Both live in this one sheet rather
            // than behind a link to somewhere else, because a legal page
            // nobody can find has not been provided.
            TextButton.icon(
              onPressed: () => showPrivacySheet(context),
              icon: const Icon(Icons.lock_outline_rounded, size: 18),
              label: const Text('Privacy'),
            ),
            TextButton.icon(
              onPressed: () => showTermsSheet(context),
              icon: const Icon(Icons.gavel_rounded, size: 18),
              label: const Text('Terms of use'),
            ),
            // Here as well as in the Account tab, because this sheet is
            // reachable from every screen and from the first second of
            // the app, without going anywhere.
            TextButton.icon(
              key: const Key('about-send-feedback'),
              onPressed: () => sendFeedback(context, FeedbackDraft.general()),
              icon: const Icon(Icons.mail_outline_rounded, size: 18),
              label: const Text('Send feedback'),
            ),
            TextButton.icon(
              key: const Key('about-report-problem'),
              onPressed: () => sendFeedback(
                context,
                FeedbackDraft.problem(),
              ),
              icon: const Icon(Icons.flag_outlined, size: 18),
              label: const Text('Report a problem'),
            ),
            const FeedbackAddressLine(),
            // Attribution, which is an obligation rather than a courtesy.
            // Almost everything this app is built on is BSD-3-Clause, and
            // that licence asks for the copyright notice to be reproduced
            // in the materials shipped with the binary. Flutter collects
            // every bundled package's licence itself; this is the door to
            // it, and without the door the obligation is unmet.
            TextButton.icon(
              onPressed: () => showLicensePage(
                context: context,
                applicationName: 'Intrinsic',
                applicationLegalese:
                    'Valuations are educational estimates, not investment '
                    'advice.',
              ),
              icon: const Icon(Icons.article_outlined, size: 18),
              label: const Text('Open-source licences'),
            ),
          ],
        ),
      ),
    ),
  );
}
