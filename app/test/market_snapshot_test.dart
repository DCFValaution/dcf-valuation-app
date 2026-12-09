/// Market multiples, beside a valuation they are not part of.
///
/// The card's whole job is to be reference information without being
/// mistaken for the model's answer, and to show a dash wherever a figure
/// does not exist rather than a zero or a negative multiple that reads
/// like a bargain.
library;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:dcf_app/formatting.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/ui.dart';
import 'package:dcf_app/valuation_api.dart';

Widget wrap(Widget child) => MaterialApp(
  theme: buildLightTheme(),
  home: Scaffold(body: SingleChildScrollView(child: child)),
);

const apple = MarketSnapshot(
  currency: 'USD',
  marketCap: 4975383019520,
  peRatio: 38.125,
  pbRatio: 44.386,
  dividendYield: 0.00316,
  revenueTtm: 478834000000,
  netMargin: 0.27604,
  eps: 8.98,
  currentRatio: 1.0232,
);

/// JPMorgan: a bank. Its balance sheet is not split current and
/// non-current, so the current ratio is withheld - the same treatment the
/// price/earnings ratio gets on a loss, and for the same reason: the
/// division would produce a number that looks like a measurement.
const bank = MarketSnapshot(
  currency: 'USD',
  marketCap: 840000000000,
  peRatio: 15.2,
  pbRatio: 2.6,
  dividendYield: 0.019,
  revenueTtm: 180000000000,
  netMargin: 0.3,
  eps: 20.4,
  currentRatio: null,
);

/// Crocs: profitable at the operating line, a loss after a write-down, and
/// paying no dividend.
const lossMaker = MarketSnapshot(
  currency: 'USD',
  marketCap: 6900000000,
  peRatio: null,
  pbRatio: 5.4,
  dividendYield: null,
  revenueTtm: 4000000000,
  netMargin: -0.0201,
  eps: -1.50,
  currentRatio: 1.2653,
);

