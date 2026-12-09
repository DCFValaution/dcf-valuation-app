/// Where the discount rate comes from, folded into the card that shows it.
///
/// WHY THIS EXISTS
/// ---------------
/// The discount rate is the single assumption the answer is most
/// sensitive to, and it was the one a reader could do least with. The
/// slider said 9.57% and the glossary said what a weighted average cost
/// of capital is; between the two there was nothing connecting that
/// number to this company. Three glossary entries - risk-free rate,
/// equity risk premium, beta - had no way to be opened at all, because
/// the app never showed the things they name.
///
/// All four inputs are already measured, dated and attributed by the
/// backend. They were simply never rendered.
///
/// WHAT IT SAYS, AND WHAT IT REFUSES TO SAY
/// ----------------------------------------
/// The arithmetic, in the order it is done, with each measured input
/// labelled by where it came from and when. No TOTAL is recomputed here:
/// every figure the panel presents as a result is the backend's own, so
/// the panel cannot disagree with the valuation it explains. A line whose
/// figure the backend did not send is LEFT OUT rather than shown as zero
/// - a weight of 0% would be a claim about the company, and an absent row
/// is a gap a reader can see.
///
/// HOW IT READS
/// ------------
///       Risk-free rate                3.98%
///     + Beta x Equity risk premium     4.77%
///     = Cost of equity                 9.68%
///
/// The one figure this file does arithmetic on is that middle product,
/// and it is the product of the two rows printed directly beneath it with
/// their own values and sources. The first draft put the "x" on the beta
/// row, which made the first two lines read as risk-free TIMES beta - the
/// wrong formula, stated confidently, in the one place a reader comes to
/// check the formula.
library;

import 'package:flutter/material.dart';

// The slider's own formatter, not a second one that agrees with it today.
// The panel is this slider's footer and titles itself with the slider's
// figure; at one decimal place it said "How 9.6% is built" directly under
// a slider reading 9.57%, which invites the reader to wonder which of the
// two the model used.
import 'assumption_sliders.dart' show formatPercent;
import 'glossary_sheet.dart';
import 'theme.dart';
import 'valuation_api.dart';

class WaccBuildUp extends StatelessWidget {
  const WaccBuildUp({
    super.key,
    required this.inputs,
    required this.figures,
  });

  /// The four measured inputs, as the backend sent them.
  final List<Assumption> inputs;

  /// The arithmetic between them and the rate on the slider.
  final Map<String, double> figures;

  /// Nothing to open when the backend sent neither half. The DDM path
  /// has no weights and no cost of debt, and a panel titled "How 9.57%
  /// is built" that then showed one line would be worse than no panel.
  bool get hasEnough =>
      figures['wacc'] != null &&
      figures['cost_of_equity'] != null &&
      inputs.length >= 2;

