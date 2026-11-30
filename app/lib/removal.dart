/// One definition of "remove", shared by the Watchlist and Saved tabs.
///
/// WHAT CAME BEFORE
/// ----------------
/// The two tabs disagreed, in opposite directions. A watchlist row could
/// only be swiped away, with no visible control, no confirmation and no
/// way back: the row was simply gone, and on a desktop browser - where
/// there is no swipe - it could not be removed at all. A save could only
/// be removed through a "⋯" menu behind a confirmation dialog, and could
/// not be swiped.
///
/// So one tab asked permission for everything and the other asked for
/// nothing, and neither could be undone. Both now do the same three
/// things: a visible control, a swipe where there is a finger, and an
/// undo bar instead of a dialog.
///
/// WHY UNDO AND NOT A DIALOG
/// -------------------------
/// A dialog asks before an action that is almost always intended, which
/// makes every removal cost two taps to protect the rare mistake. Undo
/// inverts that: removal is one gesture, and the rare mistake costs one
/// tap to repair. It only works if the undo genuinely restores - which is
/// why both stores grew a restore that puts the record back as it was,
/// rather than writing a fresh one. See `restoreTicker` and `restoreSave`
/// in user_data_store.dart.
library;

import 'package:flutter/material.dart';

import 'release_log.dart';
import 'theme.dart';

/// How long the undo bar stays up.
///
/// Four seconds is Material's default and is too short for text somebody
/// has to read before deciding; ten leaves a bar sitting over the list
/// long after the reader has moved on. Six is long enough to read
/// "Removed AAPL" and reach the button.
const Duration kUndoWindow = Duration(seconds: 6);

/// Swipe a row away, on touch screens.
///
/// Right-to-left only. A list that moves under a horizontal drag in
/// either direction catches vertical scrolls that were a few degrees off,
/// and this list scrolls vertically.
class SwipeToRemove extends StatelessWidget {
  const SwipeToRemove({
    super.key,
    required this.removalKey,
    required this.child,
    required this.onRemove,
  });

  /// Identifies the row to Flutter's dismiss machinery. Must be stable
  /// and unique within the list, or dismissing one row animates another.
  final Key removalKey;
  final Widget child;
  final VoidCallback onRemove;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Dismissible(
      key: removalKey,
      direction: DismissDirection.endToStart,
      onDismissed: (_) => onRemove(),
      background: Container(
        alignment: Alignment.centerRight,
        padding: const EdgeInsets.only(right: AppSpacing.xl),
        decoration: BoxDecoration(
          color: colors.negativeSurface,
          borderRadius: BorderRadius.circular(AppRadius.control),
        ),
        child: Icon(Icons.delete_outline_rounded, color: colors.negative),
      ),
      child: child,
    );
  }
}

/// The visible control, for every pointer that cannot swipe.
///
/// Swipe is the whole removal story on a phone and none of it on a
/// desktop browser, which is where this app is read most. A row with no
/// button there is a row that cannot be removed.
class RemoveButton extends StatelessWidget {
  const RemoveButton({
    super.key,
    required this.tooltip,
    required this.onPressed,
  });

  /// Names what goes, not just the verb: "Remove AAPL" rather than
  /// "Remove", because a tooltip on the twelfth row of a list has to say
  /// which row it belongs to.
  final String tooltip;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    return IconButton(
      icon: const Icon(Icons.close_rounded, size: 18),
      tooltip: tooltip,
      onPressed: onPressed,
      visualDensity: VisualDensity.compact,
      padding: EdgeInsets.zero,
      constraints: const BoxConstraints(minWidth: 40, minHeight: 40),
      style: IconButton.styleFrom(foregroundColor: context.colors.neutral),
    );
  }
}

/// Say what was removed, and offer it back.
///
/// TAKES THE MESSENGER, NOT A CONTEXT, ON PURPOSE
/// ----------------------------------------------
/// Removing a row unmounts it, and the row's own BuildContext is the one
/// a caller has to hand. Looking the messenger up after the write would
/// find a dead context and the bar would silently never appear - the
/// failure mode being that removal looks exactly as it did before, with
/// no undo and no error. Callers resolve [ScaffoldMessenger.of] BEFORE
/// the write, while the row is still in the tree, and the state object
/// they get outlives it.
///
/// Replaces whatever bar is already up rather than queueing behind it:
/// three quick removals used to mean the undo for the first was eighteen
/// seconds away, by which time the reader had stopped looking. The bar
/// always describes the most recent removal, which is the one somebody
/// reaching for undo means.
void showUndoBar(
  ScaffoldMessengerState messenger, {
  required String message,
  required Future<void> Function() onUndo,
  required String what,
}) {
  messenger.hideCurrentSnackBar();
  messenger.showSnackBar(
    SnackBar(
      key: const Key('undo-removal'),
      content: Text(message),
      duration: kUndoWindow,
      behavior: SnackBarBehavior.floating,
      action: SnackBarAction(
        label: 'Undo',
        onPressed: () {
          // Nothing awaits this: the bar is already closing, and the list
          // repaints from the store's stream when the write lands. A
          // failure is logged rather than shown, because the row
          // reappearing or not is the report.
          onUndo().catchError((Object e) => logFailure('undo $what', e));
        },
      ),
    ),
  );
}
