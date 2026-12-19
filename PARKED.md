# Parked

Things found while working on something else, judged real but out of scope
at the time. Each says what was observed and why it was left, so picking one
up does not mean rediscovering it.

## The local preview cannot re-derive what the backend derives

Found 19 December 2026, twenty minutes after the local DCF preview was
turned back on, by the app's own correction notice on a live drag of
MSFT's WACC:

> The quick preview showed $304.22, but the full calculation gives
> $307.24. Showing the full calculation.

The engine's arithmetic was not at fault. It had just been brought back
into step with the backend - the three-phase growth path, the staged tax
and margin paths, the terminal reinvestment formula, all nine missing
fields - and all 23 recorded parity cases reproduce to the ninth
decimal.

**The gap is one level up.** Some assumptions are derived from others.
`terminal_roic` is halfway from the return the company earns now to its
cost of capital, so moving WACC from 9.52% to 11.50% moves it from
18.37% to 19.36% at the backend. The preview holds every assumption at
the value the last response carried and changes only the one that was
dragged, because a response is all it has: re-deriving `terminal_roic`
needs the company's financials. So it computes an honest valuation of an
assumption set the backend would never build.

Measured on production, recorded in `override_parity_cases.json`:

| Dragged | Also moves | Previewable |
|---|---|---|
| WACC | `terminal_roic` | No |
| Tax rate | `terminal_roic` | No |
| Operating margin | nothing | Yes |
| Terminal growth | nothing | Yes |
| Capital expenditure | nothing | Yes |

Most sliders are previewable, which is why this was easy to miss.

**Why no test caught it.** The parity fixtures send an override to the
backend, record the assumption set that comes back, and feed that same
set to the Dart engine. Both sides start from the backend's own derived
values, so they agree by construction. What a slider actually does -
apply an override to the *previous* response's assumptions - was the one
path no fixture exercised. `override_parity_test.dart` exercises it now,
and fails if `kLocalEngineMatchesBackend` is set true while any recorded
case diverges.

**What picking this up would mean.** Two routes, neither small:

1. **Port the derivations.** The app would need `_current_roic` and the
   rest, which need the financial statements the response does not
   carry. Sending them is a much larger response for a feature that
   saves a few seconds.
2. **Let the backend pre-derive.** On a drag, ask it for the derived set
   that *would* follow a candidate override, without a full valuation.
   Cheaper to send, but it is a round trip - which is what the preview
   exists to avoid.

Neither is worth doing for a preview whose absence costs a reader about
three seconds of "Updating...". The honest default is the current one:
no figure on screen that the backend has not confirmed. This note exists
so the next person does not re-port the engine and conclude it is fixed,
which is exactly what happened on 19 December.

## The speculative screen does not refresh its assumption rows

Found 20 December 2026, while fixing the same thing on the DCF screen.

`_recalculate` in `speculative_screen.dart` sets `_outcome` and leaves
`_derived`, `_sources` and `_slider` where they were. It is the defect
`_syncDerivedRows` fixed next door: a row goes on showing a figure the
valuation above it did not use.

**It is latent, and the reason is narrower than it first looks.** This
model does derive one assumption from another. `post_profitability_growth`
is half the growth assumed until profitability, floored at terminal
growth, so the growth lever moves it - and not slightly. Measured on
production, Rivian's goes from 4.20% to 20.00% when growth is set to 40%.

What keeps the screen honest is that it has no row. It is not a slider,
not in the glossary, and the string does not appear anywhere in
`app/lib`. A figure that is never shown cannot be shown stale. Every
assumption the screen *does* show - growth, target margin, years to
profitability, the WACC, the horizon - is derived from the filings, so
none of them moves when another is held.

**Two things make it live, and there is a test for each** in
`test_speculative_api.py`:

- A displayed row becomes derived from another displayed row.
- `post_profitability_growth` gains a row - a slider, a glossary entry,
  any mention in `app/lib`.

Both fail with a message naming this note and the fix.

**The fix, when it is needed**, is `_syncDerivedRows`'s: on a confirmed
response, refresh every row the backend derived, skipping the ones the
reader is holding and the ones the app itself sent. The two maps and the
reasoning transfer unchanged; the marker (`was 4.20% - moved with your
changes`) needs a first-response map of its own, as the DCF screen has.

**Not fixed blind.** The change is small, but it is the fix whose first
version silently ate a reader's typed value on the screen next door, and
that was caught by four tests the speculative screen does not have. It
is worth doing with the same evidence - a recorded pair of real
responses either side of one override - and there is nothing to record
while nothing moves.

## Let the backend say which lever moved a derived row

Decided 20 December 2026, after the row mark shipped. The mark reads:

> was 18.37% · moved with your changes

It does not name the lever, and the app is not able to. It knows which
levers the reader is holding; it does not know which of them moved this
row, because that is the backend's derivation and the response says
nothing about it. A reader holding the WACC *and* the operating margin
has moved the long-run return on capital with one of them, and naming
either would be right by luck.

**The fix is one field, on the backend.** Each assumption gains the names
it was derived from, as `record()` already knows them:

```json
{"name": "terminal_roic", "value": 0.1936, "source": "derived",
 "moved_by": ["wacc"]}
```

Then the mark names the lever, which is what was asked for:

> was 18.37% · moved with your WACC

**What not to do, and it is tempting.** The app could hard-code that the
long-run return on capital depends on the WACC and the tax rate. It is
two lines and it would be right today. It is also a copy of the backend's
model living in the client, which is exactly what put a wrong figure
under a reader's finger on 19 December - see the note above. A copy is
right until the backend changes and silent when it does.

**Scale.** Two rows are re-derived today, both by the WACC and one of
them also by the tax rate: the long-run return on capital, which sits
halfway from the return the company earns now to its cost of capital,
and perpetual growth, whose ceiling is the WACC less three points. Take
MSFT's WACC down to 6% and both move at once. For a company whose
long-run return is already at its 25% ceiling - Apple is - the first
does not move, and for most companies the second only bites below about
7.2%, where the WACC's own ceiling falls under the Fed's long-run
figure.

So the field would name the lever on two rows, and `wacc` would be the
answer nearly every time. Worth doing when a third derivation appears,
or when the vaguer wording starts to annoy.

## Per-slider previews, after the Play Store launch

Decided 20 December 2026. The local preview stays off until the app has
shipped. Revisit it then, and revisit it as a **per-slider** decision
rather than the all-or-nothing one it is today.

The note above is the mechanism; this is the shape of the fix it points
at. Dragging a lever the backend derives nothing else from previews
exactly - that is measured, not assumed, and
`override_parity_cases.json` records which levers are which:

| Previewable today | Not previewable today |
|---|---|
| Operating margin | WACC |
| Terminal growth | Tax rate |
| Capital expenditure | |

So the honest version of this feature is not "preview" or "no preview".
It is: preview the levers whose arithmetic the device can finish, and
round-trip the two that feed `terminal_roic`. A reader dragging the
operating margin would see it move; a reader dragging WACC would see
"Updating..." for about three seconds, which is what everyone sees now.

**What that costs, and why it is not free.** `kLocalEngineMatchesBackend`
is one global constant and `supportsLocalPreview` is one flag on a
result. A per-slider design moves the decision to the lever, which means:

- a list of which levers are previewable, derived from something real
  rather than hand-maintained, or it rots the way the parity fixture did;
- `override_parity_test.dart`'s gate reworked from "is any case
  diverging" to "is this lever's case diverging";
- the first-run guide and the slider subtitle rewritten a fifth time, to
  describe a thing that is true of some sliders and not others - which is
  harder to say in one sentence than either state was.

The last of those is the real cost. "Drag a slider and the valuation
moves with it, unless it is one of two particular sliders" is not a
sentence worth putting on a first screen. It may be that the right answer
is to keep the preview off permanently and spend the effort on making
"Updating..." feel quick instead.

Not before the launch either way: it touches the figure on screen, and
the week before a release is the wrong week to do that.

## The parity fixture's NVO cases are frozen, and must be re-captured

`app/test/fixtures/parity_cases.json` carries four NVO cases that are no
longer regenerated. The currency gate refuses every non-USD filer, so no
converted company can be valued today, and NVO's are the only cases that
exercise the Dart note's exchange-rate sentence — the branch that was
missing from the app for as long as it had existed, because every recorded
case was a US filer with no such sentence to lose.

They were recorded on 16 November 2026 and are carried forward byte for
byte, flagged `"frozen": true` in the file and skipped by the generator.
Two of them still carry the September wording and a 4.00% perpetuity,
which is correct: frozen means frozen, and nothing fresh carries it.

