import 'package:flutter/material.dart';

import 'glossary_sheet.dart';
import 'theme.dart';
import 'formatting.dart';
import 'dcf_engine.dart' show kDefaultProjectionYears;

/// One assumption the user can move, with a range wide enough to be
/// interesting but not absurd.
///
/// The bounds mirror what the backend will accept - it clamps derived values
/// to defensible ranges and rejects a WACC outside roughly 4-20% - so the
/// sliders cannot ask for something the model would refuse.
class AdjustableAssumption {
  final String name;
  final String label;
  final String help;
  final double min;
  final double max;

  /// The outer limit on a typed value, where it is wider than the slider.
  ///
  /// The slider's own range is the plausible one - the zone an ordinary user
  /// drags around in, and the one these bounds are chosen to look sensible
  /// on screen. Typing is a deliberate act, and someone who types 50% growth
  /// means it, so the typed range is held open to wherever the model still
  /// produces a finite, meaningful number rather than to wherever the
  /// figures stay believable. Everything between the two is accepted,
  /// computed, and warned about.
  ///
  /// Null means the slider's own bound: for every assumption but revenue
  /// growth, typing and dragging reach exactly as far as each other.
  final double? typedMin;
  final double? typedMax;

  double get typedLow => typedMin ?? min;
  double get typedHigh => typedMax ?? max;

  /// Whether typing reaches past the slider at all.
  bool get hasWiderTypedRange => typedLow < min || typedHigh > max;

  /// How far one notch of the slider moves the value, chosen per assumption.
  ///
  /// Discount rates and terminal growth step by 0.1%: the figure is most
  /// sensitive to them, and a 0.5% jump in WACC can move a valuation by a
  /// fifth. Growth and margins step by 0.25%. Counts of years step by one,
  /// and only one - there is no such thing as 5.3 years of growth here, and
  /// the backend rejects anything fractional. Finer than 0.1% would put steps
  /// under a fingertip's width on a phone; typing a value covers the rest.
  final double step;

  /// False for a count rather than a rate - a number of years is not 500%.
  final bool isPercent;

  /// The glossary entry this row opens, where that is not its label.
  ///
  /// The speculative discount rate is the case this exists for. Its row
  /// says "Discount rate", which is what the reader needs to see - and
  /// the alias map sent that label straight to the ordinary entry, so the
  /// entry written for THIS rate, with the floor it is held to, could not
  /// be opened from anywhere in the app. The label is what the screen
  /// says; this is what it means.
  final String? glossaryTerm;

  /// The entry this row's label opens.
  String get term => glossaryTerm ?? label;

  const AdjustableAssumption({
    required this.name,
    required this.label,
    required this.help,
    required this.min,
    required this.max,
    required this.step,
    this.isPercent = true,
    this.typedMin,
    this.typedMax,
    this.glossaryTerm,
  });

  /// The same slider with its help text resolved.
  ///
  /// Only [help] changes: everything a slider DOES is the quantity's, and
  /// this is about how the row reads.
  AdjustableAssumption withHelp(String help) => AdjustableAssumption(
        name: name,
        label: label,
        help: help,
        min: min,
        max: max,
        step: step,
        isPercent: isPercent,
        typedMin: typedMin,
        typedMax: typedMax,
        glossaryTerm: glossaryTerm,
      );

  /// The same slider with bounds the backend supplied for this company.
  ///
  /// Terminal growth's ceiling is the company's own risk-free rate held
  /// below its own WACC, so it cannot be a constant here. Everything else
  /// keeps the bounds that belong to the quantity.
  ///
  /// A max below the min would be a backend fault rather than something to
  /// render, so it is ignored in favour of the control's own range: a
  /// slider that cannot be moved is worse than one with the wrong ceiling.
  AdjustableAssumption withBounds({double? min, double? max}) {
    final lo = min ?? this.min;
    final hi = max ?? this.max;
    if (!(hi > lo)) return this;
    return AdjustableAssumption(
      name: name,
      label: label,
      help: help,
      min: lo,
      max: hi,
      step: step,
      isPercent: isPercent,
      typedMin: typedMin,
      typedMax: typedMax,
      glossaryTerm: glossaryTerm,
    );
  }

  /// Slider notches between [min] and [max].
  int get divisions => ((max - min) / step).round();

  /// Whole numbers only: a count of years.
  bool get isWholeNumber => !isPercent;

  /// The nearest value this slider can actually hold.
  ///
  /// A slider's own arithmetic leaves float noise - 10.3% can arrive as
  /// 0.10300000000000001 - which would otherwise travel to the backend and
  /// show up as a spurious "changed". Rates are held to a millionth.
  double snap(double value) {
    if (isWholeNumber) return value.roundToDouble().clamp(min, max);
    final notches = ((value - min) / step).round();
    final snapped = min + notches * step;
    // Clamped, because the notch grid does not have to land on the ceiling.
    // It always used to: every maximum was a whole number of steps from
    // zero. A company-specific ceiling is whatever that company's risk-free
    // rate happens to be - 3.98% against a 0.1% step - and rounding to the
    // nearest notch would put the value a notch above its own maximum, which
    // for this assumption means above the risk-free rate.
    final bounded = snapped.clamp(min, max);
    return (bounded * 1e6).round() / 1e6;
  }

  String format(double value) => isPercent
      ? formatPercent(value)
      : '${value.round()} ${value.round() == 1 ? 'year' : 'years'}';

  /// Bounds as the user types them: "4.00%" and "20.00%", or "1" and "15".
  String get _minText => isPercent ? formatPercent(min) : '${min.round()}';
  String get _maxText =>
      isPercent ? formatPercent(max) : '${max.round()} years';

  /// The outer bounds, as the user types them.
  String get _typedMinText =>
      isPercent ? formatPercent(typedLow) : '${typedLow.round()}';
  String get _typedMaxText => isPercent
      ? formatPercent(typedHigh)
      : '${typedHigh.round()} years';
}

