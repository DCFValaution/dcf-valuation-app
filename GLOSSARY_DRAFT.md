# Glossary / tap-to-explain — draft 3, as built

**Status: built and live.** `glossary.dart` holds the entries,
`glossary_sheet.dart` the sheet and the tappable label, and
`glossary_drift_test.dart` the four checks that keep this file honest.
This document is the wording record; the code is the source of truth, and
where the two disagree the drift tests fail.

**What changed since draft 2**, all of it approved in review:

| Entry | Change |
| --- | --- |
| Return on invested capital | the unification landed, so the conditional sentence is now fixed text |
| Return on capital, long run | names where the starting figure comes from; restores "never set below the cost of capital" |
| Terminal value | the refusal speaks in multiples, not percentages: above the whole company's worth it is shown with a warning, past about one and a half times no figure is reported |
| Risk-free rate | says which of the two sources produced the number |
| Terminal growth | names the three-point margin |
| Fade | "by year ten" became the forecast's own length, now that it can be changed |
| Speculative discount rate | the minimum is a token rather than a vague "higher" |
| **Forecast length** | new: the control, lengthen-only, 10–20 |
| **Forecast after profitability** | new: the speculative control |
| **Growth in the long run** | new: growth after the WHOLE forecast adds nothing for a speculative company, because the long-run return is set equal to its cost |
| **Multiples**, **Marginal tax rate** | new, because a heading and a slider named them and nothing explained them |

**One correction to the review itself.** "The middle value of the last
three years" was asked for and is not what the code does: the median runs
over the window the rest of the app uses for its ratios, which varies by
company. The entry says "the middle value across the years available".

**Five definitions reworded after reading them on a phone**, which is
where the awkward ones show. Each was approved in review:

| Entry | Now reads |
| --- | --- |
| Intrinsic value per share | "What one share is worth, based on the cash the business is expected to produce." (was "What this model works out one share is worth, from...") |
| Forecast after profitability | "How many years the company is forecast like any other, after it reaches its target margin and before the long-run assumption takes over." |
| Reinvestment | "Growth has to be paid for. Selling more means buying more of what it takes to sell." (was "...cannot sell more without buying more of what it sells with") |
| Sensitivity | "How far the answer moves when you change the two assumptions it leans on hardest." (was "...when the two assumptions it leans on hardest are changed") |
| Operating margin | "...before interest and tax are taken out." |

**And a defect the four checks could not see.** `GlossaryValues` was
provided inside the headline card, so every mark below it - the sliders,
the Advanced panel, the sensitivity heading - opened a sheet reading
"Currently {terminal_roic}" rather than a figure. The scope now sits
above the whole result, and the speculative and hypothetical screens
carry their own, because a pushed route does not inherit the one that
pushed it. `glossary_values_test.dart` opens the real marks on the real
screens and fails on a literal brace.

**How to read an entry.** Each one carries four fields. Only the first three
are ever shown to a reader:

| Field | Shown? | Rule |
| --- | --- | --- |
| Definition | yes | 1–2 sentences, for someone who has never studied finance |
| In this app | yes | 2–3 sentences, how Intrinsic gets or uses it |
| The maths | yes, optional | only where a formula genuinely helps; omitted on most entries |
| `source` | **never** | the file this was checked against, for the drift tests and code comments |

`{braced}` tokens are filled from the valuation on screen, so the sheet shows
what this company actually used rather than a figure that goes stale.

---

## 1. Corrections since draft 1

Four claims in draft 1 were wrong. All four are corrected below.

| Claim in draft 1 | Actually |
| --- | --- |
| "Market price is never an input to the valuation" | **False.** Price sets the equity weight in the cost of capital, and the debt-to-equity the industry beta is relevered on. Price feeds the discount rate through two separate paths. |
| "if the price source gives nothing, every other figure is unaffected" | **False**, for the same reason — losing the price changes the weights. |
| "cap-weighted industry betas" | **False.** They are Damodaran's own published averages across the firms in an industry; the table carries a firm count, not weights. |
| Marginal tax rate "falls back to 21% when no taxed year exists" | **Misattributed.** 21% is the fallback for the *effective* rate. The long-run marginal target is a flat **25%**, and it does not fall back. |

**Two further things the audit turned up**, neither a wording problem:

1. **The terminal-return floor can be overridden by its own cap.** The rule
   floors the long-run return at the cost of capital so growth can never
   destroy value, then caps it at 25%. Applied in that order, a company whose
   cost of capital exceeded 25% would end up below it. Not reachable today —
   measured beta is capped at 4.0, which puts the build-up's ceiling near 22%,
   and the slider stops at 20% — so this is an ordering latent in the code,
   not a live defect. Worth a line in the code, not in the glossary.