**Re-capture them when the ADR share-basis problem is solved** and the
currency gate can be lifted for converted filers (item 6 below). Until
then, do not edit the numbers in place to make a failing test pass — a
frozen case that no longer reproduces is telling you the engine moved,
which is the whole reason it is kept.

## The web security headers have never applied

`render.yaml` declares them, but the static site is not Blueprint-managed,
so Render has never read that file for it. The headers the API sets are
unaffected - this is the PWA only. Needs a change in the Render dashboard
rather than in this repo.

## /diagnostics/upstream cannot see the shape of what Yahoo returns

`DIAGNOSTICS_TOKEN` *is* set on Render (confirmed 11 November 2026 - an
earlier note here saying otherwise was wrong). The endpoint reports status
codes per upstream endpoint, which is how we know the crumb mint is rate
limited there (HTTP 429) and `quoteSummary` is refused (HTTP 401) while this
machine gets both.

What it cannot show is which rows a statement frame actually contains, so
the missing `Tax Provision` row that cost Amazon 70% of its value had to be
inferred from a local/production diff rather than observed. Dumping
`income_stmt.index` would turn the next one of those from detective work
into a lookup.

## Route REITs to the dividend discount model

Realty Income and Prologis are refused today, and correctly: once their
real property spending was read, an unlevered free cash flow model shows
them never generating cash, because their growth is funded externally. But
a REIT must distribute most of its taxable income to keep its status, which
makes its dividend about as close to a contractual cash flow as equity
offers. The DDM path already exists for banks; pointing REITs at it would
turn two refusals into figures.

## Analyst estimates, for a second version

Every forecast in the model is derived from the filings, which is the
point, but a reader comparing it against the street has to go elsewhere.
Alpha Vantage's free tier (25 calls a day) is a candidate source. Check the
licensing before displaying any of it: redistributing someone else's
estimates is a different question from consuming them.

## Play Store release

Needs a Google Play Developer account ($25, one-off), an App Bundle (.aab)
rather than the APK built today, the data-safety form completed, and a
privacy policy at a public URL. None of it is code; all of it gates
release.

## Monetization, after the Play Store release

Free tier limited in some way - the Excel export, or roughly five
valuations a week - with the rest paid. Deliberately sequenced after the
store release rather than before it, so the first public version is not
also the first paid one.

## An always-on server

Render's free tier sleeps after fifteen minutes, so the first request after
a quiet spell pays a cold start of several seconds, which reads as the app
being broken. Starter is $7 a month. Worth settling before anyone is
invited to use it.

## Captive finance arms distort the bridge

Deere and companies like it run a lending business inside the group. Its
borrowings are inventory for that business rather than leverage on the
industrial one, so debt, WACC weights and free cash flow all read wrong
when the two are consolidated. Decide between refusing them, as banks are
refused, and separating the finance arm. They are valued today with no
special handling.

## Warnings should not be drowned out by the headline

The model says plainly when it is unsure, and the figure is rendered large
and bold directly above it. Check, before any public release, that someone
scanning the screen sees the caveat and not only the number.

One case deserves its own flag: a terminal value above about 100% of
enterprise value. Tesla is at 109%, which means the explicitly projected
years contribute negative value and the entire figure rests on the terminal
assumption - the one part of the model nobody can check. It is not an error
and the number is computed correctly, but a reader is entitled to be told
that the forecast they can see is not what produced the answer.

## The caveat block does not use the width it has

At phone width the badge, the one-line qualifier, the split bar and the
callout stack, which is the right shape for a narrow column. At 1280px they
still stack, so a single sentence runs the full width of the window and the
split bar is a thin line stretched across it.

The design this was built from put the callout in a side column at wide
widths, with the figure and its qualifier on the left. Worth doing; it was
left out to keep the first version of the tiers to one shape.

## The honesty note still says WACC

Everything else a reader meets now says "the discount rate"; the honesty
note says "It assumes a WACC of 11.86%". Left alone deliberately - the
sentence is duplicated character for character in Dart so it can update
mid-drag, so changing it means editing both and regenerating the parity
fixtures, which is more than a word swap deserves on its own.

Consider "a discount rate (WACC) of X%" the next time that note is edited
in lockstep for some other reason.

## Typed-price variant rejected (November 2026)

Too much friction for users.

Investigated as a way to launch without licensing a price feed: the reader
types the market price, the model multiplies it by the share count from the
filings for market-cap weights, and beta comes bottom-up from Damodaran's
industry tables relevered on the company's own debt. It worked
analytically - the weights came out within a point of the market-based ones
(Apple 98.5% against a true 98.5%, Alphabet 96.7% against 98.7%) - and the
residual error was the beta alone, within +/-23% on seven of nine
companies.

It was rejected on the interaction, not the arithmetic: asking for a price
on every valuation is a question the reader came to the app to have
answered.

The consequence is that a licensed end-of-day price feed is now on the
critical path for any public release, rather than one option among several.

## Cosmetic copy typos

Small wording and punctuation errors across the app, noticed in passing and
not collected. Worth one pass with fresh eyes before the store listing.

## Refresh the long-run growth ceiling each time the Fed publishes

`LONG_RUN_NOMINAL_GROWTH`, `LONG_RUN_GROWTH_AS_OF` and `SEP_NEXT_DUE` in
`assumptions.py` hold **4.2% as of 9 December 2026** - the FOMC's
longer-run medians for real GDP (2.2%) and PCE inflation (2.0%), from the
Summary of Economic Projections. The **next SEP is 17 March 2027**, and
the figure is flagged stale seven days after that.

**The dates are tentative.** The FOMC publishes its calendar a year ahead
but does not confirm a meeting until the one before it, so `SEP_NEXT_DUE`
should be **re-checked after the January 2027 meeting (26-27 January)**
and corrected if March moves.

Run `python -I tools/sep_impact.py` for the before/after: it values a
spread of companies at the old and new ceilings with everything else held
identical. Last time, 11 of 24 moved, all upward by 0.3-2.7%, and only
companies with a WACC above 7.0% were touched at all - below that the
three-point spread binds first. Dividend-model companies never move: they
hold a flat 2.5% of their own.

**Watch November 2027.** The Committee moved the fourth 2027 projection
meeting to 16-17 November and scheduled no December meeting, so the gap
to the first 2028 SEP is about four months rather than three. That is
what retired the old hundred-day staleness rule, which would have called
the November figure stale about three weeks before a newer one existed.

## Refresh the equity risk premium monthly

`DAMODARAN_IMPLIED_ERP` and `DAMODARAN_ERP_AS_OF` in `assumptions.py` are
configured rather than fetched, deliberately. Damodaran republishes at the
start of each month; the figure is flagged stale after sixty days, so the
current one starts warning around **31 December 2026**. Updating it is two
lines and a before/after.

## The static risk-free fallback is 90bp stale and swings a valuation 18%

`FALLBACK_RISK_FREE_RATE = 0.0425` in `assumptions.py` against a live
ten-year par yield of **5.15%** (13 November 2026). The gap is not cosmetic:
it was found by accident during the Stage 0 before/after, when one run of
BABA came out at **$223.00** instead of **$189.31** - a **+17.8%** move -
because both rate lookups failed and the static default fired.

Stage 0 makes this rarer (two independent sources now, Treasury and the
aggregator, where there was one), and nothing about the fallback changed, so
it was left alone deliberately rather than quietly re-based mid-change.

Two things worth doing, both needing a decision:

1. **Re-base the constant**, with a before/after. It has no as-of date and
   no staleness flag, unlike the ERP and the long-run growth figure, which
   is why it drifted this far unnoticed.
2. **Say when it fires.** Today a valuation built on the static default is
   indistinguishable from one built on the live curve: the provenance
   records `"default"`, but nothing is promoted to a warning tier. An 18%
   swing in the headline figure arguably belongs in the caution tier.

## The app's honesty note drops the exchange-rate sentence when a slider moves

`analysis.honesty_note()` adds a sentence naming the conversion rate for a
company whose statements are in another currency. `buildHonestyNote()` in
`app/lib/dcf_engine.dart`, which rebuilds the note locally as a slider moves
so it does not have to be re-fetched mid-drag, has no equivalent branch.

So on TSM the sentence is there on first load and vanishes the moment the
reader touches a slider. Pre-existing, found while changing the sentence's
wording for Stage 0. The parity fixtures do not catch it because none of the
recorded cases is a converted company - which is the other half of the fix.

## PUBLIC_DATA_CONTACT is not set on Render

`public_data.public_user_agent()` reads it and omits the contact when it is
missing. Treasury and the ECB do not care. **The SEC does** - it requires an
automated client to declare a contact address and throttles or refuses one
that does not - so this has to be set in the Render dashboard before the
EDGAR fetcher does anything in production. It is deliberately not hard-coded
in the repo; see `SOURCES.md`.

