// The feedback channel, and what it is allowed to know about a reader.
//
// The whole point of a feedback email is that the reader reads it before
// it is sent. So the draft must contain nothing they would be surprised
// to find in it: three facts about the software, and for a problem report
// the two facts that make it reproducible. No uid, no account identifier,
// no email address, no device id.
//
// PRIVACY.md now says exactly that, which makes it a claim the code has
// to keep.

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:dcf_app/feedback.dart';

void main() {
  group('the address', () {
    // THE GUARD IS NOT HERE, DELIBERATELY. An assertion that the address
    // is real would be red from the moment this lands until somebody
    // fills it in, and a suite with one known-red test is a suite whose
    // next genuine failure gets waved past. So the hard stop lives in
    // tools/check_release_ready.sh, which the release build runs and
    // which refuses to build while the placeholder is there. A build
    // that will not run cannot be ignored; a red test can.
    //
    // What is tested here is the detector that gate uses.
    test('the placeholder detector recognises a placeholder', () {
      expect(looksLikePlaceholder('REPLACE_ME@example.com'), isTrue);
      expect(looksLikePlaceholder('anything@example.com'), isTrue);
      expect(looksLikePlaceholder('REPLACE_ME@intrinsic.app'), isTrue);
    });

    test('the detector passes a real address', () {
      expect(looksLikePlaceholder('hello@intrinsic.app'), isFalse);
      expect(looksLikePlaceholder('intrinsic.feedback@gmail.com'), isFalse);
    });

    test('the current address is reported honestly either way', () {
      // Not an assertion about which it is - just that the flag agrees
      // with the constant, so the release gate is reading the truth.
      expect(feedbackAddressIsPlaceholder,
          looksLikePlaceholder(kFeedbackEmail));
    });

    test('it looks like one address and not a list', () {
      expect(kFeedbackEmail, contains('@'));
      expect(kFeedbackEmail.trim(), kFeedbackEmail);
      expect(kFeedbackEmail, isNot(contains(',')));
      expect(kFeedbackEmail, isNot(contains(' ')));
    });
  });

  group('the version', () {
    test('it matches pubspec.yaml', () {
      // A const compiled into the artifact it describes is accurate; a
      // const that has drifted from the pubspec describes a different
      // build than the one running. The glossary stays true the same
      // way - by a test that reads the source of truth.
      final pubspec = File('pubspec.yaml').readAsLinesSync();
      final line = pubspec.firstWhere((l) => l.startsWith('version:'));
      final declared = line.split(':')[1].trim();
      expect(
        kAppVersion,
        declared,
        reason: 'kAppVersion in lib/feedback.dart must match pubspec.yaml. '
            'Bumping the version means bumping both.',
      );
    });
  });

  group('what a general draft contains', () {
    final draft = FeedbackDraft.general();

    test('the version and platform, and a prompt to write in', () {
      expect(draft.body, contains(kAppVersion));
      expect(draft.body, contains(platformLabel));
      expect(draft.body, contains('What happened'));
    });

    test('no ticker, because none was on screen', () {
      expect(draft.body, isNot(contains('Company on screen')));
      expect(draft.body, isNot(contains('Figure shown')));
      expect(draft.subject, 'Intrinsic feedback');
    });

    test('the prompt comes before the machine detail', () {
      // So the cursor lands where the reader types, rather than after a
      // block of version strings they have to scroll past.
      expect(draft.body.indexOf('What happened'),
          lessThan(draft.body.indexOf('Version:')));
    });
  });

  group('what a problem draft contains', () {
    test('the ticker and the figure that were on screen', () {
      final draft =
          FeedbackDraft.problem(ticker: 'aapl', figure: r'$197.49');
      expect(draft.subject, contains('AAPL'));
      expect(draft.body, contains('Company on screen: AAPL'));
      expect(draft.body, contains(r'Figure shown: $197.49'));
    });

    test('a ticker is upper-cased and trimmed, as the app shows it', () {
      final draft = FeedbackDraft.problem(ticker: '  msft ');
      expect(draft.subject, 'Intrinsic problem report: MSFT');
    });

    test('no ticker when there is none, rather than an empty line', () {
      for (final empty in [null, '', '   ']) {
        final draft = FeedbackDraft.problem(ticker: empty);
        expect(draft.subject, 'Intrinsic problem report');
        expect(draft.body, isNot(contains('Company on screen')));
      }
    });

    test('no figure line when no figure was shown', () {
      final draft = FeedbackDraft.problem(ticker: 'KO', figure: '  ');
      expect(draft.body, isNot(contains('Figure shown')));
    });

    test('it tells the reader they can delete any of it', () {
      // The sentence that makes the whole arrangement honest: the draft
      // is theirs before it is ours.
      expect(fullProblemDraft().body, contains('Delete anything'));
    });
  });

  group('what must never be in a draft', () {
    // The list is the promise PRIVACY.md makes, written as a test.
    const forbidden = [
      'uid',
      'Uid',
      'UID',
      'accountId',
      'account identifier',
      'anonymous',
      'deviceId',
      'device identifier',
      'token',
      'Bearer',
      'idToken',
      'firebase',
      'Firebase',
      'locale',
      'latitude',
      'installation',
    ];

    for (final draft in [
      FeedbackDraft.general(),
      FeedbackDraft.problem(),
      FeedbackDraft.problem(ticker: 'AAPL', figure: r'$197.49'),
    ]) {
      test('${draft.subject} carries nothing identifying', () {
        for (final term in forbidden) {
          expect(draft.body, isNot(contains(term)),
              reason: '$term must never appear in a feedback draft');
          expect(draft.subject, isNot(contains(term)));
        }
      });
    }
  });

  group('nothing else is in the draft at all', () {
    // The group above is a DENYLIST, and a denylist passes for every
    // identifier nobody thought to write down. The promise made to the
    // reader is the other shape: the draft carries the version, the
    // platform, and what was on screen, and NOTHING ELSE. So this lists
    // what is allowed and fails on anything new, which is what would
    // actually catch a field added later in good faith.
    const allowedLabels = {
      'Version',
      'Platform',
      'Company on screen',
      'Figure shown',
    };

    for (final draft in [
      FeedbackDraft.general(),
      FeedbackDraft.problem(),
      FeedbackDraft.problem(ticker: 'AAPL', figure: r'$197.49'),
    ]) {
      test('${draft.subject}: every labelled line is one of four', () {
        final labelled = draft.body
            .split('\n')
            .where((l) => RegExp(r'^[A-Z][A-Za-z ]+: ').hasMatch(l))
            .map((l) => l.split(':').first)
            .toSet();
        expect(labelled.difference(allowedLabels), isEmpty,
            reason: 'a new line was added to the feedback draft. If it '
                'carries anything about the reader or their device, it '
                'breaks the promise in PRIVACY.md; if it is harmless, '
                'add it to allowedLabels and say so there.');
      });
    }

    test('the whole body is prose plus those lines', () {
      // Belt and braces: a field smuggled in without a "Label: " shape
      // would slip past the check above.
      final body = FeedbackDraft.problem(ticker: 'AAPL', figure: r'$2.00')
          .body;
      for (final line in body.split('\n')) {
        if (line.trim().isEmpty) continue;
        final isLabelled =
            allowedLabels.any((l) => line.startsWith('$l: '));
        final isPrompt = line.startsWith('What happened') ||
            line.startsWith('The lines below help us reproduce it.') ||
            line.startsWith('---');
        expect(isLabelled || isPrompt, isTrue,
            reason: 'unexpected line in a feedback draft: "$line"');
      }
    });
  });

  group('the mailto URI', () {
    test('it addresses the project and carries subject and body', () {
      final draft =
          FeedbackDraft.problem(ticker: 'AAPL', figure: r'$197.49');
      final uri = draft.mailto;
      expect(uri.scheme, 'mailto');
      expect(uri.path, kFeedbackEmail);
      expect(uri.queryParameters['subject'], draft.subject);
      expect(uri.queryParameters['body'], draft.body);
    });

    test('newlines survive the encoding', () {
      // A body whose line breaks were eaten arrives as one paragraph with
      // the version welded onto the reader's last sentence.
      final uri = FeedbackDraft.general().mailto;
      expect(uri.queryParameters['body'], contains('\n'));
    });

    test('a ticker cannot inject a second header', () {
      // The ticker reaches this from a text field. Uri's own encoding is
      // what stops a crafted one adding a bcc, and this is the test that
      // says so rather than assuming it.
      final draft = FeedbackDraft.problem(ticker: 'AAPL&bcc=x@y.com');
      expect(draft.mailto.queryParameters.keys, ['subject', 'body']);
      expect(draft.mailto.queryParameters['bcc'], isNull);
    });
  });
}

/// A problem draft with everything filled in, for the readability check.
FeedbackDraft fullProblemDraft() =>
    FeedbackDraft.problem(ticker: 'AAPL', figure: r'$197.49');
