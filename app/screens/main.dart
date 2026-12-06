/// A harness for photographing the real screens.
///
/// NOT A MOCKUP. Every widget below is the one that ships -
/// `AccountScreen`, `ValuationGateView`, `FreeCountPill`,
/// `LastFreeValuationCard`, `SignInWithGoogleButton` - imported from
/// lib/ and rendered unmodified. Nothing here reimplements a screen.
///
/// What IS supplied is the state they would have been given at runtime:
/// a `FakeAccountService` (the same one the test suite uses) and a fixed
/// `Allowance` in place of the one the server sends in response headers.
/// That is the only way to photograph the gate's offline state, or the
/// last-free card, without arranging a real network failure and really
/// spending a real allowance.
///
///     flutter run -t screens/main.dart -d <device>
///
/// Delete this directory once the screenshots are taken.
///
/// The bar across the bottom is HARNESS CHROME - it switches screen and
/// theme so one build covers every state - and is not part of any screen.
library;

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'package:dcf_app/account_screen.dart';
import 'package:dcf_app/account_service.dart';
import 'package:dcf_app/allowance.dart';
import 'package:dcf_app/free_valuations.dart';
import 'package:dcf_app/google_sign_in_button.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/valuation_api.dart';
import 'package:dcf_app/advanced_panel.dart';
import 'package:dcf_app/glossary_sheet.dart';
import 'package:dcf_app/dcf_engine.dart' show fadeLinear;
import 'package:dcf_app/app_shell.dart';
import 'package:dcf_app/user_data_store.dart';
import 'package:dcf_app/valuation_gate.dart';
import 'package:dcf_app/welcome_screen.dart';

void main() => runApp(const ShotsApp());

/// Stands in for `dart:io`'s, which a web build cannot name. The gate
/// classifies by runtime type NAME precisely so that one screen can treat
/// the same failure the same way on both platforms.
class SocketException implements Exception {
  const SocketException(this.message);
  final String message;

  @override
  String toString() => 'SocketException: $message';
}

/// Signed in, with something to show in "What we hold".
AccountService signedInService() => FakeAccountService(
      signedIn: const Account(uid: 'uid-1', email: 'a.reader@gmail.com'),
    )..countedValuations = 18;

/// The anonymous account every installation has from first launch.
AccountService anonymousService() => FakeAccountService(
      signedIn: const Account(uid: 'anon-install-1', isAnonymous: true),
    );

const gatedLifetime = ValuationGated(
  message: 'You have used your 3 free valuations. Signing in with Google '
      'lifts the limit — it is free, and it keeps your work too.',
  limit: 3,
  window: 'lifetime',
  signInLiftsLimit: true,
  isNetworkLimit: false,
);

class ShotsApp extends StatefulWidget {
  const ShotsApp({super.key});

  @override
  State<ShotsApp> createState() => _ShotsAppState();
}

class _ShotsAppState extends State<ShotsApp> {
  /// Taken from the URL - `?s=3&dark=1` - so a screenshot is ONE
  /// navigation with no clicks.
  ///
  /// Not a nicety: CanvasKit does not reliably re-lay-out after a
  /// viewport change followed by taps, so a two-click route to a state
  /// produced a canvas wider than the window and screenshots with the
  /// right-hand side cut off. Loading straight into the state avoids the
  /// interaction entirely.
  late ThemeMode _mode =
      Uri.base.queryParameters['dark'] == '1' ? ThemeMode.dark : ThemeMode.light;
  late int _screen =
      int.tryParse(Uri.base.queryParameters['s'] ?? '') ?? 0;

  /// Which tab the shell opens on - `?tab=0..3` - and whether the reader
  /// has an account - `?signed=1`. Both exist so the shell's eight states
  /// (four tabs x guest/signed-in) are eight URLs rather than eight
  /// entries in the list below.
  final int _tab = int.tryParse(Uri.base.queryParameters['tab'] ?? '') ?? 0;
  final bool _signed = Uri.base.queryParameters['signed'] == '1';