**A valuation working is not evidence that this is set.** It was once read
that way - a company valued cleanly in production, therefore the contact
must be configured - and the inference is empty: nothing in production
reads `edgar_data` at all, so no amount of successful valuing exercises the
SEC path. `test_edgar_data.py` asserts that no production module imports
it. The only thing that would test this variable is the EDGAR fetcher
running in production, which is exactly what has not happened yet.

## If the app ever charges, the ECB imposes a second obligation

The ECB permits free use of its reference rates, cited. But: "Where the
information is incorporated in documents that are sold (regardless of the
medium), the natural or legal person publishing the information must inform
buyers, both before they pay any subscription or fee and each time they
access the information taken from this website, that the information may be
obtained free of charge through this website."

Whether a paid app tier is a "document that is sold" is a lawyer question,
recorded in `SOURCES.md`. It is free today, so nothing is owed today. It
becomes a release blocker on the day a price is attached to anything.

## Data sources and licences now live in SOURCES.md

Not parked - done, and pointed at from here so it is findable. `SOURCES.md`
records, per source, what it is, the licence clause verbatim, what the app
relies on, and what attribution is owed. It holds Damodaran's in-person
permission (November 2026), the price-licence status, and the open lawyer
questions.

## EDGAR Stage 1-2 findings, for Stage 3 to act on

The shadow fetcher and the comparison harness are built and read by nothing
in production. The first diff across seventeen companies produced **525
differences, every one classified**. What Stage 3 has to decide, in order of
how much it moves the headline figure:

**1. The base year loses its trailing twelve months, and that is the whole
gap.** EDGAR's annual revenue agrees with the aggregator's annual revenue
within 0.5% in **42 of 57 period-matched years**. But the aggregator's *base
year* is a TTM figure, and EDGAR has no quarters, so the base-year revenue
comes out **-4% to -29%** lower: NVDA -28.7%, BRK-B -43.7%, META -16.8%,
AMZN -10.1%, MSFT -4.2%, AAPL +0.0%. This is not a tagging problem and no
tag chain will fix it. Either the migration reads quarterly facts too (10-Q
for domestic filers, nothing for 20-F filers) or the base year goes back to
annual for everyone, which undoes the TTM work shipped at 1.0.22+23.

**2. Eighty-three tag-chain gaps, each naming the tag to add.** The harness
searches the filing for a tag carrying the aggregator's figure under a
plausible name, so these are a to-do list rather than a complaint. The
largest: `shortTermDebt` (18) wants `OperatingLeaseLiabilityCurrent` for
GOOGL/META/COIN and `CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings`
for BP; `longTermDebt` (10) wants the `...AndCapitalLeaseObligations`
variants; `depreciationAndAmortization` (10) wants
`ifrs-full:DepreciationAndAmortisationExpense` for BP; `interestIncome` (9)
wants `InterestIncomeOther`, `InvestmentIncomeNet`,
`InvestmentIncomeInterestAndDividend`.

**3. JPM's common equity is out by exactly its preferred stock.** EDGAR's
`StockholdersEquity` is 342,393 + 20,045 = 362,438 against the aggregator's
342,393. The DDM measures return on *common* equity, so the chain has to
subtract `PreferredStockValue` rather than pick a different tag. Classified
definitional because no single tag carries the answer; it is still a fix.

**4. Fifteen cases where EDGAR is the better source**, and all fifteen are
the bug class this project has already been bitten by twice - a line the
filer tagged, absent from the aggregator, read downstream as nil.
**Amazon's short-term debt is missing for all four years** ($2.7bn, $5.0bn,
$8.5bn, $3.0bn); Alphabet's for 2025 ($2.0bn); Coinbase's interest income
for all four; Realty Income's notes receivable in 2022 ($933m) where the
aggregator says zero - and a zero on `loans` is how the router decides a
company is not a lender.

**5. The SEC's ticker list can point at the wrong registrant.** XOM maps to
"ExxonMobil Holdings Corporation" (CIK 2115436), a 2026 holding company with
98 tags and no annual revenue; fifty years of accounts sit under "Exxon Mobil
Corporation" (CIK 34088). There is no machine-readable successor link, so
`edgar_data.CIK_OVERRIDES` is hand-maintained and `edgar_financials()`
refuses loudly when a CIK has no annual history. The first version of this
returned an empty company and XOM valued at a 0% operating margin without a
word of complaint. **Every ticker needs this check before a switch.**

**6. ADR ratios and dual-class structures.** TSM's filings are per ordinary
share and the aggregator's are per ADR, five to one; Berkshire's A and B
classes differ by 1,500. The harness measures the ratio from the share
counts and only treats it as a depositary ratio when it lands on a round
number - Tesla measured 0.94, which was a basic-against-diluted mismatch and
not a ratio at all.

**7. Berkshire disagrees by forty per cent on revenue** (247bn against
411bn for 2025) and is the one company where the definitional difference is
large enough to be a different company. Investment gains and the insurance
presentation. Needs its own look.

## Precision-weighted betas, properly: the next version of this

Investigated November 2026. **This is now the thing to build**, and the
history of how it got here is the reason to build it rather than something
simpler.

Three designs have been through the beta path in one week:

1. **1.0.31 and earlier.** A company's own beta if it lay inside
   SANE_BETA's band, Blume-adjusted; a flat 1.0 otherwise. The flat 1.0 was
   the complaint: it said nothing about the company.
2. **1.0.32.** The industry beta, relevered, weighted against the
   company's own by the t-statistic of its own regression, ramping from
   nothing at |t| = 1.5 to everything at |t| = 2.5. **Wrong, and reverted
   in 1.0.33.**
3. **1.0.33.** As 1.0.31, but the fallback is the relevered industry beta
   instead of a flat 1.0. The industry figure stands in for a missing
   measurement and never competes with one.

**Why 1.0.32 was wrong, because it is the trap to avoid here too.** The
t-statistic tests a beta against **zero**, and that is not the question the
code faces. The question is whether the company's own figure beats the
industry's, and a measurement can answer that while failing the other:
Johnson & Johnson measured 0.183 with a standard error of 0.15, so it cannot
rule out zero (t = 1.25) but rules out the 0.96 industry beta by **more than
five standard errors**. Weighting it away threw out the more precise of the
two estimates.

Worse, the test was correlated with what it tested. **t = beta / se**, and
standard errors across large companies cluster in one narrow band, so t is
very nearly proportional to beta: a *low* beta is mechanically harder to
measure "significantly" than a high one. Of the ten largest US
pharmaceutical companies, the only two clearing |t| = 2.5 were the two with
the highest raw betas. The rule therefore pushed every defensive company
upward - a bias dressed as a correction.

**What to build instead.** Combine the two estimates by their *relative*
precision, which is what Vasicek actually says:

    w = s2_prior / (s2_prior + se^2)
    beta = w x beta_raw + (1 - w) x beta_prior

This asks the right question. A company with a tight standard error keeps
its own figure whatever its size; a company with a loose one moves toward
the prior; and nothing is ever compared against zero. Note that `se` enters
as a variance and not as a ratio to beta, which is exactly why it does not
inherit the t-statistic's bias.

Two things have to be right for it to work, and both were the reason it was
not adopted in November:

**The prior must be cap-weighted, not equal-weighted.** Damodaran's industry
averages are equal-weighted across every US filer in the industry, and for
Drugs (Pharmaceutical) that is **228 companies, most of them small,
cash-burning and financing-dependent**. The ten largest have a median Blume
beta of 0.475 against a relevered industry figure of 0.984 - **2.07x** - and
on Johnson & Johnson the difference is $218 against $361. An equal-weighted
average of 228 small drug developers is not a prior for a $671bn defensive.
He publishes industry membership at
<https://pages.stern.nyu.edu/~adamodar/pc/datasets/indname.xls>, so a
cap-weighted industry beta can be computed from the member firms.

**The prior variance must be per-industry.** A pilot across the usual
twenty-two tickers plus Coinbase tried three choices of `s2_prior` and none
worked for both ends:

| s2_prior | where it comes from | LMT | COIN |
| --- | --- | --- | --- |
| 0.072 | spread of Damodaran's 96 industry averages | **0.506** correct | 1.158 wrong |
| 0.250 | halfway | 0.260 wrong | 1.823 wrong |
| 0.716 | spread of individual firms' betas, less mean sampling variance | 0.147 wrong | **2.529** correct |

The failures differ in kind, which is why no middle value helps. Coinbase's
regression is precise, so any correct method must leave its 3.46 nearly
alone; a tight prior crushes it to 1.16 and moves the headline figure 87%.
Lockheed's is imprecise *and* centred near zero, so only a tight prior
rescues it. What Vasicek's own formulation wants is the spread *within the
company's own industry*: Aerospace/Defense clusters tightly, so Lockheed
shrinks hard; Investments & Asset Management is dispersed across 283 firms,
so Coinbase barely moves.