2. **Every other "never"/"only"/"always" in draft 1 checked out**, including
   that the diagnostic return on capital has no cell in the workbook, that
   Blume's adjustment is deliberately not applied on top of an industry
   average, and that a bank or insurer is discounted at its cost of equity
   outright.

---

## 2. The terms

### 2.1 The headline figures

**Intrinsic value per share**
What one share is worth based on the cash the business itself is expected to
produce, rather than on what the market happens to be paying for it today.
*In this app:* each future year's cash is converted into what it is worth
today and added up. Debt is taken off, cash on hand is added, and what is left
is divided between the shares.
`source: dcf.py:486-491`

**Discounted cash flow**
A way of valuing a company from the cash it is expected to generate, converted
into today's money — because a dollar arriving in ten years is worth less than
a dollar now.
*In this app:* the standard method here. Banks and insurers are valued on
their dividends instead, and companies that are not yet profitable get a
separate, explicitly speculative estimate.
`source: dcf.py, relative.py:21-22`

**Market price**
What one share currently trades at.
*In this app:* it is the comparison the valuation is set against, and it also
feeds the cost of capital — the company's market value decides how much of its
funding counts as shareholders' money. So the price is not an input to the cash
forecast, but it is not outside the model either.
`source: assumptions.py:757-769`

**Implied upside / downside**
How far the market price sits below or above this valuation, as a percentage.
A positive number means the valuation is higher than the price.
*In this app:* it is left blank, not shown as zero, when no price is available.
`source: dcf.py:496-498`

**Enterprise value**
What the whole business is worth to everyone with a claim on it — shareholders
and lenders together — before working out who gets what.
*In this app:* the forecast years and the value of everything beyond them,
both in today's money, added together.
`source: dcf.py:486`

**Net debt**
What a company owes, less the cash it already holds. It is the borrowing that
would really have to be settled.
*In this app:* getting from the whole business to the shareholders' share
means adding cash and taking off debt. Any stake in a subsidiary owned by
someone else comes off too, since that is not the shareholders' either.
`source: dcf.py:488-490`

**Share count**
The number of shares the company's value is divided between.
*In this app:* the last step — the shareholders' share of the business,
divided by this.
`source: dcf.py:491`

### 2.2 What the future is discounted at

**Discount rate**
The yearly rate used to shrink future money down to what it is worth today. A
higher rate means future cash counts for less, so the company is worth less.
*In this app:* {discount_rate_label} for this company, currently
{discount_rate}. Everything in the forecast is discounted at it, and it is the
single assumption the answer is most sensitive to.
`source: assumption_sliders.dart:206-212, 317-318`

**Weighted average cost of capital**
A company is funded partly by shareholders and partly by lenders, and the two
want different returns. This blends them, in proportion to how much of each
the company uses.
*In this app:* the shareholders' required return comes from the build-up
below; the lenders' is what the company actually pays on its borrowings. The
blend is currently {wacc}.
*The maths:* share of equity × cost of equity, plus share of debt × cost of
debt after tax.
`source: assumptions.py:887-896`

**Cost of equity**
The return shareholders need in order to be compensated for the risk of owning
the shares rather than something safe.
*In this app:* built up from a safe rate, plus the extra investors demand for
owning shares at all, scaled by how volatile this particular share is. For a
bank or insurer this is the discount rate on its own, with no borrowing
blended in.
`source: assumptions.py:892, 909; ddm.py:116`

**Cost of debt**
The interest rate a company actually pays on the money it has borrowed.
*In this app:* taken from what it has really been charged — interest paid
against the debt it carried — rather than estimated from a credit rating. The
middle year of those available is used, so one refinancing cannot set it.
`source: assumptions.py:893, 912-917`

**Risk-free rate**
The return you can get with essentially no risk of not being paid back. In
practice, a government bond.
*In this app:* the yield on ten-year US government debt, taken from the
Treasury's own published curve, currently {risk_free_rate}. If that is
unavailable it falls back to a quoted index for the same length of bond.
`source: market_data.py:2917-2932`

**Equity risk premium**
The extra yearly return investors expect for owning shares instead of
government bonds. It is the price of taking stock-market risk.
*In this app:* currently {equity_risk_premium}, taken from what share prices
themselves imply rather than from an average of the past. It is dated, and
flagged in the app once it gets old.
`source: assumptions.py:263-298`

