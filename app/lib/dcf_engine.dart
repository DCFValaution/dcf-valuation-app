/// A Dart port of the backend's DCF engine (`dcf.py`), for live recomputation
/// while a slider is being dragged.
///
/// WHY THIS EXISTS
/// ---------------
/// Every assumption change would otherwise be a network round trip, which is
/// far too slow to drag against. This recomputes locally so the figure tracks
/// the slider, and the backend still confirms the result once the drag ends.
///
/// THE BACKEND REMAINS THE SOURCE OF TRUTH
/// ---------------------------------------
/// This engine is a *preview*. It is seeded entirely from what the backend
/// returned - base-year data and the full assumption set - and only the slider
/// values vary. It never fetches data, never derives an assumption, and never
/// decides whether a company is suitable to value. If it and the backend
/// disagree, the backend wins and the user is told.
///
/// Because it duplicates logic that lives in Python, `test/dcf_engine_test.dart`
/// checks it against the reference spreadsheet case and against recorded
/// backend responses for several assumption combinations. Any divergence
/// should fail those tests rather than quietly show a wrong number.
library;

import 'dart:math' as math;

import 'formatting.dart';

/// The company's reported starting point. All monetary values in $mm.
class BaseYearData {
  final double revenue;
  final double totalDebt;
  final double cash;
  final double shares; // millions
  final double currentPrice;

  /// The outside shareholders' claim on partly-owned subsidiaries, $mm.
  ///
  /// Part of the equity bridge, so the preview has to carry it or it would
  /// disagree with the backend by this much per share on every drag. Zero
  /// for most companies, and defaulted so an older response still parses.
  final double minorityInterest;

  const BaseYearData({
    required this.revenue,
    required this.totalDebt,
    required this.cash,
    required this.shares,
    required this.currentPrice,
    this.minorityInterest = 0,
  });

  factory BaseYearData.fromJson(Map<String, dynamic> json) => BaseYearData(
    revenue: (json['revenue'] as num).toDouble(),
    totalDebt: (json['total_debt'] as num).toDouble(),
    cash: (json['cash'] as num).toDouble(),
    shares: (json['shares'] as num).toDouble(),
    currentPrice: (json['current_price'] as num).toDouble(),
    minorityInterest: (json['minority_interest'] as num?)?.toDouble() ?? 0,
  );
}

/// The inputs that drive the projection. Rates are decimals: 0.06 is 6%.
class DcfAssumptions {
  final double revenueGrowth;
  final double operatingMargin;
  final double taxRate;
  final double daPct;
  /// Capex as a share of revenue in the FIRST projected year - what the
  /// company spends now, not an average of what it used to.
  final double capexPct;

  /// Capex as a share of revenue in the FINAL projected year, and the level
  /// the perpetuity assumes. Null means no fade: [capexPct] is held flat,
  /// which is what this engine did before the fade existed.
  final double? capexTerminalPct;
  final double nwcPct;
  final double wacc;
  final double terminalGrowth;
  final int projectionYears;

  /// Off by default: with the fade off this engine projects one rate held
  /// across every year, exactly as it always has.
  final bool fadeEnabled;

  /// The last year that still grows at the full starting rate.
  final int fadeStartYear;

  /// 'linear' or 'exponential'.
  final String fadePattern;

  /// The shape of the three-phase decline, 'linear' or 'exponential'.
  ///
  /// Linear for every company measured, and the API does not send it, so
  /// this is the backend's own default rather than a choice made here. It
  /// is a field and not a constant because dcf.py has it as one, and a
  /// difference that exists there should be visible here.
  final String growthDeclinePattern;

  // --- The staged shapes the backend adds on top of the flat ones -------
  //
  // Each is null when the backend did not send it, and null means "the flat
  // behaviour this engine always had". That is not a fallback chosen here:
  // it is what dcf.py does with the same field unset, so a response from an
  // older deployment still reproduces.

  /// Year one's own growth rate. Set means the three-phase path replaces
  /// [revenueGrowth] and the fade entirely, as `growth_path` does.
  final double? yearOneGrowth;