  static const _names = [
    'Account', 'Anon', 'Gate', 'Net', 'Fail', 'Offline', 'Counter',
    'Button', 'Welcome', 'Shell', 'Adv', 'SpecAdv', 'Gloss',
  ];

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      title: 'Screens',
      theme: buildLightTheme(),
      darkTheme: buildDarkTheme(),
      themeMode: _mode,
      // `?scale=2` photographs the system text size at 200%, which is
      // where a long glossary entry stops fitting and the fade appears.
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(
          textScaler: TextScaler.linear(
              double.tryParse(Uri.base.queryParameters['scale'] ?? '') ?? 1.0),
        ),
        child: child!,
      ),
      home: Builder(
        builder: (context) => Scaffold(
          body: switch (_screen) {
            // The shipping screen, whole.
            0 => AccountScreen(
                service: signedInService(),
                watchlistCount: 6,
                savesCount: 3,
              ),
            1 => AccountScreen(service: anonymousService()),
            2 => _GatePage(service: anonymousService()),
            // The gate's two failure states. Reached by tapping the
            // sign-in button, which is the only way the real screen
            // enters them - the state belongs to the widget, and nothing
            // here sets it from outside.
            // The per-network cap. A reader can meet this having valued
            // nothing at all, so it must never claim they spent their own
            // three.
            3 => _GatePage(
                service: anonymousService(),
                gated: const ValuationGated(
                  message: 'Free valuations from this network are used up '
                      'for today. Signing in with Google is free and lifts '
                      'the limit.',
                  limit: 200,
                  window: 'day',
                  signInLiftsLimit: true,
                  isNetworkLimit: true,
                ),
              ),
            4 => _GatePage(
                service: FakeAccountService(
                  signedIn: const Account(
                      uid: 'anon-install-1', isAnonymous: true),
                )..failNextSignIn = 'Google turned the request down.',
              ),
            5 => _GatePage(
                service: FakeAccountService(
                  signedIn: const Account(
                      uid: 'anon-install-1', isAnonymous: true),
                )..throwNextSignIn = const SocketException('connection reset'),
              ),
            6 => const _CounterPage(),
            7 => const _ButtonPage(),
            8 => WelcomeScreen(
                accounts: anonymousService(),
                onAnswered: () {},
              ),
            // The shipping shell, whole. A real ValuationApi, because
            // localhost is an allowed origin on the live backend - so the
            // Value tab here values a real company and shows the real
            // allowance the server sent, rather than a number typed into
            // a mock.
            // The two Advanced panels, open, with the forecast length
            // moved off its default so the note is in the picture.
            10 => _AdvancedPage(years: int.tryParse(
                Uri.base.queryParameters['yrs'] ?? '') ?? 15),
            11 => _SpeculativeAdvancedPage(years: int.tryParse(
                Uri.base.queryParameters['yrs'] ?? '') ?? 15),
            // A real glossary sheet, with tokens filled from a real
            // company's figures. `?g=` picks the term.
            12 => _GlossaryPage(
                term: Uri.base.queryParameters['g'] ??
                    'Weighted average cost of capital'),
            _ => _ShellPage(
                key: ValueKey('shell-$_tab-$_signed'),
                signedIn: _signed,
                tab: _tab,
              ),
          },
          bottomNavigationBar: _chrome(context),
        ),
      ),
    );
  }

  Widget _chrome(BuildContext context) => Container(
        color: context.scheme.surfaceContainerHighest,
        padding: const EdgeInsets.fromLTRB(4, 2, 4, 2),
        child: SafeArea(
          top: false,
          child: Row(
            children: [
              for (var i = 0; i < _names.length; i++)
                Expanded(
                  child: TextButton(
                    onPressed: () => setState(() => _screen = i),
                    style: TextButton.styleFrom(
                      padding: EdgeInsets.zero,
                      foregroundColor: i == _screen
                          ? context.scheme.primary
                          : context.colors.textSecondary,
                    ),
                    child: Text(_names[i],
                        style: TextStyle(
                          fontSize: 10,
                          fontWeight: i == _screen
                              ? FontWeight.w700
                              : FontWeight.w500,
                        )),
                  ),
                ),
              IconButton(
                iconSize: 17,
                visualDensity: VisualDensity.compact,
                onPressed: () => setState(() => _mode = _mode == ThemeMode.light
                    ? ThemeMode.dark
                    : ThemeMode.light),
                icon: Icon(
                  _mode == ThemeMode.light
                      ? Icons.dark_mode_outlined
                      : Icons.light_mode_outlined,
                  color: context.colors.textSecondary,
                ),
              ),
            ],
          ),
        ),
      );
}