Both of those come off the same work - fetching `indname.xls` and computing
betas for the member firms, roughly **twenty firms x ninety-six industries =
1,900 regressions**, cached and refreshed when the table is. The
peer-fetching path built for relative valuation is the place to hang it. Do
either and the other is nearly free.

**The small-industry problem bites a variance far harder than a mean.** A
prior variance estimated from four firms is not a prior variance. Oil/Gas
(Integrated) has four members and is the prior for Exxon, Chevron and BP;
Chemical (Diversified) has four; Rubber & Tires has three; Reinsurance has
**one**. 1.0.33 only uses the industry *mean*, which four firms support
badly but do support. These industries would need a pooled fallback for the
variance - another judgement, with no obvious right answer.

**What 1.0.33 leaves on the table, and it is not small.** With the
significance test gone, a measured beta inside SANE_BETA's band is used
however bad the regression was. That restores 1.0.31's behaviour, including
its discount rates: Lockheed's cost of equity comes out at **5.99%** - an
equity risk premium of 1.81 percentage points - from a regression with an
**R-squared of 0.004**. Merck gets 6.12% and Johnson & Johnson 6.23%,
against Apple's 8.74%. Those are hard numbers to defend on their own terms,
and the precision-weighted version is what fixes them without reintroducing
the bias.

**And the band's floor is now the cliff.** The own-beta-or-industry decision
turns on SANE_BETA's 0.10 floor, and the companies near it cross it on
ordinary data drift: Lockheed measured 0.087 on 18 November and 0.121 on
20 November, moving from the industry beta to its own in two days, with the
valuation going from $566 to $1,016. Precision weighting has no such edge,
because nothing switches.

**What it is.** Blume shrinks every beta two thirds of the way from 1.0,
whatever the regression was worth. Vasicek shrinks each one toward an
industry prior by *how much the regression is worth*:

    w = s2_prior / (s2_prior + se^2)
    beta_adj = w x beta_raw + (1 - w) x beta_prior

`se` is the standard error of the company's own slope; `s2_prior` is the
variance of betas in the population being shrunk toward. A precisely
measured beta barely moves; a noisy one moves a long way. It is strictly
better reasoning than Blume, which ignores both.

**Why it was not adopted: no single prior variance works.** The pilot ran
all twenty-two check tickers plus Coinbase against three choices of
`s2_prior`:

| s2_prior | where it comes from | LMT | COIN |
| --- | --- | --- | --- |
| 0.072 | spread of Damodaran's 96 industry averages | **0.506** correct | 1.158 wrong |
| 0.250 | halfway | 0.260 wrong | 1.823 wrong |
| 0.716 | spread of individual firms' betas, less mean sampling variance | 0.147 wrong | **2.529** correct |

The two failures are different in kind, which is why no middle value helps.
Coinbase's regression is *precise* - t = 5.7 - so any correct Bayesian
method must leave its 3.46 nearly alone; a tight prior crushes it to 1.16
and moves the headline figure 87%. Lockheed's is imprecise *and centred near
zero*, so only a tight prior rescues it; a loose one leaves it at 0.15,
which is not a beta a defence prime can have. Shrinking correctly is not
enough when the prior itself is a poor description of the company.

**The principled fix, and what it costs.** Vasicek's own formulation wants
`s2_prior` to be the spread *within the company's own industry*, not across
industries or across all firms. Aerospace/Defense clusters tightly, so
Lockheed would shrink hard and land near 0.5; "Investments & Asset
Management" is wildly dispersed across 283 firms, so Coinbase would barely
move. That is the version worth having.

Damodaran's table publishes no dispersion column - only the average - so
this means computing betas for the member firms of each industry: roughly
**twenty firms x ninety-six industries = 1,900 regressions**, cached and
refreshed when the table is. The peer-fetching path built for relative
valuation is the obvious place to hang it. Damodaran does publish
`indname.xls`, which lists the companies in each industry, so the
membership does not have to be guessed.

**The small-industry problem bites this harder than the gate.** A prior
variance estimated from four firms is not a prior variance. Oil/Gas
(Integrated) has four members and is the prior for Exxon, Chevron and BP;
Chemical (Diversified) has four; Rubber & Tires has three; Reinsurance has
**one**. The gate only uses the industry *mean*, which four firms can
support badly but can support. A *variance* from four firms cannot be used
at all, so these industries would need a fallback to a pooled estimate -
another judgement, and one with no obvious right answer.

**Where the working files are.** The pilot script, the full
raw/Blume/Vasicek/WACC/value table for the twenty-two tickers plus Coinbase,
and the SIC-to-industry map it used were written during the November 2026
investigation. The map itself survived: it is now `industry_betas.py`, built
for the S&P 500, so the join work does not have to be redone.

## The industry beta is probably too high for large-cap pharma

Checked November 2026, when the significance ramp shipped. Not a bug, and
not fixed: an open question about the prior itself, with a measurable amount
of money riding on it.

**The finding.** The ten largest US-listed pharmaceutical filers (SIC 2834,
foreign private issuers excluded) have a median raw beta of **0.216** and a
median Blume-adjusted beta of **0.475**. Damodaran's Drugs (Pharmaceutical)
average, relevered on each company's own borrowing, comes out at a median
**0.984** - **2.07x the median Blume figure and 4.55x the median raw one**.
Eight of the ten take that industry figure wholly or mostly.

What it is worth, on Johnson & Johnson:

| beta | where from | WACC | value |
| --- | --- | --- | --- |
| 0.452 | its own, Blume-adjusted (the old rule) | 6.75% | $364.49 |
| 0.964 | Drugs (Pharmaceutical), relevered (1.0.32 only) | 8.85% | $218.15 |
| 0.509 | cap-weighted Blume of the ten largest | 6.98% | $361.35 |

So the question "is the industry beta fair for large-cap pharma" is the same
question as "was the old answer right for pharma after all", and 40% of the
headline figure turns on it.

**Why it is probably too high: a composition effect.** Damodaran's average
is **equal-weighted across 228 US drug companies**, and only about a dozen
of those are in the S&P 500. The rest are small, cash-burning,
financing-dependent developers, which are far more market-sensitive than a
$671bn company selling inelastic products. His published levered beta for
the industry is 0.983 - an average company - and large-cap pharma is
defensive by every other measure. The cap-weighted raw beta of the ten
largest is 0.267, in line with their median, so this is not one outlier
dragging an average down; the whole large-cap cohort is low.

**Why it is nonetheless defensible.** The large caps' own betas are not
measurements: median |t| is 1.22 and median R-squared is **0.025**. A beta
of 0.183 +/- 0.15 is not evidence of a low beta, it is an absence of
evidence. An average of 228 noisy betas is a far more precise estimate of
the industry's beta than any single one of them, because the noise cancels
and the signal does not. That is the real statistical argument for the
industry figure, and it stands.

**This finding is what killed the significance test.** Since t = beta / se
and the standard errors across this group are all in the 0.15-0.27 band,
**t is roughly proportional to beta**: a low beta is mechanically harder to
measure significantly than a high one. The two names of the ten that clear
|t| >= 2.5 (Abbott at 0.505, Zoetis at 0.631) are the two highest raw betas
in the group. So the 1.0.32 rule systematically kept high betas and replaced
low ones, pushing every defensive company upward - a bias, not a correction,
and on top of the composition effect above. 1.0.33 reverted it; the industry
beta is now a fallback for a missing measurement only.

Which means the numbers above are no longer what ships - Johnson & Johnson
is back on its own 0.465 - but the composition question stands, because the
fallback still uses the equal-weighted average and the replacement described
under "Precision-weighted betas" will use it as a prior for every company.

**What would settle it.** A size-matched or cap-weighted industry beta.
Damodaran publishes no size breakdown, but he does publish the membership
of each industry at
<https://pages.stern.nyu.edu/~adamodar/pc/datasets/indname.xls>, so a
cap-weighted industry beta could be computed from the member firms. That is
the same infrastructure the parked Vasicek work needs, and doing either
makes the other nearly free.

## EDGAR Stage 3 findings, and what still blocks Stage 4

November 2026. Stage 3 worked through the seventy-nine "tag chain wrong"
findings: seventeen tags added, ten suggestions refused and recorded in
`tools/edgar_compare.REJECTED_TAGS`, leaving twenty-two. **Stage 4 - the
switch itself - is not recommended yet**, and the list below is why.

### Three bugs found, all of the same shape: a chain reaching into the past

Every one of these was a silent substitution of an old or wrong figure for a
current one, and every one went straight into the headline.

