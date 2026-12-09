/// Where the discount rate comes from, now that the app says.
///
/// WHAT WAS MISSING
/// ----------------
/// The discount rate is the assumption the answer is most sensitive to
/// and the one a reader could do least with. The slider said 9.57%; the
/// glossary said what a weighted average cost of capital is; nothing
/// connected that number to this company. Five entries - the risk-free
/// rate, the equity risk premium, beta, and the two costs of capital -
/// could not be opened from anywhere, and three of them were listed in
/// `kReferenceOnly` as waiting on exactly this panel.
///
/// All four measured inputs were already in the response, dated and
/// attributed. They were simply never rendered.
///
/// WHAT THESE TESTS PIN
/// --------------------
/// That the figures shown are the BACKEND'S, not recomputed here - a
/// panel that does its own arithmetic can disagree with the valuation it
/// explains - that a figure the backend did not send is left out rather
/// than shown as zero, and that the formula reads the way the formula is
/// (the first draft read as risk-free TIMES beta).
library;

import 'package:dcf_app/assumption_sliders.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/valuation_api.dart';
import 'package:dcf_app/wacc_build_up.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// Apple's real figures, from a live /valuation/AAPL response.
const _inputs = [
  Assumption(
    name: 'risk_free_rate',
    value: 0.0501,
    source: 'derived',
    detail: 'US Treasury 10-year par yield as of 4 December 2026',
    isPercent: true,
  ),
  Assumption(
    name: 'equity_risk_premium',
    value: 0.0441,
    source: 'published',
    detail: "Damodaran's implied equity risk premium, November 2026",
    isPercent: true,
    asOf: 'November 2026',
  ),
  Assumption(
    name: 'beta',
    value: 1.0586923202319913,
    source: 'derived',
    detail: 'Blume-adjusted from raw 1.09; computed from 59 monthly '
        'returns against the S&P 500 over five years, the convention '
        'market data providers use',
    isPercent: false,
  ),
  Assumption(
    name: 'cost_of_debt',
    value: 0.035404364107734405,
    source: 'derived',
    detail: 'median interest expense / average debt '
        '(FY2023; FY2024 to FY2026 report no interest expense)',
    isPercent: true,
  ),
];

/// The shield is struck at the MARGINAL rate, so `tax_rate` here is 25%
/// and `after_tax_cost_of_debt` is 3.54% x 0.75 - not the 17% effective
/// rate this response used to carry, which disagreed on screen with the
/// "Tax rate, long run" slider a few rows further down.
const _figures = {
  'risk_free_rate': 0.0501,
  'equity_risk_premium': 0.0441,
  'beta': 1.0586923202319913,
  'cost_of_equity': 0.09678833132223082,
  'cost_of_debt': 0.035404364107734405,
  'after_tax_cost_of_debt': 0.026553273080800804,
  'tax_rate': 0.25,
  'weight_equity': 0.9843115153154154,
  'weight_debt': 0.015688484684584576,
  'wacc': 0.09573091386928904,
};

Widget wrap({
  List<Assumption> inputs = _inputs,
  Map<String, double> figures = _figures,
}) => MaterialApp(
  theme: buildLightTheme(),
  home: Scaffold(
    body: SingleChildScrollView(
      child: WaccBuildUp(inputs: inputs, figures: figures),
    ),
  ),
);

Future<void> open(WidgetTester tester) async {
  await tester.tap(find.byKey(const Key('wacc-build-up')));
  await tester.pumpAndSettle();
}

