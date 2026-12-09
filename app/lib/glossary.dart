/// What every term on the screen means, in words that assume nothing.
///
/// WHY THIS EXISTS
/// ---------------
/// The screen is dense with terms a reader has to already know: WACC,
/// terminal value, beta, the equity risk premium, reinvestment. A model
/// whose vocabulary you cannot read is a model you cannot argue with, and
/// arguing with it is the entire point of this app.
///
/// THREE RULES, and they are what makes an entry here different from a
/// textbook one.
///
/// It is written for somebody who has never studied finance. Not
/// simplified - a simplification that is wrong is worse than the jargon -
/// but said without assuming any of it.
///
/// It says what THIS app does, not what the technique is in general.
/// "Beta measures volatility against the market" is true everywhere and
/// useless here; what a reader wants to know is where this beta came
/// from and what happens when it cannot be measured.
///
/// It carries live values. `{braced}` tokens are filled from the
/// valuation on screen, so the sheet says 9.6% rather than "the discount
/// rate" and cannot go stale against the figure beside it.
///
/// WHAT IS DELIBERATELY NOT HERE
/// -----------------------------
/// No identifiers. A reader never meets `terminal_roic` or `roic.py`; the
/// `source` field records where a claim was checked, for the drift tests
/// and for whoever edits this next, and is never rendered.
///
/// No project history. "This used to be computed two ways and was
/// unified" belongs in a commit message. The entry says what is true now.
library;

import 'formatting.dart';

/// One term, as a reader meets it.
class GlossaryEntry {
  const GlossaryEntry({
    required this.term,
    required this.definition,
    required this.inThisApp,
    this.maths,
    this.seeAlso,
    required this.source,
  });

  /// The name as it appears on screen. The key a caller looks up is the
  /// screen's own label, so a term renamed in the UI and not here fails
  /// the drift test rather than silently losing its explanation.
  final String term;

  /// One or two sentences, for somebody who has never studied finance.
  final String definition;

  /// Two or three sentences: where this app gets it, and what it does
  /// with it. May contain `{braced}` tokens.
  final String inThisApp;

  /// Only where a formula genuinely helps. Most entries have none: a
  /// formula offered to someone who did not ask is another thing to
  /// bounce off.
  final String? maths;

  /// One other entry worth reading next, by its key.
  ///
  /// For terms that sit at different levels of the same idea: capital
  /// expenditure and depreciation are both inputs to reinvestment, and a
  /// reader who looked one up is often after the other. Not a general
  /// cross-reference field - one link, where the next question is
  /// obvious.
  final String? seeAlso;

  /// Where the claim was checked. NEVER SHOWN. It exists so the drift
  /// tests can say which file to read when an entry stops being true.
  final String source;
}

/// Fill `{braced}` tokens from the valuation on screen.
///
/// An unknown token is left as it is rather than blanked: a sentence with
/// a visible `{terminal_roic}` in it is obviously broken and gets fixed,
/// while a sentence with a hole in it reads as finished prose that
/// happens to say nothing.
String fillTokens(String text, Map<String, String> values) {
  return text.replaceAllMapped(RegExp(r'\{(\w+)\}'), (m) {
    final value = values[m.group(1)];
    return value == null || value.isEmpty ? m.group(0)! : value;
  });
}

/// On-screen labels that mean a term filed under another name.
///
/// The screen says "WACC (discount rate)" because the slider has to be
/// identifiable at a glance beside nine others; the glossary files it
/// under its full name because that is what a reader is looking up. An
/// alias keeps both without a second copy of the entry to fall out of
/// step with the first.
///
/// A label here but not in the glossary is a broken tap, so the drift
/// tests resolve every slider label through this map and fail on any that
/// lands nowhere.
const Map<String, String> kGlossaryAliases = {
  'WACC (discount rate)': 'Weighted average cost of capital',
  'Growth, year 1': 'Revenue growth',
  'Growth, years 2–5': 'Revenue growth',
  'Revenue growth (measured)': 'Revenue growth',
  'Revenue growth on the way': 'Revenue growth',
  // Renamed from "Depreciation, year 10" when the forecast stopped being
  // ten years for every company. The old label is kept so a save, a
  // screenshot or a link written against it still resolves.
  //
  // Both of these pointed at "Reinvestment" until a reader tapped them
  // and found an entry that never uses either word: the ⓘ on "Capital
  // expenditure" opened a sheet titled Reinvestment, which is a
  // different idea at a different level. They resolve to their own
  // entries now, and each of those points on to Reinvestment.
  'Depreciation, final year': 'Depreciation',
  'Depreciation, year 10': 'Depreciation',
  'How growth is paid for': 'Reinvestment',
  'Tax rate, long run': 'Marginal tax rate',
  // Renamed from "Terminal value" when the bar it describes got a
  // handle. The screen says what the thing is in the words the rest of
  // the screen uses; the old name is what a reader who has met the term
  // elsewhere will look up, and what any save or link already says.
  'Terminal value': 'Value after the forecast',
  // The horizon slider's own row is labelled "Years", because the heading
  // above it already says which years. On its own it explains nothing, so
  // it resolves to the entry that does.
  'Years': 'Forecast length',
};