**1. Total equity read as a minority interest.**
`StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest` was
second in the `minorityInterest` chain and is total equity INCLUDING the
minority. Johnson & Johnson tags `MinorityInterest` once in its whole
history and that tag in twenty periods, so for the latest period the chain
returned **$81.5bn - all of J&J's equity - for the equity bridge to
subtract**. Alphabet, Amazon, Microsoft and JPMorgan tag no minority
interest at all and would have taken their whole equity the same way. Fixed;
an absent figure now reads as nil, which is what it is.

**2. The trailing cash figure dropped every marketable security.**
`edgar_ttm_base` built `cash_and_short_term` from the cash chain alone,
where the field means cash AND short-term investments - which is what the
equity bridge adds back. Alphabet came out at $56.7bn against $400.3bn,
NVIDIA $22.4bn against $113.6bn, Exxon $12.4bn against $56.4bn. Fixed by
summing both chains; Alphabet now agrees to the dollar.

**3. A balance-sheet chain preferred the first tag that answered over the
newest figure.** A tag a filer stopped using keeps answering forever.
Exxon's `LongTermInvestments` last appeared on 2025-12-31 at **$271m** and
beat `LongTermInvestmentsAndReceivablesNet` at 2026-09-30 and **$44,293m**;
Alphabet's $376m from March 2025 beat $135,230m from September 2026. Fixed:
`_latest_instant` now takes the newest date across the whole chain, with
chain order breaking a tie only. This is the same mistake as the share count
that came from 2013 - a chain that falls back by preference rather than by
date reaches into the past and does not say so.

### What a value match does not prove

The tag finder matches by VALUE, so a suggestion means "this tag carries the
aggregator's figure", never "this tag means the same thing". Ten were
refused: an operating lease liability is not interest-bearing debt
(Coinbase, Alphabet, Meta); a point-in-time share count is not a weighted
average (Tesla); total equity is not common equity (J&J); and
`AvailableForSaleSecuritiesDebtMaturitiesRollingYearTwoThroughFiveAmortizedCostBasis`
matched depreciation on the word "amortized" (Microsoft). The keyword gate
was tightened for the last one and the rest are recorded with their reasons
so they are not re-suggested every run.

### The twenty-two that remain, and why most are not missing tags

Checked by hand: in most the tag the aggregator used is **already in our
chain** and something earlier answered for that period. The classifier now
says so rather than sending a reader to find a tag that does not exist.
Three of them are cases where **ours is the better figure**:

- **Coinbase's cash.** Ours $11.3bn excluding restricted cash; the
  aggregator's $16.9bn includes it. Restricted cash is not available to
  shareholders and must not be what the bridge adds back.
- **Johnson & Johnson's short-term debt.** `DebtCurrent` $8,500m against
  `ShortTermBorrowings` $8,495m. Ours is the broader, correct total.
- **Meta's interest expense.** `InterestExpenseDebt` against the broader
  non-operating figure. Interest on debt is what a cost of debt wants.

`stockRepurchased` for BRK-B, O and TSM is genuinely unfixable by tags:
**Berkshire has stopped buying back stock**, so nil is correct; Realty
Income tags only *preferred* redemptions, which are not a return to common
holders; TSM's IFRS treasury-share tag is ambiguous in sign and TSM is a
20-F filer Stage 4 does not touch.

### What blocks Stage 4

**EDGAR lags the aggregator by up to a quarter.** NVIDIA's aggregator base
is the October quarter and EDGAR's is July, because the Q3 10-Q is not
indexed yet - a 16.3% revenue difference that is purely timing. A switch
means the base period is sometimes a quarter behind, which is a decision
rather than a bug, and it has to be said on screen.

**Operating margin genuinely differs**, because the aggregator normalises
operating income and EDGAR uses `OperatingIncomeLoss` as filed: Coca-Cola
29.8% to 24.7%, Johnson & Johnson 25.8% to 19.6%, Exxon 11.7% to 14.3%.
Already catalogued as definitional, and it moves answers by double digits.
Whether a normalised margin or the filed one is the better base for a
forecast is the real question and it has not been answered.

**NVIDIA's long-term investments are not tagged in any form we can find** -
the aggregator's $51.2bn appears nowhere in the filing as an instant, so it
is assembled. Same class as the fifteen "EDGAR more correct" cases, in the
other direction.

**Coinbase's newest investments instant is from March 2022.** The newest-date
rule now picks it correctly and it is still four years old. The staleness
machinery in `TTMBase.stale` should be refusing it, and does not.

**JPMorgan, Prologis and Berkshire are still wrong on EDGAR** and need their
own look before anyone switches.

### The dominant driver was our own, not EDGAR's

Chased to the end, and it is one cause rather than several: **EDGAR supplies
five years of annual history where the aggregator supplies four**, and the
revenue growth assumption is a CAGR over "as many years as the source gave".
So the window moves with the provider, and the extra year is 2021 - which
was anomalous in opposite directions depending on the sector:

| | aggregator window | EDGAR window | growth |
| --- | --- | --- | --- |
| **Coinbase** | FY2022-FY2025, 3.2 to 7.2bn | FY2021-FY2025, **7.8** to 7.2bn | +31% (clamped 15%) to **-2.2%** (clamped 0%) |
| **Exxon** | FY2022-FY2025, 398.7 to 323.9bn | FY2021-FY2025, **276.7** to 332.2bn | -6.7% (clamped 0%) to **+4.68%** |
| **Microsoft** | 3-year CAGR | 4-year CAGR | 16.1% (clamped 15%) to **13.74%** |

2021 was Coinbase's crypto-boom peak and Exxon's post-COVID trough, so
including it reverses the sign of the trend for both. That is the whole of
Coinbase's -42.9% and Exxon's +55.4%.

**This is a flaw in the derivation, not in either source.** A growth
assumption whose measurement window depends on how much history a provider
happens to return is not reproducible, and it would have been worth fixing
with or without EDGAR. The fix is to fix the window - a stated number of
years, with fewer than that being a refusal or a disclosed shortfall - and
it should land BEFORE Stage 4, so the switch is measured against a stable
derivation rather than being blamed for one.

### Equity-method investments in the bridge

`EquityMethodInvestments` was added to the `longTermInvestments` chain
because the aggregator includes it and the chain's job is to be comparable.
But Coca-Cola's $20.7bn of equity-method stakes is a bottling network, not a
bank balance, and the equity bridge adds `investments` back to shareholders
as though it were cash. That is the aggregator's choice inherited rather
than a decision taken, and it is worth taking properly - for both sources at
once, since it is not an EDGAR question.

## Book-equity WACC weights: built, measured, rejected

November 2026. When no share price can be obtained the WACC weights cannot
be computed, and the discount rate falls back to a generic 8.5% with a
serious warning saying the figure says little about the company. Weighting
equity at BOOK value instead looked like an obvious improvement on that. It
was built, measured on the one company where all three answers could be
compared, and **it was worse than the thing it was meant to improve on.**

Apple, with the price source blocked:

| weights | WACC | distance from the truth |
| --- | --- | --- |
| market capitalisation (the truth, from a last-known price) | **9.38%** | - |
| book common equity | 6.75% | **2.63 points** |
| the generic rate, no weights at all | 8.50% | 0.88 points |

The book weights were three times further out. So the tier was dropped and
the generic rate kept, and `capital_values()` now carries only a market
value.

**Why, and why the threshold could not save it.** Apple has spent a decade
buying its own shares back, and a buyback retires equity at market value
while removing it from the balance sheet at book. After enough of them book
equity bears no relation to what the equity is worth: Apple's book equity is
a small fraction of its market capitalisation, so weighting on book put most
of the capital structure into debt and handed the discount rate to the cost
of debt - which is why the WACC came out nearly three points low.

A guard was tried: use book equity only when it is at least 20% of book
capital (`MIN_BOOK_EQUITY_SHARE`). It does not help, and cannot. The test it
applies is book equity against book capital, and the thing that is wrong is
book equity against MARKET equity - which is the figure that is missing. A
threshold cannot measure the gap it was introduced because of.

**What would work, and why it is not obviously worth it.** An industry
median market-to-book ratio would let a book figure be scaled toward a
market one, and Damodaran publishes exactly that alongside the industry
betas already baked into `industry_beta_data.py`. But it is a third-party
average standing in for the one number this whole situation is defined by
not having, and the generic rate at least announces itself as generic. A
reader told "8.5%, and this says little about your company" is better served
than one told "6.75%" computed from a company's accounting history and
someone else's industry average.

**What shipped instead** is the cheaper half of the same idea, and it covers
the common case: the last price this app obtained, however old, with its own
date on screen and a caution-tier warning saying it is not today's. A real
price from an earlier session gives real market-capitalisation weights, so
the WACC is derived rather than generic and the comparison with the market
survives. Only a company for which no price was ever obtained reaches the
generic rate now.