  /// The rate held through years two to five. Null with [yearOneGrowth] set
  /// means year one's rate is held instead.
  final double? yearsTwoToFiveGrowth;

  /// The rate tax converges to by the final year. An effective rate is below
  /// the statutory one for reasons that expire, so holding it forever says
  /// none of them do.
  final double? marginalTaxRate;

  /// Depreciation as a share of revenue in the final year. Assets bought in
  /// year three depreciate in year four onward, so a company whose capital
  /// spending is falling still has depreciation rising, and holding it flat
  /// is what made a heavy spender's forecast never turn cash positive.
  final double? daTerminalPct;

  /// The margin the company is assumed to converge to, and the year it gets
  /// there. The API sends neither today; both are here so that the day it
  /// does, this engine is already reading them.
  final double? targetOperatingMargin;
  final int? marginConvergenceYear;

  /// The return on new capital assumed in perpetuity. Growth has to be paid
  /// for: a company growing at g at a return of ROIC reinvests g / ROIC of
  /// its profit, so the terminal cash flow is NOPAT x (1 - g / ROIC) rather
  /// than the last forecast year's free cash flow, which carries whatever
  /// investment that year happened to need.
  ///
  /// Null falls back to the discount rate, which says a mature company earns
  /// exactly its cost of capital and creates no value by growing - the same
  /// default dcf.py takes, and the conservative one.
  final double? terminalRoic;

  /// Whether the perpetuity is built from reinvestment-adjusted profit
  /// rather than the last forecast year's cash flow. See the note where it
  /// is used. On for every DCF the backend builds today.
  final bool terminalReinvestment;

  const DcfAssumptions({
    required this.revenueGrowth,
    required this.operatingMargin,
    required this.taxRate,
    required this.daPct,
    required this.capexPct,
    this.capexTerminalPct,
    required this.nwcPct,
    required this.wacc,
    required this.terminalGrowth,
    this.projectionYears = 5,
    this.fadeEnabled = false,
    this.fadeStartYear = 1,
    this.fadePattern = fadeLinear,
    this.growthDeclinePattern = fadeLinear,
    this.yearOneGrowth,
    this.yearsTwoToFiveGrowth,
    this.marginalTaxRate,
    this.daTerminalPct,
    this.targetOperatingMargin,
    this.marginConvergenceYear,
    this.terminalRoic,
    this.terminalReinvestment = false,
  });

  /// Build from the backend's flat name/value map, which is how the app holds
  /// the assumption set between requests.
  ///
  /// The two patterns and the margin target are named parameters rather
  /// than map keys because the map holds doubles and the patterns are
  /// words. They are not optional detail: both patterns are settable in
  /// the Advanced panel and both are read by this engine, so a caller that
  /// leaves them out previews a straight line while the backend confirms a
  /// curve. `assumption_wiring_test.dart` checks that the app passes them.
  factory DcfAssumptions.fromMap(
    Map<String, double> m, {
    String growthDeclinePattern = fadeLinear,
    String fadePattern = fadeLinear,
    double? targetOperatingMargin,
    int? marginConvergenceYear,
  }) => DcfAssumptions(
    growthDeclinePattern: growthDeclinePattern,
    fadePattern: fadePattern,
    targetOperatingMargin: targetOperatingMargin,
    marginConvergenceYear: marginConvergenceYear,
    revenueGrowth: m['revenue_growth'] ?? 0,
    operatingMargin: m['operating_margin'] ?? 0,
    taxRate: m['tax_rate'] ?? 0,
    daPct: m['da_pct'] ?? 0,
    capexPct: m['capex_pct'] ?? 0,
    // Absent means no fade, which is not the same as an anchor of zero.
    capexTerminalPct: m['capex_terminal_pct'],
    // Absent means the backend sent no staged path, so the flat rate
    // stands. Zero would be a company assumed not to grow at all, which
    // is a different claim.
    yearOneGrowth: m['year_one_growth'],
    yearsTwoToFiveGrowth: m['years_two_to_five_growth'],
    marginalTaxRate: m['marginal_tax_rate'],
    daTerminalPct: m['da_terminal_pct'],
    terminalRoic: m['terminal_roic'],
    // Stated by the backend, not inferred. This used to read the presence
    // of `terminal_roic` as the answer, which held only because every DCF
    // sends both; `assumptions.py` now records the flag itself.
    //
    // Absent still means off, and that is not a fallback but a fact about
    // older responses: a backend that sends no flag is one that built the
    // perpetuity from the last forecast year's cash flow. The frozen
    // November cases in `parity_cases.json` are exactly that, and they
    // reproduce because absence is read this way.
    terminalReinvestment: (m['terminal_reinvestment'] ?? 0) != 0,
    nwcPct: m['nwc_pct'] ?? 0,
    wacc: m['wacc'] ?? 0,
    terminalGrowth: m['terminal_growth'] ?? 0,
    projectionYears:
        (m['projection_years'] ?? kDefaultProjectionYears).round(),
    fadeEnabled: (m['fade_enabled'] ?? 0) != 0,
    fadeStartYear: (m['fade_start_year'] ?? 1).round(),
  );