/// Entries nothing on screen opens, and why each one is allowed to stay.
///
/// A glossary entry earns its place by being reachable: somewhere in the
/// app a `GlossaryLabel` names it, and a reader who wonders what a word
/// means can tap it. An entry with no label pointing at it is a file in
/// this repository, not documentation - and `Value after the forecast`
/// spent its whole life as one, which is how this list came to exist.
///
/// So anything here is a DEBT, not a category. Each reason says what is
/// actually on screen and what giving it a door would take, because the
/// alternative - "it is internal" - is the sentence that let an entry
/// about the biggest number in the model go unopenable.
///
/// `glossary_reachability_test.dart` holds both ends: an entry that is
/// neither reachable nor named here fails, and so does one named here
/// that turns out to be reachable.
const Map<String, String> kReferenceOnly = {
  // The risk-free rate, the equity risk premium and beta were all here,
  // as one debt rather than three: the response carried `wacc_inputs`
  // and `wacc_build_up` and the app rendered neither, so there was no row
  // to hang a mark on. The build-up panel under the discount-rate slider
  // is that row, and all three came off this list when it was built.
  // Nothing replaced them, which is the point of keeping this comment.
  //
  // Not a missing label: a missing table.
  'Free cash flow': 'What the model values, and there is no row anywhere '
      'to hang it on. The response’s `projection` array is read for the '
      'growth path and nothing else, so the app never renders a cash-flow '
      'table — the figures leave only through the Excel export. A handle '
      'needs that table built first, which is a screen, not a label.',
};

/// The entry for an on-screen label, following an alias if there is one.
GlossaryEntry? glossaryFor(String label) =>
    kGlossary[label] ?? kGlossary[kGlossaryAliases[label] ?? ''];