## The operating-margin window should be 5-7 years, once EDGAR lands

The rule that ships picks the margin from a four-year window: the latest
year when it is monotone across the window or sits inside the earlier
years' own range, and the median otherwise. Four years is what Yahoo's
statements reliably carry, not what the rule wants.

Four is enough to tell a trend from an exception most of the time and not
always. 3M is the case that shows the edge: the PFAS and earplug charge put
-43.6% two years back, and with a four-year window the charge is still
inside it, so the rule has to reason around an outlier that a longer window
would have left behind. Merck's and Pfizer's one-offs sit at the same
distance. A five-to-seven-year window would let a single bad year be a
single bad year rather than a quarter of the evidence.

Yahoo gives four years of income statements and EDGAR gives ten or more, so
this is a Stage 4 follow-up rather than a change that can be made now.
Widening the window on four years of data changes nothing; widening it on
ten changes which companies take the median, and that needs its own
before/after across the scan.

## Exclude one-off charges by their own tag, rather than inferring them

The margin rule detects a one-off by its shape - a year outside the range
of the years around it. That is an inference, and it is wrong in both
directions: a genuine step change in profitability looks like a one-off for
one year, and a charge spread over two years looks like a trend.

The filings say so directly. US GAAP has tags for the things that cause
these years - `LitigationSettlementExpense`,
`RestructuringCharges`, `GoodwillImpairmentLoss`,
`AssetImpairmentCharges` - and a company that took a litigation charge
reported it under one. Reading them turns "this year looks unusual" into
"this year contains $10.3bn of litigation settlement", which is both more
accurate and sayable in provenance.

Needs EDGAR as the statement source (Stage 4), and needs care about
double-counting: some of those tags are already inside operating income and
some are not, and the answer differs by filer.

## Reinvestment that counts R&D and acquisitions, not just capital spending

The forecast's last year and the perpetuity that follows it charge different
amounts for the same thing. Amazon's year ten reinvests 7.3% of revenue; the
perpetuity starting the next year reinvests 2.3%, because the forecast's
investment is set from the industry's capital-spending relationship while
the terminal's is set from growth (reinvestment = g / ROIC). Nothing makes
them meet, and for a heavy investor the gap is most of why terminal value
reaches 130% of enterprise value.

**The fix that was tried, and why it was withdrawn.** Setting depreciation's
end point so the last forecast year reinvests exactly what the perpetuity
does closes the seam - Amazon fell from 160% to 111% - and breaks three
other things, because it makes depreciation a plug rather than a fact about
an asset base:

  * it neuters the refusal guard. The check asks whether the last forecast
    year produces cash; a plug that forces that year's net investment to the
    small terminal figure means it always does. Tested at capital spending
    of 10%, 18%, 25%, 35% and 45% of revenue, no company was refused;
  * it drives depreciation to nil for asset-light companies, which is not a
    describable business;
  * it drives depreciation to EQUAL capital spending for heavy ones, which
    is the "investment is free" bug 1.0.40 removed, returning by another
    door. Lucid came out at 100% of revenue for both lines.

**What would actually close it.** The two ends measure different things.
Damodaran's own reinvestment includes net R&D and acquisitions; this model's
capital spending line includes neither. That is also why the terminal rule
asks more of an asset-light company than its capital spending can express -
Coca-Cola needs 6.4% of revenue reinvested in perpetuity against a mature
capital spend of 3.8%, and Nvidia 7.2% against 2.8%. The same is true of
Apple, Palantir and Coinbase.

The missing investment is real and it is in the filings: R&D is an expense
line and acquisitions are a cash-flow line, both of which EDGAR gives
directly. So this belongs with the Stage 4 follow-ups rather than as a
formula.

**It errs conservative in the meantime.** Where the terminal asks for more
investment than the forecast charges, the forecast's cash flows are too high
and the terminal's too low; the perpetuity dominates, which the serious
warning at 100% of enterprise value reports, and above 150% the company is
refused outright rather than valued.

---

## Terminal return on capital is not reachable on the speculative path

**What it is.** The standard DCF derives a `terminal_roic` - roughly halfway
from the return a company earns now to its cost of capital, capped at 25% -
and the perpetuity reinvests `g / roic` of its cash flow accordingly. A
company that earns more than its cost of capital therefore creates value by
growing.

The speculative path has no such lever. `terminal_roic` is not among the
overrides it accepts (the list is beta, cost_of_debt, equity_risk_premium,
mature_capex_pct, mature_da_pct, mature_nwc_pct, post_profitability_growth,
projection_years, risk_free_rate, speculative_revenue_growth,
target_operating_margin, tax_rate, terminal_growth, wacc and
years_to_profitability), and `speculative.py` does not set it when it builds
the Assumptions for the stage after profitability either. So that stage falls
to `roic = wacc`.

WHICH YEARS THAT AFFECTS, SAID PRECISELY. Not the years after profitability -
those are an ordinary forecast and growth in them very much does add value,
which is why lengthening them moves Snowflake from $40.09 to $98.98. It is
the LONG RUN, after the whole forecast ends, where the perpetuity reinvests
`g / roic`: with the return set equal to the cost of capital, growth there
pays for itself exactly and adds nothing.

**Why it is parked rather than fixed.** It errs conservative, and in the one
direction that matters here. These are companies that do not yet earn a
profit; assuming the one they eventually reach also compounds above its cost
of capital, forever, is a second speculation stacked on the first. The
current rule makes the figure depend on reaching the target margin and
nothing more, which is the claim the screen actually makes.

**What closing it would need.** Not a UI control. The asymmetry is in the
engine - the after-profitability stage would have to derive a terminal return
the way the standard path does, from a company that has no history of earning
one. Exposing the existing default as a slider would offer a reader a lever
over an assumption the model has no basis for, which is worse than not
offering it.

**What must stay true while it is parked.** The glossary says so plainly for
speculative companies: growth after profitability adds no value in this
model, because the return on capital is assumed to equal the cost of it.

## "Company at a glance" is empty on Render

Observed live on https://intrinsic-web.onrender.com on 6 December 2026,
valuing AAPL: market cap, P/E, P/B, dividend yield and EPS all show an em
dash, while the valuation itself and the current share price are both there.

That is as far as the observation goes. The reading that fits it - and it is
a reading, not a measurement - is the one recorded above: these rows come
from the upstream quote endpoint, and `/diagnostics/upstream` reports
`quoteSummary` refused from Render (HTTP 401) while this machine gets it. A
local run showing the same five rows filled would confirm that and has not
been done.

**Why it is noted rather than fixed.** The fix is the EDGAR move - reading
the company figures from the filings the valuation already uses, instead of
from a quote endpoint that answers this machine and not Render. That is the
next piece of work, so a patch here would be thrown away by it. Recorded so
the EDGAR work has the symptom to check itself against: these five rows are
what "done" has to fill in.

## The glossary's "Terminal value" entry cannot be opened

