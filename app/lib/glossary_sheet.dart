/// Tap a term, get the sheet.
///
/// A SHEET RATHER THAN A TOOLTIP, and rather than a separate page.
///
/// A tooltip has to be short enough to hover over, which forces exactly
/// the compression that made the term confusing in the first place. A
/// page takes the reader away from the figure the term qualifies, and
/// coming back is a decision rather than a reflex. The sheet keeps the
/// valuation on screen behind it and closes with a swipe.
///
/// THE ICON IS THE AFFORDANCE, and it is deliberately quiet. These sit
/// beside almost every label on the screen; drawn loudly they would be a
/// field of blue dots competing with the figure. Drawn too quietly they
/// are decoration nobody presses. A small outlined mark in the secondary
/// ink, with the label itself part of the target, is the compromise - the
/// whole phrase is tappable, so it does not ask for a precise tap on a
/// 16-pixel circle.
library;

import 'package:flutter/material.dart';

import 'glossary.dart';
import 'theme.dart';


/// The live values every glossary sheet below this point fills from.
///
/// An inherited scope rather than a parameter threaded through each
/// widget. The labels that need explaining are six layers down inside
/// sliders, stat tiles and table headings, and passing a map through all
/// of them would mean every one of those widgets carrying an argument it
/// does nothing with - and the one that forgets it shows `{wacc}` to a
/// reader.
class GlossaryValues extends InheritedWidget {
  const GlossaryValues({
    super.key,
    required this.values,
    this.details = const {},
    required super.child,
  });

  final Map<String, String> values;

  /// Each assumption's `detail` from the backend, by assumption name.
  ///
  /// Carried here rather than passed to the sheet separately so that the
  /// figures and the sentence explaining them cannot come from different
  /// responses. One scope is built per result; a sheet opened under it
  /// reads both halves from that one object, so "9.52%, because the
  /// company is funded 98.8% by equity" is always one valuation talking.
  /// Pass them apart and nothing stops a stale detail sitting under a
  /// fresh number after a slider moves, which is the exact failure the
  /// preview was turned off to prevent.
  final Map<String, String> details;

  static Map<String, String> of(BuildContext context) =>
      context
          .dependOnInheritedWidgetOfExactType<GlossaryValues>()
          ?.values ??
      const {};

  static Map<String, String> detailsOf(BuildContext context) =>
      context
          .dependOnInheritedWidgetOfExactType<GlossaryValues>()
          ?.details ??
      const {};

  // EQUIVALENT MUTANT, recorded rather than covered: replacing this with
  // a flat `true` survives the suite, and correctly. Over-notifying costs
  // rebuilds and never shows a wrong figure, so the only test that could
  // fail it would be asserting that something did NOT rebuild - a
  // performance claim dressed as a correctness one, and the kind of test
  // that gets deleted the first time it flakes. Both halves ARE covered
  // against under-notifying, which is the direction that puts last
  // response's sentence under this response's number.
  @override
  bool updateShouldNotify(GlossaryValues old) =>
      old.values != values || old.details != details;
}

/// Show the entry for [term], with its tokens filled.
///
/// Silently does nothing when the term has no entry. A missing entry is a
/// bug the drift tests catch, and an error dialog in front of a reader is
/// not the place to report it.
Future<void> showGlossarySheet(
  BuildContext context,
  String term, {
  Map<String, String> values = const {},
  String? provenance,
}) {
  final entry = glossaryFor(term);
  if (entry == null) return Future<void>.value();

  return showModalBottomSheet<void>(
    context: context,
    showDragHandle: true,
    isScrollControlled: true,
    // No explicit maxHeight. Measured on a 320px screen at 200% text,
    // the sheet already takes 592 of 640 pixels and scrolls the rest -
    // adding a 0.9 cap shrank the visible area to 528 and gave the reader
    // LESS of the entry per screen, not more. The clipping this was meant
    // to fix was never clipping: it was the fold, and the entry below it
    // was always reachable. See the fade below for what was actually
    // missing.
    builder: (context) =>
        _GlossarySheet(entry: entry, values: values, provenance: provenance),
  );
}

/// The sheet, with a sign that there is more of it.
///
/// WHAT WAS ACTUALLY WRONG, since the first attempt fixed the wrong
/// thing. The sheet already took 592 of 640 pixels on a small phone at
/// 200% text and scrolled the remainder, so the end of a long entry was
/// always reachable. What it never did was SAY SO: the last visible line
/// sat flush against the bottom edge, which reads as the end of the text
/// rather than the edge of a window onto it.
///
/// A fade over the final few pixels, drawn only while there is something
/// below, is the smallest honest signal - it makes the last line look
/// cut off, which it is, instead of finished.
class _GlossarySheet extends StatefulWidget {
  const _GlossarySheet({
    required this.entry,
    required this.values,
    this.provenance,
  });