const List<AdjustableAssumption> kAdjustable = [
  // Year one and years two to five are separate claims, so they are
  // separate controls. What a company just did is close to a fact; what it
  // does for the next four years is a judgement. One slider said the same
  // thing about both.
  AdjustableAssumption(
    name: 'year_one_growth',
    label: 'Growth, year 1',
    help: 'The latest financial year’s own growth, applied to year one',
    min: 0.0,
    max: 0.40,
    step: 0.0025,
    typedMin: -0.99,
    typedMax: 10.0,
  ),
  AdjustableAssumption(
    name: 'years_two_to_five_growth',
    label: 'Growth, years 2–5',
    help: 'Held for four years, then declining to the terminal rate by '
        'year {final_year}',
    min: 0.0,
    max: 0.30,
    step: 0.0025,
    typedMin: -0.99,
    typedMax: 10.0,
  ),
  AdjustableAssumption(
    name: 'revenue_growth',
    label: 'Revenue growth (measured)',
    help: 'The three-year trend the years 2–5 rate is derived from',
    min: 0.0,
    max: 0.25,
    step: 0.0025,
    // Typing reaches far past the slider, in both directions.
    //
    // The floor is the maths. Below -100% the revenue multiplier turns
    // negative and the forecast alternates sign year to year - revenue of
    // -$96bn, then +$19bn - which is not a shrinking company, it is a
    // broken one. -99% is the last value just inside that wall.
    //
    // The ceiling is not the maths: the model stays finite out to growth of
    // about 1e16 before a double overflows. It is where the answer stops
    // being a number anyone can read. +1000% is already five times the most
    // extravagant real company and leaves the per-share figure printable.
    typedMin: -0.99,
    typedMax: 10.0,
  ),
  AdjustableAssumption(
    name: 'operating_margin',
    label: 'Operating margin',
    help: 'EBIT as a share of revenue',
    min: 0.0,
    max: 0.60,
    step: 0.0025,
  ),
  // Capital spending, as a share of revenue, in the FIRST projected year.
  // The projection glides from here to a normalized long-run level, so this
  // is where the company is now rather than where the model assumes it
  // settles - which is why the help line names the year.
  //
  // The slider stops at 60%, which covers every ordinary business and most
  // extraordinary ones. Typing reaches 150%: Oracle's trailing intensity is
  // 105% of revenue, and a ceiling that cannot express a real company's real
  // spending is a quiet error rather than a safety rail.
  AdjustableAssumption(
    name: 'capex_pct',
    label: 'Capital expenditure',
    help: 'Share of revenue spent on capital in year 1',
    min: 0.0,
    max: 0.60,
    step: 0.0025,
    typedMax: 1.50,
  ),
  AdjustableAssumption(
    name: 'wacc',
    label: 'WACC (discount rate)',
    help: 'Overrides the CAPM build-up',
    min: 0.04,
    max: 0.20,
    step: 0.001,
  ),
  AdjustableAssumption(
    name: 'terminal_growth',
    label: 'Terminal growth',
    help: 'Perpetual growth; must stay below the discount rate',
    min: 0.0,
    max: 0.06,
    step: 0.001,
  ),
  // The projection-length and fade-start sliders are gone. The horizon is
  // ten years for every company now, and the decline over years six to ten
  // IS the fade - so both controls described a shape the model no longer
  // has. They remain available through the API and the spreadsheet, where
  // a caller who wants a different horizon can still ask for one.
  AdjustableAssumption(
    name: 'marginal_tax_rate',
    label: 'Tax rate, long run',
    help:
        'The rate the effective rate converges to by year {final_year}. An '
        'effective rate is what was paid, and the reasons it sits below the '
        'statutory rate expire.',
    min: 0.0,
    max: 0.45,
    step: 0.0025,
  ),
  // Return on new capital in perpetuity. It sets how much of its profit the
  // company has to reinvest to grow at the terminal rate at all: g / ROIC.
  // Unreadable without the company's own return and its cost of capital
  // beside it, which the screen shows from the response's `reference`.
  AdjustableAssumption(
    name: 'terminal_roic',
    label: 'Return on capital, long run',
    // PLAIN WORDS. "Growth costs g / this in reinvestment" is the
    // formula written out with one of its symbols left as a symbol, which
    // is the one form of explanation that helps nobody: a reader who
    // knows what g is did not need the sentence, and a reader who does
    // not has been handed algebra.
    help:
        'What the company earns on money it puts back into the business. '
        'The lower this is, the more it has to reinvest to grow at all.',
    min: 0.03,
    max: 0.40,
    step: 0.0025,
  ),
  AdjustableAssumption(
    name: 'da_terminal_pct',
    // NOT "year 10". The forecast was ten years for every company when
    // this was written, and is a control now: at fifteen this row sat
    // directly below an Advanced panel saying the glide reaches the
    // terminal rate at year fifteen, and contradicted it. "Final year" is
    // true at any length, so it needs no substitution.
    label: 'Depreciation, final year',
    help:
        'Depreciation as a share of revenue once investment settles. The gap '
        'between this and capital expenditure is net investment, and it does '
        'not go away.',
    min: 0.0,
    max: 0.40,
    step: 0.0025,
  ),
];

/// Shown only when the reader opts into a margin that changes.
///
/// Deliberately not in the list above. The margin from the filings is the
/// one figure in the model that came from the company rather than from a
/// judgement about it, and a slider sitting there pre-filled would invite a
/// view the model has no basis for.
/// How many years are forecast before the perpetuity takes over.
///
/// LENGTHEN ONLY, and the floor is the default rather than the engine's
/// lower bound. A shorter forecast moves value into the perpetuity,
/// which is the one part of the model nobody can check - and it is the
/// direction somebody reaches for when they do not like the answer.
/// Amazon measures $54.99 at five years against $35.38 at ten, and
/// nothing about shortening the forecast makes the larger figure more
/// true.
///
/// Lengthening does the opposite. Apple runs $190.25 to $224.84 across
/// this range while the share of its value sitting beyond the forecast
/// falls from 54.8% to 32.8%: the reader is taking on more of the model,
/// not less. The backend refuses anything below ten, so this range is the
/// control agreeing with the engine rather than guarding it.
const AdjustableAssumption kForecastHorizon = AdjustableAssumption(
  name: 'projection_years',
  // "Years", not "Forecast length": the control above the slider already
  // carries that heading, and the row repeating it printed the same
  // phrase twice, one line apart.
  label: 'Years',
  help: 'Years forecast before the long-run assumption takes over',
  min: 10,
  max: 20,
  step: 1,
  isPercent: false,
);