Nothing in the app names it. Every sheet is opened by a `GlossaryLabel`, and
the terms handed to one are the adjustable rows' labels, `Intrinsic value per
share`, `Sensitivity`, `Return on invested capital`, `Multiples` and `Peer
group`. There is no glossary index screen, so an entry with no label pointing
at it has no way in - and `Terminal value` has none. Found while live-checking
the token fix on 6 December 2026, which is how it came up: the sheet could not
be opened to check it.

It is not an accident that the word is absent. `_TerminalValueBar` carries no
caption deliberately, and the caveat prose around it was rewritten to stop
showing a reader the words "terminal value" and "enterprise value" at all -
the screen reader label still says them, because that is what it has instead
of the picture. So the entry documents vocabulary the app no longer shows.

**What closing it would need.** A decision, not a patch: either give the bar
or the caveat a handle and put the term back in front of readers, or accept
that the entry is reference material for the repo rather than something
reachable. Note that `glossary_drift_test.dart` compares entries against the
tokens the code supplies, which is a different question - an orphaned entry
passes it, which is why this one lived unseen. A reachability check over
every entry would say how many others are in the same position.

## The provider drops interest expense, and the note blamed the company

Apple's cost-of-debt label read "median interest expense / average debt
(FY2023; FY2024 to FY2026 report no interest expense)". Apple's own 10-K
reports interest expense in every one of those years. The gap is the
aggregator's. A company carrying $100bn of debt and paying nothing on it
would be a remarkable fact about that company, and the label asserted it
with a straight face - confidently wrong, which is worse than the vague
line it replaced. Reworded so the subject of the sentence is us: "our
data source has no interest expense for FY2024-FY2026".

**How widespread it is.** A sweep of 50 large caps across sectors, four
fiscal years each (`scratchpad/sweep_interest.py`, detail in
`sweep_interest.txt`): **12 of 200 company-years blank against debt over
$500m, 4 of 50 companies affected.**

| | blank | usable |
| --- | --- | --- |
| AAPL | FY2024-FY2026 | FY2023 |
| CRM | FY2023-FY2026 | none |
| NKE | FY2023-FY2026 | none |
| LLY | FY2025 | FY2022-FY2024 |

Salesforce and Nike have **no usable year at all**, so their entire cost
of debt is the risk-free + 2% fallback. Both report interest expense in
their 10-Ks. Apple keeps one real year out of four, which is a median of
one observation. Only Lilly degrades gracefully.

**Why EDGAR fixes it.** The gap is the aggregator failing to carry a line
the filer tagged - the same bug class as the fifteen cases above, and the
third time this project has been bitten by it. `edgar_data.py` already
names `InterestExpense`, `InterestExpenseDebt`,
`InterestExpenseNonoperating` and `InterestExpenseOperating` in its tag
chain, so the figures come from the filings themselves and the note gets
to describe the company again rather than our supplier.

**The wording failure generalised.** Auditing for the same mistake turned
up nine more notes that described a gap in our data as a fact about the
company: the tax provision, capital spending, capex-and-depreciation
together, the Alibaba trailing-capex fallback, working capital, book value
in the peer multiples, trailing revenue, operating income, and the
cost-of-debt fallback itself. All reworded to name the source. The test is
whether the figure appears in *every* filing of its kind - a tax provision
and an operating income line always do, so their absence is never the
filer's. Two notes were already correct and are the model for it:
`market_data.py` distinguishes "X reports no borrowings" (guarded by
`debt_was_reported()`, a real statement about the company) from the
balance sheet not naming a debt line at all. `edgar_data.py`'s "not
reported in any quarterly filing" is also right, because there EDGAR *is*
the filings.

## One retired field name took production down for a day

On 8 December 2026 production refused every ticker in the index:

```
unsupported_listing — The data provider did not say which currency AAPL reports in.
```

`currency_pair_of` has three sources for the reporting currency. Two of
them, `info.financialCurrency` and `profile.financialCurrency`, come from
quoteSummary, which needs a crumb a datacentre IP does not get. So on
Render the third is not a fallback, it is the only source - which is why
`fetch_reporting_currency` carried the comment that refusing on a missing
label "would refuse every company on Render". It then did exactly that.

**The cause.** That lookup asked the fundamentals-timeseries endpoint for
one field, `annualTotalRevenue`. Yahoo retired it. The endpoint kept
answering **HTTP 200 with a meta block and no rows**, and the only guard
was `if response.status_code != 200`, so an empty success read as a
company that does not state its currency. Measured at the time:

| request | result |
| --- | --- |
| `type=annualTotalRevenue` | 200, 99 bytes, no rows |
| same, with a valid crumb | 200, 99 bytes, no rows |
| `type=annualNetIncome` | 200, 697 bytes, `currencyCode: USD` |
| `annualNetIncome,annualTotalRevenue` | NetIncome has rows, TotalRevenue has none |

Not auth, not the period window, not throttling: that one field name.

**Why it was invisible here.** From a residential IP the crumb path
answers and the lookup is never reached - `get_info` returns 188 keys with
`financialCurrency: USD`. The fallback had been dead for some time with no
local symptom, and the suite had no test where the profile lacks the field
and the timeseries endpoint is the only thing answering. The one path every
production request depends on was the one path nothing exercised.

**Fixed** by asking for four fields and taking the currency from whichever
returns rows, by parsing the response rather than pattern-matching it so
that "no rows at all" is distinguishable from "rows that are untagged",
and by refusing with the transient market-data message instead of
`unsupported_listing` when the source is what failed.

**The canary did its job.** It ran at 19:27Z, failed, and opened issue #2
at 19:29Z, having last passed at 20:42Z the night before - which brackets
the outage to within a day. Nobody read it, and the issue did not help:
it said "not suitable, with no reason given" while the body on the wire
named the cause in a full sentence. `check()` tested for `upstream_error`
and for `reasons`, and a 422 carrying neither fell through to the generic
line. A canary that drops the reason it was handed converts a named cause
into a day of guessing. It now prints the code and the message, and
asserts that production published a reporting currency at all.

### EDGAR would move this off Yahoo entirely

An XBRL monetary fact names its own unit, so the reporting currency comes
from the filing rather than from a separate field on a separate endpoint
that can be retired without notice. `edgar_data.reporting_currency_of()`
already reads it off the units on the company's own revenue facts, and its
docstring already makes the argument: "unlike the aggregator, which
carries a separate currency field that could disagree with the numbers,
this is read off the figures themselves: an XBRL monetary fact names its
unit, so a EUR filing cannot be mistaken for a USD one."

That is a third independent reason to move company figures to EDGAR, on
top of the fifteen dropped-line cases and the missing interest expense
above. All three are the same failure in different clothes: a field the
filer tagged, absent from the aggregator, read downstream as an absence in
the company. Here it did not merely distort a figure - it took the whole
service down, and the thing that saved us was a field name we had not
hard-coded.

## And then the second field name, the next day

The entry above was written on 9 December 2026, a few hours before this
one. Shipping its fix took production from

```
422 unsupported_listing - The data provider did not say which currency AAPL reports in.
```

to

```
502 upstream_error - Market data for this company isn't available right now,
                     so the discount rate can't be worked out. Try again later.