/// The gate, in the frame the app gives it: an app bar and a scroll view.
class _GatePage extends StatelessWidget {
  const _GatePage({required this.service, this.gated = gatedLifetime});

  final AccountService service;
  final ValuationGated gated;

  @override
  Widget build(BuildContext context) => Column(
        children: [
          AppBar(
            title: const Text('Sign in to continue'),
            leading: const Icon(Icons.arrow_back_rounded),
          ),
          Expanded(
            child: SingleChildScrollView(
              padding: const EdgeInsets.fromLTRB(
                  AppSpacing.lg, AppSpacing.lg, AppSpacing.lg, AppSpacing.xxxl),
              child: ValuationGateView(
                gated: gated,
                service: service,
                // Null, always. The gate is shown to an anonymous
                // reader, who cannot keep a save - so the real app passes
                // null here too, and the screen says the true useful
                // thing instead of offering a button to an empty page.
                onOpenSaved: null,
                onBack: () {},
              ),
            ),
          ),
        ],
      );
}

/// The pill in the header, and the card on the last one.
class _CounterPage extends StatelessWidget {
  const _CounterPage();

  /// ONE allowance, feeding both. The pill prints `remaining` and the
  /// card appears only when `onLastOne`, exactly as main.dart wires them -
  /// so a harness that showed "2 free valuations left" above "One free
  /// valuation left" was showing a state the app cannot produce.
  static const allowance = Allowance(
    plan: 'anonymous',
    window: 'lifetime',
    limit: 3,
    remaining: 1,
  );

  @override
  Widget build(BuildContext context) => Column(
        children: [
          AppBar(
            title: const Text('Intrinsic'),
            actions: const [
              Padding(
                padding: EdgeInsets.only(right: AppSpacing.xs),
                child: Center(child: FreeCountPill(allowance: allowance)),
              ),
              Icon(Icons.account_circle_outlined),
              SizedBox(width: AppSpacing.lg),
            ],
          ),
          Padding(
            padding: const EdgeInsets.all(AppSpacing.lg),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const TextField(
                  decoration: InputDecoration(
                    hintText: 'Ticker or company name',
                    prefixIcon: Icon(Icons.search_rounded, size: 20),
                  ),
                ),
                const SizedBox(height: AppGap.block),
                SizedBox(
                  height: 52,
                  child: FilledButton(
                      onPressed: () {},
                      child: const Text('Value this company')),
                ),
                const SizedBox(height: AppGap.section),
                if (allowance.onLastOne)
                  LastFreeValuationCard(onSignIn: () {}),
              ],
            ),
          ),
        ],
      );
}

