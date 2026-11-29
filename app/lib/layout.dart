import 'package:flutter/widgets.dart';

/// Where the navigation moves from the bottom of the screen to the side.
///
/// 600 logical pixels is Material's own compact/medium boundary, and this
/// app had no width convention of its own to follow - the only other
/// width rule in the codebase switches a two-column grid at 320.
///
/// The reason the navigation moves at all: on a wide browser window a bar
/// pinned to the bottom edge puts the controls as far from the content as
/// the window allows, and spends vertical space - which is the scarce
/// axis for a valuation, since the result is a long column. A rail spends
/// horizontal space instead, which a wide window has going spare, and
/// keeps the destinations beside what they lead to.
///
/// Named rather than written out at each use, because a breakpoint that
/// appears twice is a breakpoint that will eventually disagree with
/// itself.
const double kRailBreakpoint = 600;

/// How wide the content itself is allowed to get.
///
/// The rail fixed where the navigation sits on a wide window and exposed
/// a problem that had always been there and never been visible: with no
/// wide layout to meet, nothing stopped the content filling the window.
/// A watchlist row stretched across 1200 pixels puts its ticker and its
/// figure at opposite ends of the screen, and a line of explanation at
/// that measure is a line nobody finishes.
///
/// 960 is a reading measure for this content, not a grid unit: the result
/// is a column of cards and prose, and this is about where a line stops
/// being comfortable to track back from.
const double kContentMaxWidth = 960;

/// Whether this width should use the side rail rather than the bottom bar.
bool usesRail(double width) => width >= kRailBreakpoint;

/// Whether the enclosing view is wide enough for the rail.
///
/// Reads the nearest MediaQuery, so it answers for the window a test or
/// the harness has set up rather than for the physical screen.
bool usesRailOf(BuildContext context) =>
    usesRail(MediaQuery.sizeOf(context).width);
