/// Pins the encoding claim `json_response.dart` rests on, and keeps the
/// helper from being gone round.
library;

import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

import 'json_response.dart';

/// The em dash this project's prose uses, and the en dash in the WACC
/// details. Both are above U+00FF, which is what makes them the test.
const _emDash = '\u2014';
const _enDash = '\u2013';

void main() {
  group('what the harness could not carry', () {
    test('the bare constructor throws on an em dash, which is why this exists',
        () {
      // Not a hypothetical: this is the exact call these tests used to make,
      // and the exact failure a regenerated fixture produced.
      expect(
        () => http.Response(jsonEncode({'note': 'moves materially $_emDash so'}),
            200),
        throwsArgumentError,
      );
    });

    test('the helper carries an em dash and an en dash through intact', () {
      final r = jsonResponse({'note': 'FY2024${_enDash}FY2026 $_emDash so'});
      final back = jsonDecode(r.body) as Map<String, dynamic>;
      expect(back['note'], 'FY2024${_enDash}FY2026 $_emDash so');
    });

    test('the helper names UTF-8 on the response it builds', () {
      // application/json alone already encodes as UTF-8, so this does not
      // change behaviour - it pins the contract, which is that a JSON API
      // says which charset it sent.
      expect(jsonResponse(const {'a': 1}).headers['content-type'],
          'application/json; charset=utf-8');
    });

    test('the helper keeps the status and the headers it is given', () {
      final r = jsonResponse({'code': 'not_suitable'}, 422,
          const {'x-valuations-remaining': '3'});
      expect(r.statusCode, 422);
      expect(r.headers['x-valuations-remaining'], '3');
    });

    test('a content type from the caller that means latin1 does not win', () {
      // Each of these reads as latin1 if it reaches the constructor:
      // text/plain and an explicit iso-8859-1 by their own rules, and the
      // capitalised key because the lookup is lowercase, so it is not seen
      // at all and the default applies. A test passing any of them is saying
      // "this is JSON", not asking for latin1.
      for (final h in const [
        {'content-type': 'text/plain'},
        {'content-type': 'application/json; charset=iso-8859-1'},
        {'Content-Type': 'application/json'},
        {'content-type': 'application/json'},
      ]) {
        final r = jsonResponse({'note': 'a $_emDash b'}, 200, h);
        expect(jsonDecode(r.body)['note'], 'a $_emDash b',
            reason: 'lost the em dash when the caller passed $h');
      }
    });
  });

  group('which content type selects which codec', () {
    // The table in json_response.dart, measured rather than asserted from
    // the package's source - the rule is the media type, not the charset.
    void encodes(String label, Map<String, String> headers,
        {required bool utf8Clean}) {
      test(label, () {
        http.Response call() => http.Response(
            jsonEncode({'n': 'a $_emDash b'}), 200, headers: headers);
        if (utf8Clean) {
          expect(jsonDecode(call().body)['n'], 'a $_emDash b');
        } else {
          expect(call, throwsArgumentError);
        }
      });
    }

    encodes('no content type falls back to latin1', const {}, utf8Clean: false);
    encodes('application/json is enough on its own',
        const {'content-type': 'application/json'}, utf8Clean: true);
    encodes('application/json with the charset spelled out',
        const {'content-type': 'application/json; charset=utf-8'},
        utf8Clean: true);
    encodes('text/plain falls back to latin1',
        const {'content-type': 'text/plain'}, utf8Clean: false);
    encodes('an explicit iso-8859-1 is honoured, and cannot carry it',
        const {'content-type': 'application/json; charset=iso-8859-1'},
        utf8Clean: false);
    encodes('a capitalised key is not read at all, so latin1 applies',
        const {'Content-Type': 'application/json'}, utf8Clean: false);
  });

  group('what the app does', () {
    test('a real response decodes as UTF-8 even with no charset on it', () {
      // The reason this is a harness limit and not a live bug: the app
      // receives bytes, and those decode correctly as served.
      final served = http.Response.bytes(
        utf8.encode(jsonEncode({'note': 'moves materially $_emDash so'})),
        200,
        headers: const {'content-type': 'application/json'},
      );
      expect(jsonDecode(served.body)['note'], 'moves materially $_emDash so');
    });
  });

  group('nothing goes round it', () {
    test('no test builds a JSON response with the bare constructor', () {
      // Allowing for a line break between the two, as the formatter puts one.
      final bare = RegExp(r'http\.Response\(\s*jsonEncode\(');

      // A positive control. Without it, breaking the pattern empties the
      // search and the test passes while checking nothing - the same way a
      // vacuous test passes.
      expect(bare.hasMatch('return http.Response(jsonEncode(body), 200);'),
          isTrue, reason: 'the pattern no longer matches what it is for');
      expect(bare.hasMatch('http.Response(\n        jsonEncode(b), 200)'),
          isTrue, reason: 'the pattern missed a wrapped call');
      expect(bare.hasMatch('jsonResponse(body, 200)'), isFalse);

      final offenders = <String>[];
      for (final f in Directory('test').listSync().whereType<File>()) {
        if (!f.path.endsWith('_test.dart')) continue;
        if (f.path.endsWith('json_response_test.dart')) continue;
        if (bare.hasMatch(f.readAsStringSync())) {
          offenders.add(f.uri.pathSegments.last);
        }
      }
      expect(
        offenders,
        isEmpty,
        reason: 'These serialise a body with http.Response, which encodes as '
            'latin1 and throws on the dashes the backend actually sends. Use '
            'jsonResponse() from json_response.dart instead.',
      );
    });

    test('and the helper is actually reachable from the suite', () {
      // Guards the guard: a renamed helper would empty the check above
      // without failing it.
      expect(File('test/json_response.dart').existsSync(), isTrue);
      expect(File('test/json_response.dart').readAsStringSync(),
          contains('http.Response jsonResponse('));
    });
  });
}
