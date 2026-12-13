import 'package:flutter/material.dart';

import 'account_service.dart';
import 'google_sign_in_button.dart';
import 'main.dart' show showPrivacySheet, showTermsSheet;
import 'release_log.dart';
import 'theme.dart';
import 'ui.dart';

/// The first thing a new reader sees, and the only screen that asks them
/// to decide anything before they have seen the app work.
///
/// It exists because the app's two honest qualifications - that the
/// figures come from the company's own filings, and that none of it is
/// advice - were previously discoverable only after a valuation, which is
/// after the point they matter.
///
/// WHAT IT MUST NOT DO
/// -------------------
/// Cost anybody their free valuations. Signing in from here is the SAME
/// `AccountService.signIn()` the rest of the app calls, deliberately, not
/// a parallel path: that call keeps the anonymous uid and its counter
/// through a cancelled or failed sign-in, and a second implementation
/// would be a second chance to get that wrong.
///
/// A failure here is therefore not a dead end. The reader is told, and
/// "Continue as guest" is still sitting underneath - with the allowance
/// they walked in with.
class WelcomeScreen extends StatefulWidget {
  const WelcomeScreen({
    super.key,
    required this.accounts,
    required this.onAnswered,
  });

  final AccountService accounts;

  /// Called once they have chosen, either way. The caller records that
  /// and moves on; this screen does not write the flag itself, because
  /// "they chose" and "we stored it" are different facts and only the
  /// caller knows whether the second one matters.
  final VoidCallback onAnswered;

  @override
  State<WelcomeScreen> createState() => _WelcomeScreenState();
}

class _WelcomeScreenState extends State<WelcomeScreen> {
  bool _busy = false;
  String? _error;

  Future<void> _signIn() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.accounts.signIn();
      if (!mounted) return;
      widget.onAnswered();
    } on AccountError catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        // Cancelling is not a failure and must not be dressed as one.
        // They closed the Google window; the screen simply comes back.
        _error = e.message == cancelled ? null : e.message;
      });
    } catch (e, stack) {
      // Whatever it was, the spinner stops. A button that cannot stop
      // saying "Signing in…" is indistinguishable from a hung app.
      logFailure('welcome sign-in', e, stack);
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = 'Signing in did not finish. Please try again.';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;

    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(
                AppSpacing.xl, AppSpacing.xxl, AppSpacing.xl, AppSpacing.xl),
            child: ConstrainedBox(
              // The column stops widening long before the window does.
              // A welcome screen set in full-width lines on a desktop
              // monitor is a wall, not an introduction.
              constraints: const BoxConstraints(maxWidth: 420),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Row(
                    children: [
                      const BrandMark(size: 34),
                      const SizedBox(width: AppSpacing.md),
                      Text('Intrinsic', style: context.text.headlineSmall),
                    ],
                  ),
                  const SizedBox(height: AppSpacing.xxl),
                  Text(
                    'What a company is worth,\nfrom its own filings',
                    style: context.text.headlineMedium,
                  ),
                  const SizedBox(height: AppSpacing.lg),
                  Text(
                    'Intrinsic estimates what a listed company is worth by '
                    'forecasting the cash it is expected to produce, using '
                    'figures taken from the accounts it files — not from '
                    "anyone's opinion of it.",
                    style: context.text.bodyMedium
                        ?.copyWith(color: colors.textSecondary),
                  ),
                  const SizedBox(height: AppSpacing.xxl),
                  const _WelcomePoint(
                    icon: Icons.description_outlined,
                    title: 'Every assumption is shown',
                    detail:
                        'Growth, margin, tax and the discount rate are each '
                        'labelled with where they came from, and you can '
                        'change any of them.',
                  ),
                  const _WelcomePoint(
                    icon: Icons.school_outlined,
                    title: 'Built to be learned from',
                    detail:
                        'It is a model to argue with. It is not investment '
                        'advice, and it does not tell you what to buy.',
                  ),
                  const _WelcomePoint(
                    icon: Icons.bookmark_border_rounded,
                    title: 'Sign in to keep your work',
                    detail:
                        'A watchlist and saved valuations, and no limit on '
                        'how many companies you value.',
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  if (_error != null) ...[
                    Callout(text: _error!, tone: Tone.caution),
                    const SizedBox(height: AppSpacing.lg),
                  ],
                  // Full width, like every other primary action in the
                  // app. It was hugging its label, which made the
                  // primary choice look lighter than the secondary one
                  // below it.
                  SizedBox(
                    width: double.infinity,
                    child: SignInWithGoogleButton(
                      key: const Key('welcome-sign-in'),
                      onPressed: _busy ? null : _signIn,
                      busy: _busy,
                    ),
                  ),
                  const SizedBox(height: AppSpacing.md),
                  Center(
                    child: TextButton(
                      key: const Key('welcome-guest'),
                      onPressed: _busy ? null : widget.onAnswered,
                      child: const Text('Continue as guest'),
                    ),
                  ),
                  Center(
                    child: Text(
                      'Guests get three free valuations.',
                      style: context.text.bodySmall
                          ?.copyWith(color: colors.textSecondary),
                    ),
                  ),
                  const SizedBox(height: AppSpacing.lg),
                  // Not the tappable DisclaimerLine the result screen
                  // uses: that one opens a sheet, and a sheet over the
                  // welcome screen puts a second decision in front of
                  // somebody who has not made the first one yet.
                  Text(
                    'Educational estimate, not investment advice. Figures '
                    'come from public filings and may be wrong or out of '
                    'date.',
                    style: context.text.bodySmall
                        ?.copyWith(color: colors.textSecondary),
                  ),
                  // These DO open sheets, which the comment above says
                  // this screen avoids. The distinction is who started
                  // it: that comment is about putting a second decision
                  // in front of somebody unprompted, and a link they
                  // chose to tap is not that. It would be worse to ask
                  // someone to sign in with their Google account while
                  // giving them no way to read the terms first.
                  const SizedBox(height: AppSpacing.sm),
                  Wrap(
                    children: [
                      TextButton(
                        key: const Key('welcome-terms'),
                        onPressed: () => showTermsSheet(context),
                        child: Text('Terms of use',
                            style: context.text.bodySmall),
                      ),
                      TextButton(
                        key: const Key('welcome-privacy'),
                        onPressed: () => showPrivacySheet(context),
                        child:
                            Text('Privacy', style: context.text.bodySmall),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _WelcomePoint extends StatelessWidget {
  const _WelcomePoint({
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