  DcfAssumptions copyWith(Map<String, double> overrides) =>
      DcfAssumptions.fromMap(
        {...toMap(), ...overrides},
        growthDeclinePattern: growthDeclinePattern,
        fadePattern: fadePattern,
        targetOperatingMargin: targetOperatingMargin,
        marginConvergenceYear: marginConvergenceYear,
      );

  Map<String, double> toMap() => {
    'revenue_growth': revenueGrowth,
    'operating_margin': operatingMargin,
    'tax_rate': taxRate,
    'da_pct': daPct,
    'capex_pct': capexPct,
    // Omitted rather than zeroed when there is no fade, so a round trip
    // through the map cannot turn "hold it flat" into "fade to nothing".
    'capex_terminal_pct': ?capexTerminalPct,
    'year_one_growth': ?yearOneGrowth,
    'years_two_to_five_growth': ?yearsTwoToFiveGrowth,
    'marginal_tax_rate': ?marginalTaxRate,
    'da_terminal_pct': ?daTerminalPct,
    'terminal_roic': ?terminalRoic,
    // Emitted for the same reason `fade_enabled` is: `copyWith` rebuilds
    // from this map, so a flag left out of it is a flag a slider move
    // switches off. Leaving this one out moved the terminal value on the
    // first drag.
    'terminal_reinvestment': terminalReinvestment ? 1 : 0,
    'nwc_pct': nwcPct,
    'wacc': wacc,
    'terminal_growth': terminalGrowth,
    'projection_years': projectionYears.toDouble(),
    'fade_enabled': fadeEnabled ? 1 : 0,
    'fade_start_year': fadeStartYear.toDouble(),
  };
}

/// The forecast horizon, where a payload does not carry its own.
///
/// Ten years for every company: a shorter forecast does not make a model
/// more honest, it moves value into the perpetuity, which is the part
/// nobody can check. It was five when the horizon was a control.
const int kDefaultProjectionYears = 10;

const String fadeLinear = 'linear';
const String fadeExponential = 'exponential';