```

on all four canary tickers, TSLA included - which should have been
refused by the suitability guard and never reached it. The site was still
down, for a different retired field in the same family, and the currency
fix had been masking it: `currency_pair_of` raised before `_resolve_shares`
was ever called.

Measured against the fundamentals-timeseries endpoint for AAPL that day:

| type | rows |
| --- | --- |
| `annualDilutedAverageShares` | 0 |
| `annualBasicAverageShares` | 0 |
| `quarterlyDilutedAverageShares` | 0 |
| `quarterlyBasicAverageShares` | 0 |
| `annualOrdinarySharesNumber` | 4 |
| `annualShareIssued` | 4 |
| `quarterlyOrdinarySharesNumber` | 5 |

The *averages* were gone; the point-in-time counts were not. So every
income statement row arrived with `weightedAverageShsOutDil: None`, on
every path, from a laptop as much as from Render - and
`test_production_shape.py` had been documenting "the ANNUAL income
statements carry no share count at all, in any row" since the previous
outage, so this was the second time that fact mattered and the first time
nothing was left behind it.

`_resolve_shares` has five sources. The first three read the statements,
which were empty. The last two - `profile.sharesOutstanding` and
`marketCap / price` - both read a profile built from quoteSummary, which
needs a crumb Yahoo mints for a datacentre IP about once in fourteen
attempts. From a residential IP the fourth source answered and nothing
showed. From Render there was nothing at all, and the refusal came out of
`base_year_from` before suitability ran, which is why even the companies
the model declines to value stopped saying why.

### What was done, and what it costs

`annualOrdinarySharesNumber` and `quarterlyOrdinarySharesNumber` are
still served, crumb-free, over the endpoint the currency fix had just
been pointed at. The count is taken from whichever carries the newest
`asOfDate` and filled into the profile during `fetch_financials` - only
where the quote endpoint supplied nothing, so no working valuation
changes its denominator.

Three things about it are worth keeping in view.

**It is a snapshot, not an average.** A weighted diluted average accounts
for shares issued partway through the year and for convertibles that will
become shares; a point-in-time count does neither. It is a worse
denominator than the statements' own figure. It is a far better one than
refusing to value the company, and it is labelled
`statements: OrdinarySharesNumber (point-in-time, no weighted average,
as of YYYY-MM-DD)` wherever it surfaces, rather than inheriting the
`quote: sharesOutstanding` wording that branch used to carry
unconditionally.

**`annualShareIssued` is served and deliberately unused.** Issued and
outstanding differ by the treasury holding: stock a company has
repurchased but not retired is issued and not outstanding, and only the
outstanding count belongs under a per-share figure.

Measured for AAPL on 9 December 2026 the two are identical to the share,
in all four years:

| as of | ordinary | issued | difference |
| --- | --- | --- | --- |
| 2023-09-30 | 15,550,061,000 | 15,550,061,000 | 0 |
| 2024-09-30 | 15,116,786,000 | 15,116,786,000 | 0 |
| 2025-09-30 | 14,773,260,000 | 14,773,260,000 | 0 |
| 2026-09-30 | 14,532,259,000 | 14,532,259,000 | 0 |

Which is the reason to exclude it, not a reason to relax about it. Apple
retires the stock it buys back rather than holding it in treasury, so for
Apple the two names coincide - and Apple is what the canary checks. A
company that does hold treasury stock would be divided by a count that is
too high, would report a per-share value that is too low, and would trip
nothing: not the output, not the canary, not a test. The wrong name
agreeing with the right one on the single ticker we watch is the worst
case, not the safe one.

**The fetch is in `fetch_financials`, not in `_resolve_shares`.** It
belongs next to the figure it fills in, but that is not why. `base_year_from()`
is a pure function of `CompanyFinancials`, every test that fakes a company
does it by faking `fetch_financials`, and a network call inside that call
tree walks straight past all of them - which is how the placeholder ticker
"GOOD" was once valued with Gladstone Commercial's real revenue. The
comment on `CompanyFinancials.ttm` says so, and it was the only thing
standing between this fix and that bug a second time.

### The pattern, now that there are two of it

Both outages were one undocumented field name disappearing, served as
HTTP 200 with no rows. Both were fixed by asking for more names. That
lowers the odds and does not touch the cause: the names are Yahoo's
private vocabulary, and a retired one is indistinguishable from a figure
the company does not report unless something counts the rows.

Two in one week is the argument for EDGAR, tracked as
DCFValaution/dcf-valuation-app#3. XBRL facts carry their own unit, their
accession number, their period and their form type, and the tags are
published US GAAP rather than a vendor's internal naming. The share count
in particular has a real tag,
`WeightedAverageNumberOfDilutedSharesOutstanding` - which is the figure
this fix had to settle for approximating.

## The fourth one did not fail, it just changed every answer

Three retired field names in two days each announced themselves: a
refusal, a 502, an inapplicable multiple. The fourth did not.

`_TTM_SERIES["revenue"]` read `trailingTotalRevenue`, the same name whose
retirement took the reporting currency down. Revenue is the one figure
`fetch_ttm_base` cannot build a base without, so it returned None - for
every company on earth. Nothing raised, nothing was refused, and every
valuation quietly moved from a trailing-twelve-month base to the last
full financial year.

It was found while answering a question about one ticker. Tesla had been
refused for terminal-value dominance and was being valued at $14.24
against a $364.70 price, and the question was whether that was new data
or our own code.

Neither, as it turned out. Measured 9 December 2026:

| | annual FY2025 base | trailing base |
| --- | --- | --- |
| revenue | 94,827 | 103,570 |
| capex | 8,527 | 15,414 |
| operating margin | 5.11% | 5.11% |
| revenue growth | 5.19% | 5.19% |
| terminal growth | 4.00% | 4.00% |
| WACC | 11.63% | 11.63% |
| forecast PV | +$4.64bn | **-$17.6bn** |
| terminal share of EV | 78% | **45x** |
| verdict | $14.24 | **refused** |

Margin, growth, terminal growth and the discount rate are identical. Only
the base moved, and with it capital spending - $15.4bn trailing against
$8.5bn for the financial year, nearly double. That is what made every
forecast year negative, the terminal value 45 times the business, and the
refusal fire. A company the model is built to decline was being given a
price, because one field name had been retired somewhere else entirely.

### How the two wrong answers were ruled out

The margin had collapsed from 17.0% to 5.1% over four years, which is a
real change and the obvious suspect. It is not the cause: overriding the
margin back to 17% still values Tesla, at $39.23, with a terminal share
of 45.7%. Higher margins raise the figure. So does growth - 30% gives
$29.47. Neither reproduces a refusal at any value tried.

The code had changed too, in the same week: an adjustable forecast
horizon, and a fix holding the perpetuity below the discount rate where
it divides. Also not the cause. The 1 December code, in a throwaway
worktree against today's data, returns the same figures to four
significant digits: terminal share 0.7803, forecast PV 4,640, equity
56,301. `TV_REFUSAL_SHARE` has been 1.50 since it was introduced, and the
horizon default is still ten years.

The decisive test was restoring the trailing base in memory and leaving
everything else alone. Tesla was refused again, at 45x, with the forecast
summing to -$17.6bn.

### What it says about silent degradation

The app disclosed the fallback, per company, in the sentence it is
supposed to:

> This valuation uses the last full financial year rather than the latest
> twelve months, because the data source reported no trailing revenue
> figure. For a company that has grown or shrunk since, the starting
> point is out of date and every figure built on it with it.

That is honest, and it was not enough. Nothing aggregated it, so nobody
could see that it was true of every company at once rather than of the
odd awkward filer. The canary passed throughout, because the figures
stayed inside its value-against-price band - the band was never the
question.

A check that every company has lost the same optional input would have
caught this on 8 December. A per-company disclosure cannot, because the
reader of one valuation has no way to know it is universal.

## The figure was right and the divisor was not

10 December 2026. A question about one ticker - why Novo Nordisk valued at
$141.65 against a $41.38 price - turned out to be two faults, and the
larger one had been shipped that afternoon by the commit that restored the
trailing base.

### What the measurements said

| | value | price | ratio | depositary ratio |
| --- | --- | --- | --- | --- |
| TM | $20.08 | $209.53 | 0.10x | 1 ADR = 10 shares |
| TSM | $70.15 | $340.49 | 0.21x | 1 ADR = 5 shares |
| BABA | $21.05 | $87.89 | 0.24x | 1 ADS = 8 shares |
| SONY | $23.95 | $25.89 | 0.92x | 1:1 |
| ASML | $653.88 | $1,310.88 | 0.50x | 1:1 |
| SAP | $119.57 | $210.26 | 0.57x | 1:1 |
| AAPL | $193.56 | $352.90 | 0.55x | n/a |
| NVO | $141.56 | $41.57 | 3.41x | 1:1, and a separate fault |

The ratio column is the depositary ratio, and the 1:1 listings sit beside
AAPL's 0.55x on pure dollars. Toyota's equity value came to $236.5bn
against a $245.9bn market capitalisation, four per cent apart. The company
was valued correctly and then divided by the whole company's ordinary
share count while being compared with the price of an ADR.

### How it got there, which is the part worth remembering

Nobody wrote a bug. Four correct decisions composed into one:

1. `_TTM_SERIES["shares_diluted"]` read `trailingDilutedAverageShares`,
   which is quoted on the ADR basis. Right.
2. Yahoo retired it. Not ours.
3. From 8 December the trailing base was gone entirely, so the quote's
   `sharesOutstanding` answered - also ADR basis. Right, and by luck.
4. The trailing base was restored with `shares_diluted` still retired, so
   it fell through to `shares_ordinary`, the whole company's count.

Step 4 came with a deliberate decision not to give `shares_diluted` a
fallback, on the grounds that a point-in-time count is not a weighted
average. That reasoning was correct and incomplete. `OrdinarySharesNumber`
is also a different share BASIS, not merely a different measurement, and
nothing in the code or the comment said so. The guard was against the
wrong axis.

### The second fault: a revenue series that is not the revenue

Both `TotalRevenue` names are retired, so the fallback is
`OperatingRevenue`. For NVO that reports DKK 729.42bn, where its own
income statement reconciles twice to DKK 309.06bn:

    GrossProfit    250.28 + CostOfRevenue   58.79 = 309.06
    TotalExpenses  181.41 + OperatingIncome 127.66 = 309.06

Gross revenue set against net-basis costs. The net margin on 309.06bn is
33.1%, which is Novo; on 729.42bn it is 14%, which is nobody.

Across seventeen tickers that reconstruction equals `OperatingRevenue`
exactly for fifteen, is 3.6% below for BABA - plausibly a real
definitional difference - and is wrong only for NVO. So the reconstruction
is a better fallback than the series we chose, and it was available all
along.

### What ruled out the obvious explanation

The hypothesis was currency: DKK figures over ADR shares, or a rate
applied twice or not at all. It is not, and one comparison settles it.
SONY and TM both report in JPY and take the same rate from the same
source. SONY came out at 0.92x and TM at 0.10x. A currency fault cannot
be selective between two companies sharing a currency and a rate.

Every revenue also lands at the right dollar scale once converted - TM
$314bn, TSM $115bn, ASML $35.5bn - which is not what a doubled or missing
conversion looks like.

### Why the response was a refusal rather than a fix

Neither fault is about being foreign. A depositary ratio is a listing
structure and a revenue series is a revenue series. But every listing that
reaches either one today reports in a currency other than US dollars, and
a reader cannot be expected to notice that a figure is out by the
depositary ratio of a listing nobody mentioned. So non-USD reporters are
refused, by `UnsupportedListingError`, until the basis is established per
figure rather than assumed.

The two currency tests that pin the conversion clause now hold that gate
off deliberately. The machinery is correct and has to stay correct for
when the gate comes off; a feature gated out of reach is a feature nobody
notices rotting.
