/// The two things a reader can keep, and the one gate in front of them.
///
/// Both buttons call [requireAccount] first. That is the entire account
/// system from the app's point of view: nothing else in Intrinsic asks who
/// you are, and a test asserts it by driving every other path and finding
/// no sheet.
///
/// Declining costs nothing — the sheet closes and the figure is still on
/// screen — so neither button warns, nags, or explains itself before it is
/// pressed.
library;

import 'dart:async';

import 'package:flutter/material.dart';

import 'account_service.dart';
import 'release_log.dart';
import 'sign_in_sheet.dart';
import 'theme.dart';
import 'user_data_store.dart';

/// Builds the store for a signed-in account. Injected so tests can hand
/// back a fake without Firebase.
typedef StoreFor = UserDataStore Function(Account account);

class SaveActions extends StatefulWidget {
  const SaveActions({
    super.key,
    required this.ticker,
    required this.companyName,
    required this.assumptions,
    required this.value,
    required this.accounts,
    required this.storeFor,
    this.busy = false,
  });

  final String ticker;
  final String? companyName;

  /// Only what the reader changed, which is what a save is for. The
  /// derived model is recomputed on open, so storing it would be storing
  /// today's answer to a question that will be asked again.
  final Map<String, double> assumptions;

  /// Kept beside the save for the comparison only.
  final double? value;

  final AccountService? accounts;
  final StoreFor storeFor;
  final bool busy;

  @override
  State<SaveActions> createState() => _SaveActionsState();
}

class _SaveActionsState extends State<SaveActions> {
  String get ticker => widget.ticker;
  AccountService? get accounts => widget.accounts;
  StoreFor get storeFor => widget.storeFor;
  Map<String, double> get assumptions => widget.assumptions;
  double? get value => widget.value;
  String? get companyName => widget.companyName;

  StreamSubscription<List<WatchlistEntry>>? _watch;
  StreamSubscription<Account?>? _accountWatch;

  /// Whether this company is on the watchlist, or null while unknown -
  /// which is every guest, and a signed-in reader whose list has not
  /// arrived yet. Null shows the neutral label rather than guessing "not
  /// on it": a button that says "Add to watchlist" and flips to "On
  /// watchlist" a second later has told the reader something false.
  bool? _onWatchlist;

  /// A confirmation, not a state. See [_save].
  bool _justSaved = false;

  /// Held so it can be cancelled. An uncancelled timer outlives the
  /// widget - harmless here because of the mounted check, but it keeps
  /// the test binding alive and would hide a real leak next to it.
  Timer? _savedFor;

  @override
  void initState() {
    super.initState();
    _listen();
    _accountWatch = accounts?.changes.listen((_) {
      if (mounted) _listen();
    });
  }

  @override
  void didUpdateWidget(SaveActions old) {
    super.didUpdateWidget(old);
    if (old.ticker != widget.ticker) {
      setState(() {
        _onWatchlist = null;
        _justSaved = false;
      });
      _listen();
    }
  }

  /// Follow the watchlist, so the button says what is true now rather
  /// than what was true when the valuation was built.
  void _listen() {
    _watch?.cancel();
    _watch = null;
    final account = (accounts?.signedIn ?? false) ? accounts!.current : null;
    if (account == null) {
      if (mounted) setState(() => _onWatchlist = null);
      return;
    }
    _watch = storeFor(account).watchlist().listen(
      (rows) {
        if (!mounted) return;
        setState(() => _onWatchlist = rows.any((r) => r.ticker == ticker));
      },
      onError: (Object e) => logFailure('watchlist membership', e),
    );
  }

  @override
  void dispose() {
    _savedFor?.cancel();
    _watch?.cancel();
    _accountWatch?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    // COMPACT, and sized to its labels.
    //
    // Two full-width 48-high buttons were right at the foot of the page,
    // where they were the last thing and had the room. Directly under
    // the figure they would compete with it: the intrinsic value is the
    // thing on this screen, and a pair of slabs immediately beneath it
    // reads as the primary action rather than as two optional ones.
    final watching = _onWatchlist ?? false;
    // Wrap, not Row. "Add to watchlist" beside "Save" overflows a 320dp
    // screen by 122 pixels, and the narrow-width harness says so rather
    // than leaving it to be found on a phone. Wrapping lets the pair sit
    // on one line wherever there is room and stack where there is not,
    // which is better than shortening a label that had to grow to match
    // the tab it fills.
    return Wrap(
      spacing: AppSpacing.sm,
      runSpacing: AppSpacing.sm,
      children: [
        _CompactAction(
          actionKey: const Key('add-to-watchlist'),
          icon:
              watching ? Icons.bookmark_rounded : Icons.bookmark_add_outlined,
          // Named for the place it puts things, so the button and the
          // destination agree. "Watch" was a verb for a tab called
          // Watchlist.
          label: watching ? 'On watchlist' : 'Add to watchlist',
          selected: watching,
          onPressed: widget.busy ? null : () => _toggleWatchlist(context),
        ),
        _CompactAction(
          actionKey: const Key('save-valuation'),
          icon: _justSaved ? Icons.check_rounded : Icons.save_outlined,
          label: _justSaved ? 'Saved' : 'Save',
          selected: _justSaved,
          onPressed: widget.busy ? null : () => _save(context),
        ),
      ],
    );
  }