/// The growth rate used in each projected year, in order.
///
/// Mirrors `growth_path` in dcf.py exactly, because this engine previews what
/// that one will confirm, and two curves that disagree would show the user a
/// figure the backend then quietly corrects.
///
/// With the fade off it is the starting rate repeated. With it on, the rate
/// holds through [DcfAssumptions.fadeStartYear] and then glides to the
/// terminal rate, arriving exactly at the final projected year so the handoff
/// to the perpetuity is seamless.
List<double> growthPath(DcfAssumptions a) {
  final n = a.projectionYears;
  // A staged path replaces the flat rate and the fade both, exactly as it
  // does in dcf.py: the fade is the older shape, and the two are not
  // combined.
  if (a.yearOneGrowth != null) return threePhaseGrowth(a);

  final start = a.revenueGrowth;
  if (!a.fadeEnabled) return List<double>.filled(n, start);

  final terminal = a.terminalGrowth;
  // A fade starting at or after the final year has nowhere to run. Not an
  // error: it is the flat projection, asked for a different way.
  final hold = a.fadeStartYear < 1
      ? 1
      : (a.fadeStartYear > n ? n : a.fadeStartYear);
  final steps = n - hold;
  if (steps <= 0) return List<double>.filled(n, start);

  // The exponential shape is a ratio, so it needs both ends positive to mean
  // anything; where they are not there is no sensible constant factor, and
  // the straight line is used rather than one being invented.
  final exponential =
      a.fadePattern == fadeExponential && start > 0 && terminal > 0;

  final path = List<double>.filled(hold, start, growable: true);
  for (var i = 1; i <= steps; i++) {
    final progress = i / steps;
    path.add(
      exponential
          ? start * math.pow(terminal / start, progress).toDouble()
          : start + (terminal - start) * progress,
    );
  }
  // The final year is the terminal rate exactly: the perpetuity begins from
  // this rate, and a float's width between them is a seam.
  path[path.length - 1] = terminal;
  return path;
}

/// Years two to five run at the second rate; year six begins the decline.
const int holdUntilYear = 5;

/// Year one, then years two to five, then a decline to the terminal rate.
///
/// Mirrors `three_phase_growth` in dcf.py. The decline ends exactly at the
/// final projected year, so the handoff to the perpetuity has no seam.
///
/// A forecast shorter than six years has no decline phase and simply runs
/// out; one shorter than two is year one alone. Neither is the intended
/// shape - the horizon is ten - but a caller may ask for either and gets
/// the sensible truncation rather than an exception.
List<double> threePhaseGrowth(DcfAssumptions a) {
  final n = a.projectionYears;
  final first = a.yearOneGrowth!;
  final held = a.yearsTwoToFiveGrowth ?? first;
  final terminal = a.terminalGrowth;

  final path = <double>[first];
  final holdTo = holdUntilYear < n ? holdUntilYear : n;
  for (var t = 2; t <= holdTo; t++) {
    path.add(held);
  }
  final steps = n - holdUntilYear;
  if (steps > 0) {
    // Exponential is a ratio, so it needs both ends positive to mean
    // anything. Where they are not - a company assumed to shrink, or a
    // terminal rate of nil - there is no constant factor to apply and the
    // straight line is used instead of inventing one.
    final exponential =
        a.growthDeclinePattern == fadeExponential && held > 0 && terminal > 0;
    for (var i = 1; i <= steps; i++) {
      final progress = i / steps;
      path.add(
        exponential
            ? held * math.pow(terminal / held, progress).toDouble()
            : held + (terminal - held) * progress,
      );
    }
    path[path.length - 1] = terminal;
  }
  return path.length > n ? path.sublist(0, n) : path;
}

/// Capital expenditure as a share of revenue, per projected year.
///
/// The twin of the backend's `capex_path`. It has to stay the twin: the
/// preview this engine produces is shown while a slider is being dragged, and
/// any difference between the two becomes a figure the backend then quietly
/// corrects on the next confirmation.
///
/// Year one holds at [DcfAssumptions.capexPct] - the trailing intensity the
/// base year displays - and the remaining years step to
/// [DcfAssumptions.capexTerminalPct], landing on it exactly in the final year
/// so the perpetuity begins from a normalized level.
List<double> capexPath(DcfAssumptions a) {
  final n = a.projectionYears;
  final start = a.capexPct;
  final terminal = a.capexTerminalPct;
  if (terminal == null) return List<double>.filled(n, start);

  // One held year, always - deliberately not fadeStartYear, which belongs to
  // the growth fade. The two fades answer different questions and keep their
  // own shape.
  final steps = n - 1;
  if (steps <= 0) return List<double>.filled(n, start);

  final path = <double>[start];
  for (var i = 1; i <= steps; i++) {
    path.add(start + (terminal - start) * (i / steps));
  }
  // Pinned, for the same reason the growth fade pins its last year.
  path[path.length - 1] = terminal;
  return path;
}

