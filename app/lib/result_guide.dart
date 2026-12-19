import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'release_log.dart';
import 'theme.dart';
import 'ui.dart';

/// Whether the reader has DISMISSED the guide to reading a result - not
/// whether they have seen one.
///
/// Same distinction, and for the same reason, as [WelcomeState]: somebody
/// who scrolls past the card without reading it has seen it and decided
/// nothing. The flag is written when they tap it away, and at no other
/// point.
///
/// Every read and write is wrapped, because storage can be unavailable - a
/// private window, blocked site data, a platform channel that is not ready
/// - and the answer to "I cannot tell" is to show the guide. One card too
/// many is a recoverable mistake; a first valuation with nothing
/// explaining it is the thing this exists to prevent.
class ResultGuideState {
  ResultGuideState({SharedPreferencesAsync? prefs})
      : prefs = prefs ?? SharedPreferencesAsync();

  final SharedPreferencesAsync prefs;

  static const _key = 'result_guide_dismissed';

  Future<bool> dismissed() async {
    try {
      return await prefs.getBool(_key) ?? false;
    } catch (e, stack) {
      logFailure('result guide read', e, stack);
      return false;
    }
  }

  Future<void> markDismissed() async {
    try {
      await prefs.setBool(_key, true);
      logStep('result guide', 'dismissed');
    } catch (e, stack) {
      // They still lose the card for this session, because the widget
      // does not wait on this to hide itself. The cost of the write
      // failing is seeing it once more next launch.
      logFailure('result guide write', e, stack);
    }
  }
}

/// In-memory, for tests and the screenshot harness.
class FakeResultGuideState implements ResultGuideState {
  FakeResultGuideState({bool dismissed = false})
      : _dismissed = dismissed;  // ignore: prefer_initializing_formals

  @override
  SharedPreferencesAsync get prefs =>
      throw UnsupportedError('the fake stores nothing');

  bool _dismissed;

  /// What a test asserts on, so "they dismissed it" is observable.
  int marks = 0;

  @override
  Future<bool> dismissed() async => _dismissed;

  @override
  Future<void> markDismissed() async {
    _dismissed = true;
    marks++;
  }
}

/// The four things worth knowing the first time a valuation appears.
///
/// WHY THESE FOUR, and not a tour of the screen. Each one answers a
/// question a first-time reader demonstrably has and the screen does not
/// otherwise answer:
///
///   1. What the big number is. It is an estimate of per-share worth, and
///      the price beside it is the market's. A reader who takes it for a
///      forecast or a target has misread the whole app.
///   2. That the assumptions are not ours. They are derived per company
///      and each is labelled with where it came from, which is the claim
///      the app is built on and the reason to trust any of it.
///   3. That they can be changed. The sliders are the product - the point
///      is to argue with the model, not to receive its answer.
///   4. That how much of the answer sits in the far future is shown. A
///      valuation that is 80% terminal value is a different kind of claim
///      from one that is 40%, and that bar is where it says so.
///
/// Nothing here is a step in a sequence, so there is no Next: a reader who
/// wants one point and not the others should be able to take it and go.
const resultGuidePoints = <(IconData, String, String)>[
  (
    Icons.calculate_outlined,
    'The figure is an estimate, not a target',
    'It is what this model thinks one share is worth, given the '
        'assumptions below. The price next to it is what the market is '
        'paying today. The two disagreeing is the interesting part, not a '
        'prediction that one will move.',
  ),
  (
    Icons.description_outlined,
    'Every assumption says where it came from',
    'Growth, margin, tax and the discount rate are derived from this '
        "company's own filings, and each one is labelled with the figures "
        'it was taken from. Tap any label to see the workings.',
  ),
  (
    Icons.tune_rounded,
    'Change anything you disagree with',
    // Written four times in two days, which is the point of the test that
    // holds it to kLocalEngineMatchesBackend. It promised motion during
    // the drag; the preview went off and the promise became false; the
    // engine's arithmetic caught up and it went back on; a live drag
    // showed the preview correcting itself, because the backend re-derives
    // assumptions the device cannot, and it went off again. This is the
    // wording for the off state, and the only one a reader has actually
    // been shown for more than twenty minutes.
    'Drag a slider, and when you let it go the valuation is worked out '
        'again from your figures. What you changed stays shown against '
        'what it was.',
  ),
  (
    Icons.timelapse_rounded,
    'Check how much is the far future',
    'The terminal value bar shows how much of the answer comes from '
        'beyond the forecast. A high share is not an error, but it means '
        'the estimate rests on assumptions about a long way off.',
  ),
];

/// The card itself, shown once above the first valuation.
///
/// Deliberately NOT an overlay, a spotlight or a stack of steps. It sits
/// in the scroll beside the figures it describes, so a reader can look
/// from a sentence to the thing it is about; it blocks nothing; and it
/// cannot be left half-finished. It also costs no valuation, which a
/// walkthrough that valued a company for them would.
class ResultGuide extends StatelessWidget {
  const ResultGuide({super.key, this.onDismiss, this.heading});

  /// Null in the re-opened sheet, where there is nothing to dismiss: the
  /// reader closes the sheet instead.
  final VoidCallback? onDismiss;

  final String? heading;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return AppCard(
      key: const Key('result-guide'),
      tone: Tone.accent,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            heading ?? 'How to read this',
            style: context.text.titleMedium,
          ),
          const SizedBox(height: AppSpacing.xs),
          Text(
            'Four things worth knowing, once.',
            style: context.text.bodySmall
                ?.copyWith(color: colors.textSecondary),
          ),
          const SizedBox(height: AppSpacing.xl),
          for (final (icon, title, detail) in resultGuidePoints)
            _GuidePoint(icon: icon, title: title, detail: detail),
          if (onDismiss != null)
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton(
                key: const Key('result-guide-dismiss'),
                onPressed: onDismiss,
                child: const Text('Got it'),
              ),
            ),
        ],
      ),
    );
  }
}

class _GuidePoint extends StatelessWidget {
  const _GuidePoint({
    required this.icon,
    required this.title,
    required this.detail,
  });

  final IconData icon;
  final String title;
  final String detail;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.xl),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 19, color: context.scheme.primary),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title, style: context.text.titleSmall),
                const SizedBox(height: 2),
                Text(
                  detail,
                  style: context.text.bodySmall
                      ?.copyWith(color: context.colors.textSecondary),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// The same four points, re-opened on request from the empty state.
///
/// Dismissing the card is meant to be final, so this is how a reader who
/// dismissed it and then wanted it back gets it without having to find a
/// setting. The empty state is the host because it is the screen between
/// valuations: wherever they go next, they were just there.
Future<void> showResultGuideSheet(BuildContext context) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    builder: (context) => SafeArea(
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(
          AppSpacing.xl,
          0,
          AppSpacing.xl,
          AppSpacing.xxl,
        ),
        child: ResultGuide(
          key: const Key('result-guide-sheet'),
          heading: 'How to read a valuation',
        ),
      ),
    ),
  );
}