void main() {
  group('parsing', () {
    test('a null field stays null rather than becoming zero', () {
      final s = MarketSnapshot.fromJson({
        'currency': 'USD',
        'market_cap': 1.0e9,
        'pe_ratio': null,
        'eps': null,
      })!;
      expect(s.peRatio, isNull);
      expect(s.eps, isNull);
      expect(s.marketCap, 1.0e9);
      expect(s.currentRatio, isNull);
    });

    test('an entirely empty snapshot is no snapshot', () {
      // A card of nothing but dashes is worse than no card.
      expect(MarketSnapshot.fromJson({'currency': 'USD'}), isNull);
      expect(MarketSnapshot.fromJson(null), isNull);
    });
  });

  group('the whole path, response to widget', () {
    // The gap that let a dead panel ship. MarketSnapshot.fromJson was
    // tested, and MarketSnapshotCard was tested, and the line joining them
    // was missing: ValuationSuccess.fromJson never read the field, so the
    // card's null check was always false and nothing rendered. Both ends
    // passed their tests the whole time.
    Map<String, dynamic> response() => {
      'method': 'dcf',
      'company': {
        'ticker': 'AAPL',
        'company_name': 'Apple Inc.',
        'sector': 'Technology',
      },
      'intrinsic_value_per_share': 188.08,
      'current_price': 342.37,
      'upside_downside': -0.45,
      'note': 'n',
      'assumptions': <dynamic>[],
      'snapshot': {
        'currency': 'USD',
        'market_cap': 4975383019520.0,
        'pe_ratio': 38.125,
        'pb_ratio': 44.386,
        'dividend_yield': 0.00316,
        'revenue_ttm': 478834000000.0,
        'net_margin': 0.27604,
        'current_ratio': 1.0232,
        'eps': 8.98,
      },
    };

    test('a valuation carries its snapshot off the wire', () {
      final result = ValuationSuccess.fromJson(response());
      expect(
        result.snapshot,
        isNotNull,
        reason:
            'the field has to survive the response parse, not just '
            'parse correctly when handed to it directly',
      );
      expect(result.snapshot!.peRatio, closeTo(38.125, 0.001));
      expect(result.snapshot!.eps, closeTo(8.98, 0.001));
    });

    test('and a response without one is simply without one', () {
      final json = response()..remove('snapshot');
      expect(ValuationSuccess.fromJson(json).snapshot, isNull);
    });

    testWidgets('the card renders from a parsed response', (tester) async {
      // End to end in one test: JSON in, pixels out.
      final result = ValuationSuccess.fromJson(response());
      await tester.pumpWidget(
        wrap(MarketSnapshotCard(snapshot: result.snapshot!)),
      );
      expect(find.text('Company at a glance'), findsOneWidget);
      expect(find.text(r'$5.0T'), findsOneWidget);
      expect(find.text('38.1x'), findsOneWidget);
      expect(find.text('1.0'), findsOneWidget);
    });
  });

  group('the card', () {
    testWidgets('shows every field for a company that has them', (
      tester,
    ) async {
      await tester.pumpWidget(wrap(const MarketSnapshotCard(snapshot: apple)));

      expect(find.text('Company at a glance'), findsOneWidget);
      expect(find.text(r'$5.0T'), findsOneWidget);
      expect(find.text('38.1x'), findsOneWidget);
      expect(find.text('44.4x'), findsOneWidget);
      expect(find.text(r'$478.8B'), findsOneWidget);
      expect(find.text('27.6%'), findsOneWidget);
      expect(find.text('0.3%'), findsOneWidget);
      expect(find.text(r'$8.98'), findsOneWidget);
      // One decimal and no multiple suffix: a current ratio is read as a
      // bare number, not as "1.0x".
      expect(find.text('1.0'), findsOneWidget);
      expect(find.text('Current ratio'), findsOneWidget);
    });

    testWidgets('a bank is not shown a current ratio at all', (tester) async {
      await tester.pumpWidget(wrap(const MarketSnapshotCard(snapshot: bank)));

      // THIS USED TO ASSERT A DASH, and the dash is what changed.
      //
      // On production every market figure came back empty and this card
      // was five dashes in a row - a reader's first impression of a
      // company being a row of nothing. A withheld figure is still a
      // figure a reader cannot use, so the row goes rather than printing
      // a label beside an em dash.
      expect(find.text('Current ratio'), findsNothing);
      expect(find.text('—'), findsNothing);
      // Everything else about a bank is reportable, and still is.
      expect(find.text('15.2x'), findsOneWidget);
      expect(find.text('2.6x'), findsOneWidget);
    });

    testWidgets('says it is not part of the valuation', (tester) async {
      // The separation is the point: a market multiple is not a second
      // opinion from the model.
      await tester.pumpWidget(wrap(const MarketSnapshotCard(snapshot: apple)));
      expect(find.textContaining('not part of the valuation'), findsOneWidget);
    });

    testWidgets('a loss-maker is shown no multiple rather than a negative one', (
      tester,
    ) async {
      await tester.pumpWidget(
        wrap(const MarketSnapshotCard(snapshot: lossMaker)),
      );

      // Two rows gone, and only two: the price/earnings ratio and the
      // dividend yield. Both are figures that do not exist, and a label
      // beside an em dash was telling a reader nothing twice.
      expect(find.text('—'), findsNothing);
      expect(find.text('P/E'), findsNothing);
      expect(find.text('Dividend yield'), findsNothing);
      expect(
        find.text('0.0%'),
        findsNothing,
        reason:
            'a non-payer has no '
            'yield, which is not a yield of zero',
      );

      // The loss is a fact and is printed, in both the places it shows.
      // Hiding the per-share figure while printing the margin would be two
      // fields disagreeing about whether the company made money.
      expect(find.text('-2.0%'), findsOneWidget);
      expect(find.text(r'-$1.50'), findsOneWidget);
    });

    testWidgets('a foreign listing is labelled in its own currency', (
      tester,
    ) async {
      const baba = MarketSnapshot(
        currency: 'USD',
        marketCap: 272283680768,
        peRatio: 16.594,
        eps: 6.5957,
        revenueTtm: 153450761034,
        netMargin: 0.10346,
      );
      await tester.pumpWidget(wrap(const MarketSnapshotCard(snapshot: baba)));
      // A ratio of two converted figures: the rate cancels, so the number
      // is the same whichever currency the statements arrived in.
      // Converted to the trading currency, so the EPS beside a dollar
      // price is in dollars - the bug this panel would otherwise have
      // shipped printed it as 44.00 yuan.
      expect(find.text(r'$6.60'), findsOneWidget);
      expect(find.text('16.6x'), findsOneWidget);
      expect(find.textContaining('in USD'), findsOneWidget);
    });
  });

  group('formatting', () {
    test('money shortens the way a reader says it', () {
      expect(compactMoney(4975383019520), r'$5.0T');
      expect(compactMoney(478834000000), r'$478.8B');
      expect(compactMoney(6900000000), r'$6.9B');
    });

    test('a loss is shortened the same way, with one sign', () {
      expect(compactMoney(-1400000000), r'-$1.4B');
    });

    test('a currency without a known symbol keeps its code', () {
      expect(currencySymbol('USD'), r'$');
      expect(currencySymbol('CHF'), 'CHF ');
    });
  });

  group('the production card', () {
    testWidgets('a card with nothing on it is a note, not five dashes', (
      tester,
    ) async {
      await tester.pumpWidget(
        wrap(const MarketSnapshotCard(snapshot: nothingArrived)),
      );

      // THE SHIPPED BUG, as a test. "Company at a glance" over market cap
      // —, EPS —, P/E —, P/B —, dividend yield — was a reader's first
      // sight of the company.
      expect(find.text('—'), findsNothing);
      expect(find.byKey(const Key('snapshot-mostly-missing')), findsOneWidget);
      expect(
        find.textContaining('the data source, not the company'),
        findsOneWidget,
        reason: 'the reader has to be told whose fault the gap is, or they '
            'read it as the company having no figures',
      );
    });

    testWidgets('a full card says nothing about missing data', (tester) async {
      // The note has to stay rare or it becomes furniture.
      await tester.pumpWidget(wrap(const MarketSnapshotCard(snapshot: apple)));

      expect(find.byKey(const Key('snapshot-mostly-missing')), findsNothing);
    });

    testWidgets('a bank keeps its card: one row short is not mostly short', (
      tester,
    ) async {
      await tester.pumpWidget(wrap(const MarketSnapshotCard(snapshot: bank)));

      expect(find.byKey(const Key('snapshot-mostly-missing')), findsNothing,
          reason: 'one withheld figure out of eight is the card working, '
              'not the source failing');
    });

    testWidgets('computed figures are named, not quietly presented', (
      tester,
    ) async {
      await tester.pumpWidget(
        wrap(const MarketSnapshotCard(snapshot: computed)),
      );

      final note = find.byKey(const Key('snapshot-calculated'));
      expect(note, findsOneWidget);
      final text = tester.widget<Text>(note).data!;
      // Named, not counted: "market cap and P/E" tells a reader which
      // claims are the weaker ones; "5 figures" does not.
      for (final named in ['market cap', 'EPS', 'P/E', 'P/B',
                           'dividend yield']) {
        expect(text, contains(named), reason: named);
      }
      expect(text, contains('calculated from the filings'));
      // And the figures themselves are still shown - the point was to
      // compute them, not to apologise instead.
      expect(find.text('38.1x'), findsOneWidget);
    });

    testWidgets('one computed figure reads as one, not as a list', (
      tester,
    ) async {
      // The sentence is built, so the singular has to be built too: "P/E
      // are calculated from the filings" is the kind of seam that makes a
      // reader distrust the rest of the card.
      await tester.pumpWidget(wrap(const MarketSnapshotCard(
        snapshot: MarketSnapshot(
          currency: 'USD',
          marketCap: 3900000000000,
          peRatio: 38.1,
          pbRatio: 44.4,
          dividendYield: 0.0032,
          revenueTtm: 478834000000,
          netMargin: 0.276,
          eps: 8.98,
          currentRatio: 1.02,
          calculated: {'eps'},
        ),
      )));

      final text = tester
          .widget<Text>(find.byKey(const Key('snapshot-calculated')))
          .data!;
      expect(text, 'EPS is calculated from the filings and today’s '
          'price.');
    });

    testWidgets('a provider that supplied its own figures says nothing', (
      tester,
    ) async {
      // `apple` carries no `calculated` set, which is what a working
      // quote looks like. A line saying where the figures came from would
      // be boilerplate on every single valuation.
      await tester.pumpWidget(wrap(const MarketSnapshotCard(snapshot: apple)));

      expect(find.byKey(const Key('snapshot-calculated')), findsNothing);
      expect(find.textContaining('calculated from the filings'), findsNothing);
    });
  });
}
// ---------------------------------------------------------------------------
// The production card: five dashes, and what replaced them
// ---------------------------------------------------------------------------
//
// On production every market figure came back empty, so a reader's first
// sight of a company was "Company at a glance" over a row of em dashes -
// market cap, EPS, P/E, P/B and dividend yield, all of them. None of that
// data was actually missing: the share count the valuation itself divides
// by was on file, and price times that count is a market capitalisation.
//
// So the card now does two things it did not. It computes what it can
// from the filings and the last close, and it SAYS SO, because a figure
// worked out here is a weaker claim than one an exchange quoted. What
// still cannot be computed is hidden rather than dashed, and when most of
// the card is hidden it says why the gap is the source's fault and not the
// company's.

/// What production sent before the fix: a card with nothing on it.
const nothingArrived = MarketSnapshot(
  currency: 'USD',
  marketCap: null,
  peRatio: null,
  pbRatio: null,
  dividendYield: null,
  revenueTtm: null,
  netMargin: null,
  eps: null,
  currentRatio: null,
);

/// What production sends now: the quote still missing, the figures that
/// descend from a share count computed, and each one declared.
const computed = MarketSnapshot(
  currency: 'USD',
  marketCap: 3900000000000,
  peRatio: 38.1,
  pbRatio: 44.4,
  dividendYield: 0.0032,
  revenueTtm: 478834000000,
  netMargin: 0.276,
  eps: 8.98,
  currentRatio: 1.02,
  calculated: {'market_cap', 'eps', 'pe_ratio', 'pb_ratio', 'dividend_yield'},
);