/// Google's mark, at the size it ships, in both themes.
class _ButtonPage extends StatelessWidget {
  const _ButtonPage();

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.all(AppSpacing.xl),
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('Google sign-in button',
                style: context.text.headlineMedium),
            const SizedBox(height: AppGap.heading),
            Text(
              "Google's supplied mark, unaltered: no recolouring, no "
              'redrawing, only scaling. Their colours for the light and '
              'dark variants, their wording, and the pill shape - one of '
              'the two their guidelines sanction.',
              style: context.text.bodySmall?.copyWith(height: 1.5),
            ),
            const SizedBox(height: AppGap.section),
            SignInWithGoogleButton(onPressed: () {}),
            const SizedBox(height: AppGap.block),
            const SignInWithGoogleButton(busy: true, onPressed: null),
          ],
        ),
      );
}


/// The four-destination shell, seeded so no tab is empty for the sake of
/// being empty.
class _ShellPage extends StatefulWidget {
  const _ShellPage({super.key, required this.signedIn, required this.tab});

  final bool signedIn;
  final int tab;

  @override
  State<_ShellPage> createState() => _ShellPageState();
}

class _ShellPageState extends State<_ShellPage> {
  late final FakeUserDataStore _store = FakeUserDataStore();
  bool _seeded = false;

  @override
  void initState() {
    super.initState();
    _seed();
  }

  /// A watchlist and a save, so the signed-in tabs photograph as a
  /// reader would actually find them. An empty list is a real state and
  /// it has its own screens; it is not the one being reviewed here.
  Future<void> _seed() async {
    await _store.addTicker('AAPL');
    await _store.addTicker('MSFT');
    await _store.addTicker('KO');
    // WITH their figures. Adding a ticker alone leaves a row reading
    // "Not valued yet", which is the state of a company added seconds
    // ago and not the state the rows are being reviewed in.
    final asOf = DateTime.now().subtract(const Duration(hours: 5));
    await _store.cacheRows([
      WatchlistEntry(
          ticker: 'AAPL',
          name: 'Apple Inc.',
          lastValue: 194.99,
          lastPrice: 231.40,
          asOf: asOf),
      WatchlistEntry(
          ticker: 'MSFT',
          name: 'Microsoft Corporation',
          lastValue: 468.12,
          lastPrice: 429.80,
          asOf: asOf),
      WatchlistEntry(
          ticker: 'KO',
          name: 'The Coca-Cola Company',
          lastValue: 61.05,
          lastPrice: 70.22,
          asOf: asOf),
    ]);
    await _store.putSave(
      name: 'Apple, lower growth',
      ticker: 'AAPL',
      assumptions: const {'revenue_growth': 0.04, 'operating_margin': 0.31},
      savedValue: 182.40,
    );
    await _store.putSave(
      name: 'Coca-Cola, my own margin',
      ticker: 'KO',
      assumptions: const {'revenue_growth': 0.03, 'operating_margin': 0.29},
      savedValue: 58.10,
    );
    if (mounted) setState(() => _seeded = true);
  }

  @override
  Widget build(BuildContext context) {
    if (!_seeded) return const SizedBox.shrink();
    return AppShell(
      initialTab: widget.tab,
      api: ValuationApi(client: _NeverAnswers()),
      accounts: widget.signedIn ? signedInService() : anonymousService(),
      storeFor: (_) => _store,
    );
  }
}

/// An HTTP client that never answers.
///
/// The Watchlist tab asks the API for today's figures as soon as it has
/// rows. Against the live backend that spends a real allowance every time
/// a screenshot is taken; against a closed port it fails, and the status
/// line turns amber with "Could not refresh just now" over every shot.
/// Neither is the state being photographed. A request that simply never
/// returns leaves the seeded rows on screen under a quiet "Refreshing…",
/// which is a true description of what the screen is doing.
class _NeverAnswers extends http.BaseClient {
  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) =>
      Future.any([]);
}


/// The DCF Advanced panel, open.
///
/// The real panel with the state it would have at runtime - a growth path,
/// a return on capital, a discount rate - because the forecast-length
/// control sits underneath all of it and a screenshot of it alone would
/// not show where a reader meets it.
class _AdvancedPage extends StatefulWidget {
  const _AdvancedPage({required this.years});

