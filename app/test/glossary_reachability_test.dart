/// An entry nobody can open is not documentation, it is a file.
///
/// WHAT WAS WRONG
/// --------------
/// The glossary had twelve entries with nothing on screen pointing at
/// them. `Terminal value` was one, and it was found the hard way: a live
/// check asked for the terminal value sheet and there was no way to open
/// it. `glossary_drift_test.dart` could not see it, because it asks a
/// different question - whether every `{token}` an entry uses is supplied -
/// and an entry no reader reaches passes that happily.
///
/// WHAT THIS ASKS
/// --------------
/// Every entry is either reached by a `GlossaryLabel` that renders
/// somewhere in the app, or named in [kReferenceOnly] with a reason. Both
/// directions: an entry in neither place fails, and so does one in
/// [kReferenceOnly] that turns out to be reachable, so the list cannot rot
/// into an excuse.
///
/// Reachability is measured by rendering, not by reading the source. A
/// `term:` argument in a file proves nothing about whether the widget
/// holding it is ever built, and `GlossaryLabel` deliberately renders
/// plain text for a term with no entry - so the thing to count is a label
/// that is on screen AND resolves.
library;

import 'dart:convert';
import 'dart:io';

import 'package:dcf_app/glossary.dart';
import 'package:dcf_app/glossary_sheet.dart';
import 'package:dcf_app/hypothetical_screen.dart';
import 'package:dcf_app/main.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/valuation_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'narrow_width_test.dart' show Backend, openRelative, valueTicker;

final Map<String, dynamic> _cases = jsonDecode(
  File('test/fixtures/relative_cases.json').readAsStringSync(),
) as Map<String, dynamic>;

/// The recorded AAPL valuation with two things the recordings lack.
///
/// No fixture carries a `terminal_value*` warning or a `capital_returns`
/// block, so the split bar and the capital-returns line - two of the
/// three places a mark lives outside the sliders - never render in a
/// test. That is not a gap in the recordings: these are companies whose
/// forecast years carry their own weight and whose returns the backend
/// did not send. It does mean the two surfaces have to be asked for by
/// hand, and this asks for exactly them and nothing else.
ValuationApi _terminalValueApi() {
  final body = Map<String, dynamic>.from(
    _cases['valuation_AAPL']['body'] as Map<String, dynamic>,
  );
  body['warning_items'] = [
    {
      'kind': 'terminal_value_high',
      'severity': 'caution',
      'headline': 'Most of this figure is the years after the forecast.',
      'text': 'Eighty-two per cent of the value is beyond the last '
          'forecast year, so the answer leans on an assumption about '
          'growth that nobody can check.',
      'detail': {'tv_pct': 0.82},
    },
  ];
  body['capital_returns'] = {
    'roic': 0.25,
    'wacc': 0.096,
    'spread': 0.154,
    'verdict': 'above',
    'reads_as': 'Earns well above what its capital costs.',
    'detail': 'Median return on invested capital over five years.',
  };
  return ValuationApi(
    baseUrl: 'http://test',
    client: MockClient((request) async => http.Response(
          jsonEncode(body),
          200,
          headers: const {'content-type': 'application/json'},
        )),
  );
}

/// Every glossary mark on screen that actually opens something, by the key
/// its entry is filed under.
Set<String> openableNow(WidgetTester tester) {
  final out = <String>{};
  for (final label
      in tester.widgetList<GlossaryLabel>(find.byType(GlossaryLabel))) {
    if (glossaryFor(label.term) == null) continue;
    out.add(kGlossary.containsKey(label.term)
        ? label.term
        : kGlossaryAliases[label.term]!);
  }
  return out;
}

/// Unfold the discount rate's build-up, if this screen has one.
///
/// Folded shut by default and the only place the risk-free rate, the
/// equity risk premium, beta and the two costs of capital are named -
/// all five were in [kReferenceOnly] until it was built, three of them
/// described as waiting on exactly this panel.
Future<void> openBuildUp(WidgetTester tester) async {
  final header = find.byKey(const Key('wacc-build-up'));
  if (header.evaluate().isEmpty) return;
  await tester.ensureVisible(header);
  await tester.pump();
  await tester.tap(header);
  await tester.pumpAndSettle();
}

/// Unfold the Advanced panel, if this screen has one.
Future<void> openAdvanced(WidgetTester tester) async {
  final header = find.byKey(const Key('advanced-header'));
  if (header.evaluate().isEmpty) return;
  await tester.ensureVisible(header);
  await tester.pump();
  await tester.tap(header);
  await tester.pumpAndSettle();
}

