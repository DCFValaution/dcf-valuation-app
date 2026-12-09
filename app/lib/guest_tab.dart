import 'package:flutter/material.dart';

import 'account_service.dart';
import 'google_sign_in_button.dart';
import 'release_log.dart';
import 'theme.dart';
import 'ui.dart';

/// What Watchlist and Saved show to somebody who has not signed in.
///
/// The app used to reach these two screens through a single button that
/// branched on whether you had an account, and the reasoning written
/// beside it was: "Account for somebody with no account is a page about
/// nothing, and a watchlist for somebody with no watchlist is the same
/// page with a different title."
///
/// That is a fair objection to a BLANK tab and it is what this answers. A
/// tab that explains what signing in buys has a job: it is the only place
/// a guest finds out those features exist, and the alternative - hiding
/// the destinations until they are usable - means nobody discovers them
/// without signing in first, for a reason they have not been told.
///
/// It also keeps the app from opening Firestore streams it has no right
/// to. The shell builds this INSTEAD OF the real screen, so a signed-out
/// reader never subscribes to a collection the rules will refuse.
class GuestTab extends StatefulWidget {
  const GuestTab({
    super.key,
    required this.accounts,
    required this.icon,
    required this.pageTitle,
    required this.title,
    required this.body,
  });

  final AccountService accounts;
  final IconData icon;

  /// The tab's own name - "Watchlist", "Saved" - for the bar at the top.
  ///
  /// Separate from [title], which is the headline INSIDE the tab. This
  /// stands in for the real screen, so it needs the real screen's title
  /// and the system inset that comes with having one; without it a guest
  /// got content drawn over the clock where a signed-in reader did not.
  final String pageTitle;

  /// What this tab would hold, named as the reader would name it.
  final String title;

  /// One or two sentences on what signing in gets them HERE - not a
  /// general pitch for having an account.
  final String body;

  @override
  State<GuestTab> createState() => _GuestTabState();
}

class _GuestTabState extends State<GuestTab> {
  bool _busy = false;
  String? _error;

  Future<void> _signIn() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      // The same call every other entry point makes. It keeps the
      // anonymous uid and the free valuations already counted through a
      // cancelled or failed attempt; a second implementation here would
      // be a second chance to lose them.
      await widget.accounts.signIn();
      if (!mounted) return;
      setState(() => _busy = false);
    } on AccountError catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = e.message == cancelled ? null : e.message;
      });
    } catch (e, stack) {
      logFailure('guest tab sign-in', e, stack);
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
      appBar: AppBar(title: Text(widget.pageTitle)),
      body: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(AppSpacing.xl),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 380),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Icon(widget.icon, size: 40, color: context.scheme.primary),
                const SizedBox(height: AppSpacing.xl),
                Text(
                  widget.title,
                  textAlign: TextAlign.center,
                  style: context.text.titleLarge,
                ),
                const SizedBox(height: AppSpacing.md),
                Text(
                  widget.body,
                  textAlign: TextAlign.center,
                  style: context.text.bodyMedium
                      ?.copyWith(color: colors.textSecondary),
                ),
                const SizedBox(height: AppSpacing.xxl),
                if (_error != null) ...[
                  Callout(text: _error!, tone: Tone.caution),
                  const SizedBox(height: AppSpacing.lg),
                ],
                SignInWithGoogleButton(
                  key: const Key('guest-tab-sign-in'),
                  onPressed: _busy ? null : _signIn,
                  busy: _busy,
                ),
                const SizedBox(height: AppSpacing.md),
                Text(
                  'Signing in is free.',
                  textAlign: TextAlign.center,
                  style: context.text.bodySmall
                      ?.copyWith(color: colors.textSecondary),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