class ProjectionYear {
  final int period;
  final double revenue;

  /// The rate this year actually grew at.
  final double revenueGrowth;
  final double ebit;
  final double tax;
  final double nopat;
  final double da;
  final double capex;

  /// The share of revenue this year's capex actually was.
  final double capexPct;
  final double deltaNwc;
  final double ufcf;
  final double discountFactor;
  final double pvUfcf;

  const ProjectionYear({
    required this.period,
    required this.revenue,
    required this.revenueGrowth,
    required this.ebit,
    required this.tax,
    required this.nopat,
    required this.da,
    required this.capex,
    required this.capexPct,
    required this.deltaNwc,
    required this.ufcf,
    required this.discountFactor,
    required this.pvUfcf,
  });
}

class DcfResult {
  final List<ProjectionYear> years;
  final double pvUfcfSum;
  final double terminalValue;
  final double pvTerminalValue;
  final double enterpriseValue;
  final double equityValue;
  final double intrinsicValuePerShare;
  final double currentPrice;
  final double upsideDownside;
  final double tvPctOfEv;

  const DcfResult({
    required this.years,
    required this.pvUfcfSum,
    required this.terminalValue,
    required this.pvTerminalValue,
    required this.enterpriseValue,
    required this.equityValue,
    required this.intrinsicValuePerShare,
    required this.currentPrice,
    required this.upsideDownside,
    required this.tvPctOfEv,
  });
}

/// Thrown when the inputs make a growth-perpetuity DCF meaningless.
///
/// Only the arithmetic preconditions are checked here. Judgements about
/// whether a *company* suits this model - operating losses, banks - stay in
/// the backend, which is the only place with the filings to decide.
class DcfInputError implements Exception {
  final String message;
  const DcfInputError(this.message);
  @override
  String toString() => message;
}

/// The tax rate each projected year. Mirrors `tax_path` in dcf.py.
///
/// An effective rate is what a company paid, and it is usually below the
/// statutory one for reasons that expire: carry-forwards run out, structures
/// get challenged, profits come home. Carrying it to the terminal year says
/// none of that ever happens.
///
/// Flat where no marginal rate was given, which is what this engine did
/// before the glide existed.
List<double> taxPath(DcfAssumptions a) {
  final n = a.projectionYears;
  final end = a.marginalTaxRate;
  if (end == null) return List<double>.filled(n, a.taxRate);
  if (n <= 1) return [end];
  final start = a.taxRate;
  return [
    for (var t = 0; t < n; t++) start + (end - start) * (t / (n - 1)),
  ];
}

/// The operating margin each projected year. Mirrors `margin_path`.
///
/// Flat unless a target and a year to reach it were both given. Holding the
/// margin from the filings is the right default: it is the one figure in the
/// model that came from the company rather than from a judgement about it.
///
/// The API sends neither field today, so this is flat for every company -
/// but it is here rather than assumed, because the day it is sent is the day
/// a preview would silently stop matching again.
List<double> marginPath(DcfAssumptions a) {
  final n = a.projectionYears;
  final target = a.targetOperatingMargin;
  final byYear = a.marginConvergenceYear;
  if (target == null || byYear == null || byYear == 0) {
    return List<double>.filled(n, a.operatingMargin);
  }
  final start = a.operatingMargin;
  return [
    for (var t = 1; t <= n; t++)
      start + (target - start) * math.min(t / byYear, 1.0),
  ];
}

/// Depreciation as a share of revenue, each projected year. Mirrors
/// `da_path`.
List<double> daPath(DcfAssumptions a) {
  final n = a.projectionYears;
  final end = a.daTerminalPct;
  if (end == null) return List<double>.filled(n, a.daPct);
  if (n <= 1) return [end];
  final start = a.daPct;
  return [
    for (var t = 0; t < n; t++) start + (end - start) * (t / (n - 1)),
  ];
}