/// A tall, narrow view so a scrolling screen builds all of itself.
void useTallView(WidgetTester tester) {
  tester.view.physicalSize = const Size(500, 4000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}

/// Walk every screen a glossary mark can be on, calling [collect] at each.
///
/// SHARED ON PURPOSE. Two tests need this walk - whether every entry can
/// be opened, and whether each label's words appear in the entry it
/// opens - and a second copy would drift from the first the next time a
/// screen is added. What each test does with the labels it finds differs;
/// where it looks must not.
Future<void> walkEveryScreen(
  WidgetTester tester,
  void Function(WidgetTester) collect,
) async {
  useTallView(tester);

    // The DCF result: the headline eyebrow, every slider, the sensitivity
    // table and the return on capital.
    await tester.pumpWidget(DcfApp(api: Backend().api(), path: '/'));
    await valueTicker(tester, 'AAPL');
    collect(tester);

    // The discount rate's build-up, under its slider and folded shut.
    await openBuildUp(tester);
    collect(tester);

    // And the Advanced panel behind it, which is folded shut: the
    // forecast-horizon slider lives there, and its row is the only thing
    // in the app that opens "Forecast length".
    await openAdvanced(tester);
    collect(tester);

    // A bank, which is valued by the dividend path, and the relative lens
    // behind it.
    await tester.pumpWidget(DcfApp(api: Backend().api(), path: '/'));
    await valueTicker(tester, 'JPM');
    collect(tester);
    await openRelative(tester);
    collect(tester);

    // A company with no profits, past its opt-in.
    await tester.pumpWidget(DcfApp(api: Backend().api(), path: '/'));
    await valueTicker(tester, 'RIVN');
    collect(tester);
    // Asserted, not skipped if absent. A walk that quietly misses a
    // screen reports every entry on it as an orphan, which reads as a
    // glossary problem and is a test problem.
    final optIn = find.byKey(const Key('speculative-opt-in'));
    expect(optIn, findsOneWidget,
        reason: 'the speculative screen is not being reached, so none of '
            'its labels can be counted');
    await tester.ensureVisible(optIn);
    await tester.pump();
    await tester.tap(optIn);
    await tester.pump();
    await tester.pump();
    collect(tester);

    // Its Advanced panel, folded by default, which is where the horizon
    // heading and the long-run mark under it live.
    final specAdvanced =
        find.byKey(const Key('speculative-advanced-header'));
    expect(specAdvanced, findsOneWidget,
        reason: 'the speculative Advanced panel is where the forecast '
            'heading and the long-run label are');
    await tester.ensureVisible(specAdvanced);
    await tester.pump();
    await tester.tap(specAdvanced);
    await tester.pumpAndSettle();
    collect(tester);

    // The hypothetical screen, which has sliders of its own.
    final placeholders = (jsonDecode(
      File('test/fixtures/hypothetical_cases.json').readAsStringSync(),
    ) as Map<String, dynamic>)['intc_speculative_refused']['body']
        ['hypothetical_placeholders'] as Map<String, dynamic>;
    await tester.pumpWidget(MaterialApp(
      theme: buildLightTheme(),
      home: HypotheticalScreen(
        api: Backend().api(),
        ticker: 'INTC',
        companyName: 'Intel Corporation',
        placeholders: HypotheticalInputs(
          revenueGrowth: (placeholders['revenue_growth'] as num).toDouble(),
          targetOperatingMargin:
              (placeholders['target_operating_margin'] as num).toDouble(),
          yearsToTarget: (placeholders['years_to_target'] as num).round(),
          capexPct: (placeholders['capex_pct'] as num?)?.toDouble() ?? 0,
        ),
      ),
    ));
    await tester.pump();
    await tester.pump();
    collect(tester);

    // The split bar, which needs a caveat no recording carries.
    await tester.pumpWidget(DcfApp(api: _terminalValueApi(), path: '/'));
    await valueTicker(tester, 'AAPL');
    collect(tester);

}

void main() {
  testWidgets('EVERY ENTRY IS OPENABLE, OR SAYS WHY NOT', (tester) async {
    final reached = <String>{};
    await walkEveryScreen(tester, (t) => reached.addAll(openableNow(t)));

    // --- the two assertions ------------------------------------------
    final orphans = kGlossary.keys
        .where((k) => !reached.contains(k) && !kReferenceOnly.containsKey(k))
        .toList();
    expect(orphans, isEmpty,
        reason: 'nothing on screen opens: ${orphans.join(', ')}. Give each '
            'a label, or name it in kReferenceOnly with the reason.');

    // The other direction, so the list cannot become a place to put
    // entries that are perfectly reachable.
    final stale = kReferenceOnly.keys.where(reached.contains).toList();
    expect(stale, isEmpty,
        reason: '${stale.join(', ')} can be opened, so the reason given in '
            'kReferenceOnly is no longer true');
  });

  test('kReferenceOnly names real entries, with real reasons', () {
    for (final entry in kReferenceOnly.entries) {
      expect(kGlossary.containsKey(entry.key), isTrue,
          reason: '"${entry.key}" is not an entry');
      expect(entry.value.trim().length, greaterThan(40),
          reason: '"${entry.key}" needs a reason somebody can act on, not a '
              'word');
    }
  });

  testWidgets('THE SPLIT BAR OPENS THE ENTRY FOR WHAT IT DRAWS',
      (tester) async {
    // The bar is a proportion with no caption, and the words "terminal
    // value" were deliberately taken off the screen - so for a reader
    // there was a picture of something unnamed, and the entry explaining
    // it had no door. The handle is that door, in the plain words the
    // rest of the screen uses.
    useTallView(tester);
    await tester.pumpWidget(DcfApp(api: _terminalValueApi(), path: '/'));
    await valueTicker(tester, 'AAPL');

    final handle = find.byKey(const Key('glossary-tap-Value after the '
        'forecast'));
    expect(handle, findsOneWidget,
        reason: 'the bar has no way into its own entry');

    await tester.ensureVisible(handle);
    await tester.pump();
    await tester.tap(handle);
    await tester.pumpAndSettle();

    // Opened, and filled: the share is the one the caveat carried, not a
    // brace. This is the sheet the live check could not reach.
    expect(find.text('Value after the forecast'), findsWidgets);
    expect(find.textContaining('82.0%'), findsOneWidget,
        reason: 'the entry quotes {tv_share}, so the GlossaryValues scope '
            'has to cover the caveat card as well as the headline one');
    expect(find.textContaining('{'), findsNothing,
        reason: 'a brace reached the reader, which is the bug this sheet '
            'could not be opened to check');
  });

  test('the old name still resolves', () {
    // A save, a screenshot or a link written against "Terminal value"
    // keeps working, by the same alias the renamed depreciation row uses.
    expect(glossaryFor('Terminal value'), isNotNull);
    expect(glossaryFor('Terminal value'),
        same(glossaryFor('Value after the forecast')));
  });
}