  final GlossaryEntry entry;
  final Map<String, String> values;

  /// The backend's own sentence for this figure, or null when the term
  /// is not one of this valuation's assumptions.
  final String? provenance;

  @override
  State<_GlossarySheet> createState() => _GlossarySheetState();
}

class _GlossarySheetState extends State<_GlossarySheet> {
  final _controller = ScrollController();

  /// Whether anything remains BELOW the fold. Drives the fade, which is
  /// a statement about where the reader is.
  bool _more = false;

  /// Whether the entry is longer than the sheet at all. Drives the
  /// scrollbar, which is a statement about the entry - so it stays put
  /// once the reader reaches the end, where the fade correctly goes.
  bool _scrollable = false;

  GlossaryEntry get entry => widget.entry;
  Map<String, String> get values => widget.values;
  String? get provenance => widget.provenance;

  @override
  void initState() {
    super.initState();
    _controller.addListener(_check);
    // After the first layout, because before it there is no extent to
    // compare against and every sheet would claim to have more.
    WidgetsBinding.instance.addPostFrameCallback((_) => _check());
  }

  void _check() {
    if (!mounted || !_controller.hasClients) return;
    final position = _controller.position;
    final more = position.maxScrollExtent - position.pixels > 8;
    final scrollable = position.maxScrollExtent > 0;
    if (more != _more || scrollable != _scrollable) {
      setState(() {
        _more = more;
        _scrollable = scrollable;
      });
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    // The sheet's own background, so the fade ends in the colour
    // behind it rather than in an approximation of it.
    final sheet = Theme.of(context).bottomSheetTheme.backgroundColor ??
        Theme.of(context).colorScheme.surface;
    return SafeArea(
      child: Stack(
        children: [
          _body(context, colors),
          // Only while there is something below. A permanent fade would
          // be a decoration that lies on every short entry.
          if (_more)
            Positioned(
              left: 0,
              right: 0,
              bottom: 0,
              height: 48,
              child: IgnorePointer(
                child: Container(
                  key: const Key('glossary-more-below'),
                  decoration: BoxDecoration(
                    gradient: LinearGradient(
                      begin: Alignment.topCenter,
                      end: Alignment.bottomCenter,
                      colors: [
                        sheet.withValues(alpha: 0),
                        sheet,
                      ],
                    ),
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }

  Widget _body(BuildContext context, AppColors colors) {
    // A thin one, and only on an entry that does not fit.
    //
    // It matters most where the fade helps least: on the web with a
    // mouse, where there is no inertia to discover the scroll by
    // accident, and a reader can sit looking at a sheet with no idea the
    // pointer will do anything inside it.
    return Scrollbar(
      controller: _controller,
      thumbVisibility: _scrollable,
      thickness: 3,
      radius: const Radius.circular(2),
      child: SingleChildScrollView(
        controller: _controller,
        padding: const EdgeInsets.fromLTRB(
            AppSpacing.xxl, 0, AppSpacing.xxl, AppSpacing.xxl),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              entry.term,
              key: const Key('glossary-term'),
              style: context.text.titleLarge
                  ?.copyWith(fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: AppSpacing.lg),
            Text(
              entry.definition,
              key: const Key('glossary-definition'),
              style: context.text.bodyMedium?.copyWith(height: 1.5),
            ),
            const SizedBox(height: AppSpacing.lg),
            // "In this app" is a heading rather than a sentence opener,
            // because the distinction it draws is the whole point: what
            // follows is this model's choice, not the technique in
            // general, and a reader has to be able to see where one ends
            // and the other begins.
            Text(
              'In this app',
              style: context.text.labelLarge?.copyWith(
                fontWeight: FontWeight.w700,
                color: colors.textSecondary,
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            Text(
              fillTokens(entry.inThisApp, values),
              key: const Key('glossary-in-this-app'),
              style: context.text.bodyMedium?.copyWith(height: 1.5),
            ),
            // Below "In this app" rather than above it, because the two
            // answer different questions and the general one comes
            // first: what this model does with the term, and then where
            // THIS company's figure came from. A reader who already
            // knows the term skips the first and finds the second.
            //
            // Null when the term is not one of the valuation's own
            // assumptions - the sections above are written and always
            // true, this one is a particular company's working and does
            // not exist for a term nobody derived.
            if (provenance != null && provenance!.trim().isNotEmpty) ...[
              const SizedBox(height: AppSpacing.lg),
              Text(
                'Where this figure comes from',
                style: context.text.labelLarge?.copyWith(
                  fontWeight: FontWeight.w700,
                  color: colors.textSecondary,
                ),
              ),
              const SizedBox(height: AppSpacing.sm),
              Text(
                capitaliseProvenance(provenance!),
                key: const Key('glossary-provenance'),
                style: context.text.bodyMedium?.copyWith(height: 1.5),
              ),
            ],
            if (entry.maths != null) ...[
              const SizedBox(height: AppSpacing.lg),
              Container(
                key: const Key('glossary-maths'),
                padding: const EdgeInsets.all(AppSpacing.lg),
                decoration: BoxDecoration(
                  color: colors.accentSurface,
                  borderRadius: BorderRadius.circular(AppRadius.control),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'The maths',
                      style: context.text.labelSmall?.copyWith(
                        fontWeight: FontWeight.w700,
                        color: colors.textSecondary,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      fillTokens(entry.maths!, values),
                      style: context.text.bodySmall?.copyWith(height: 1.5),
                    ),
                  ],
                ),
              ),
            ],
            if (entry.seeAlso != null) ...[
              const SizedBox(height: AppSpacing.lg),
              Text(
                key: const Key('glossary-see-also'),
                'See also: ${entry.seeAlso}',
                style: context.text.bodySmall?.copyWith(
                  color: colors.textSecondary,
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

/// A label with the mark that says it can be tapped.
///
/// The whole phrase is the target, not just the icon: a reader reaching
/// for an explanation is reaching for the word they did not understand,
/// and asking them to hit a small circle beside it instead is asking them
/// to aim at the wrong thing.
/// A provenance sentence with its first letter made a capital.
///
/// The backend writes these to follow on from the row they explain - the
/// terminal growth one begins "held at long-run US nominal growth" - so
/// under a heading of their own they start mid-sentence. Under "Where this
/// figure comes from" they are the sentence, and a lowercase opening reads
/// as a fragment someone forgot to finish.
///
/// Only the first character changes. The rest is left exactly as written,
/// because these strings carry currency codes, tickers, a capitalised
/// "CAPM" and people's names, and a general-purpose sentence-caser would
/// damage all four. Text that already starts with a capital, a digit or a
/// symbol is returned untouched.
String capitaliseProvenance(String text) {
  final trimmed = text.trim();
  if (trimmed.isEmpty) return trimmed;
  final first = trimmed[0];
  final upper = first.toUpperCase();
  // Equal for a digit, a symbol, an already-capital letter, and for one
  // half of a surrogate pair, which must not be rebuilt from its halves.
  if (upper == first) return trimmed;
  return '$upper${trimmed.substring(1)}';
}

class GlossaryLabel extends StatelessWidget {
  const GlossaryLabel({
    super.key,
    required this.term,
    this.text,
    this.style,
    this.values = const {},
    this.detailKey,
  });

  /// The glossary key. Also the visible text unless [text] overrides it -
  /// for an eyebrow that reads "INTRINSIC VALUE PER SHARE" above an entry
  /// titled "Intrinsic value per share".
  final String term;
  final String? text;
  final TextStyle? style;
  final Map<String, String> values;

  /// Which assumption's sentence this label stands for, if any.
  ///
  /// A KEY, NOT THE TEXT. The glossary is keyed by the label a screen
  /// shows ("WACC (discount rate)"); the backend's details are keyed by
  /// the assumption's name ("wacc"), and only the row that renders the
  /// slider knows both. So the row names the key and the sheet reads the
  /// sentence from the scope - which keeps the figures and the sentence
  /// one response's, where handing the text in would not.
  ///
  /// Null for a heading or a term nobody derived, and those show no
  /// provenance section at all.
  final String? detailKey;

  @override
  Widget build(BuildContext context) {
  final known = glossaryFor(term) != null;
    final label = Text(text ?? term, style: style);
    // No entry, no affordance. A mark that opens nothing is worse than no
    // mark: it teaches the reader that these do not work.
    if (!known) return label;

    return Semantics(
      button: true,
      hint: 'Explain this term',
      child: InkWell(
        key: Key('glossary-tap-$term'),
        onTap: () => showGlossarySheet(
          context,
          term,
          // What the caller gave, else what the screen is showing.
          values: values.isNotEmpty ? values : GlossaryValues.of(context),
          // Always from the scope, never from the caller, so the
          // sentence and the figures above it are one response's. A
          // label that could be handed its own detail could be handed
          // last valuation's.
          provenance: detailKey == null
              ? null
              : GlossaryValues.detailsOf(context)[detailKey],
        ),
        borderRadius: BorderRadius.circular(AppRadius.chip),
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 2, horizontal: 2),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Flexible(child: label),
              const SizedBox(width: 4),
              Icon(
                Icons.help_outline_rounded,
                size: 13,
                color: context.colors.textSecondary,
              ),
            ],
          ),
        ),
      ),
    );
  }
}
