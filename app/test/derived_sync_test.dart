// A row must not state a number the valuation did not use.
//
// The assumption rows were built once, from the response to the first
// valuation, and never rebuilt. That was fine while every row was either
// derived once or moved by the reader - and wrong the moment the backend
// began deriving one assumption from another.
//
// Dragging MSFT's WACC from 9.52% to 11.50% moves the long-run return on
// capital from 18.37% to 19.36%, because it sits halfway from the return
// the company earns now to its cost of capital. The headline was built
// with 19.36%. The row went on saying 18.37%, with the word `derived`
// next to it. The glossary sheet and the WACC build-up read the response
// directly and had the new figure all along, so the row disagreed with
// the sheet that explains it.
//
// The fixture is a real pair of production responses either side of that
// one override - see tools/generate_derived_sync_fixture.py.

import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:dcf_app/main.dart';
import 'package:dcf_app/valuation_api.dart';

import 'json_response.dart';

Map<String, dynamic> _fixture() =>
    jsonDecode(File('test/fixtures/derived_sync_case.json').readAsStringSync())
        as Map<String, dynamic>;

double _assumption(Map<String, dynamic> body, String name) =>
    ((body['assumptions'] as List<dynamic>)
            .cast<Map<String, dynamic>>()
            .firstWhere((a) => a['name'] == name)['value'] as num)
        .toDouble();

/// The label the row prints beside an unchanged value, as the app builds
/// it: `derived`, or `derived (clamped)` once the backend names a bound.
String _sourceLabel(Map<String, dynamic> body, String name) =>
    ValuationSuccess.fromJson(body).assumption(name)!.sourceLabel;