**Beta**
How much a share tends to move when the market as a whole moves. Above 1 means
it swings more than the market; below 1, less.
*In this app:* {beta} for this company. Where its own measured figure cannot
be trusted — too few observations, or too noisy — the typical figure for its
industry is used instead.
`source: assumptions.py:375-388, 831`

**Blume adjustment**
A correction that nudges a measured beta toward 1, because companies' betas
tend to drift toward the market average as they mature.
*In this app:* applied to a company's own measured beta, two-thirds the
measured figure and one-third the market's 1.0. It is deliberately not applied
to an industry figure, which is an average and so has already been pulled
toward the middle.
`source: assumptions.py:384-388, 775-778`

**Industry beta**
When a company's own volatility cannot be measured reliably, the typical
figure for its industry stands in.
*In this app:* the published average for the industry, which strips out the
effect of each company's borrowing, then puts this company's own borrowing
back in. It is an average across the firms in that industry, not weighted by
their size, and the app records how many firms it covers.
`source: assumptions.py:772-787; industry_beta_data.py:8-14`

### 2.3 The forecast

**Revenue growth**
How fast sales are expected to grow each year. It is the assumption the whole
forecast is built on.
*In this app:* three separate controls, because they are three different
claims. **Year 1** is what the company just did — close to a fact. **Years
2–5** is a judgement about the next four years. **Revenue growth (measured)**
is the three-year trend from the filings that the years 2–5 figure is derived
from; move it and the derived figure follows.
`source: assumption_sliders.dart:133-175`

**Operating margin**
The share of each dollar of sales left as profit after the costs of running
the business, before interest and tax.
*In this app:* read from four years of filings. If the margin has moved
steadily one way, or the latest year sits within the range of the earlier
ones, the latest year is used. Only when one year breaks the pattern does the
app fall back to the middle year, so a single exceptional charge cannot set the
forecast.
`source: assumptions.py:479-503, 656-686, 1154-1168`

**Marginal tax rate**
The tax rate that applies to the next dollar of profit, as opposed to the
average rate a company has actually been paying.
*In this app:* the effective rate a company pays today is moved toward a flat
25% by the end of the forecast. What it pays now is what it paid; the reasons
it sits below the full rate — past losses, timing, one-off reliefs — generally
expire.
`source: assumptions.py:441, 1653-1659`

**Capital expenditure**
Money spent on long-lived things: factories, equipment, buildings, fleets.
*In this app:* taken as a share of revenue, from the middle of the years
available, and allowed to settle at a different level by the end of the
forecast.
`source: assumption_sliders.dart:198-200; assumptions.py:17`

**Depreciation**
The accounting charge that spreads the cost of a long-lived asset across the
years it is actually used, rather than charging it all at once.
*In this app:* a company that is still growing spends more on new assets than
it writes off on old ones. The app lets the write-off rise toward the spending
without reaching it, and the gap that remains is real money leaving the
business.
`source: assumption_sliders.dart:254-260`

**Reinvestment**
What a company spends on growing, over and above replacing what wears out.
Growth has to be paid for.
*In this app:* it is the gap between what the company spends on assets and
what it writes off. The app does not let that gap close to nothing, because a
company that grows while investing nothing is not a business anyone can point
to.
`source: reinvestment.py:1-22`

**Sales-to-capital**
Another way of working out what growth costs: instead of a share of revenue,
investment is a share of the *increase* in revenue. A company that stops
growing then stops investing extra.
*In this app:* one of two rules you can choose in the advanced panel. Spending
as a share of revenue is the default.
`source: advanced_panel.dart:407-444; api.py:508-512`

**Working capital**
The short-term money tied up in day-to-day trading: stock on the shelves and
money owed by customers, less money owed to suppliers.
*In this app:* growing companies tie up more of it, and that is cash leaving
the business. The app measures how much extra each dollar of new revenue has
historically absorbed.
`source: assumptions.py:18, 476; plain_language.py:196-197`

**Free cash flow**
The cash left after a company has paid its running costs, its tax and its
investment — the cash genuinely available to the people who funded it.
*In this app:* this is what gets discounted. It is measured before interest,
so it belongs to lenders and shareholders together.
`source: dcf.py:486`

**Fade**
No company grows at the same rate forever. The forecast slides from the
near-term rate down to the long-run one rather than dropping in one step.
*In this app:* growth holds for years two to five, then declines to the
long-run rate by year ten. You can choose whether that decline is in equal
steps or steeper at first.
`source: assumption_sliders.dart:150-152; advanced_panel.dart:281-287`