  /// On and off, because being on a watchlist is a state and not an
  /// event. The Watchlist tab can already remove; a button here that
  /// could only ever add would make this the one place the state was
  /// one-way.
  Future<void> _toggleWatchlist(BuildContext context) async {
    final account = await requireAccount(context, accounts,
        reason: 'Add $ticker to your watchlist');
    if (account == null || !context.mounted) return;

    final store = storeFor(account);
    final wasOn = _onWatchlist ?? false;
    if (wasOn) {
      await store.removeTicker(ticker);
      if (context.mounted) {
        _say(context, '$ticker removed from your watchlist.');
      }
    } else {
      await store.addTicker(ticker);
      if (context.mounted) _say(context, '$ticker is on your watchlist.');
    }
    // The stream reports the truth. This only covers the gap before it
    // arrives, and a store in a test that never emits.
    if (mounted) setState(() => _onWatchlist = !wasOn);
  }

  Future<void> _save(BuildContext context) async {
    final account = await requireAccount(context, accounts,
        reason: 'Save this valuation');
    if (account == null || !context.mounted) return;

    final name = await _askName(context);
    if (name == null || !context.mounted) return;

    await storeFor(account).putSave(
      name: name,
      ticker: ticker,
      assumptions: assumptions,
      savedValue: value,
    );
    if (context.mounted) _say(context, 'Saved as “$name”.');

    // A CONFIRMATION, not a state, and deliberately not a toggle.
    //
    // Saving writes a NEW named save each time, so one company can have
    // several: the derived model, and two arguments with it. There is no
    // single "the save" for this button to turn off, and one that read
    // "Saved" for ever would be claiming to describe something it cannot
    // identify. Removing one belongs on the Saved tab, where the reader
    // can see which.
    if (!mounted) return;
    setState(() => _justSaved = true);
    _savedFor?.cancel();
    _savedFor = Timer(const Duration(seconds: 3), () {
      if (mounted) setState(() => _justSaved = false);
    });
  }

  /// A name, suggested rather than demanded.
  ///
  /// The suggestion names the company and how many assumptions were
  /// changed, because "NVDA" on its own is useless the moment there are
  /// two of them.
  Future<String?> _askName(BuildContext context) {
    final changed = assumptions.length;
    final suggestion = changed == 0
        ? '$ticker — derived model'
        : '$ticker — $changed '
            '${changed == 1 ? 'assumption' : 'assumptions'} changed';

    return showDialog<String>(
      context: context,
      builder: (_) => _SaveNameDialog(suggestion: suggestion),
    );
  }

  static void _say(BuildContext context, String message) {
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
  }
}

/// The name dialog, owning its controller.
///
/// A controller disposed right after `await showDialog` is disposed while
/// the dialog is still animating out, and the field rebuilds once more on
/// the way. Owning it here and disposing in [dispose] is the only version
/// that does not throw on the exit frame.
class _SaveNameDialog extends StatefulWidget {
  const _SaveNameDialog({required this.suggestion});

  final String suggestion;

  @override
  State<_SaveNameDialog> createState() => _SaveNameDialogState();
}

class _SaveNameDialogState extends State<_SaveNameDialog> {
  late final TextEditingController _controller =
      TextEditingController(text: widget.suggestion);

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Save this valuation'),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TextField(
            key: const Key('save-name-field'),
            controller: _controller,
            autofocus: true,
            maxLength: 120,
            decoration: const InputDecoration(labelText: 'Name'),
          ),
          Text(
            'Your assumptions are saved, not the figures. Reopening '
            'recomputes from today’s market data, so you see both what you '
            'assumed and what has moved.',
            style: context.text.labelSmall
                ?.copyWith(color: context.colors.textSecondary, height: 1.4),
          ),
        ],
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Cancel'),
        ),
        FilledButton(
          key: const Key('save-confirm'),
          onPressed: () {
            final text = _controller.text.trim();
            Navigator.of(context)
                .pop(text.isEmpty ? widget.suggestion : text);
          },
          child: const Text('Save'),
        ),
      ],
    );
  }
}


/// One of the two optional actions above the fold.
///
/// Sized to its label rather than stretched, and 40 high rather than 48:
/// still a comfortable touch target, visibly lighter than the primary
/// Value button, and short enough that the pair does not crowd the
/// figure they sit under.
class _CompactAction extends StatelessWidget {
  const _CompactAction({
    required this.actionKey,
    required this.icon,
    required this.label,
    required this.onPressed,
    this.selected = false,
  });

  final Key actionKey;
  final IconData icon;
  final String label;
  final VoidCallback? onPressed;

  /// Done, or on. Tinted rather than filled: these stay secondary to the
  /// figure above them even when reporting success.
  final bool selected;

  @override
  Widget build(BuildContext context) {
    return OutlinedButton.icon(
      key: actionKey,
      onPressed: onPressed,
      icon: Icon(icon, size: 17),
      label: Text(label),
      style: OutlinedButton.styleFrom(
        minimumSize: const Size(0, 40),
        padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg),
        visualDensity: VisualDensity.compact,
        foregroundColor: selected ? context.scheme.primary : null,
        backgroundColor: selected ? context.colors.accentSurface : null,
        side: BorderSide(
          color: selected ? context.scheme.primary : context.colors.hairline,
        ),
      ),
    );
  }
}