/// Run the model. Mirrors `run_dcf` in dcf.py line for line.
DcfResult runDcf(BaseYearData base, DcfAssumptions a) {
  if (a.terminalGrowth >= a.wacc) {
    throw const DcfInputError(
      'Terminal growth must be below WACC for the Gordon growth formula.',
    );
  }
  if (a.projectionYears < 1) {
    throw const DcfInputError('The projection needs at least one year.');
  }
  if (base.shares <= 0) {
    throw const DcfInputError('Share count must be positive.');
  }

  // One rate per projected year; all the same with the fade off.
  final growthByYear = growthPath(a);
  // One capex intensity per projected year; all the same where there is no
  // anchor to fade to.
  final capexByYear = capexPath(a);
  // And one tax rate, one margin and one depreciation share per year, each
  // flat unless the backend sent an end point for it.
  final taxByYear = taxPath(a);
  final marginByYear = marginPath(a);
  final daByYear = daPath(a);

  final years = <ProjectionYear>[];
  var prevRevenue = base.revenue;

  for (var t = 1; t <= a.projectionYears; t++) {
    final revenue = prevRevenue * (1 + growthByYear[t - 1]);
    final ebit = revenue * marginByYear[t - 1];
    final tax = ebit * taxByYear[t - 1];
    final nopat = ebit - tax;
    final da = revenue * daByYear[t - 1];
    final capexPct = capexByYear[t - 1];
    final capex = revenue * capexPct;
    final deltaNwc = (revenue - prevRevenue) * a.nwcPct;
    final ufcf = nopat + da - capex - deltaNwc;
    final discountFactor = 1 / math.pow(1 + a.wacc, t).toDouble();
    final pvUfcf = ufcf * discountFactor;

    years.add(
      ProjectionYear(
        period: t,
        revenue: revenue,
        revenueGrowth: growthByYear[t - 1],
        ebit: ebit,
        tax: tax,
        nopat: nopat,
        da: da,
        capex: capex,
        capexPct: capexPct,
        deltaNwc: deltaNwc,
        ufcf: ufcf,
        discountFactor: discountFactor,
        pvUfcf: pvUfcf,
      ),
    );
    prevRevenue = revenue;
  }

  final pvUfcfSum = years.fold<double>(0, (sum, y) => sum + y.pvUfcf);

  // Growth has to be paid for. A company growing at g with a return of ROIC
  // on new capital reinvests g / ROIC of its profit to do it, so the cash
  // left over is NOPAT x (1 - g / ROIC) - not the last forecast year's free
  // cash flow, which carries whatever investment that year happened to
  // need. ROIC defaults to the discount rate, which says a mature company
  // earns exactly its cost of capital and so creates no value by growing:
  // Damodaran's default, and the conservative one, since any higher ROIC is
  // a claim about a competitive advantage lasting forever.
  //
  // Every DCF the backend builds has this on. It is a field rather than a
  // constant because dcf.py has it as one, and because a response from a
  // deployment that predates it still has to reproduce.
  final double terminalValue;
  if (a.terminalReinvestment) {
    final roic = a.terminalRoic ?? a.wacc;
    final reinvestmentRate = roic == 0 ? 0.0 : a.terminalGrowth / roic;
    terminalValue =
        years.last.nopat *
        (1 + a.terminalGrowth) *
        (1 - reinvestmentRate) /
        (a.wacc - a.terminalGrowth);
  } else {
    terminalValue =
        years.last.ufcf * (1 + a.terminalGrowth) / (a.wacc - a.terminalGrowth);
  }
  final pvTerminalValue = terminalValue * years.last.discountFactor;

  final enterpriseValue = pvUfcfSum + pvTerminalValue;
  // The same bridge the backend uses: minority interest leaves with the
  // debt, because enterprise value counts a partly-owned subsidiary's cash
  // flows in full.
  final equityValue =
      enterpriseValue + base.cash - base.totalDebt - base.minorityInterest;
  final intrinsicValuePerShare = equityValue / base.shares;

  final upsideDownside = base.currentPrice == 0
      ? 0.0
      : (intrinsicValuePerShare - base.currentPrice) / base.currentPrice;
  final tvPctOfEv = enterpriseValue == 0
      ? 0.0
      : pvTerminalValue / enterpriseValue;

  return DcfResult(
    years: years,
    pvUfcfSum: pvUfcfSum,
    terminalValue: terminalValue,
    pvTerminalValue: pvTerminalValue,
    enterpriseValue: enterpriseValue,
    equityValue: equityValue,
    intrinsicValuePerShare: intrinsicValuePerShare,
    currentPrice: base.currentPrice,
    upsideDownside: upsideDownside,
    tvPctOfEv: tvPctOfEv,
  );
}