const List<AdjustableAssumption> kMarginTarget = [
  AdjustableAssumption(
    name: 'target_operating_margin',
    label: 'Target operating margin',
    help: 'The margin you are assuming the company reaches',
    min: -0.20,
    max: 0.60,
    step: 0.0025,
  ),
  AdjustableAssumption(
    name: 'margin_convergence_year',
    label: 'Reached by year',
    help: 'How long you are assuming it takes to get there',
    min: 1,
    max: 10,
    step: 1,
    isPercent: false,
  ),
];

/// The dividend discount model's own levers.
///
/// A different model has different inputs: there is no revenue growth or
/// operating margin to move, because the projection is of dividends. Bounds
/// again mirror what the backend accepts, so no slider position can produce a
/// request it would reject.
const List<AdjustableAssumption> kDdmAdjustable = [
  AdjustableAssumption(
    name: 'dividend_growth',
    label: 'Dividend growth',
    help: 'Annual growth through the first stage',
    min: 0.0,
    max: 0.20,
    step: 0.0025,
  ),
  AdjustableAssumption(
    name: 'high_growth_years',
    label: 'Growth stage length',
    help: 'How long dividends grow at that rate before settling',
    min: 1,
    max: 15,
    step: 1,
    isPercent: false,
  ),
  AdjustableAssumption(
    name: 'cost_of_equity',
    label: 'Cost of equity (discount rate)',
    // This row had no entry at all and rendered as plain text. The
    // general one fits it: a dividend model discounts at what the
    // shareholders require, because theirs is the cash being discounted.
    glossaryTerm: 'Discount rate',
    help: 'Overrides the CAPM build-up',
    min: 0.04,
    max: 0.20,
    step: 0.001,
  ),
  AdjustableAssumption(
    name: 'terminal_growth',
    label: 'Terminal growth',
    help: 'Perpetual growth; must stay below the cost of equity',
    min: 0.0,
    max: 0.06,
    step: 0.001,
  ),
];

/// The speculative estimate's levers: the path to profitability it assumes.
///
/// These are the assumptions the figure rests on most heavily, and the ones
/// the disclaimer names. Ranges stay inside what the backend accepts - years
/// are whole numbers from 1 to 15 there - and the target margin starts above
/// zero, since a company that never earns a margin has no path to value.
const List<AdjustableAssumption> kSpeculativeAdjustable = [
  AdjustableAssumption(
    name: 'years_to_profitability',
    label: 'Years to profitability',
    help: 'How long until the target margin is reached',
    min: 1,
    max: 15,
    step: 1,
    isPercent: false,
  ),
  AdjustableAssumption(
    name: 'target_operating_margin',
    label: 'Target operating margin',
    help: 'The margin it is assumed to reach, and keep',
    min: 0.02,
    max: 0.40,
    step: 0.0025,
  ),
  AdjustableAssumption(
    name: 'speculative_revenue_growth',
    label: 'Revenue growth on the way',
    help: 'Annual growth until profitability',
    min: 0.0,
    max: 0.40,
    step: 0.0025,
  ),
  AdjustableAssumption(
    name: 'wacc',
    label: 'Discount rate',
    // Not the ordinary one: this rate is held to a floor the others are
    // not, and the entry that says so is the entry this row must open.
    glossaryTerm: 'Speculative discount rate',
    help: 'Overrides the build-up and its 10% floor',
    min: 0.06,
    max: 0.25,
    step: 0.001,
  ),
];

String formatPercent(double v) => percent(v, places: 2);

/// Where the capital-spending glide ends, in a sentence.
///
/// Null where there is nothing to say: an anchor so close to the current
/// rate that the fade is not a fact about this company. The threshold is
/// half a percentage point, which is where the glide stops being visible
/// in the figures it produces.
///
/// Out here beside the other note-builders rather than inside the screen
/// that shows it, because the wording is the whole of it and a sentence
/// buried in a `State` method has no test.
String? capexGlideNote({
  required double start,
  required double anchor,
  required int years,
}) {
  if ((anchor - start).abs() < 0.005) return null;
  final direction = anchor < start ? 'down to' : 'up to';
  // "The perpetuity beyond that assumes the lower rate" asks the reader to
  // know what a perpetuity is and which rate is lower, in a note whose
  // whole job is to stop them misreading the number above it. The forecast
  // has an end; what happens after it is the thing to say.
  return 'Capital spending glides $direction ${formatPercent(anchor)} of '
      'revenue by year $years, the average of the last three years. '
      'After the forecast, the long-run figure assumes the lower rate, '
      'not this one.';
}

/// The message for terminal growth at or above the discount rate - one
/// wording, used by the panel and by typed entry, so a dragged value and a
/// typed one are refused in the same words.
String growthGuardMessage(List<AdjustableAssumption> specs) {
  final rateLabel = discountRateName(specs) == 'cost_of_equity'
      ? 'the cost of equity'
      : 'WACC';
  return 'Terminal growth must stay below $rateLabel. Nothing grows faster '
      'than its discount rate forever — the maths gives an infinite or '
      'negative value.';
}

/// The outcome of checking a typed value: exactly one of [value] or [error].
class ExactValue {
  final double? value;
  final String? error;
  const ExactValue.accepted(double this.value) : error = null;
  const ExactValue.rejected(String this.error) : value = null;
}

