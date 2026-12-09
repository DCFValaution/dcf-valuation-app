/// The bound, on the slider, in the running app.
///
/// WHAT SURVIVED A MUTATION
/// ------------------------
/// `Assumption.sourceLabel` had six unit tests and every one of them
/// passed while `main.dart` went on handing the raw `source` token to the
/// slider. The label was right and nothing used it. A getter is not a
/// feature until something renders it, so this test values a company and
/// reads the line under its slider.
///
/// WHY THE RESPONSE IS BUILT HERE
/// ------------------------------
/// The shared recordings do have clamped assumptions, and all of them are
/// rows the panel does not show: Apple's net working capital is held up
/// to -10% of revenue, and `nwc_pct` has no slider. Rather than put a
/// slider on screen to be tested, this takes Apple's real response and
/// clamps one row the reader can actually see - revenue growth, whose
/// ceiling is 25% and which Rivian really does hit.
library;

import 'dart:convert';
import 'dart:io';

import 'package:dcf_app/main.dart';
import 'package:dcf_app/valuation_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'narrow_width_test.dart' show valueTicker;

final _cases =
    jsonDecode(File('test/fixtures/relative_cases.json').readAsStringSync())
        as Map<String, dynamic>;

/// Apple's response with one visible row clamped, in the named direction.
Map<String, dynamic> _withClamped({
  required double raw,
  required double limit,
}) {
  final body = jsonDecode(jsonEncode(_cases['valuation_AAPL']['body']))
      as Map<String, dynamic>;
  for (final a in (body['assumptions'] as List).cast<Map<String, dynamic>>()) {
    if (a['name'] == 'revenue_growth') {
      a['value'] = limit;
      a['source'] = 'derived (clamped)';
      a['detail'] = 'the three-year trend; raw '
          '${(raw * 100).toStringAsFixed(1)}% clamped';
      a['limit'] = limit;
      a['raw'] = raw;
    }
  }
  return body;
}

ValuationApi _api(Map<String, dynamic> body) => ValuationApi(
  baseUrl: 'http://test',
  client: MockClient((request) async {
    if (request.url.path.startsWith('/valuation/')) {
      return http.Response(
        jsonEncode(body),
        200,
        headers: const {'content-type': 'application/json'},
      );
    }
    return http.Response('{"status":"ok"}', 200);
  }),
);

/// Every non-empty line of text on screen, so a failure can say what IS
/// there rather than only that one guess was not.
List<String> _labels(WidgetTester tester) => tester
    .widgetList<Text>(find.byType(Text))
    .map((t) => t.data ?? '')
    .where((s) => s.isNotEmpty)
    .toList();

Future<List<String>> _value(
  WidgetTester tester,
  Map<String, dynamic> body,
) async {
  // Tall, because a row that was never laid out is not a row this test
  // can read.
  tester.view.physicalSize = const Size(500, 6000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);

  await tester.pumpWidget(DcfApp(api: _api(body)));
  await valueTicker(tester, 'AAPL');
  await tester.pumpAndSettle();
  return _labels(tester);
}

void main() {
  testWidgets('a bound that bit from above reads as a cap on the slider', (
    tester,
  ) async {
    final labels = await _value(
      tester,
      _withClamped(raw: 0.481, limit: 0.25),
    );

    expect(
      labels.where((s) => s.contains('derived (capped at 25%)')),
      isNotEmpty,
      reason: 'measured 48.1%, held down to the 25% ceiling',
    );
    expect(
      labels.where((s) => s.contains('derived (clamped)')),
      isEmpty,
      reason: 'the token is internal; it is not a sentence',
    );
  });

  testWidgets('a bound that bit from below reads as a floor', (tester) async {
    // The direction matters on screen, not only in a getter: "capped at
    // 0%" on a figure that was raised to zero describes the opposite of
    // what happened.
    final labels = await _value(
      tester,
      _withClamped(raw: -0.12, limit: 0.0),
    );

    expect(
      labels.where((s) => s.contains('derived (floored at 0%)')),
      isNotEmpty,
      reason: 'measured -12%, held up to the 0% floor',
    );
    expect(labels.where((s) => s.contains('capped')), isEmpty);
  });

  testWidgets('the rows that were not clamped keep saying "derived"', (
    tester,
  ) async {
    // The label is a presentation of one token, not a rewrite of the
    // vocabulary. Most rows say "derived" and must go on saying it.
    final labels = await _value(
      tester,
      _withClamped(raw: 0.481, limit: 0.25),
    );

    expect(labels.where((s) => s.startsWith('derived ·')), isNotEmpty);
  });
}