### 2.4 Beyond the forecast

**Terminal value**
The value of everything after the last forecast year, in a single lump —
because a company does not stop at year ten.
*In this app:* it is often most of the answer, so the app shows what share of
the total it accounts for, currently {tv_share}. When that share gets high
enough that the forecast is barely contributing, the app refuses to show a
figure at all.
`source: dcf.py:486, 499`

**Terminal growth**
The rate a company is assumed to grow at forever, once the forecast ends.
*In this app:* {terminal_growth}, held below three separate ceilings and
whichever bites first wins. Nothing can outgrow the whole economy forever, so
it is capped at the long-run growth rate and at the safe rate of return; it is
also held a clear margin below the discount rate, because the arithmetic turns
violent as the two approach each other.
`source: assumptions.py:106-175`

**Perpetuity**
The arithmetic for valuing a stream of cash that goes on forever and grows at
a steady rate.
*In this app:* it divides by the discount rate minus the growth rate, which is
why those two must never meet. As the gap narrows, the answer runs away; at
zero it is meaningless.
`source: assumption_sliders.dart:216-217; assumptions.py:140-144`

**Return on capital, long run**
What the company is assumed to earn on each new dollar it invests, once it has
settled into maturity.
*In this app:* {terminal_roic}, derived from what the company earns now rather
than assumed. It is set roughly midway between today's return and the
company's cost of capital, on the view that competition takes about half of
any advantage, and it is capped — a very high return sustained forever is a
claim that an advantage never erodes.
`source: assumptions.py:1662-1684, 445`

**Terminal reinvestment**
Growth after the forecast still has to be paid for. A company cannot grow
forever without buying anything.
*In this app:* the long-run cash flow is not just the last forecast year
carried on. The company is assumed to hold back enough profit to fund its
growth, and only what is left over counts as available to investors. The faster
it grows, or the less it earns on what it invests, the more it has to hold back.
*The maths:* the share of profit reinvested is the growth rate divided by the
long-run return on capital.
`source: dcf.py:465-480; assumptions.py:1755-1756`

### 2.5 Alongside the valuation

**Return on invested capital**
How much profit a business earns on the money tied up in it. Set against what
that money costs, it says whether the business creates value or destroys it.
*In this app:* measured from what the business owns and uses, with cash and
money owed to suppliers excluded, and taken as the middle of three years so one
bad year cannot decide it. {roic_model_sentence}
`source: roic.py:1-29, 96-113, 162`

> **This entry depends on the pending model decision.** With the unification
> you approved, `{roic_model_sentence}` reads: *"The same figure sets the
> starting point for the long-run return the valuation assumes."* Without it,
> the two figures are computed differently and the sentence has to say so.
> Draft 2 assumes the unification lands.

**Sensitivity**
How much the answer moves when an assumption moves. It shows which assumptions
actually matter and which barely register.
*In this app:* a grid of discount rate against long-run growth. A combination
the model cannot value is left blank rather than shown as zero.
`source: valuation_api.dart:822-831, 878`

### 2.6 Comparing against other companies

**Multiple**
A shortcut valuation: a company's price divided by some measure of its size,
compared against what other companies trade at.
*In this app:* a multiple is left out rather than fudged where it has no
meaning — no price-to-earnings for a company with no earnings.
`source: relative.py:16-26, 54`

**Price/earnings** — the share price divided by profit per share. The rough
number of years of current profit you are paying for.
`source: relative.py:16`

**EV/EBITDA** — the whole business, including its debt, against its profit
before interest, tax and the write-off of its assets. Useful when comparing
companies that carry very different amounts of debt.
`source: relative.py:17`

**Price/sales** — price against revenue. Used where profits are too small or
too erratic for earnings to mean much.
`source: relative.py:21-22`

**Price/book** — price against the accounting value of what a company owns
less what it owes. For a bank this is the standard comparison, because its
assets are mostly financial and carried close to their value.
`source: relative.py:54`

**Peer median**
The middle value among the comparable companies, which one unusual company
cannot drag around.
*In this app:* the peers are chosen for you and you can change them, and the
app will show why each was picked.
`source: relative_view.dart:556-640`

### 2.7 Companies valued on their dividends

**Dividend discount model**
Valuing a company by the dividends it is expected to pay out, rather than by
the cash the business generates.
*In this app:* used for banks and insurers, where borrowing is the raw
material of the business rather than a way of funding it, so the usual cash
measure means nothing. The app says why it chose this route.
`source: ddm.py:2; relative.py:21-22`