/// Read what someone typed into a slider's exact-value box.
///
/// Rates are typed as percentages - "10.3" or "10.3%" means 10.3% - and held
/// to a hundredth of a percent, finer than any slider step but not so fine
/// that float noise leaks through. Counts must be whole numbers.
///
/// Out-of-range input is rejected with the range, not clamped: silently
/// turning a typed 25% into 20% would put a number on screen the user did not
/// ask for and might not notice. Terminal growth at or above the discount
/// rate is rejected with the same message the panel shows when a drag gets
/// there - checked only when the value typed is one of that pair, so an
/// unrelated field is never refused for a problem it did not cause.
ExactValue parseExactValue({
  required AdjustableAssumption spec,
  required String text,
  required Map<String, double> current,
  required List<AdjustableAssumption> specs,
}) {
  var cleaned = text.trim().toLowerCase().replaceAll(',', '.');
  cleaned = cleaned.replaceAll(RegExp(r'%|years?|y'), '').trim();

  final parsed = double.tryParse(cleaned);
  if (parsed == null || !parsed.isFinite) {
    return ExactValue.rejected(
      spec.isPercent
          ? 'Enter a number, like 10.3 for 10.3%.'
          : 'Enter a whole number of years.',
    );
  }

  final double value;
  if (spec.isWholeNumber) {
    if (parsed != parsed.roundToDouble()) {
      return ExactValue.rejected(
        'Enter a whole number of years, from ${spec._minText} to ${spec._maxText}.',
      );
    }
    value = parsed;
  } else {
    value = (parsed / 100 * 10000).round() / 10000;
  }

  const tolerance = 1e-9;
  if (value < spec.typedLow - tolerance || value > spec.typedHigh + tolerance) {
    return ExactValue.rejected(
      spec.hasWiderTypedRange
          // The slider's range is not the limit here, so quoting it would
          // refuse a value the app would in fact have computed.
          ? 'Outside the computable range. Enter a value from '
                '${spec._typedMinText} to ${spec._typedMaxText}.'
          : 'Enter a value from ${spec._minText} to ${spec._maxText}.',
    );
  }

  final rateName = discountRateName(specs);
  if ((spec.name == 'terminal_growth' || spec.name == rateName) &&
      growthExceedsDiscountRate({...current, spec.name: value}, specs)) {
    return ExactValue.rejected(growthGuardMessage(specs));
  }

  return ExactValue.accepted(value);
}

/// What to say about a value typed outside the slider's plausible range.
///
/// Null for anything inside it, which is every value an ordinary user will
/// ever hold: the slider cannot leave its own range, so this is only ever
/// reached by someone who typed a figure deliberately.
///
/// It informs rather than blocks. The valuation is computed and shown
/// exactly as it would be for any other input, because the user asked for
/// this number and the model can answer; what the note adds is that the
/// answer describes a company that probably does not exist. The tone is the
/// app's own - a statement about the assumption, not a telling-off.
String? outOfNormalRangeNote(AdjustableAssumption spec, double value) {
  if (!spec.hasWiderTypedRange) return null;
  const tolerance = 1e-9;
  if (value > spec.max + tolerance) {
    return 'Sustained growth this high is very unlikely for a real company — '
        'this valuation is likely unrealistic.';
  }
  if (value < spec.min - tolerance) {
    return 'This assumes the company shrinks every year — unusual; treat '
        'this valuation with caution.';
  }
  return null;
}

/// The discount rate among [specs] - 'wacc' for a DCF, 'cost_of_equity' for a
/// DDM. Returns null if the panel offers neither.
String? discountRateName(List<AdjustableAssumption> specs) {
  for (final name in const ['wacc', 'cost_of_equity']) {
    if (specs.any((s) => s.name == name)) return name;
  }
  return null;
}

/// Whether terminal growth has been dragged to or past the discount rate,
/// which no growth-perpetuity model can survive.
///
/// Shared with the screen so the warning, the disabled export and the panel
/// itself cannot disagree about when the inputs are unusable.
bool growthExceedsDiscountRate(
  Map<String, double> current,
  List<AdjustableAssumption> specs,
) {
  final rateName = discountRateName(specs);
  if (rateName == null) return false;
  final rate = current[rateName];
  final g = current['terminal_growth'];
  if (rate == null || g == null) return false;
  return g >= rate;
}

/// The forecast's last year, where a help text has to name it.
///
/// A token rather than a sentence built per screen: the specs are const
/// and shared, and the substitution happens in exactly one place.
const String _kFinalYear = '{final_year}';

class AssumptionSliders extends StatelessWidget {
  const AssumptionSliders({
    super.key,
    required this.derived,
    required this.current,
    required this.sources,
    this.firstDerived = const {},
    required this.busy,
    required this.onChanged,
    required this.onChangeEnd,
    required this.onReset,
    required this.statusLine,
    this.specs = kAdjustable,
    // "the valuation updates as you go" was true while the device
    // previewed each drag frame. It is not now: the figure changes when
    // the slider is released and the backend answers. See
    // kLocalEngineMatchesBackend.
    this.subtitle =
        'Derived from the filings. Drag to explore — the valuation is '
        'worked out again each time you let go.',
    this.noteFor,
    this.footerFor,
    this.finalYear = kDefaultProjectionYears,
  });

  /// The last forecast year, which some help texts name.
  ///
  /// SUBSTITUTED HERE RATHER THAN IN THE SPECS, because the specs are
  /// const and a copy made per screen is a copy somebody renders without
  /// making. Three of them said "by year 10" in prose while the Advanced
  /// panel directly above said the glide reaches the terminal rate at
  /// year fifteen - the panel was right, and the rows under it were
  /// repeating a number that stopped being true the day the horizon
  /// became a control.
  ///
  /// Defaults to ten, which is what it is unless a reader lengthens it.
  final int finalYear;