void main() {
  late Map<String, dynamic> fixture;
  late Map<String, dynamic> before;
  late List<Map<String, dynamic>> cases;
  late List<http.Request> posts;

  /// The case under test, chosen per test. The backend below answers with
  /// its response whenever a POST carries the WACC override.
  late Map<String, dynamic> current;
  Map<String, dynamic> after() => current['after'] as Map<String, dynamic>;
  double overridden() =>
      ((current['overrides'] as Map<String, dynamic>)['wacc'] as num).toDouble();

  setUp(() {
    fixture = _fixture();
    before = fixture['before'] as Map<String, dynamic>;
    cases = (fixture['cases'] as List<dynamic>).cast<Map<String, dynamic>>();
    current = cases.first;
    posts = [];
  });

  Map<String, dynamic> caseNamed(String label) =>
      cases.firstWhere((c) => c['label'] == label);

  /// The backend: the underived response to a plain valuation, and the
  /// re-derived one to a POST that carries the WACC override.
  ValuationApi backend() => ValuationApi(
    baseUrl: 'http://test',
    client: MockClient((request) async {
      if (request.method == 'POST') {
        posts.add(request);
        final body = jsonDecode(request.body) as Map<String, dynamic>;
        final overrides =
            (body['overrides'] as Map<String, dynamic>?) ?? const {};
        return jsonResponse(
            overrides.containsKey('wacc') ? after() : before, 200);
      }
      return jsonResponse(before, 200);
    }),
  );

  Future<void> value(WidgetTester tester) async {
    await tester.enterText(find.byType(TextField), fixture['ticker'] as String);
    await tester.tap(find.widgetWithText(FilledButton, 'Value'));
    await tester.pump();
    await tester.pump();
  }

  Finder sliderFor(String name) => find.descendant(
    of: find
        .ancestor(
          of: find.byKey(ValueKey('exact-$name')),
          matching: find.byType(Column),
        )
        .first,
    matching: find.byType(Slider),
  );

  /// What the row prints - the figure a reader actually sees, not the
  /// thumb position.
  String rowText(WidgetTester tester, String name) => tester
      .widget<Text>(
        find
            .descendant(
              of: find.byKey(ValueKey('exact-$name')),
              matching: find.byType(Text),
            )
            .first,
      )
      .data!;

  Future<void> dragWaccAndSettle(WidgetTester tester, double to) async {
    final s = sliderFor('wacc');
    await tester.ensureVisible(s);
    tester.widget<Slider>(s).onChanged!(to);
    await tester.pump();
    tester.widget<Slider>(s).onChangeEnd!(to);
    await tester.pump();
    // Past the release debounce, then let the response land.
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
  }

  testWidgets('a re-derived row shows the value the figure was built with', (
    tester,
  ) async {
    await tester.pumpWidget(DcfApp(api: backend()));
    await value(tester);

    final wasDerived = _assumption(before, 'terminal_roic');
    final nowDerived = _assumption(after(), 'terminal_roic');
    expect(
      nowDerived,
      isNot(closeTo(wasDerived, 1e-9)),
      reason: 'the fixture exists to carry a row that moves; re-record it',
    );

    expect(
      rowText(tester, 'terminal_roic'),
      '${(wasDerived * 100).toStringAsFixed(2)}%',
      reason: 'the underived value, before anything is dragged',
    );

    await dragWaccAndSettle(tester, overridden());

    expect(
      rowText(tester, 'terminal_roic'),
      '${(nowDerived * 100).toStringAsFixed(2)}%',
      reason: 'the backend re-derived this from the new WACC and built the '
          'figure with it, so this is what the row has to say',
    );
    expect(
      tester.widget<Slider>(sliderFor('terminal_roic')).value,
      closeTo(nowDerived, 1e-9),
      reason: 'the thumb moves with the number, or they disagree',
    );
  });

  testWidgets('the dragged row keeps its own value and its mark', (
    tester,
  ) async {
    // The trap in the fix: the response carries the override under its own
    // name, so copying every row back would make baseline and slider equal.
    await tester.pumpWidget(DcfApp(api: backend()));
    await value(tester);

    final baseline = _assumption(before, 'wacc');
    await dragWaccAndSettle(tester, overridden());

    expect(
      rowText(tester, 'wacc'),
      '${(overridden() * 100).toStringAsFixed(2)}%',
      reason: 'the reader set this one',
    );
    expect(
      find.textContaining('was ${(baseline * 100).toStringAsFixed(2)}%'),
      findsOneWidget,
      reason: 'what they moved away from stays in view; it is also what the '
          'app diffs against to know the lever is still held',
    );
  });

  testWidgets('and the override is still sent on the next release', (
    tester,
  ) async {
    // The failure this guards is silent: lose the override and the figure
    // reverts to the underived one with nothing on screen to say so.
    await tester.pumpWidget(DcfApp(api: backend()));
    await value(tester);

    await dragWaccAndSettle(tester, overridden());
    posts.clear();
    // A second release of the same lever, at the same place.
    await dragWaccAndSettle(tester, overridden());

    expect(posts, isNotEmpty, reason: 'a release asks the backend again');
    final sent =
        (jsonDecode(posts.last.body) as Map<String, dynamic>)['overrides']
            as Map<String, dynamic>;
    expect(
      sent['wacc'],
      closeTo(overridden(), 1e-9),
      reason: 'the lever is still held, so it still travels',
    );
    expect(
      sent.containsKey('terminal_roic'),
      isFalse,
      reason: 'the reader never set this one. Sending it back would pin a '
          'derived value as an override and stop it following the WACC',
    );
  });

  testWidgets('the label travels with the value, not behind it', (
    tester,
  ) async {
    // A row prints `derived - <what it is>` while it is untouched, so the
    // word is as much on screen as the number. Take the same lever far
    // enough and the re-derived value lands on its ceiling: the backend
    // then says `derived (clamped)`, and a row carrying this response's
    // number under the last one's label would be telling a reader the
    // figure was free to be what it is.
    current = caseNamed('rederived and clamped');
    final wasLabel = _sourceLabel(before, 'terminal_roic');
    final nowLabel = _sourceLabel(after(), 'terminal_roic');
    expect(
      nowLabel,
      isNot(wasLabel),
      reason: 'this case exists to carry a label that changes; re-record it',
    );

    await tester.pumpWidget(DcfApp(api: backend()));
    await value(tester);
    expect(find.textContaining(wasLabel), findsWidgets);

    await dragWaccAndSettle(tester, overridden());

    // A marked row gives up its usual `derived - what it is` line, so a
    // bound has to survive into the mark or the row that most needs
    // explaining is the one explained least.
    expect(
      find.textContaining('moved with your changes · $nowLabel'),
      findsOneWidget,
      reason: 'the bound the backend named is on the row it applies to, '
          'even once that row carries a mark instead of its usual line',
    );
    expect(
      rowText(tester, 'terminal_roic'),
      '${(_assumption(after(), 'terminal_roic') * 100).toStringAsFixed(2)}%',
      reason: 'and the number it was held to',
    );
  });

  testWidgets('a backend that forgets to label an override costs nothing', (
    tester,
  ) async {
    // The response says which rows it derived, and the app knows which it
    // asked for. Both are checked, because the two ways of being wrong do
    // not cost the same: leaving a row alone that could have been
    // refreshed shows a stale number until the next release, while
    // refreshing one the reader is holding throws their figure away,
    // puts the derived one back under it, and says nothing.
    //
    // Not hypothetical. Every stub in the suite that answers each request
    // with one canned body is a backend that does not label overrides,
    // and against the first version of this fix a WACC typed as exactly
    // 10.3% came back reading 9.55%.
    final unlabelled = jsonDecode(jsonEncode(after())) as Map<String, dynamic>;
    for (final a in (unlabelled['assumptions'] as List<dynamic>)
        .cast<Map<String, dynamic>>()) {
      if (a['name'] == 'wacc') a['source'] = 'derived';
    }
    current = {
      'label': 'override not labelled',
      'overrides': current['overrides'],
      'after': unlabelled,
    };

    await tester.pumpWidget(DcfApp(api: backend()));
    await value(tester);
    await dragWaccAndSettle(tester, overridden());

    // The row's number is no test at all here: this stub echoes the
    // override's own value, so 11.50% is on screen either way. What goes
    // if the row is treated as derived is the baseline behind it - and
    // with the baseline equal to the slider, the lever reads as untouched.
    expect(
      rowText(tester, 'wacc'),
      '${(overridden() * 100).toStringAsFixed(2)}%',
      reason: 'the figure the reader set is still the figure on the row',
    );
    expect(
      find.textContaining(
        'was ${(_assumption(before, 'wacc') * 100).toStringAsFixed(2)}%',
      ),
      findsOneWidget,
      reason: 'the lever still reads as held, which is the thing that is '
          'lost when a response forgets to say so',
    );

    posts.clear();
    await dragWaccAndSettle(tester, overridden());
    final sent =
        (jsonDecode(posts.last.body) as Map<String, dynamic>)['overrides']
            as Map<String, dynamic>;
    expect(
      sent['wacc'],
      closeTo(overridden(), 1e-9),
      reason: 'and it still travels, or the next release quietly values the '
          'company at the rate the reader moved away from',
    );

    expect(
      rowText(tester, 'terminal_roic'),
      '${(_assumption(after(), 'terminal_roic') * 100).toStringAsFixed(2)}%',
      reason: 'and the rows nobody is holding still follow the response',
    );
  });

  testWidgets('Reset puts the derived rows back too, not just the figure', (
    tester,
  ) async {
    // Reset needs the sync more than a release does. It rebuilds the
    // sliders from the baseline map, and that map now holds whatever the
    // last response re-derived - so without a sync the rows would come
    // back carrying the overridden run's derivations beside the underived
    // run's figure, which is precisely what Reset is for undoing.
    await tester.pumpWidget(DcfApp(api: backend()));
    await value(tester);
    await dragWaccAndSettle(tester, overridden());
    expect(
      rowText(tester, 'terminal_roic'),
      '${(_assumption(after(), 'terminal_roic') * 100).toStringAsFixed(2)}%',
      reason: 'the drag moved it, as the other tests here establish',
    );

    // Scrolled to first on purpose: a tap on an off-screen button misses,
    // and a miss is a console warning rather than a failure - so the test
    // goes green against a Reset that was never pressed.
    final reset = find.widgetWithText(TextButton, 'Reset');
    await tester.ensureVisible(reset);
    await tester.pumpAndSettle();
    await tester.tap(reset);
    await tester.pump();
    await tester.pumpAndSettle();

    expect(
      rowText(tester, 'terminal_roic'),
      '${(_assumption(before, 'terminal_roic') * 100).toStringAsFixed(2)}%',
      reason: 'back to what the company derives on its own, which is the '
          'figure Reset just put on screen',
    );
    expect(
      rowText(tester, 'wacc'),
      '${(_assumption(before, 'wacc') * 100).toStringAsFixed(2)}%',
      reason: 'and the lever the reader was holding is let go of',
    );
    // Spelt out rather than searching for `was `, which also matches the
    // prose of a caveat: "the trailing revenue figure was rebuilt from
    // the income statement".
    expect(
      find.textContaining(
        'was ${(_assumption(before, 'wacc') * 100).toStringAsFixed(2)}%',
      ),
      findsNothing,
      reason: 'nothing is held any more, so no row is marked as changed',
    );
  });

  group('the mark on a row the reader did not move', () {
    testWidgets('says what it was, and that something else moved it', (
      tester,
    ) async {
      await tester.pumpWidget(DcfApp(api: backend()));
      await value(tester);
      expect(
        find.textContaining('moved with your changes'),
        findsNothing,
        reason: 'nothing has been moved yet',
      );

      await dragWaccAndSettle(tester, overridden());

      expect(
        find.text(
          'was ${(_assumption(before, 'terminal_roic') * 100).toStringAsFixed(2)}%'
        ' \u00b7 moved with your changes',
        ),
        findsOneWidget,
        reason: 'the long-run return on capital was re-derived from the new '
            'WACC, and the row says so without claiming the reader set it',
      );
    });

    testWidgets('and not on the row the reader is holding', (tester) async {
      // The lever they moved has its own words. Two marks saying different
      // things about one change would be worse than neither.
      await tester.pumpWidget(DcfApp(api: backend()));
      await value(tester);
      await dragWaccAndSettle(tester, overridden());

      final waccRow = find.ancestor(
        of: find.byKey(const ValueKey('exact-wacc')),
        matching: find.byType(Column),
      ).first;
      expect(
        find.descendant(
          of: waccRow,
          matching: find.textContaining('moved with your changes'),
        ),
        findsNothing,
      );
      expect(
        find.descendant(
          of: waccRow,
          matching: find.textContaining(
            'was ${(_assumption(before, 'wacc') * 100).toStringAsFixed(2)}%',
          ),
        ),
        findsOneWidget,
        reason: 'it keeps the mark that means you changed this',
      );
    });

    testWidgets('on every row the response moved, not just the first', (
      tester,
    ) async {
      // The case a reader is most likely to meet, and the one the first
      // seven recorded drags missed: take the WACC down to 6% and the
      // terminal growth ceiling - three points below it - bites before
      // the Fed's long-run figure does. Perpetual growth comes down from
      // 4.20% to 3.00% without being touched, alongside the return on
      // capital. Both are inside the WACC slider's own range.
      current = caseNamed('two rows rederived');
      final moved = (current['rederived'] as List<dynamic>).cast<String>();
      expect(moved.length, greaterThan(1), reason: 're-record the fixture');

      await tester.pumpWidget(DcfApp(api: backend()));
      await value(tester);
      await dragWaccAndSettle(tester, overridden());

      for (final name in moved) {
        expect(
          find.textContaining(
            'was ${(_assumption(before, name) * 100).toStringAsFixed(2)}%'
            ' · moved with your changes',
          ),
          findsOneWidget,
          reason: '$name was re-derived and says so',
        );
      }
      expect(
        find.textContaining('moved with your changes'),
        findsNWidgets(moved.length),
        reason: 'and no row the response left alone is marked',
      );
    });

    testWidgets('and not on a row nothing moved', (tester) async {
      // Most rows are untouched by a drag of the WACC, and an untouched
      // row has to look untouched or the mark means nothing.
      await tester.pumpWidget(DcfApp(api: backend()));
      await value(tester);
      await dragWaccAndSettle(tester, overridden());

      expect(
        find.textContaining('moved with your changes'),
        findsOneWidget,
        reason: 'exactly the one row the response re-derived, and no other',
      );
    });

    testWidgets('Reset clears it', (tester) async {
      await tester.pumpWidget(DcfApp(api: backend()));
      await value(tester);
      await dragWaccAndSettle(tester, overridden());
      expect(find.textContaining('moved with your changes'), findsOneWidget);

      final reset = find.widgetWithText(TextButton, 'Reset');
      await tester.ensureVisible(reset);
      await tester.pumpAndSettle();
      await tester.tap(reset);
      await tester.pump();
      await tester.pumpAndSettle();

      expect(
        find.textContaining('moved with your changes'),
        findsNothing,
        reason: 'the row is back at the value it was first derived at, so '
            'there is nothing left to have moved',
      );
    });
  });
}