/// Every term, keyed by the label the screen itself shows.
const Map<String, GlossaryEntry> kGlossary = {
  // --- The headline figures -------------------------------------------
  'Intrinsic value per share': GlossaryEntry(
    term: 'Intrinsic value per share',
    definition: 'What one share is worth, based on the cash the business '
        'is expected to produce.',
    inThisApp: 'It is the output of the assumptions shown beside it, not a '
        'fact about the company. Change any of them and it moves, which is '
        'what the sliders are for.',
    source: 'dcf.py:531',
  ),
  'Market price': GlossaryEntry(
    term: 'Market price',
    definition: 'What a share is changing hands for today.',
    inThisApp: 'Shown beside the estimate for comparison, currently '
        '{current_price}. It is not an input to the forecast, but it is not '
        'absent from the model either: it sets how much of the company is '
        'financed by shares rather than debt, which feeds the discount '
        'rate.',
    source: 'assumptions.py:773-780',
  ),
  'Implied upside / downside': GlossaryEntry(
    term: 'Implied upside / downside',
    definition: 'How far the estimate sits above or below the market price.',
    inThisApp: 'A comparison, not a forecast of where the price will go. It '
        'says what this model thinks, and the market may be right.',
    source: 'dcf.py:537',
  ),

  // --- What the future is discounted at --------------------------------
  'Discount rate': GlossaryEntry(
    term: 'Discount rate',
    definition: 'Money later is worth less than money now, and the discount '
        'rate is how much less.',
    inThisApp: 'One of the assumptions the figure is most sensitive to, '
        'currently {wacc}. Where the forecast is of the whole business it '
        'is built from what this company’s shareholders and lenders each '
        'require, weighted by how much of the company each of them funds; '
        'where the forecast is of dividends alone, the lenders are not in '
        'it and the rate is the cost of equity on its own — what the '
        'shareholders require, and nothing else.',
    source: 'assumptions.py:945-980',
  ),
  'Cost of equity': GlossaryEntry(
    term: 'Cost of equity',
    definition: 'What a company’s shareholders require for holding its '
        'shares rather than something safe — the return that makes the '
        'risk worth taking.',
    inThisApp: 'Built, not looked up: the risk-free rate plus beta times '
        'the equity risk premium. On the dividend path it IS the discount '
        'rate, because a dividend reaches a shareholder and nobody else; '
        'on the cash-flow path it is one of two costs, weighted against '
        'what the lenders charge.',
    maths: 'Risk-free rate + beta × equity risk premium.',
    source: 'assumptions.py:945-980',
  ),
  'Cost of debt': GlossaryEntry(
    term: 'Cost of debt',
    definition: 'The interest rate a company actually pays on what it '
        'owes.',
    inThisApp: 'Measured from the filings — interest expense against '
        'average debt — rather than taken from a credit rating. Counted '
        'after tax, because interest is deductible and so a pound of '
        'interest costs less than a pound.',
    seeAlso: 'Weighted average cost of capital',
    source: 'assumptions.py:860-900',
  ),
  'Weighted average cost of capital': GlossaryEntry(
    term: 'Weighted average cost of capital',
    definition: 'What a company’s money costs, counting both its '
        'shareholders and its lenders. Written WACC almost everywhere, '
        'including on the slider that opens this.',
    inThisApp: 'Currently {wacc}. This is the discount rate the forecast '
        'uses: every future year is divided down by it, so a higher rate '
        'makes distant cash worth less today. Shareholders are weighted '
        'by what the market says their shares are worth and lenders by '
        'what the accounts say is owed; interest is counted after tax, '
        'because interest reduces a tax bill.',
    maths: 'The cost of equity times the share financed by equity, plus '
        'the after-tax cost of debt times the share financed by debt.',
    source: 'assumptions.py:945-980',
  ),
  'Risk-free rate': GlossaryEntry(
    term: 'Risk-free rate',
    definition: 'The return you can get with essentially no risk of not '
        'being paid back. In practice, a government bond.',
    inThisApp: 'The yield on ten-year US government debt, currently '
        '{risk_free_rate}, taken from the Treasury’s own published '
        'curve. If that is unavailable a quoted index for the same length '
        'of bond is used instead, and the valuation says so — the two '
        'normally agree closely, so the note tells you which you are '
        'looking at rather than warning you about it.',
    source: 'public_data.py:212-245; analysis.py:756',
  ),
  'Equity risk premium': GlossaryEntry(
    term: 'Equity risk premium',
    definition: 'The extra return investors expect for owning shares '
        'rather than government debt.',
    inThisApp: 'Currently {equity_risk_premium}, from a published estimate '
        'computed from what the market costs today against the cash it is '
        'expected to produce. It is not measured from this company.',
    source: 'assumptions.py:DAMODARAN_IMPLIED_ERP',
  ),
  'Beta': GlossaryEntry(
    term: 'Beta',
    definition: 'How much a share tends to move when the market as a whole '
        'moves. Above one means it swings further; below one, less.',
    inThisApp: 'Currently {beta}, measured from five years of this '
        'company’s own monthly returns where there is enough history '
        'and the answer lands between 0.10 and 4.00. Outside that, or with '
        'too little history, the average for its industry is used instead '
        'and the valuation says which.',
    source: 'assumptions.py:_capm_inputs',
  ),

  // --- The forecast ----------------------------------------------------
  'Revenue growth': GlossaryEntry(
    term: 'Revenue growth',
    definition: 'How fast sales are assumed to grow.',
    inThisApp: 'Year one uses the latest financial year’s own growth; '
        'years two to five hold the measured trend over the period, which '
        'one unusual year cannot swing.',
    source: 'assumptions.py:1679-1690',
  ),
  'Operating margin': GlossaryEntry(
    term: 'Operating margin',
    definition: 'What share of sales is left as profit from the day-to-day '
        'business, before interest and tax are taken out.',
    inThisApp: 'Currently {operating_margin}, held at the latest year’s '
        'own margin. Where it has been moving steadily the valuation says '
        'so, because holding it flat is then an assumption rather than an '
        'observation.',
    source: 'assumptions.py:MARGIN_TREND_DISCLOSE',
  ),
  'Marginal tax rate': GlossaryEntry(
    term: 'Marginal tax rate',
    definition: 'The rate a company is assumed to pay on its profits in '
        'the long run.',
    inThisApp: 'The forecast starts from what this company actually paid, '
        'taken as the middle value across the profitable years available, '
        'and moves towards a flat long-run rate by the end of the '
        'forecast. Where no year was taxed, a standard rate stands in.',
    source: 'assumptions.py:FALLBACK_TAX_RATE, 1781-1800',
  ),
  'Forecast length': GlossaryEntry(
    term: 'Forecast length',
    definition: 'How many years are forecast in detail before the long-run '
        'assumption takes over.',
    inThisApp: '{projection_years} years. It can be lengthened to twenty but '
        'not shortened below ten: a shorter forecast does not simplify the '
        'model, it just moves more of the answer into the part nobody can '
        'check. Lengthening usually raises the figure, because more years '
        'of growth are counted first.',
    source: 'assumptions.py:1671-1690',
  ),
  'Capital expenditure': GlossaryEntry(
    term: 'Capital expenditure',
    definition: 'Money spent on long-lived things: factories, equipment, '
        'buildings, fleets. Not the cost of running them — the cost of '
        'having them in the first place.',
    inThisApp: 'Set as a share of revenue. Year one starts from the middle '
        'of the years on file, and you can let it settle at a different '
        'share by the final year — lighter as a company stops building '
        'out, heavier if it is still laying track.',
    seeAlso: 'Reinvestment',
    source: 'assumption_sliders.dart; assumptions.py:17',
  ),
  'Depreciation': GlossaryEntry(
    term: 'Depreciation',
    definition: 'The accounting charge that spreads the cost of a '
        'long-lived asset over the years it is used, rather than counting '
        'all of it in the year it was bought. It is not money leaving the '
        'business — the money left when the asset was paid for.',
    inThisApp: 'A growing company spends more on new assets than it writes '
        'off on old ones, so the write-off is allowed to rise toward '
        'capital expenditure WITHOUT reaching it. You set where it lands '
        'in the final year of the forecast; the gap still open then is '
        'real money going into growth rather than into keeping the lights '
        'on.',
    seeAlso: 'Reinvestment',
    source: 'assumption_sliders.dart',
  ),
  'Reinvestment': GlossaryEntry(
    term: 'Reinvestment',
    definition: 'Growth has to be paid for. Selling more means buying '
        'more of what it takes to sell.',
    inThisApp: 'What the company spends on equipment and stock is '
        'subtracted before anything counts as available to investors, so '
        'faster growth costs more and shows up as less cash, not more.',
    source: 'reinvestment.py',
  ),
  'Free cash flow': GlossaryEntry(
    term: 'Free cash flow',
    definition: 'The cash a business has left after paying for everything '
        'it needs to keep running and growing.',
    inThisApp: 'This is what the model values: profit after tax, with '
        'depreciation added back because it is not a payment, less what is '
        'spent on equipment and tied up in day-to-day running.',
    source: 'dcf.py:440-460',
  ),
  'Fade': GlossaryEntry(
    term: 'Fade',
    definition: 'No company grows at the same rate forever. The forecast '
        'glides from the near-term rate down to the long-run one rather '
        'than dropping in one step, and the shape of that glide is '
        'whether it gives way evenly or steeply at first.',
    inThisApp: 'Growth holds for years two to five, then declines to the '
        'long-run rate by the end of the forecast — year '
        '{projection_years} here. You can choose whether that decline is in '
        'equal steps or steeper at first.',
    source: 'dcf.py:growth_path',
  ),

  // --- Beyond the forecast ---------------------------------------------
  // Filed under the words the screen shows, not the words a textbook
  // uses: the bar this explains is captioned "Value after the forecast",
  // because the caveat and the refusal beside it stopped saying "terminal
  // value" and "enterprise value" to readers on purpose. "Terminal
  // value" is an alias, so looking up the term still works.
  'Value after the forecast': GlossaryEntry(
    term: 'Value after the forecast',
    definition: 'What the company is worth beyond the last forecast year, '
        'in a single lump — because a company does not stop when the '
        'forecast does. Its textbook name is terminal value.',
    inThisApp: 'It is often most of the answer, so the app shows what share '
        'of the total it accounts for, currently {tv_share}. Once it passes '
        'the whole company’s worth the forecast years are contributing '
        'less than nothing, and the figure is shown with a warning saying '
        'so; past about one and a half times, or where the company comes '
        'out worth nothing at all, no figure is reported.',
    source: 'dcf.py:486; analysis.py:1249, 1272',
  ),
  'Terminal growth': GlossaryEntry(
    term: 'Terminal growth',
    definition: 'The rate a company is assumed to grow at forever, once the '
        'forecast ends.',
    inThisApp: 'Currently {terminal_growth}, held below three separate '
        'ceilings, whichever bites first. Nothing outgrows the whole '
        'economy forever, so it is capped at the long-run growth rate and '
        'at the safe rate of return; it is also held at least three '
        'percentage points below the discount rate, because the arithmetic '
        'turns violent as the two approach each other.',
    source: 'assumptions.py:175-192',
  ),
  'Return on capital, long run': GlossaryEntry(
    term: 'Return on capital, long run',
    definition: 'What the company is assumed to earn on each new dollar it '
        'invests, once it has settled into maturity.',
    inThisApp: 'Currently {terminal_roic}, which starts from the return the '
        'company earns today — the same figure shown beside the '
        'valuation — and moves roughly halfway towards what its '
        'capital costs, on the view that competition takes about half of '
        'any advantage. It is never set below the cost of capital, since '
        'that would assume the company destroys value by growing, and it is '
        'capped above, because a very high return sustained forever is a '
        'claim that an advantage never erodes.',
    source: 'assumptions.py:1833, 1662-1684',
  ),
  'Return on invested capital': GlossaryEntry(
    term: 'Return on invested capital',
    definition: 'How much profit a business earns on the money tied up in '
        'it. A company that earns above its cost of capital creates value '
        'with every pound it puts in; one that earns below destroys it.',
    inThisApp: 'Measured from what the business owns and uses, with cash '
        'and money owed to suppliers excluded, and taken as the middle '
        'value across the years available so one bad year cannot decide '
        'it. The same figure sets the starting point for the long-run '
        'return the valuation assumes.',
    source: 'roic.py:26-28, 162; assumptions.py:750-756',
  ),
  'Sensitivity': GlossaryEntry(
    term: 'Sensitivity',
    definition: 'How far the answer swings when you change the two '
        'assumptions it leans on hardest — which is to say how sensitive '
        'the figure is to being wrong about them.',
    inThisApp: 'The grid re-runs the whole model at each pair of discount '
        'rate and long-run growth. The spread across it is the honest '
        'width of the estimate; the single figure above is one cell of it.',
    source: 'dcf.py:567-600',
  ),

  'Multiples': GlossaryEntry(
    term: 'Multiples',
    definition: 'A price expressed as a number of times something else '
        '— profit, sales, or what the company owns.',
    inThisApp: 'Shown beside the median of a peer group, as information '
        'rather than as a valuation. A multiple says what the market is '
        'paying for similar companies today; it carries whatever the '
        'market is getting wrong about the whole group, so no figure here '
        'is drawn from it.',
    source: 'relative.py',
  ),

  // --- Companies valued on their dividends -----------------------------
  'Discounted cash flow': GlossaryEntry(
    term: 'Discounted cash flow',
    definition: 'Valuing a company on the cash the business itself is '
        'expected to produce, counting cash that arrives later as worth '
        'less than cash that arrives now.',
    inThisApp: 'This company was valued with it, as is every company '
        'except the banks and insurers the dividend model covers. It '
        'forecasts '
        '{projection_years} years of cash, reduces each year by {wacc} for '
        'every year of waiting, adds what the years after the forecast are '
        'worth, and takes off the debt to leave what one share is worth.',
    source: 'dcf.py:453-531',
  ),
  'Dividend discount model': GlossaryEntry(
    term: 'Dividend discount model',
    definition: 'Valuing a company on the dividends it pays rather than the '
        'cash the business produces.',
    inThisApp: 'Banks and insurers are valued with it. For them the usual '
        'approach doesn’t work well: borrowing is the raw material of the '
        'business rather than a way of financing it, so the cash left over '
        'after investment does not mean what it means elsewhere.',
    source: 'ddm.py',
  ),

  // --- Companies that are not yet profitable ---------------------------
  'Years to profitability': GlossaryEntry(
    term: 'Years to profitability',
    definition: 'How long until the company is assumed to start making an '
        'operating profit.',
    inThisApp: 'Currently {years_to_profitability} years. The losses along '
        'the way are subtracted, not ignored: the cash burned getting there '
        'is a real cost to anyone owning the shares now.',
    source: 'speculative.py:THE PATH',
  ),
  'Target operating margin': GlossaryEntry(
    term: 'Target operating margin',
    definition: 'The margin the company is assumed to reach, and then keep.',
    inThisApp: 'Currently {target_operating_margin}. The margin moves '
        'towards it in a straight line over the years to profitability, '
        'rather than arriving all at once.',
    source: 'speculative.py:THE PATH',
  ),
  'Forecast after profitability': GlossaryEntry(
    term: 'Forecast after profitability',
    definition: 'How many years the company is forecast like any other, '
        'after it reaches its target margin and before the long-run '
        'assumption takes over.',
    inThisApp: '{projection_years} years, on top of the '
        '{years_to_profitability} spent getting there. For a company that '
        'reaches profitability quickly this changes the figure a great '
        'deal; for one burning cash for years it barely moves it.',
    source: 'speculative.py:212-222; speculative_assumptions.py:281-292',
  ),
  'Growth in the long run': GlossaryEntry(
    term: 'Growth in the long run',
    definition: 'Whether growing after the whole forecast has ended makes '
        'the company worth more.',
    inThisApp: 'For a company that is not yet profitable, it does not. '
        'Beyond the forecast the company is assumed to earn exactly what '
        'its capital costs, so growth there pays for itself and adds '
        'nothing. For an established company the app estimates a long-run '
        'return that can sit above that cost; here it does not, because a '
        'company that has never earned a profit gives no basis for claiming '
        'it will earn more than its capital costs forever.',
    source: 'speculative.py:212-222; dcf.py:471-477',
  ),
  'Speculative discount rate': GlossaryEntry(
    term: 'Speculative discount rate',
    definition: 'Money later is worth less than money now, and the discount '
        'rate is how much less.',
    inThisApp: 'Held to a minimum of {speculative_wacc_floor} however the '
        'build-up comes out, because a business with no profits yet is a '
        'riskier thing to value than one with a record.',
    source: 'speculative_assumptions.py:55, 273-277',
  ),
};