  /// A spec with the forecast's own length written into its help.
  ///
  /// Applied to the whole list in one place, so a row cannot be rendered
  /// from a spec that skipped it.
  AdjustableAssumption _resolved(AdjustableAssumption spec) =>
      spec.help.contains(_kFinalYear)
          ? spec.withHelp(spec.help.replaceAll(_kFinalYear, '$finalYear'))
          : spec;

  /// An optional line to draw under a given assumption's row.
  ///
  /// The hypothetical screen puts the company's real figure here, beside the
  /// assumption it contradicts. Null everywhere else, where the assumptions
  /// came from the filings and have nothing to contradict.
  final Widget? Function(String name)? noteFor;

  /// A widget folded INSIDE one row's card, below its slider.
  ///
  /// Different from [noteFor], which places a note after the card as a
  /// sibling. A note is commentary about the row; a footer is part of it.
  /// The discount-rate build-up sat outside the card and read as a
  /// section of its own that happened to follow the slider, rather than
  /// as the card's own answer to "where did this number come from".
  final Widget? Function(String name)? footerFor;

  /// The line under the heading. Overridden where "valuation" would be the
  /// wrong word - the speculative screen above all.
  final String subtitle;

  /// Which levers this panel offers, which depends on the model that produced
  /// the figure. Defaults to the DCF's.
  final List<AdjustableAssumption> specs;

  /// The backend's own values, as returned with no overrides. The baseline
  /// that "modified" is measured against.
  final Map<String, double> derived;

  /// Current slider positions.
  final Map<String, double> current;

  /// Backend provenance label per assumption, e.g. "derived" or "default".
  final Map<String, String> sources;

  final bool busy;
  final void Function(String name, double value) onChanged;

  /// Fired when a drag finishes, so the backend can confirm the local figure.
  final VoidCallback onChangeEnd;
  final VoidCallback onReset;

  /// Rendered beneath the sliders: says whether the figure above is a local
  /// preview or has been confirmed by the backend.
  final Widget statusLine;

  /// What each row was derived at before anything was dragged.
  ///
  /// Not the same map as [derived], and the difference is the point.
  /// [derived] is the baseline the backend most recently computed, which
  /// moves: hold the WACC higher and the long-run return on capital is
  /// derived higher with it, because it sits halfway from the return the
  /// company earns now to its cost of capital. This one is the first
  /// response's, kept still, so a row can say what it used to be.
  ///
  /// Empty on the screens that do not track it, where no row is marked.
  final Map<String, double> firstDerived;

  bool _isModified(String name) {
    final a = derived[name];
    final b = current[name];
    if (a == null || b == null) return false;
    // Slider steps are coarse; treat sub-0.01% differences as unchanged.
    return (a - b).abs() > 0.00005;
  }

  int get modifiedCount => specs.where((a) => _isModified(a.name)).length;

  /// Gordon growth needs a discount rate above g, whichever model is in use -
  /// WACC for the DCF, cost of equity for the DDM. Catching it here gives an
  /// explanation in place, rather than a round trip that comes back as "not
  /// suitable".
  bool get _growthExceedsDiscountRate =>
      growthExceedsDiscountRate(current, specs);

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final modified = modifiedCount;
    final blocked = _growthExceedsDiscountRate;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          crossAxisAlignment: CrossAxisAlignment.center,
          children: [
            Text('Assumptions', style: context.text.titleMedium),
            const SizedBox(width: AppSpacing.md),
            if (modified > 0)
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.md,
                  vertical: 4,
                ),
                decoration: BoxDecoration(
                  color: colors.accentSurface,
                  borderRadius: BorderRadius.circular(AppRadius.chip),
                ),
                child: Text(
                  '$modified changed',
                  style: context.text.labelSmall?.copyWith(
                    color: context.scheme.primary,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
            const Spacer(),
            if (modified > 0)
              TextButton.icon(
                onPressed: busy ? null : onReset,
                icon: const Icon(Icons.restart_alt_rounded, size: 17),
                label: const Text('Reset'),
                style: TextButton.styleFrom(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.md,
                  ),
                  visualDensity: VisualDensity.compact,
                ),
              ),
          ],
        ),
        const SizedBox(height: AppSpacing.xs),
        Text(
          subtitle,
          style: context.text.bodySmall?.copyWith(color: colors.textSecondary),
        ),
        const SizedBox(height: AppSpacing.xl),
        ...specs.map(_resolved).expand(
          (spec) => [
            _SliderRow(
              spec: spec,
              value: current[spec.name] ?? derived[spec.name] ?? spec.min,
              derivedValue: derived[spec.name],
              firstDerivedValue: firstDerived[spec.name],
              source: sources[spec.name] ?? '',
              modified: _isModified(spec.name),
              // Sliders stay live during a background confirmation: blocking
              // them would make the panel feel stuck for a network round trip
              // the user never asked for.
              enabled: true,
              onChanged: (v) => onChanged(spec.name, spec.snap(v)),
              onChangeEnd: onChangeEnd,
              // A typed value takes exactly the path a drag does: the same
              // change, then the same end-of-gesture confirmation.
              onExactValue: (v) {
                onChanged(spec.name, v);
                onChangeEnd();
              },
              validate: (text) => parseExactValue(
                spec: spec,
                text: text,
                current: current,
                specs: specs,
              ),
              footer: footerFor?.call(spec.name),
            ),
            ?noteFor?.call(spec.name),
          ],
        ),
        if (blocked) ...[
          const SizedBox(height: AppSpacing.sm),
          Container(
            padding: const EdgeInsets.all(AppSpacing.lg),
            decoration: BoxDecoration(
              color: colors.negativeSurface,
              borderRadius: BorderRadius.circular(AppRadius.control),
            ),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(
                  Icons.error_outline_rounded,
                  size: 17,
                  color: colors.negative,
                ),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Text(
                    growthGuardMessage(specs),
                    style: context.text.bodySmall?.copyWith(
                      color: colors.negative,
                    ),
                  ),
                ),
              ],
            ),
          ),
        ],
        const SizedBox(height: AppSpacing.lg),
        statusLine,
      ],
    );
  }
}