**Dividend growth** — how fast the dividend is assumed to grow through the
first, faster stage.
`source: assumption_sliders.dart:300-302`

**Growth stage** — how many years that faster stage lasts before settling to
the permanent rate.
`source: assumption_sliders.dart:308-309`

**Dividend yield** — the yearly dividend as a percentage of the share price;
what you would earn from dividends alone if the price never moved.

**Payout ratio** — the share of profit handed to shareholders rather than kept
in the business. A high one leaves less to fund growth; above 100% a company is
paying out more than it earns.

**Return on equity** — profit as a percentage of the shareholders' own money
in the business. For a bank it is the headline measure of how hard that money
is working.

*A figure the app could not work out is left off this card rather than shown
as zero.*
`source: main.dart:2836-2844`

### 2.8 Companies that are not yet profitable

**Years to profitability** — how long until the company is assumed to start
making an operating profit.
`source: assumption_sliders.dart:342-343`

**Target operating margin** — the margin it is assumed to reach, and then keep.
`source: assumption_sliders.dart:351-353`

**Revenue growth on the way** — how fast sales grow over that period.
`source: assumption_sliders.dart:359-366`

**Discount rate (here)** — held to a higher minimum than for an established
company, because a business with no profits yet is a riskier thing to value.
`source: assumption_sliders.dart:367-374`

---

## 3. Design (approved, with the two additions)

Unchanged from draft 1: a bottom sheet on both Android and web; a single
`glossary.dart` keyed by the assumption name already used in the code rather
than by display label; the three drift tests.

**Icons go on:** each stat eyebrow on the result screen, each slider label,
each multiple's label in the relative tab, **the Worth-knowing return-on-capital
line**, and **the sensitivity table heading**. Not on words inside prose.

**Two things this revision adds to the entry shape:**

1. **`source` is a field, not body text.** It never renders. The drift tests
   read it, and it is what a code comment points at, so whoever changes a
   derivation meets the claim that describes it.
2. **`{braced}` tokens** are filled from the valuation on screen. This is what
   keeps the sheet from going stale: no rate, premium or date is written into
   the text. A token with nothing behind it drops the sentence containing it
   rather than rendering a blank — which needs a fourth drift test: **every
   token used in an entry must be one the result screen can actually supply.**

   *Corrected after it shipped:* `fillTokens` leaves the braces VISIBLE for a
   missing or empty value, and deliberately. A sentence with a hole in it
   reads as finished prose that happens to say nothing; a visible
   `{terminal_roic}` is obviously broken and gets fixed. The fourth drift
   test exists, and `kSuppliedTokens` is now read from `glossaryValuesFor`
   rather than hand-written — which it was, which is how `{wacc}` reached
   readers on the web.

---

## 4. Still open

1. **The return-on-capital unification** — approved in principle, table sent
   separately, not committed. §2.5 assumes it lands.
2. **One wording call for you:** I have used "working capital" rather than
   "net working capital" and "fade" rather than "fade/glide", matching what the
   app already says on screen rather than what the code calls them. Say if you
   want the formal names instead.


---

## 5. Reachability, and the entry that had no door

A sheet is reached by tapping a `GlossaryLabel`; there is no index screen. So
an entry with no label naming it cannot be opened, and twelve of twenty-seven
were in that position. `Terminal value` was found the hard way - a live check
asked for that sheet and there was no way in.

**What changed.** The split bar under the headline now carries its name as a
handle: "Value after the forecast", which is what the thing is in the words
the rest of the screen uses. The entry is filed under that name and
`Terminal value` is an alias, so looking up the textbook term still works.
The bar still shows no number - the qualifier above and the callout below
both give the percentage, and naming the thing is not repeating the figure.

**What the rest needs.** `kReferenceOnly` in `glossary.dart` names the other
eleven with a reason each, and `glossary_reachability_test.dart` holds both
ends: an entry neither reachable nor listed fails, and so does one listed
that turns out to be reachable. The list is a debt, not a category. Two of
the reasons are worth reading before anything else:

- **`Speculative discount rate`** is shadowed, not merely unmarked. The
  speculative screen's slider says "Discount rate", which the alias map sends
  to the ordinary entry - so the speculative one never opens, and it is the
  only place `{speculative_wacc_floor}` is used. The pin test on that figure
  currently protects a sentence no reader can reach.
- **`Risk-free rate`, `Equity risk premium` and `Beta`** have no surface at
  all, and the response already carries `wacc_inputs` and `wacc_build_up`,
  which the app renders nowhere. One build-up panel would give all three a
  home.