/// The discount-rate floor for a company that has never been profitable.
///
/// A copy of `MIN_SPECULATIVE_WACC` in `speculative_assumptions.py:55`,
/// which is the authority. It is duplicated here because the figure is a
/// rule rather than a result: it never appears in an assumption the
/// response carries, so there is nothing for the client to read it from.
/// Both sides are pinned by a test, so changing one and not the other
/// fails rather than quietly showing the wrong number.
const double kSpeculativeWaccFloor = 0.10;

/// The live figures an entry's `{tokens}` are filled from.
///
/// ONE BUILDER FOR EVERY SCREEN, because there are three that show these
/// marks - the valuation, the speculative estimate and the hypothetical -
/// and three copies of this formatting would be three chances for a sheet
/// to quote 9.56% beside a figure reading 9.6%.
///
/// [assumptions] is keyed by the backend's own assumption names, so a
/// value renamed upstream yields an empty string here and the token
/// survives visibly rather than the sentence quietly losing its number.
Map<String, String> glossaryValuesFor(
  Map<String, double?> assumptions, {
  double? currentPrice,
  double? tvShare,
}) {
  String pct(double? v) => v == null ? '' : percent(v);
  String years(double? v) => v == null ? '' : v.round().toString();
  double? at(String name) => assumptions[name];

  return {
    // The dividend model calls the same thing `cost_of_equity`, and
    // its slider now opens the `Discount rate` entry - which quotes
    // this token. Without the fallback that reader is shown a literal
    // {wacc}.
    'wacc': pct(at('wacc') ?? at('cost_of_equity')),
    'risk_free_rate': pct(at('risk_free_rate')),
    'equity_risk_premium': pct(at('equity_risk_premium')),
    'beta': (at('beta') ?? 0) == 0 ? '' : at('beta')!.toStringAsFixed(2),
    'operating_margin': pct(at('operating_margin')),
    'terminal_growth': pct(at('terminal_growth')),
    'terminal_roic': pct(at('terminal_roic')),
    'projection_years': years(at('projection_years')),
    'years_to_profitability': years(at('years_to_profitability')),
    'target_operating_margin': pct(at('target_operating_margin')),
    // A RULE, NOT A FIGURE FROM THE RESPONSE, and the only token here
    // that is. The floor is the backend's and never travels in an
    // assumption, so there is nothing to read it off; the alternative
    // was an entry that said "held to a minimum of {...}" to every
    // reader who opened it. Pinned on both sides - see the Dart test
    // beside the constant and `test_speculative_floor_pin.py`.
    'speculative_wacc_floor': percent(kSpeculativeWaccFloor, places: 0),
    'current_price': currentPrice == null
        ? ''
        : currencySymbol('USD') + fixed(currentPrice, 2),
    'tv_share': pct(tvShare),
  };
}