/// The optional claim that the margin goes somewhere else.
///
/// Off by default, and deliberately not part of [kAdjustable]: see the note
/// on [kMarginTarget]. When it is switched on the target seeds at the
/// company's own margin, so the first thing the reader sees is their own
/// starting point rather than a number the model made up.
/// The forecast length, as a control rather than a constant.
///
/// It sits in the Advanced panel on both screens because it changes the
/// SHAPE of the model rather than one of its numbers - the panel's own
/// stated remit - and because almost nobody should touch it. The default
/// is the figure the app stands behind.
class ForecastHorizonControl extends StatelessWidget {
  const ForecastHorizonControl({
    super.key,
    required this.years,
    required this.onChanged,
    this.onChangeEnd,
    this.busy = false,
    this.speculative = false,
  });

  final int years;
  final ValueChanged<int> onChanged;
  final VoidCallback? onChangeEnd;
  final bool busy;

  /// On the speculative screen this is the forecast AFTER profitability.
  /// The path to profitability has its own length, and its own slider on
  /// the main screen, so the two have to be told apart here.
  final bool speculative;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // The heading is the handle. Both of these name an entry, and
        // the speculative one named the only entry written for the
        // stage it heads - with nothing anywhere pointing at it.
        GlossaryLabel(
          term: speculative
              ? 'Forecast after profitability'
              : 'Forecast length',
          style: context.text.labelLarge
              ?.copyWith(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 2),
        Text(
          // The range is in the sentence, because a slider's own ends are
          // only legible once you have dragged it to them.
          speculative
              ? 'Years of ordinary forecast once the target margin is '
                  'reached, before the long-run assumption takes over. '
                  '10–20 years; it can be lengthened but not shortened.'
              : 'Years forecast in detail before the long-run assumption '
                  'takes over. 10–20 years: it can be lengthened but not '
                  'shortened, because a shorter forecast only moves value '
                  'into the part nobody can check.',
          style: context.text.labelSmall?.copyWith(
            color: colors.textSecondary,
            height: 1.4,
          ),
        ),
        // What happens AFTER the years this slider sets, which on the
        // speculative path is the thing readers get wrong: beyond the
        // forecast the company is assumed to earn exactly what its
        // capital costs, so growth there adds nothing.
        if (speculative) ...[
          const SizedBox(height: AppSpacing.xs),
          GlossaryLabel(
            term: 'Growth in the long run',
            text: 'What growth after that is worth',
            style: context.text.labelSmall?.copyWith(
              color: colors.textSecondary,
              fontWeight: FontWeight.w600,
            ),
          ),
        ],
        const SizedBox(height: AppSpacing.sm),
        _SliderRow(
          spec: kForecastHorizon,
          value: years.toDouble(),
          derivedValue: 10,
          // "your assumption" only once it is one. At ten the reader is
          // looking at the figure the app stands behind, and labelling
          // that as theirs would quietly hand them the authorship of a
          // default they never touched.
          source: years == 10 ? 'the model' : 'your assumption',
          modified: years != 10,
          enabled: !busy,
          onChanged: (v) => onChanged(kForecastHorizon.snap(v).round()),
          onChangeEnd: onChangeEnd ?? () {},
          onExactValue: (v) {
            onChanged(v.round());
            onChangeEnd?.call();
          },
          validate: (text) => parseExactValue(
            spec: kForecastHorizon,
            text: text,
            current: const {},
            specs: const [kForecastHorizon],
          ),
        ),
        if (years != 10) ...[
          const SizedBox(height: AppSpacing.sm),
          Container(
            key: const Key('horizon-note'),
            padding: const EdgeInsets.all(AppSpacing.md),
            decoration: BoxDecoration(
              color: colors.cautionSurface,
              borderRadius: BorderRadius.circular(AppRadius.control),
            ),
            // The same sentence the backend puts on the result. Said here
            // as well because this is where the reader is making the
            // choice, and a note they meet only afterwards is a note that
            // arrived too late to inform it.
            child: Text(
              'A $years-year forecast instead of the usual 10. A longer '
              'forecast usually raises the figure, because more years of '
              'growth are counted before the long-run assumption takes '
              'over.',
              style: context.text.labelSmall
                  ?.copyWith(color: colors.caution, height: 1.4),
            ),
          ),
        ],
      ],
    );
  }
}


class MarginTargetControls extends StatelessWidget {
  const MarginTargetControls({
    super.key,
    required this.enabled,
    required this.onEnabledChanged,
    required this.target,
    required this.onTargetChanged,
    required this.year,
    required this.onYearChanged,
    required this.onChangeEnd,
    required this.busy,
  });

  /// Whether the reader has asked for a margin that moves.
  final bool enabled;
  final ValueChanged<bool> onEnabledChanged;

  /// The margin being assumed, and the year it is reached.
  final double target;
  final ValueChanged<double> onTargetChanged;
  final int year;
  final ValueChanged<int> onYearChanged;

  final VoidCallback onChangeEnd;
  final bool busy;

  AdjustableAssumption get _targetSpec => kMarginTarget[0];
  AdjustableAssumption get _yearSpec => kMarginTarget[1];

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Where the margin ends up',
                    style: context.text.titleSmall,
                  ),
                  const SizedBox(height: 2),
                  Text(
                    'The forecast holds the margin from the filings. '
                    'Switch this on to assume it moves instead.',
                    style: context.text.labelSmall?.copyWith(
                      color: colors.textSecondary,
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(width: AppSpacing.md),
            Switch(
              key: const Key('margin-target-toggle'),
              value: enabled,
              onChanged: busy ? null : onEnabledChanged,
            ),
          ],
        ),
        if (enabled) ...[
          const SizedBox(height: AppSpacing.lg),
          _SliderRow(
            spec: _targetSpec,
            value: target,
            derivedValue: null,
            source: 'your assumption',
            modified: true,
            enabled: true,
            onChanged: (v) => onTargetChanged(_targetSpec.snap(v)),
            onChangeEnd: onChangeEnd,
            onExactValue: (v) {
              onTargetChanged(v);
              onChangeEnd();
            },
            validate: (text) => parseExactValue(
              spec: _targetSpec,
              text: text,
              current: const {},
              specs: kMarginTarget,
            ),
          ),
          _SliderRow(
            spec: _yearSpec,
            value: year.toDouble(),
            derivedValue: null,
            source: 'your assumption',
            modified: true,
            enabled: true,
            onChanged: (v) => onYearChanged(_yearSpec.snap(v).round()),
            onChangeEnd: onChangeEnd,
            onExactValue: (v) {
              onYearChanged(v.round());
              onChangeEnd();
            },
            validate: (text) => parseExactValue(
              spec: _yearSpec,
              text: text,
              current: const {},
              specs: kMarginTarget,
            ),
          ),
        ],
      ],
    );
  }
}


