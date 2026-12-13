import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'feedback.dart';
import 'theme.dart';

/// Open the reader's mail app, and if there isn't one, show the address.
///
/// The fallback is the whole reason this is a function rather than three
/// call sites each calling [openFeedbackEmail]. On the web a browser with
/// no mail handler registered does nothing at all - no error, no window,
/// no hint that the tap was received. A reader who has just tried to
/// report a bug and watched nothing happen has been given a second bug.
///
/// So when nothing opened, the address is put on screen where it can be
/// copied. That is the only useful thing left to do, and it is better
/// than an error message about something the reader cannot fix.
Future<void> sendFeedback(BuildContext context, FeedbackDraft draft) async {
  final opened = await openFeedbackEmail(draft);
  if (opened || !context.mounted) return;
  await showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    builder: (context) => _AddressSheet(draft: draft),
  );
}

class _AddressSheet extends StatelessWidget {
  const _AddressSheet({required this.draft});

  final FeedbackDraft draft;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return SafeArea(
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(
          AppSpacing.xl,
          0,
          AppSpacing.xl,
          AppSpacing.xxl,
        ),
        child: Column(
          key: const Key('feedback-address-sheet'),
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('No mail app opened', style: context.text.titleMedium),
            const SizedBox(height: AppSpacing.xs),
            Text(
              'This browser has no mail app registered, so nothing could '
              'be opened for you. The address is below.',
              style: context.text.bodySmall
                  ?.copyWith(color: colors.textSecondary),
            ),
            const SizedBox(height: AppSpacing.xl),
            // SELECTABLE, not just copyable. A reader who wants to read
            // it out, or copy half of it, should not be forced through a
            // button to do so.
            SelectableText(
              kFeedbackEmail,
              key: const Key('feedback-address'),
              style: context.text.titleSmall,
            ),
            const SizedBox(height: AppSpacing.lg),
            Row(
              children: [
                FilledButton.icon(
                  key: const Key('feedback-copy-address'),
                  onPressed: () async {
                    await Clipboard.setData(
                      const ClipboardData(text: kFeedbackEmail),
                    );
                    if (!context.mounted) return;
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(content: Text('Address copied')),
                    );
                  },
                  icon: const Icon(Icons.copy_rounded, size: 18),
                  label: const Text('Copy address'),
                ),
                const SizedBox(width: AppSpacing.md),
                TextButton(
                  key: const Key('feedback-copy-message'),
                  onPressed: () async {
                    // The drafted body too, because retyping the version
                    // and the ticker by hand is how a report arrives
                    // without them.
                    await Clipboard.setData(
                      ClipboardData(text: '${draft.subject}\n\n${draft.body}'),
                    );
                    if (!context.mounted) return;
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(content: Text('Message copied')),
                    );
                  },
                  child: const Text('Copy the message too'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

/// "Report a problem with this valuation", for the end of a result.
///
/// Carries the ticker and the figure actually on screen, so a report
/// arrives with the two facts that make it reproducible. Nothing else
/// about the reader travels with it - see [FeedbackDraft].
class ReportThisValuation extends StatelessWidget {
  const ReportThisValuation({
    super.key,
    required this.ticker,
    this.figure,
  });

  final String ticker;

  /// As displayed, string and all, because "what the reader saw" is the
  /// fact worth sending - not a number re-derived here that may round or
  /// format differently from the one on screen.
  final String? figure;

  @override
  Widget build(BuildContext context) {
    return Align(
      alignment: Alignment.centerLeft,
      child: TextButton.icon(
        key: const Key('report-this-valuation'),
        onPressed: () => sendFeedback(
          context,
          FeedbackDraft.problem(ticker: ticker, figure: figure),
        ),
        icon: const Icon(Icons.flag_outlined, size: 16),
        label: Text(
          'Report a problem with this valuation',
          style: context.text.bodySmall,
        ),
      ),
    );
  }
}

/// The address itself, selectable and copyable, under the feedback rows.
///
/// A tap on "Send feedback" hands a `mailto:` to the platform, and on the
/// web the platform's answer cannot be trusted: Chrome reports the launch
/// as successful whether or not a mail client exists, so a reader with
/// none sees the tap do nothing at all and gets no fallback sheet, because
/// nothing told us to show one. `launchUrl`'s return value is the only
/// signal there is.
///
/// So the address is also just there, in text, as the thing that cannot
/// fail. Quiet enough not to compete with the buttons above it.
class FeedbackAddressLine extends StatelessWidget {
  const FeedbackAddressLine({super.key});

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final messenger = ScaffoldMessenger.maybeOf(context);

    return Padding(
      key: const Key('about-feedback-address'),
      padding: const EdgeInsets.only(
        left: AppSpacing.md,
        top: AppSpacing.xs,
        bottom: AppSpacing.sm,
      ),
      child: Row(
        children: [
          Flexible(
            child: SelectableText(
              kFeedbackEmail,
              key: const Key('about-feedback-address-text'),
              style: context.text.labelSmall?.copyWith(
                color: colors.textSecondary,
              ),
            ),
          ),
          const SizedBox(width: AppSpacing.xs),
          IconButton(
            key: const Key('about-feedback-address-copy'),
            tooltip: 'Copy the address',
            visualDensity: VisualDensity.compact,
            iconSize: 16,
            color: colors.textSecondary,
            icon: const Icon(Icons.copy_rounded),
            onPressed: () async {
              await Clipboard.setData(
                const ClipboardData(text: kFeedbackEmail),
              );
              messenger?.showSnackBar(
                const SnackBar(content: Text('Address copied')),
              );
            },
          ),
        ],
      ),
    );
  }
}
