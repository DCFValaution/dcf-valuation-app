/// What the reader is told about the free allowance, before the gate.
///
/// Two things, and the restraint between them is the design:
///
///   [FreeCountPill]            a hairline pill in the header, at label
///                              weight. The whole of it, while valuations
///                              remain.
///   [LastFreeValuationCard]    on the LAST one only. The single moment the
///                              count earns any emphasis.
///
/// Both are courtesies. Neither decides anything: the numbers come from
/// response headers the server sets, and the refusal, when it comes, is a
/// 403 that the server alone chooses to send.
library;

import 'package:flutter/material.dart';

import 'allowance.dart';
import 'theme.dart';

class FreeCountPill extends StatelessWidget {
  const FreeCountPill({super.key, required this.allowance});

  final Allowance allowance;

  @override
  Widget build(BuildContext context) {
    final left = allowance.remaining ?? 0;
    return Container(
      key: const Key('free-count-pill'),
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: 5,
      ),
      decoration: BoxDecoration(
        color: context.scheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(AppRadius.chip),
        border: Border.all(color: context.colors.hairline),
      ),
      child: Text(
        // Singular when there is one, because "1 free valuations left" is
        // the kind of thing that makes a reader trust the numbers less.
        left == 1 ? '1 free valuation left' : '$left free valuations left',
        style: context.text.labelSmall?.copyWith(fontWeight: FontWeight.w600),
      ),
    );
  }
}

/// Nothing left, said before they tap rather than after.
///
/// The gate already explains itself when a valuation is refused. This is
/// for the moment BEFORE that: a reader who opens the app with none left
/// used to see an ordinary home screen and find out by being turned
/// down. Now the count is read at launch, so the app knows, and saying
/// so costs one card.
///
/// Deliberately does NOT disable the Value button. Re-opening a company
/// already valued today is free - the marker exists and is not counted
/// twice - so a disabled button would be wrong about what they can do,
/// and wrong in the direction that makes the app look more restrictive
/// than it is.
class FreeValuationsUsedUpCard extends StatelessWidget {
  const FreeValuationsUsedUpCard({super.key, this.limit, this.onSignIn});

  /// How many they had, so the card can count what was spent rather than
  /// assert a number that configuration can change.
  final int? limit;

  final VoidCallback? onSignIn;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final spent = limit == null
        ? 'your free valuations'
        : 'your $limit free valuation${limit == 1 ? '' : 's'}';
    return Container(
      key: const Key('free-valuations-used-up'),
      padding: const EdgeInsets.all(AppSpacing.lg),
      decoration: BoxDecoration(
        color: colors.cautionSurface,
        borderRadius: BorderRadius.circular(AppRadius.card),
        border: Border.all(color: colors.caution.withValues(alpha: 0.3)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.info_outline_rounded, size: 20, color: colors.caution),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  "You've used $spent",
                  style: context.text.titleSmall
                      ?.copyWith(color: colors.caution),
                ),
                const SizedBox(height: 2),
                Text(
                  'Signing in with Google is free and lifts the limit. '
                  'Opening a company you have already valued today still '
                  'costs nothing.',
                  style: context.text.bodySmall?.copyWith(
                    color: colors.caution,
                    height: 1.5,
                  ),
                ),
                if (onSignIn != null) ...[
                  const SizedBox(height: AppSpacing.sm),
                  TextButton(
                    key: const Key('used-up-sign-in'),
                    onPressed: onSignIn,
                    style: TextButton.styleFrom(
                      padding: EdgeInsets.zero,
                      foregroundColor: colors.caution,
                      minimumSize: const Size(0, 32),
                      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                    ),
                    child: const Text('Sign in now'),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class LastFreeValuationCard extends StatelessWidget {
  const LastFreeValuationCard({super.key, this.onSignIn});

  /// Null when there is no account system in this build, in which case the
  /// card still says what is happening and simply offers nothing.
  final VoidCallback? onSignIn;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Container(
      key: const Key('last-free-valuation'),
      padding: const EdgeInsets.all(AppSpacing.lg),
      decoration: BoxDecoration(
        color: colors.cautionSurface,
        borderRadius: BorderRadius.circular(AppRadius.card),
        border: Border.all(color: colors.caution.withValues(alpha: 0.3)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.info_outline_rounded, size: 20, color: colors.caution),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'One free valuation left',
                  style: context.text.titleSmall?.copyWith(
                    color: colors.caution,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  'After that, signing in with Google keeps it going — '
                  'free, and it saves your work too.',
                  style: context.text.bodySmall?.copyWith(
                    color: colors.caution,
                    height: 1.5,
                  ),
                ),
                if (onSignIn != null) ...[
                  const SizedBox(height: AppSpacing.sm),
                  TextButton(
                    key: const Key('last-free-sign-in'),
                    onPressed: onSignIn,
                    style: TextButton.styleFrom(
                      padding: EdgeInsets.zero,
                      foregroundColor: colors.caution,
                      minimumSize: const Size(0, 32),
                      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                    ),
                    child: const Text('Sign in now'),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}