class _SliderRow extends StatelessWidget {
  const _SliderRow({
    required this.spec,
    required this.value,
    required this.derivedValue,
    this.firstDerivedValue,
    required this.source,
    required this.modified,
    required this.enabled,
    required this.onChanged,
    required this.onChangeEnd,
    required this.onExactValue,
    required this.validate,
    this.footer,
  });

  final AdjustableAssumption spec;
  final double value;
  final double? derivedValue;

  /// What this row was derived at on the first response, or null where
  /// the screen does not track it. Compared with [value] to decide
  /// whether the backend moved this row while the reader was moving a
  /// different one.
  final double? firstDerivedValue;

  /// Whether the backend re-derived this row because another lever moved.
  ///
  /// Only ever true for a row the reader is NOT holding: one they are
  /// holding shows what they set it to, and says so in its own words.
  /// `0.00005` is the same threshold the panel uses to call a row
  /// modified, so a row cannot be below one and above the other.
  ///
  /// The `modified` line cannot be made to fail: the branch above this
  /// one catches every modified row first, and it always catches them,
  /// because a row with no derived value is never called modified.
  /// Recorded rather than covered by a test that could not fail. It stays
  /// so that this getter is true on its own terms and not only in the
  /// order the branches happen to be written in.
  bool get _movedWithAnotherLever {
    if (modified) return false;
    final was = firstDerivedValue;
    return was != null && (was - value).abs() > 0.00005;
  }

  /// The source label, but only when it names a bound the value was held
  /// to - `derived (capped at 25%)` and its kind.
  ///
  /// A marked row gives up its usual `derived · what it is` line, which is
  /// no loss while the label is the bare word. It is a real loss when the
  /// label is the only thing saying the figure is not free to be what it
  /// is: a row that moved *and* landed on its ceiling is the one most in
  /// need of explaining, and it would have been the one explained least.
  String get _boundIfAny => source.contains('(') ? ' · $source' : '';
  final String source;
  final bool modified;
  final bool enabled;
  final ValueChanged<double> onChanged;
  final VoidCallback onChangeEnd;
  final ValueChanged<double> onExactValue;
  final ExactValue Function(String text) validate;

  /// Folded in below the slider, inside this card's border and padding.
  /// The padding is what keeps it clear of the rounded corners, so no
  /// clip - and no extra compositing layer - is needed to contain it
  /// while it expands.
  final Widget? footer;

  /// Past this many notches the tick marks merge into a dotted smear, and the
  /// value on the right says where the thumb is better than they can.
  static const _maxVisibleTicks = 30;

  Future<void> _typeExactValue(BuildContext context) async {
    final typed = await showExactValueDialog(
      context: context,
      spec: spec,
      current: value,
      validate: validate,
    );
    if (typed != null) onExactValue(typed);
  }

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final accent = context.scheme.primary;