  Assumption? _input(String name) {
    for (final a in inputs) {
      if (a.name == name) return a;
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    if (!hasEnough) return const SizedBox.shrink();

    final colors = context.colors;
    final wacc = figures['wacc']!;
    final costOfEquity = figures['cost_of_equity']!;
    final afterTaxDebt = figures['after_tax_cost_of_debt'];
    final weightEquity = figures['weight_equity'];
    final weightDebt = figures['weight_debt'];
    final taxRate = figures['tax_rate'];

    return Theme(
      // The divider an ExpansionTile draws above and below itself reads as
      // a section break inside a card that already has a border.
      data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
      child: ExpansionTile(
        key: const Key('wacc-build-up'),
        dense: true,
        tilePadding: EdgeInsets.zero,
        visualDensity: VisualDensity.compact,
        expandedCrossAxisAlignment: CrossAxisAlignment.start,
        childrenPadding: const EdgeInsets.only(bottom: AppSpacing.sm),
        title: Text(
          // The figure in the title, because the question a reader has is
          // about THIS number and not about the method in general.
          'How ${formatPercent(wacc)} is built',
          style: context.text.bodySmall?.copyWith(
            color: colors.textSecondary,
            fontWeight: FontWeight.w600,
          ),
        ),
        children: [
          // --- what shareholders require ------------------------------
          _Step(
            label: 'Risk-free rate',
            term: 'Risk-free rate',
            value: _input('risk_free_rate'),
          ),
          _Premium(
            beta: _input('beta'),
            premium: _input('equity_risk_premium'),
          ),
          _Total(
            label: 'Cost of equity',
            term: 'Cost of equity',
            text: formatPercent(costOfEquity),
            note: 'what shareholders require of this company',
          ),

          // --- what lenders cost, after tax ---------------------------
          if (afterTaxDebt != null) ...[
            const SizedBox(height: AppSpacing.md),
            _Step(
              label: 'Cost of debt',
              term: 'Cost of debt',
              value: _input('cost_of_debt'),
            ),
            _Total(
              label: 'After tax',
              text: formatPercent(afterTaxDebt),
              note: taxRate == null
                  ? 'interest reduces a tax bill'
                  : 'interest reduces a tax bill, at '
                        '${formatPercent(taxRate)} tax',
            ),
          ],

          // --- how much of the company each of them funds -------------
          if (weightEquity != null && weightDebt != null) ...[
            const SizedBox(height: AppSpacing.md),
            _Row(
              label: 'Funded by shareholders',
              text: percentWhole(weightEquity),
              detail: 'at what the market says the shares are worth',
            ),
            _Row(
              label: 'Funded by lenders',
              text: percentWhole(weightDebt),
              detail: 'at what the accounts say is owed',
            ),
          ],

          const SizedBox(height: AppSpacing.md),
          Container(
            key: const Key('wacc-build-up-total'),
            padding: const EdgeInsets.all(AppSpacing.md),
            decoration: BoxDecoration(
              color: colors.accentSurface,
              borderRadius: BorderRadius.circular(AppRadius.control),
            ),
            child: Row(
              children: [
                Expanded(
                  child: GlossaryLabel(
                    term: 'Weighted average cost of capital',
                    text: 'Discount rate',
                    style: context.text.bodySmall?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
                Text(
                  formatPercent(wacc),
                  style: context.text.bodySmall?.copyWith(
                    fontWeight: FontWeight.w700,
                    fontFeatures: const [FontFeature.tabularFigures()],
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

/// A weight, which is a share of the whole rather than a rate.
///
/// Two decimal places on "61.43% funded by shareholders" is a precision
/// the figure does not have: the equity value behind it moves with the
/// price every minute the market is open.
String percentWhole(double fraction) => '${(fraction * 100).round()}%';

/// Beta times the equity risk premium: the one product this panel forms.
///
/// It is laid out as a single addend because that is what it is - the
/// whole of what gets added to the risk-free rate - and the two measured
/// figures behind it are printed underneath with their own sources, so
/// nothing is hidden inside the multiplication.
///
/// With only one of the two in hand there is no product to show, so
/// whichever arrived is shown on its own. Inventing the other, or
/// printing a product with a 1.0 standing in for the missing half, would
/// both be claims the backend did not make.
class _Premium extends StatelessWidget {
  const _Premium({required this.beta, required this.premium});

  final Assumption? beta;
  final Assumption? premium;

  @override
  Widget build(BuildContext context) {
    final b = beta;
    final p = premium;
    if (b == null || p == null) {
      // NO OPERATOR, BECAUSE THERE IS NO SUM TO STATE. "+ Beta 1.06"
      // under the risk-free rate is a different wrong formula from the
      // one this layout was written to fix, and said just as
      // confidently: beta is not added to anything. Whichever figure
      // arrived is shown as a figure.
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _Step(label: 'Beta', term: 'Beta', value: b),
          _Step(
            label: 'Equity risk premium',
            term: 'Equity risk premium',
            value: p,
          ),
        ],
      );
    }

    final colors = context.colors;
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.sm),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                '+',
                style: context.text.bodySmall?.copyWith(
                  color: colors.textSecondary,
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              Expanded(
                child: Wrap(
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    GlossaryLabel(
                      term: 'Beta',
                      text: 'Beta',
                      style: context.text.bodySmall,
                    ),
                    Text(' × ', style: context.text.bodySmall),
                    GlossaryLabel(
                      term: 'Equity risk premium',
                      text: 'Equity risk premium',
                      style: context.text.bodySmall,
                    ),
                  ],
                ),
              ),
              Text(
                key: const Key('wacc-build-up-premium'),
                formatPercent(b.value * p.value),
                style: context.text.bodySmall?.copyWith(
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ],
          ),
          Padding(
            padding: const EdgeInsets.only(left: AppSpacing.lg),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                _Measured(label: 'Beta', value: b),
                _Measured(label: 'Equity risk premium', value: p),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// One of the two figures inside the product: its value and its source.
class _Measured extends StatelessWidget {
  const _Measured({required this.label, required this.value});

  final String label;
  final Assumption value;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final shown = value.isPercent
        ? formatPercent(value.value)
        : value.value.toStringAsFixed(2);
    final detail = value.detail.isEmpty
        ? ''
        : ' — ${value.isStale && value.asOf != null ? '${value.detail}, worth refreshing' : value.detail}';
    return Text(
      '$label $shown$detail',
      style: context.text.labelSmall?.copyWith(
        color: value.isStale ? colors.caution : colors.textSecondary,
      ),
    );
  }
}

/// One measured input: its value, and where the figure came from.
class _Step extends StatelessWidget {
  const _Step({
    required this.label,
    required this.term,
    required this.value,
  });

  final String label;
  final String term;
  final Assumption? value;

  @override
  Widget build(BuildContext context) {
    final a = value;
    // Absent rather than zero: see the note at the top of this file.
    if (a == null) return const SizedBox.shrink();

    final colors = context.colors;
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.sm),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: GlossaryLabel(
                  term: term,
                  text: label,
                  style: context.text.bodySmall,
                ),
              ),
              Text(
                a.isPercent ? formatPercent(a.value) : a.value.toStringAsFixed(2),
                style: context.text.bodySmall?.copyWith(
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ],
          ),
          // Where it came from, and when. The backend writes these - "US
          // Treasury 10-year par yield as of 4 December 2026",
          // "Damodaran's implied equity risk premium, November 2026" -
          // and they are the whole reason this panel is worth more than
          // the number it explains.
          if (a.detail.isNotEmpty)
            Padding(
              padding: EdgeInsets.zero,
              child: Text(
                a.isStale && a.asOf != null
                    ? '${a.detail} — worth refreshing'
                    : a.detail,
                style: context.text.labelSmall?.copyWith(
                  color: a.isStale ? colors.caution : colors.textSecondary,
                ),
              ),
            ),
        ],
      ),
    );
  }
}

/// A figure the backend derived from the steps above it.
class _Total extends StatelessWidget {
  const _Total({
    required this.label,
    required this.text,
    required this.note,
    this.term,
  });

  final String label;
  final String text;
  final String note;
  final String? term;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final name = term;
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.xs),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Text(
                '= ',
                style: context.text.bodySmall?.copyWith(
                  color: colors.textSecondary,
                ),
              ),
              Expanded(
                child: name == null
                    ? Text(
                        label,
                        style: context.text.bodySmall?.copyWith(
                          fontWeight: FontWeight.w600,
                        ),
                      )
                    : GlossaryLabel(
                        term: name,
                        text: label,
                        style: context.text.bodySmall?.copyWith(
                          fontWeight: FontWeight.w600,
                        ),
                      ),
              ),
              Text(
                text,
                style: context.text.bodySmall?.copyWith(
                  fontWeight: FontWeight.w600,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ],
          ),
          Padding(
            padding: const EdgeInsets.only(left: AppSpacing.lg),
            child: Text(
              note,
              style: context.text.labelSmall?.copyWith(
                color: colors.textSecondary,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// A plain labelled figure with a one-line gloss: the two weights.
class _Row extends StatelessWidget {
  const _Row({
    required this.label,
    required this.text,
    required this.detail,
  });

  final String label;
  final String text;
  final String detail;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.sm),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(child: Text(label, style: context.text.bodySmall)),
              Text(
                text,
                style: context.text.bodySmall?.copyWith(
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ],
          ),
          Text(
            detail,
            style: context.text.labelSmall?.copyWith(
              color: colors.textSecondary,
            ),
          ),
        ],
      ),
    );
  }
}