  final int years;

  @override
  State<_AdvancedPage> createState() => _AdvancedPageState();
}

class _AdvancedPageState extends State<_AdvancedPage> {
  late int _years = widget.years;
  bool _fade = true;

  @override
  Widget build(BuildContext context) => SingleChildScrollView(
        padding: const EdgeInsets.all(AppSpacing.xl),
        child: AdvancedPanel(
          expanded: true,
          onExpandedChanged: (_) {},
          fadeEnabled: _fade,
          onFadeChanged: (v) => setState(() => _fade = v),
          fadeStartYear: 3,
          onStartYearChanged: (_) {},
          fadePattern: fadeLinear,
          onPatternChanged: (_) {},
          projectionYears: _years,
          onProjectionYearsChanged: (v) => setState(() => _years = v),
          // Generated to the chosen length, not a canned ten.
          //
          // A fixed list made the screenshot lie: the panel showed Yr1-Yr10
          // ending at 4.0% beside a sentence promising the terminal rate
          // "exactly at year 15". The engine was right - a 15-year forecast
          // really does return 15 rates, with the decline spread over years
          // 6 to 15 - and only this harness was wrong.
          growthPath: _growthPath(_years),
          currentRoic: 0.21,
          wacc: 0.0956,
        ),
      );
}

/// The speculative Advanced panel, open. One control, deliberately.
/// Flat for five years, then a straight line down to the terminal rate
/// over whatever is left - the shape the engine produces, at the length
/// asked for.
List<double> _growthPath(int years) {
  const start = 0.077;
  const end = 0.04;
  final decline = years - 5;
  return [
    0.151,
    for (var i = 1; i < 5; i++) start,
    for (var i = 1; i <= decline; i++) start - (start - end) * i / decline,
  ];
}

class _SpeculativeAdvancedPage extends StatefulWidget {
  const _SpeculativeAdvancedPage({required this.years});

  final int years;

  @override
  State<_SpeculativeAdvancedPage> createState() =>
      _SpeculativeAdvancedPageState();
}

class _SpeculativeAdvancedPageState extends State<_SpeculativeAdvancedPage> {
  late int _years = widget.years;

  @override
  Widget build(BuildContext context) => SingleChildScrollView(
        padding: const EdgeInsets.all(AppSpacing.xl),
        child: SpeculativeAdvancedPanel(
          expanded: true,
          onExpandedChanged: (_) {},
          projectionYears: _years,
          onProjectionYearsChanged: (v) => setState(() => _years = v),
        ),
      );
}


/// One glossary sheet, opened for real rather than rebuilt.
///
/// It calls `showGlossarySheet` the way the screen does, so what is
/// photographed is the sheet a reader gets - drag handle, scroll
/// behaviour and all - rather than a copy of its contents that could
/// drift from it.
///
/// The values are Apple's, measured on production: a 9.56% discount
/// rate, 54.8% of the value beyond the forecast, a 15-year forecast.
class _GlossaryPage extends StatefulWidget {
  const _GlossaryPage({required this.term});

  final String term;

  @override
  State<_GlossaryPage> createState() => _GlossaryPageState();
}

class _GlossaryPageState extends State<_GlossaryPage> {
  static const _values = {
    'wacc': '9.6%',
    'current_price': r'$346.85',
    'risk_free_rate': '5.1%',
    'equity_risk_premium': '4.4%',
    'beta': '1.04',
    'operating_margin': '31.0%',
    'projection_years': '15',
    'tv_share': '54.8%',
    'terminal_growth': '4.0%',
    'terminal_roic': '25.0%',
    'years_to_profitability': '6',
    'target_operating_margin': '10.0%',
    'speculative_wacc_floor': '10%',
  };

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) {
        showGlossarySheet(context, widget.term, values: _values);
      }
    });
  }

  @override
  Widget build(BuildContext context) => const SizedBox.expand();
}