    return Container(
      // The card itself, named so a footer folded into it can be shown to
      // be inside it rather than merely under it.
      key: ValueKey('row-${spec.name}'),
      margin: const EdgeInsets.only(bottom: AppSpacing.md),
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.lg,
        AppSpacing.md,
        AppSpacing.lg,
        AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: context.scheme.surface,
        borderRadius: BorderRadius.circular(AppRadius.control),
        // A changed row is outlined in the accent rather than merely tinted,
        // so "I moved this" survives a glance down a list of four.
        border: Border.all(
          color: modified ? accent.withValues(alpha: 0.55) : colors.hairline,
          width: modified ? 1.4 : 1,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                // The label is the handle for the explanation. A reader
                // who does not know what a term means is looking at the
                // term, so that is what has to be tappable.
                child: GlossaryLabel(
                  term: spec.term,
                  text: spec.label,
                  // The row is the only place that knows both the
                  // glossary's key for this label and the backend's key
                  // for its figure, so it is the only place that can
                  // join them.
                  detailKey: spec.name,
                  style: context.text.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              // The value is also the way to type one exactly. The pencil
              // says so, and the padding makes a fingertip-sized target of a
              // few characters of text.
              Semantics(
                button: true,
                label: 'Type an exact ${spec.label.toLowerCase()}',
                child: InkWell(
                  key: ValueKey('exact-${spec.name}'),
                  onTap: enabled ? () => _typeExactValue(context) : null,
                  borderRadius: BorderRadius.circular(AppRadius.chip),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.sm,
                      vertical: 6,
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          spec.format(value),
                          style: context.text.titleSmall?.copyWith(
                            color: modified ? accent : null,
                            decoration: TextDecoration.underline,
                            decorationStyle: TextDecorationStyle.dotted,
                            decorationColor: colors.textSecondary,
                          ),
                        ),
                        const SizedBox(width: AppSpacing.xs),
                        Icon(
                          Icons.edit_outlined,
                          size: 14,
                          color: colors.textSecondary,
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 2),
          // When changed, keep the original in view so the user always knows
          // what they moved away from.
          if (modified && derivedValue != null)
            Row(
              children: [
                Icon(Icons.edit_rounded, size: 11, color: accent),
                const SizedBox(width: AppSpacing.xs),
                Text(
                  'was ${spec.format(derivedValue!)} · $source',
                  style: context.text.labelSmall?.copyWith(
                    color: accent,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            )
          // The backend moved this one because the reader moved a
          // different one. Deliberately quieter than the line above it:
          // no pencil, and the ordinary secondary colour rather than the
          // accent, because the accent means *you changed this* and they
          // did not. It still says what it was, which is the useful half.
          //
          // "your changes", not "your WACC". The app knows which levers
          // are held; it does not know which of them moved this row -
          // that is the backend's derivation and the response does not
          // say. Naming one would be right by luck, and writing the
          // dependency into the app instead would be a copy of the
          // backend's model living in the client, which is the mistake
          // that put a wrong figure under a reader's finger in December.
          // See PARKED.md for the field that would earn the lever's name.
          else if (_movedWithAnotherLever)
            Text(
              'was ${spec.format(firstDerivedValue!)} · moved with your '
              'changes$_boundIfAny',
              style: context.text.labelSmall?.copyWith(
                color: colors.textSecondary,
              ),
            )
          else
            Text(
              '$source · ${spec.help}',
              style: context.text.labelSmall?.copyWith(
                color: colors.textSecondary,
              ),
            ),
          SliderTheme(
            data: SliderTheme.of(context).copyWith(
              tickMarkShape: spec.divisions > _maxVisibleTicks
                  ? SliderTickMarkShape.noTickMark
                  : null,
            ),
            child: Slider(
              value: value.clamp(spec.min, spec.max),
              min: spec.min,
              max: spec.max,
              divisions: spec.divisions,
              label: spec.format(value),
              onChanged: enabled ? onChanged : null,
              onChangeEnd: enabled ? (_) => onChangeEnd() : null,
            ),
          ),
          // Sits under the slider it belongs to, so there is no question
          // which assumption it is about. Informational colouring, not the
          // red used for inputs the model refuses: this one computed.
          ?switch (outOfNormalRangeNote(spec, value)) {
            final String note => Padding(
              key: ValueKey('out-of-range-${spec.name}'),
              padding: const EdgeInsets.only(top: AppSpacing.xs),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(
                    Icons.info_outline_rounded,
                    size: 15,
                    color: colors.textSecondary,
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(
                    child: Text(
                      note,
                      style: context.text.labelSmall?.copyWith(
                        color: colors.textSecondary,
                      ),
                    ),
                  ),
                ],
              ),
            ),
            _ => null,
          },
          // The card's own footer, under a rule that says the row has
          // ended and something about it follows. Transparent rather than
          // absent where there is no footer, so a row with one is not a
          // pixel taller than a row without.
          if (footer != null) ...[
            const SizedBox(height: AppSpacing.xs),
            DecoratedBox(
              // Named per row, because the rule is the visible part of
              // this slot: a footer handed to every row would draw a
              // hairline across the bottom of every card in the panel,
              // which is a change to all of them rather than to this one.
              key: ValueKey('footer-${spec.name}'),
              decoration: BoxDecoration(
                border: Border(top: BorderSide(color: colors.hairline)),
              ),
              child: footer,
            ),
          ],
        ],
      ),
    );
  }
}

/// A small box for typing one assumption exactly.
///
/// Returns the accepted value, or null if the user cancelled. Nothing is
/// applied until the input passes [validate]; a rejection is shown in place,
/// with the typed text kept, so it can be corrected rather than retyped.
Future<double?> showExactValueDialog({
  required BuildContext context,
  required AdjustableAssumption spec,
  required double current,
  required ExactValue Function(String text) validate,
}) {
  return showDialog<double>(
    context: context,
    builder: (_) =>
        _ExactValueDialog(spec: spec, current: current, validate: validate),
  );
}

/// Owns its text controller, so it is disposed only once the dialog has
/// finished animating away - not the moment a value is chosen, while the
/// field is still on screen.
class _ExactValueDialog extends StatefulWidget {
  const _ExactValueDialog({
    required this.spec,
    required this.current,
    required this.validate,
  });

  final AdjustableAssumption spec;
  final double current;
  final ExactValue Function(String text) validate;

  @override
  State<_ExactValueDialog> createState() => _ExactValueDialogState();
}

class _ExactValueDialogState extends State<_ExactValueDialog> {
  late final TextEditingController _controller;
  String? _error;

  @override
  void initState() {
    super.initState();
    final spec = widget.spec;
    final initial = spec.isPercent
        ? (widget.current * 100).toStringAsFixed(2)
        : '${widget.current.round()}';
    // Selected, so typing replaces it rather than appending to it.
    _controller = TextEditingController(text: initial)
      ..selection = TextSelection(baseOffset: 0, extentOffset: initial.length);
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _submit() {
    final result = widget.validate(_controller.text);
    if (result.value != null) {
      Navigator.of(context).pop(result.value);
    } else {
      setState(() => _error = result.error);
    }
  }

  @override
  Widget build(BuildContext context) {
    final spec = widget.spec;
    return AlertDialog(
      title: Text(spec.label),
      content: TextField(
        key: const Key('exact-value-field'),
        controller: _controller,
        autofocus: true,
        keyboardType: TextInputType.numberWithOptions(
          decimal: spec.isPercent,
          signed: false,
        ),
        textInputAction: TextInputAction.done,
        onSubmitted: (_) => _submit(),
        onChanged: (_) {
          if (_error != null) setState(() => _error = null);
        },
        decoration: InputDecoration(
          suffixText: spec.isPercent ? '%' : 'years',
          // The range typing can reach, which for revenue growth is far
          // wider than the slider under it. Quoting the slider's bounds
          // here would tell the user a value is unavailable when it is
          // only unusual.
          helperText:
              'From ${spec._typedMinText} to ${spec._typedMaxText}',
          errorText: _error,
          errorMaxLines: 4,
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Cancel'),
        ),
        FilledButton(
          key: const Key('exact-value-set'),
          onPressed: _submit,
          child: const Text('Set'),
        ),
      ],
    );
  }
}