// ---------------------------------------------------------------------------
// Formatting that has to match Python exactly
// ---------------------------------------------------------------------------

/// Equivalent of Python's `f"{value:,.2f}"`.
String formatMoney(double value) {
  // Rounded first, so an amount smaller than half a cent does not keep a
  // minus sign the printed figure no longer justifies - "-0.00".
  final rounded = fixed(value, 2);
  final negative = rounded.startsWith('-');
  final parts = rounded.replaceFirst('-', '').split('.');
  final digits = parts[0];

  final buffer = StringBuffer();
  for (var i = 0; i < digits.length; i++) {
    if (i > 0 && (digits.length - i) % 3 == 0) buffer.write(',');
    buffer.write(digits[i]);
  }
  return '${negative ? '-' : ''}$buffer.${parts[1]}';
}

/// Equivalent of Python's `f"{value:.2%}"`, less the negative zero that
/// formatting produces on both sides and neither side means.
String formatPercent2(double fraction) => percent(fraction, places: 2);

/// Rebuilds the backend's caveat sentence with locally recomputed figures.
///
/// The wording is duplicated from `analysis.honesty_note()` in Python. That
/// duplication is deliberate - the note must update as the slider moves, and
/// it cannot be re-fetched mid-drag - but it is a drift risk, so a test
/// asserts this reproduces the backend's own string exactly for the
/// un-overridden case.
String buildHonestyNote({
  required double intrinsicValuePerShare,
  required String companyName,
  required double wacc,
  required double terminalGrowth,
  double? equityRiskPremium,
  String? equityRiskPremiumAsOf,
  String? fxClause,
}) {
  // Python does company_name.rstrip('.') to avoid "Apple Inc..".
  final name = companyName.replaceAll(RegExp(r'\.+$'), '');
  final erpText = equityRiskPremium == null
      ? ''
      : ', an equity risk premium of ${formatPercent2(equityRiskPremium)}';

  return '\$${formatMoney(intrinsicValuePerShare)} is the output of these '
      'assumptions, not a fact about $name. It assumes a WACC of '
      '${formatPercent2(wacc)}$erpText, and '
      '${formatPercent2(terminalGrowth)} growth in perpetuity. The equity '
      'risk premium is Damodaran\'s implied premium, computed from what the '
      'S&P 500 costs today against the cash flows it is expected to produce '
      '(${equityRiskPremiumAsOf ?? ''}); a different but defensible premium '
      'moves the figure materially, and the sensitivity table shows by how '
      'much.'
      // Mirrors the backend sentence exactly; the parity test is the guard.
      ' The growth in perpetuity defaults to the lowest of the risk-free '
      'rate, long-run US nominal growth and the discount rate less three '
      'points, and that is as high as it can be set: it can be moved down '
      'but not up.'
      // A converted company's note ends with the exchange rate it rests on.
      // Appended rather than rebuilt: the rate, its date and its basis do
      // not change as a slider moves, so the backend sends the finished
      // sentence and there is only ever one copy of the wording. Empty for
      // a company that reports in the currency it trades in.
      '${fxClause ?? ''}';
}