void main() {
  group('folded shut', () {
    testWidgets('the title names the figure, not the method', (tester) async {
      // The reader's question is about THIS number. "How the discount
      // rate is built" is a topic; "How 9.57% is built" is an answer to
      // something they were already wondering.
      await tester.pumpWidget(wrap());

      expect(find.text('How 9.57% is built'), findsOneWidget);
      // And nothing inside it until asked.
      expect(find.text('Risk-free rate'), findsNothing);
    });

    testWidgets('the title carries the precision the slider does', (
      tester,
    ) async {
      // THE PANEL IS THE SLIDER'S FOOTER. At one decimal place it
      // titled itself "How 9.6% is built" directly beneath a slider
      // reading 9.57%, which leaves the reader to wonder which of the two
      // the model actually used. Two figures for one number is a worse
      // fault than either figure being long.
      await tester.pumpWidget(wrap());

      expect(find.text('How 9.6% is built'), findsNothing);
      expect(find.textContaining('9.57%'), findsOneWidget);
    });

    testWidgets('the figures alone are not enough to draw it', (
      tester,
    ) async {
      // The arithmetic without the provenance is just numbers. What makes
      // this panel worth opening is the dated, attributed inputs; with
      // none of those it would show a sum nobody can check.
      await tester.pumpWidget(wrap(inputs: const []));

      expect(find.byKey(const Key('wacc-build-up')), findsNothing);
    });

    testWidgets('nothing is drawn at all without enough to draw', (
      tester,
    ) async {
      // A panel titled "How 9.57% is built" that then shows one line
      // would be worse than no panel.
      await tester.pumpWidget(wrap(inputs: const [], figures: const {}));

      expect(find.byKey(const Key('wacc-build-up')), findsNothing);
    });
  });

  group('opened', () {
    testWidgets('the arithmetic reads in the order it is done', (
      tester,
    ) async {
      await tester.pumpWidget(wrap());
      await open(tester);

      // The equity side: risk-free + beta x premium = cost of equity.
      expect(find.text('5.01%'), findsOneWidget);
      expect(find.text('4.67%'), findsOneWidget, reason: 'beta x premium');
      expect(find.text('9.68%'), findsOneWidget, reason: 'cost of equity');

      // The debt side, after tax, at the rate the shield is worth.
      expect(find.text('3.54%'), findsOneWidget, reason: 'cost of debt');
      expect(find.text('2.66%'), findsOneWidget, reason: 'after tax');
      expect(find.textContaining('25.00% tax'), findsOneWidget);

      // The weights, and the total.
      expect(find.text('98%'), findsOneWidget);
      expect(find.text('2%'), findsOneWidget);
      expect(find.byKey(const Key('wacc-build-up-total')), findsOneWidget);
    });

    testWidgets('the formula reads risk-free PLUS beta times the premium', (
      tester,
    ) async {
      // THE BUG THIS LAYOUT FIXES. The "x" used to sit on the beta row,
      // directly under the risk-free rate, so the first two lines read as
      // risk-free TIMES beta - the wrong formula, stated confidently, in
      // the one place a reader comes to check the formula.
      //
      // Beta and the premium are now one addend on one line, with the
      // "x" between the two things it multiplies and the "+" in front of
      // the whole product.
      await tester.pumpWidget(wrap());
      await open(tester);

      final rf = tester.getRect(find.text('Risk-free rate'));
      final beta = tester.getRect(find.text('Beta'));
      final erp = tester.getRect(find.text('Equity risk premium'));
      final times = tester.getRect(find.text(' × '));
      final plus = tester.getRect(find.text('+'));

      expect(beta.center.dy, closeTo(erp.center.dy, 1.0),
          reason: 'beta and the premium are one addend on one line');
      expect(times.center.dx, greaterThan(beta.center.dx));
      expect(times.center.dx, lessThan(erp.center.dx),
          reason: 'the × sits between the two figures it multiplies');
      expect(times.center.dy, greaterThan(rf.bottom),
          reason: 'nothing multiplies the risk-free rate');
      expect(plus.center.dx, lessThan(beta.left),
          reason: 'the + is in front of the whole product');
      expect(find.text('+'), findsOneWidget,
          reason: 'one addend, so one plus sign');
    });

    testWidgets('the product is the product of the two rows beneath it', (
      tester,
    ) async {
      // The one figure this panel multiplies, and both halves of it are
      // printed underneath with their own values and sources - so a
      // reader can check the multiplication rather than take it.
      await tester.pumpWidget(wrap());
      await open(tester);

      expect(find.byKey(const Key('wacc-build-up-premium')), findsOneWidget);
      expect(find.textContaining('Beta 1.06'), findsOneWidget);
      expect(find.textContaining('Equity risk premium 4.41%'), findsOneWidget);
    });

    testWidgets('every measured input says where it came from and when', (
      tester,
    ) async {
      // THE WHOLE POINT. A rate with no provenance is a number the reader
      // has to take on faith; "US Treasury 10-year par yield as of 4
      // December 2026" is a number they can check.
      await tester.pumpWidget(wrap());
      await open(tester);

      expect(find.textContaining('US Treasury 10-year par yield'),
          findsOneWidget);
      expect(find.textContaining('as of 4 December 2026'), findsOneWidget);
      expect(
          find.textContaining(
              "Damodaran's implied equity risk premium, November 2026"),
          findsOneWidget);
      expect(find.textContaining('Blume-adjusted'), findsOneWidget);
      expect(find.textContaining('interest expense / average debt'),
          findsOneWidget);
    });

    testWidgets('a source line names the index rather than its ticker', (
      tester,
    ) async {
      // "^GSPC" is how the series is fetched. It is not what the index is
      // called to anyone reading a sentence about it.
      await tester.pumpWidget(wrap());
      await open(tester);

      expect(find.textContaining('against the S&P 500'), findsOneWidget);
      expect(find.textContaining('GSPC'), findsNothing);
    });

    testWidgets('the figures are the backend’s, not recomputed here', (
      tester,
    ) async {
      // Fed a cost of equity that does NOT equal risk-free + beta x
      // premium. The panel must print what it was given: a panel that
      // does its own arithmetic can disagree with the valuation it is
      // explaining, and then one of the two is lying.
      await tester.pumpWidget(wrap(
        figures: {..._figures, 'cost_of_equity': 0.123},
      ));
      await open(tester);

      expect(find.text('12.30%'), findsOneWidget);
      expect(find.text('9.68%'), findsNothing);
    });

    testWidgets('a figure the backend did not send is left out', (
      tester,
    ) async {
      // Not shown as zero. A weight of 0% is a claim about the company's
      // balance sheet; an absent row is a gap a reader can see.
      await tester.pumpWidget(wrap(figures: {
        'cost_of_equity': 0.09678833132223082,
        'wacc': 0.09573091386928904,
      }));
      await open(tester);

      expect(find.text('0%'), findsNothing);
      expect(find.text('Funded by shareholders'), findsNothing);
      expect(find.text('After tax'), findsNothing);
      // What survives is still right.
      expect(find.text('9.68%'), findsOneWidget);
      expect(find.byKey(const Key('wacc-build-up-total')), findsOneWidget);
    });

    testWidgets('an input the backend did not send is left out', (
      tester,
    ) async {
      // The mirror of the figures case. Beta's row carries beta's
      // provenance; with no input to attribute, printing "1.00" would be
      // inventing a measurement - and a product with a 1.0 standing in
      // for the missing half would be a worse invention, because it
      // would look like arithmetic.
      await tester.pumpWidget(wrap(
        inputs: [for (final a in _inputs) if (a.name != 'beta') a],
      ));
      await open(tester);

      expect(find.text('Beta'), findsNothing);
      expect(find.text('1.00'), findsNothing);
      expect(find.byKey(const Key('wacc-build-up-premium')), findsNothing,
          reason: 'nothing left to multiply');
      expect(find.text(' × '), findsNothing);
      // The rest of the row still reads, with the premium on its own.
      expect(find.text('Risk-free rate'), findsOneWidget);
      expect(find.text('Equity risk premium'), findsOneWidget);
      expect(find.text('9.68%'), findsOneWidget);
      // AND NO PLUS IN FRONT OF IT. A premium sitting under the risk-free
      // rate with a + states risk-free + premium, which is not the
      // formula either - it drops beta silently instead of inventing a
      // 1.0 for it. Whichever half arrived is shown as a figure, with no
      // arithmetic claimed around it.
      expect(find.text('+'), findsNothing,
          reason: 'no sum can be stated with half the product missing');
    });

    testWidgets('and the mirror: beta on its own carries no plus either', (
      tester,
    ) async {
      // The other half of the same branch, and it needs its own test: with
      // BETA missing its row is not built at all, so that case says
      // nothing about the operator the surviving row prints. Here beta is
      // the one that arrived, so its row renders - and a '+' in front of
      // it reads as risk-free + 1.06, adding a multiplier to a rate.
      await tester.pumpWidget(wrap(
        inputs: [for (final a in _inputs)
            if (a.name != 'equity_risk_premium') a],
      ));
      await open(tester);

      expect(find.text('Beta'), findsOneWidget, reason: 'this row renders');
      expect(find.text('1.06'), findsOneWidget);
      expect(find.text('Equity risk premium'), findsNothing);
      expect(find.byKey(const Key('wacc-build-up-premium')), findsNothing);
      expect(find.text('+'), findsNothing,
          reason: 'beta is a multiplier, never a term in a sum');
    });

    testWidgets('the dividend path shows the equity side and no weights', (
      tester,
    ) async {
      // A dividend valuation has no lenders in it, so there is nothing to
      // weight. The panel has to be honest about that rather than show
      // 100%/0% as though the company had no debt.
      await tester.pumpWidget(wrap(
        inputs: _inputs.take(3).toList(),
        figures: const {
          'risk_free_rate': 0.0501,
          'equity_risk_premium': 0.0441,
          'beta': 1.0586923202319913,
          'cost_of_equity': 0.09678833132223082,
          'wacc': 0.09678833132223082,
        },
      ));
      await open(tester);

      expect(find.text('Cost of equity'), findsOneWidget);
      expect(find.text('Funded by lenders'), findsNothing);
      expect(find.text('Cost of debt'), findsNothing);
    });

    testWidgets('a stale published figure says so', (tester) async {
      // The equity risk premium is the one input taken from somebody
      // else's monthly publication, so it is the one that can go out of
      // date while nothing else changes.
      await tester.pumpWidget(wrap(inputs: [
        for (final a in _inputs)
          if (a.name == 'equity_risk_premium')
            Assumption(
              name: a.name,
              value: a.value,
              source: a.source,
              detail: a.detail,
              isPercent: a.isPercent,
              asOf: a.asOf,
              isStale: true,
            )
          else
            a,
      ]));
      await open(tester);

      expect(find.textContaining('worth refreshing'), findsOneWidget);
    });
  });

  group('parsing', () {
    test('wacc_inputs and wacc_build_up come off the wire', () {
      final result = ValuationSuccess.fromJson(const {
        'company': {'ticker': 'AAPL', 'company_name': 'Apple Inc.'},
        'intrinsic_value_per_share': 200.0,
        'wacc_inputs': [
          {
            'name': 'risk_free_rate',
            'value': 0.0501,
            'source': 'derived',
            'detail': 'US Treasury 10-year par yield as of 4 December 2026',
            'is_percent': true,
          },
        ],
        'wacc_build_up': {
          'wacc': 0.0957,
          'cost_of_equity': 0.0968,
          // The backend sends these two as well, and they are not doubles.
          'equity_value_source': 'marketCap',
          'profile_price_present': true,
        },
      });

      expect(result.waccInputs.single.name, 'risk_free_rate');
      expect(result.waccInputs.single.detail, contains('US Treasury'));
      expect(result.waccBuildUp['wacc'], closeTo(0.0957, 1e-9));
      // Non-numeric keys are dropped rather than crashing the parse: the
      // same block carries flags the panel has no use for.
      expect(result.waccBuildUp.containsKey('equity_value_source'), isFalse);
      expect(result.waccBuildUp.containsKey('profile_price_present'), isFalse);
    });

    test('a response without them is simply without them', () {
      final result = ValuationSuccess.fromJson(const {
        'company': {'ticker': 'AAPL', 'company_name': 'Apple Inc.'},
        'intrinsic_value_per_share': 200.0,
      });

      expect(result.waccInputs, isEmpty);
      expect(result.waccBuildUp, isEmpty);
    });
  });

  group('where it sits', () {
    /// The real sliders panel, with the build-up handed to it the way
    /// main.dart hands it over.
    Future<void> pumpPanel(WidgetTester tester) async {
      tester.view.physicalSize = const Size(500, 4000);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);

      final values = {
        for (final s in kAdjustable) s.name: (s.min + s.max) / 2,
      };
      await tester.pumpWidget(MaterialApp(
        theme: buildLightTheme(),
        home: Scaffold(
          body: SingleChildScrollView(
            child: AssumptionSliders(
              derived: values,
              current: values,
              sources: {for (final s in kAdjustable) s.name: 'derived'},
              busy: false,
              onChanged: (_, _) {},
              onChangeEnd: () {},
              onReset: () {},
              statusLine: const SizedBox.shrink(),
              finalYear: 10,
              footerFor: (name) => name == 'wacc'
                  ? const WaccBuildUp(inputs: _inputs, figures: _figures)
                  : null,
            ),
          ),
        ),
      ));
      await tester.pumpAndSettle();
    }

    testWidgets('inside the discount rate’s own card', (tester) async {
      // A SECTION OF ITS OWN THAT HAPPENED TO FOLLOW THE SLIDER is what
      // it looked like before: outside the card's border, in the gap
      // between that row and the next, so it read as commentary about the
      // panel rather than as this row's answer to "where did this number
      // come from".
      await pumpPanel(tester);

      final card = tester.getRect(find.byKey(const ValueKey('row-wacc')));
      final panel = tester.getRect(find.byType(WaccBuildUp));

      expect(panel.top, greaterThan(card.top));
      expect(panel.bottom, lessThanOrEqualTo(card.bottom));
      expect(panel.left, greaterThanOrEqualTo(card.left));
      expect(panel.right, lessThanOrEqualTo(card.right));
    });

    testWidgets('and under the slider it explains, not above it', (
      tester,
    ) async {
      await pumpPanel(tester);

      final slider = tester.getRect(
        find.descendant(
          of: find.byKey(const ValueKey('row-wacc')),
          matching: find.byType(Slider),
        ),
      );

      expect(tester.getRect(find.byType(WaccBuildUp)).top,
          greaterThanOrEqualTo(slider.bottom));
    });

    testWidgets('only that card gets one', (tester) async {
      // `footerFor` is asked about every row. A footer that appeared
      // under all of them would be a different and much worse panel.
      await pumpPanel(tester);

      expect(find.byType(WaccBuildUp), findsOneWidget);
      expect(find.textContaining('is built'), findsOneWidget);
      // And the rule that separates a footer from its slider is drawn
      // once, on that row. It is the visible half of this slot: on every
      // row it would be a hairline across the bottom of every card.
      expect(find.byKey(const ValueKey('footer-wacc')), findsOneWidget);
      expect(find.byKey(const ValueKey('footer-terminal_growth')),
          findsNothing);
      expect(find.byKey(const ValueKey('footer-revenue_growth')), findsNothing);
    });
  });

  group('a weight is not a rate', () {
    test('it is rounded to the whole point', () {
      // "61.43% funded by shareholders" claims a precision the figure
      // does not have: the equity value behind it moves with the price
      // every minute the market is open.
      expect(percentWhole(0.9843115153154154), '98%');
      expect(percentWhole(0.015688484684584576), '2%');
      expect(percentWhole(0.5), '50%');
    });
  });
}
