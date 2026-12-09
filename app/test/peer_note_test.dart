/// The group was widened. The reader has to be told so.
///
/// WHAT WAS WRONG
/// --------------
/// The backend relaxes two things when a company has no peers its own
/// size in its own industry: first the size band, then the industry
/// group. Microsoft is the plain case - every software company the SEC
/// files beside it is less than a tenth its size, so at the ordinary band
/// it had ONE peer and the lens refused outright. Twelve of fourteen
/// measured subjects produce a figure now, and several of them stand on a
/// widened group.
///
/// The backend has sent `peer_selection.note` since that landed. The
/// Flutter model dropped it: `PeerSelection.fromJson` read `mode`, `rule`,
/// `peers` and `excluded` and never looked at `note`. So a reader saw a
/// multiple with no sign that the group behind it had been widened to get
/// one - a silent concession, which is worse than the refusal it
/// replaced, because the refusal at least told the truth.
///
/// A TEST THAT RENDERS, not one that parses. Parsing was only half of
/// what was missing: the field could have arrived on the model and still
/// gone nowhere on screen.
library;

import 'dart:convert';
import 'dart:io';

import 'package:dcf_app/relative_controller.dart';
import 'package:dcf_app/relative_view.dart';
import 'package:dcf_app/theme.dart';
import 'package:dcf_app/ticker_search.dart';
import 'package:dcf_app/valuation_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

final Map<String, dynamic> _cases = jsonDecode(
  File('test/fixtures/relative_cases.json').readAsStringSync(),
) as Map<String, dynamic>;

/// What production sends: a real recorded response with the note set.
///
/// Built from the recording rather than by hand, so the note is tested
/// inside a body whose every other field is one the backend really sent.
Map<String, dynamic> _withNote(String? note) {
  final body = jsonDecode(
    jsonEncode(_cases['produced']['body']),
  ) as Map<String, dynamic>;
  final selection = (body['relative_valuation']
      as Map<String, dynamic>)['peer_selection'] as Map<String, dynamic>;
  if (note == null) {
    selection.remove('note');
  } else {
    selection['note'] = note;
  }
  return body;
}

ValuationApi _serving(Map<String, dynamic> body) => ValuationApi(
  baseUrl: 'http://test',
  client: MockClient((request) async =>
      http.Response(jsonEncode(body), 200, headers: const {
        'content-type': 'application/json; charset=utf-8',
      })),
);

const smaller = 'Compared with companies much smaller than Microsoft '
    'Corporation: it is far larger than others in its industry.';
const broader = 'Compared with a broader industry group: Household Products';

Future<void> _show(WidgetTester tester, Map<String, dynamic> body) async {
  final api = _serving(body);
  final controller = RelativeController(api: api, ticker: 'JPM');
  final search = TickerSearchController(fetch: api.search);
  addTearDown(controller.dispose);
  addTearDown(search.dispose);

  await tester.pumpWidget(MaterialApp(
    theme: buildLightTheme(),
    home: Scaffold(
      body: SingleChildScrollView(
        child: RelativeView(controller: controller, peerSearch: search),
      ),
    ),
  ));
  controller.open();
  await tester.pumpAndSettle();
}

void main() {
  group('the note survives the wire', () {
    test('a note in the json reaches the model', () {
      final selection = PeerSelection.fromJson(
        ((_withNote(smaller)['relative_valuation']
            as Map<String, dynamic>)['peer_selection']) as Map<String, dynamic>,
      );
      expect(selection.note, smaller);
    });

    test('no note is null, not an empty string', () {
      // An empty string is truthy enough to render a blank row with an
      // icon beside it, which is the kind of thing that ships.
      final selection = PeerSelection.fromJson(
        ((_withNote(null)['relative_valuation']
            as Map<String, dynamic>)['peer_selection']) as Map<String, dynamic>,
      );
      expect(selection.note, isNull);
    });

    test('whitespace is no note either', () {
      final selection = PeerSelection.fromJson(
        ((_withNote('   ')['relative_valuation']
            as Map<String, dynamic>)['peer_selection']) as Map<String, dynamic>,
      );
      expect(selection.note, isNull);
    });
  });

  group('and reaches the screen', () {
    testWidgets('a relaxed size band is declared above the group', (
      tester,
    ) async {
      await _show(tester, _withNote(smaller));

      expect(find.byKey(const Key('peer-selection-note')), findsOneWidget);
      expect(find.textContaining('much smaller'), findsOneWidget);
    });

    testWidgets('a widened industry group is declared too', (tester) async {
      await _show(tester, _withNote(broader));

      expect(find.textContaining('broader industry group'), findsOneWidget);
      expect(find.textContaining('Household Products'), findsOneWidget);
    });

    testWidgets('it is not inside a disclosure the reader must open', (
      tester,
    ) async {
      // The concession is part of what the figure MEANS. Folded in with
      // the fine print, a reader who does not open "How these peers were
      // chosen" sees a multiple and no sign the group was widened.
      await _show(tester, _withNote(smaller));

      final note = find.byKey(const Key('peer-selection-note'));
      expect(note, findsOneWidget);
      expect(
        find.descendant(
          of: find.textContaining('How these peers were chosen'),
          matching: note,
        ),
        findsNothing,
      );
      // Above the peer rows, so it is read before the group it qualifies.
      expect(
        tester.getRect(note).top,
        lessThan(tester.getRect(find.byKey(const Key('relative-peers'))).bottom),
      );
    });

    testWidgets('an ordinary group says nothing at all', (tester) async {
      // Most companies need no qualification, and a note on every one
      // would be furniture that nobody reads by the third valuation.
      await _show(tester, _withNote(null));

      expect(find.byKey(const Key('peer-selection-note')), findsNothing);
      expect(find.textContaining('Compared with'), findsNothing);
    });
  });
}
