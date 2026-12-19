/// The one way these tests turn a recorded body into an HTTP response.
///
/// `http.Response(String, int)` does not store the string - it encodes it,
/// with the charset its own `content-type` header names, and falls back to
/// **latin1** when it cannot read one. So any character above U+00FF throws
/// `Invalid argument (string): Contains invalid characters.` before a single
/// expectation runs. The backend's prose is written in this project's house
/// style, which uses em and en dashes, so a recorded response carries
/// characters a latin1 encoder cannot represent.
///
/// Measured, in `json_response_test.dart`, because the rule is not the
/// obvious one. What matters is the media type, not the charset:
///
///   content-type                        encodes as
///   ----------------------------------  ----------
///   (none - the constructor's default)  latin1
///   application/json                    UTF-8
///   application/json; charset=utf-8     UTF-8
///   text/plain                          latin1
///   application/json; charset=iso-8859-1  latin1
///   Content-Type: application/json      latin1  <- capitalised, so unread
///
/// `application/json` is enough on its own; the charset is belt and braces.
/// The last row is the trap worth knowing: the lookup is by lowercase key, so
/// a capitalised `Content-Type` is not seen at all and the fallback applies.
///
/// This is a limit of the test harness, not of the app: a real response
/// arrives as bytes and decodes as UTF-8 correctly, which the same file pins.
///
/// The trap has been met twice. The first time it was solved inside one test
/// file, which left the same wall standing in every other, and the second
/// time was a fixture regeneration that put an em dash into a note. Hence one
/// helper, and a test that nothing goes round it.
library;

import 'dart:convert';

import 'package:http/http.dart' as http;

/// The content type a JSON API should send, and the one a recorded body is
/// served with here. Lowercase key, deliberately.
const jsonContentType = {'content-type': 'application/json; charset=utf-8'};

/// Serialises [body] and returns it as an HTTP response with [status].
///
/// Any [headers] are sent as well, which is how a test adds the ones it is
/// actually about - an allowance count, a retry hint. The content type is
/// this helper's to set and overrides a caller's, because the only reason a
/// test names one is to say "this is JSON", and some of the ways of saying it
/// silently select latin1.
http.Response jsonResponse(Object? body, [int status = 200,
    Map<String, String>? headers]) =>
    http.Response(jsonEncode(body), status,
        headers: {...?headers, ...jsonContentType});
