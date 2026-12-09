/// A rule under the header, and the boundary it is supposed to mark.
///
/// WHAT WAS REPORTED
/// -----------------
/// "When the result scrolls, content slides under the pinned search
/// header and shows half-cut text." On a second look that is the ordinary
/// clip at the top of a scroll view, not a bug, so the fix was downgraded
/// to a hairline under the header while content is beneath it.
///
/// WHERE THE FIRST ATTEMPT PUT IT
/// ------------------------------
/// On the AppBar, through Material's own `scrolledUnderElevation`. That
/// is right on every screen whose header IS the bar. It is wrong on the
/// Value screen, where the search field is pinned BELOW the bar and
/// outside the scroll view: the rule landed between two parts of the same
/// header and left the edge content actually crosses unmarked. Nothing
/// caught that, because a widget test was never asked where the line was.
/// These tests ask.
library;

import 'package:dcf_app/main.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/ui.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'narrow_width_test.dart' show Backend, valueTicker;

/// A pinned header above a scroll view, which is the shape the Value
/// screen has: the Scaffold supplies the [ScrollNotificationObserver]
/// that carries the scroll position up to the divider.
Widget _pinnedOver(Widget scrollable) => MaterialApp(
  theme: buildLightTheme(),
  home: Scaffold(
    appBar: AppBar(title: const Text('Intrinsic')),
    body: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const ScrolledUnderDivider(
          child: Padding(
            padding: EdgeInsets.all(16),
            child: Text('search field'),
          ),
        ),
        Expanded(child: scrollable),
      ],
    ),
  ),
);

Widget _rows({int count = 40}) => ListView.builder(
  itemCount: count,
  itemBuilder: (_, i) => SizedBox(height: 60, child: Text('row $i')),
);

/// The colour of the divider's bottom border, as rendered.
Color _ruleColour(WidgetTester tester) {
  final box = tester.widget<DecoratedBox>(
    find.descendant(
      of: find.byType(ScrolledUnderDivider),
      matching: find.byType(DecoratedBox),
    ),
  );
  return ((box.decoration as BoxDecoration).border! as Border).bottom.color;
}

void main() {
  testWidgets('no rule until something is under the header', (tester) async {
    // At the top of the page there is nothing beneath the header, and a
    // line there would be decoration rather than information.
    await tester.pumpWidget(_pinnedOver(_rows()));

    expect(_ruleColour(tester), Colors.transparent);
  });

  testWidgets('the rule appears once content is beneath it', (tester) async {
    await tester.pumpWidget(_pinnedOver(_rows()));
    await tester.drag(find.text('row 2'), const Offset(0, -200));
    await tester.pump();

    expect(_ruleColour(tester), AppColors.light.hairline);
  });

  testWidgets('and goes again when the page returns to the top', (
    tester,
  ) async {
    await tester.pumpWidget(_pinnedOver(_rows()));
    await tester.drag(find.text('row 2'), const Offset(0, -200));
    await tester.pump();
    await tester.drag(find.text('row 5'), const Offset(0, 400));
    await tester.pumpAndSettle();

    expect(_ruleColour(tester), Colors.transparent);
  });

  testWidgets('a scroll view nested in the page does not light it', (
    tester,
  ) async {
    // Only the page passing under the header counts. A list inside a card
    // in the page is a scroll view too, and without the depth check its
    // first drag would draw a rule across a header that nothing had moved
    // beneath.
    //
    // This case used to be written with a horizontal carousel, and that
    // was no test at all: an axis check elsewhere caught it, so the depth
    // check could be deleted and the test still passed. Nothing in this
    // app scrolls sideways; a nested vertical list is the shape the guard
    // is really for.
    await tester.pumpWidget(_pinnedOver(
      ListView(
        children: [
          SizedBox(
            height: 200,
            child: ListView(
              key: const Key('inner'),
              children: [
                for (var i = 0; i < 20; i++)
                  SizedBox(height: 50, child: Text('inner $i')),
              ],
            ),
          ),
          for (var i = 0; i < 20; i++)
            SizedBox(height: 60, child: Text('row $i')),
        ],
      ),
    ));
    await tester.drag(find.text('inner 1'), const Offset(0, -150));
    await tester.pump();

    expect(_ruleColour(tester), Colors.transparent);
    // The inner list really did move; this is not a test of nothing.
    expect(find.text('inner 1'), findsNothing);
  });

  testWidgets('the header keeps its height when the rule arrives', (
    tester,
  ) async {
    // Transparent rather than absent. A border that appears would push
    // the whole page down a pixel on the first touch of the scroll.
    await tester.pumpWidget(_pinnedOver(_rows()));
    final before = tester.getSize(find.byType(ScrolledUnderDivider));

    await tester.drag(find.text('row 2'), const Offset(0, -200));
    await tester.pump();

    expect(tester.getSize(find.byType(ScrolledUnderDivider)), before);
  });

  testWidgets('it survives having no observer to listen to', (tester) async {
    // Outside a Scaffold there is no ScrollNotificationObserver. The
    // divider has to render anyway rather than throw: it is a hairline,
    // and a hairline is never worth a red screen.
    await tester.pumpWidget(const MaterialApp(
      home: ScrolledUnderDivider(child: Text('bare')),
    ));

    expect(find.text('bare'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  group('in the app, where the header is not the bar', () {
    testWidgets('the rule sits under the search field, not above it', (
      tester,
    ) async {
      // THE BUG THE FIRST ATTEMPT SHIPPED. Material drew its rule at the
      // bottom of the AppBar, which on this screen is ABOVE the search
      // field - a line between two halves of the same header, while the
      // edge content really passes under stayed unmarked.
      tester.view.physicalSize = const Size(400, 900);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);

      await tester.pumpWidget(DcfApp(api: Backend().api(), path: '/'));
      await tester.pumpAndSettle();

      final rule = tester.getRect(find.byType(ScrolledUnderDivider)).bottom;
      final field = tester.getRect(find.byType(TextField).first).bottom;
      expect(rule, greaterThan(field));
    });

    testWidgets('and the bar does not draw a second one', (tester) async {
      tester.view.physicalSize = const Size(400, 900);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);

      await tester.pumpWidget(DcfApp(api: Backend().api(), path: '/'));
      await tester.pumpAndSettle();
      await valueTicker(tester, 'AAPL');
      await tester.pumpAndSettle();

      final bar = tester.widget<AppBar>(find.byType(AppBar).first);
      expect(bar.scrolledUnderElevation, 0);
    });
  });
}
