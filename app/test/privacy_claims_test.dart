// The in-app privacy text said the opposite of the truth for months.
//
// It was written before accounts existed and stated, in order: no
// accounts, no sign-in, no database, "nothing you do here is recorded",
// "no marketing emails - we have no address to send one to", and
// "because we store nothing, there is nothing to export, correct or
// delete". Every one of those became false the day Google sign-in
// shipped. There is Firebase Auth, a Firestore document per account, a
// watchlist, saved valuations, a free-valuation counter and an email
// address displayed on the account screen - and a /delete route whose
// whole existence contradicts the last sentence.
//
// PRIVACY.md was kept current. The sheet in the app was not, and nothing
// compared the two, so the app went on showing users a policy its own
// behaviour disproved - while Play's data-safety answers were filed from
// the other document.
//
// These tests do not try to prove the text is true; prose cannot be
// type-checked. They pin the specific claims that were wrong, so this
// particular rot cannot return in the same words, and they check the
// sheet against the features whose existence falsified it.

import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:dcf_app/legal_documents.dart';
import 'package:dcf_app/main.dart';

/// Dart source with its string concatenations joined up.
///
/// A paragraph in these sheets is written as several adjacent literals
/// wrapped at the line length, so a phrase can straddle a quote: the
/// terms really do say "if paid plans are introduced", and the source
/// really does read `'...if paid ' 'plans are introduced...'`. Matching
/// on the raw source reported the sentence missing from a document that
/// contains it. The comma between list items is what stops this joining
/// two separate paragraphs.
String joinLiterals(String source) =>
    source.replaceAll(RegExp(r"'\s*'"), '');

/// Read from the source, because the paragraphs are a const list inside a
/// function and there is no other way to see them without pumping the
/// sheet for every assertion.
String get privacySheetSource {
  final source = File('lib/main.dart').readAsStringSync();
  final start = source.indexOf('Future<void> showPrivacySheet');
  expect(start, greaterThan(-1), reason: 'the privacy sheet has moved');
  final end = source.indexOf('Future<void> showTermsSheet', start);
  return joinLiterals(source.substring(start, end));
}

String get termsSheetSource {
  final source = File('lib/main.dart').readAsStringSync();
  final start = source.indexOf('Future<void> showTermsSheet');
  expect(start, greaterThan(-1));
  // To the next top-level declaration, found FROM start. Searching from
  // the beginning of the file returned an index before this one and the
  // slice came back as a single line, which read as "the sheet lost its
  // paragraphs" rather than as the bug it was.
  final end = source.indexOf('\nFuture<', start + 1);
  return joinLiterals(
      source.substring(start, end < 0 ? source.length : end));
}

void main() {
  group('the claims that were false', () {
    // Each entry is a phrase that was in the shipped app and is not true
    // of it. Matching is on the phrase, because that is what a reader
    // saw.
    const retired = [
      'has no accounts',
      'no sign-in and no database',
      'We do not ask who you are',
      'have no way to know',
      'Nothing you do here is recorded',
      'we have no address to send one to',
      'Because we store nothing',
      'there is nothing to export, correct or delete',
      'We do not store the ticker, the valuation, or anything',
    ];

    for (final claim in retired) {
      test('"$claim" is gone', () {
        expect(privacySheetSource, isNot(contains(claim)),
            reason: 'this was false from the day sign-in shipped');
      });
    }
  });

  group('what the sheet now has to say, because the app does it', () {
    // Tied to the features themselves: if one of these is removed, the
    // sentence should go too, and this test is where that is noticed.
    const required = {
      'accounts exist at all': 'Google sign-in',
      'an anonymous account is created': 'anonymous account',
      'an email address is kept on sign-in': 'email address',
      'a watchlist is stored': 'watchlist',
      'deletion is possible': 'delete',
      'feedback can be sent': 'Feedback',
      'the full policy is reachable': '/privacy',
    };

    required.forEach((what, phrase) {
      test('it mentions $what', () {
        expect(privacySheetSource, contains(phrase));
      });
    });
  });

  group('the sheet and the policy do not contradict each other', () {
    test('neither asserts that nothing is stored', () {
      // PRIVACY.md DOES contain the old sentences - quoted, in the
      // section explaining why they could not stand. That is the
      // opposite of the problem, so the check is not "does the phrase
      // appear" but "does it appear as an assertion": anything outside a
      // blockquote.
      final asserted = File('../PRIVACY.md')
          .readAsLinesSync()
          .where((l) => !l.trimLeft().startsWith('>'))
          .join(' ');
      for (final text in [privacySheetSource, asserted]) {
        expect(text, isNot(contains('we store nothing')));
        expect(text, isNot(contains('no accounts, no sign-in')));
      }
    });

    test('the old text is still quoted, so the change is explained', () {
      // If someone deletes that section, a reader has no way to learn
      // that the policy changed or why - and the honesty of the whole
      // document rests on saying so.
      final quoted = File('../PRIVACY.md')
          .readAsLinesSync()
          .where((l) => l.trimLeft().startsWith('>'))
          .join(' ');
      expect(quoted, contains('no accounts, no sign-in'));
    });

    test('both point at the same deletion route', () {
      final policy = File('../PRIVACY.md').readAsStringSync();
      expect(policy, contains('/delete'));
      expect(privacySheetSource, contains('/delete'));
    });
  });

  group('the 13 December 2026 review, so none of it comes back', () {
    String publishedPolicy() =>
        publicPartOf(File('../PRIVACY.md').readAsStringSync())
            .replaceAll(RegExp(r'\s+'), ' ');

    // Each of these was published as fact and was not true of the code.
    // The phrase is what a reader saw, which is why the match is on the
    // phrase rather than on a paraphrase of it.
    const retired = [
      'Accounts are optional',
      'everything works without one',
      'offered in one place',
      'removed after 60 days',
      'including backups',
      'neither sets a cookie',
      // Not false, but a changelog note addressed to a reader who had
      // seen the previous version. Nobody arriving at /privacy has.
      'This is new',
    ];

    for (final claim in retired) {
      test('"$claim" is gone from the published policy', () {
        expect(publishedPolicy(), isNot(contains(claim)));
      });

      test('"$claim" is gone from the in-app sheet', () {
        expect(privacySheetSource, isNot(contains(claim)));
      });
    }

    const required = {
      'the allowance is stated': 'three companies without an account',
      'the age limit is stated': 'intended for adults (18 and over)',
      'Android attestation is named': 'Play Integrity',
      'the web gap is admitted': 'does not do this yet',
      'on-device storage is described': "browser's own storage",
      'the backup position is stated': 'no backups of our own',
    };

    required.forEach((what, phrase) {
      test(what, () {
        expect(publishedPolicy(), contains(phrase), reason: phrase);
      });
    });

    test('the sheet carries the age limit and the device storage', () {
      expect(privacySheetSource, contains('adults (18 and over)'));
      expect(privacySheetSource, contains('sign-in session'));
      expect(privacySheetSource, contains('Play Integrity'));
    });

    test('the policy sets off clauses with em dashes', () {
      final offenders = publicPartOf(File('../PRIVACY.md').readAsStringSync())
          .split('\n')
          .where((line) => line.contains(' - '))
          .toList();

      expect(offenders, isEmpty, reason: 'use an em dash (\u2014)');
    });

    test('the web App Check claim is tied to the build that decides it',
        () {
      // THE POINT OF THIS TEST. "On the web App Check uses reCAPTCHA"
      // was true of an intention and false of the build for as long as
      // nobody re-read it. The policy may only say the web does not
      // attest while the web build genuinely passes no site key, so
      // turning App Check on for the web fails here until the paragraph
      // is rewritten.
      final build = File('../tools/render_build_web.sh').readAsStringSync();
      final webAppCheckOn = build.contains('RECAPTCHA_SITE_KEY');
      final policy = publishedPolicy();

      if (webAppCheckOn) {
        expect(policy, isNot(contains('does not do this yet')),
            reason: 'the web build now activates App Check: the policy '
                'still tells readers it does not');
        expect(policy, contains('reCAPTCHA'),
            reason: 'reCAPTCHA Enterprise sets a cookie and sees the IP '
                'address; a reader has to be told');
      } else {
        expect(policy, contains('does not do this yet'));
      }
    });

    test('the 60-day claim may not return without a TTL to back it', () {
      // The markers carry one field and the rules enforce it, so an
      // expiry claim cannot be true until that changes. If a future
      // commit adds the field, this test stops guarding and the claim
      // becomes checkable against the rules instead.
      final rules =
          File('../firebase/firestore.rules').readAsStringSync();
      final hasExpiryField = rules.contains("onlyKeys(['ticker', 'expireAt']")
          || rules.contains("onlyKeys(['expireAt', 'ticker']");

      if (!hasExpiryField) {
        expect(publishedPolicy(), isNot(contains('60 days')),
            reason: 'nothing deletes the markers on a timer');
      }
    });
  });

  group('the terms sheet keeps up with the written terms', () {
    test('it no longer claims to have no governing-law clause', () {
      // Its own doc comment used to justify the omission by saying the
      // app had no accounts.
      expect(termsSheetSource, isNot(contains('no governing-law clause,')));
    });

    test('it carries the clauses TERMS.md carries', () {
      for (final phrase in ['Singapore', 'liable', 'paid plans']) {
        expect(termsSheetSource, contains(phrase), reason: phrase);
      }
    });

    test('TERMS.md covers everything it was asked to', () {
      // Whitespace-normalised, because Markdown is hard-wrapped at about
      // 72 columns and half of these phrases straddle a line break. The
      // first version of this test reported "free valuation allowance"
      // missing from a document that says it, two words either side of a
      // newline.
      // Case-folded as well as whitespace-normalised: the document
      // capitalises a phrase at the start of a sentence, and a test that
      // cares about that is testing the prose style rather than the
      // coverage it is meant to check.
      final terms = File('../TERMS.md')
          .readAsStringSync()
          .replaceAll(RegExp(r'\s+'), ' ')
          .toLowerCase();
      for (final phrase in [
        'not financial advice',
        'out of date',
        'securities and exchange commission',
        'no warranty',
        'limitation of liability',
        'scraping',
        'free valuation allowance',
        'paid plans may be introduced',
        'changes to these terms',
        'governing law',
        'singapore',
        // Added at review: the age limit, and the allowance stated as it
        // actually works rather than as "you do not need an account".
        'intended for adults (18 and over)',
        'three companies without an account',
      ]) {
        expect(terms, contains(phrase), reason: phrase);
      }
    });

    test('the terms no longer claim an account is never needed', () {
      // The old sentence promised that valuing a company needs no account.
      // Three valuations in, that stopped being true, and a term that is
      // false is worse than one that is missing.
      final terms = File('../TERMS.md')
          .readAsStringSync()
          .replaceAll(RegExp(r'\s+'), ' ');

      expect(terms, isNot(contains('You do not need an account to value')));
      expect(
        terms,
        contains('carrying on needs a Google sign-in, which is free'),
      );
    });

    test('the published terms are no longer marked as a draft', () {
      // It was published as a draft deliberately, for review. Once the
      // review has happened the notice has to go, or every reader is told
      // the terms they are agreeing to are provisional.
      final terms = File('../TERMS.md').readAsStringSync();
      final published = publicPartOf(terms);

      expect(published, isNot(contains('draft for review')));
      expect(published, contains('Last updated:'));
    });

    test('the terms set off clauses with em dashes, as the app does', () {
      // The same rule `wording_review_test.dart` holds the glossary to.
      // A legal document read on a phone is the last place to mix the two
      // conventions.
      final published = publicPartOf(File('../TERMS.md').readAsStringSync());
      final offenders = published
          .split('\n')
          .where((line) => line.contains(' - '))
          .toList();

      expect(offenders, isEmpty, reason: 'use an em dash (\u2014)');
    });

    test('the terms claim no permission they cannot evidence', () {
      // The permission is real and SOURCES.md records it, but it was a
      // brief verbal exchange with nothing in writing. A published legal
      // document should not rest on a sentence only one party could
      // attest to, so the terms describe the data as publicly published
      // and promise attribution instead - a promise the app can keep on
      // its own.
      final terms = publicPartOf(File('../TERMS.md').readAsStringSync());

      expect(terms, isNot(contains('with his permission')));
      expect(terms, isNot(contains('used with permission')));
      expect(terms, contains("publicly published data, with attribution"));
    });

    test('the attribution the terms promise is actually given', () {
      // The clause above is only honest while the app really does name
      // him beside the figures it takes from him.
      final attributed = [
        File('../app/lib/main.dart').readAsStringSync(),
        File('../app/lib/wacc_build_up.dart').readAsStringSync(),
      ].any((source) => source.contains('Damodaran'));

      expect(attributed, isTrue,
          reason: 'the terms promise attribution; nothing attributes');
    });

    test('the in-app summary carries the age limit too', () {
      // Two texts, one of them a summary: the summary may be shorter, it
      // may not be missing a term the full text sets.
      expect(termsSheetSource, contains('adults (18 and over)'));
      expect(termsSheetSource, isNot(contains('costing money - ')));
    });
  });

  group('both documents are reachable from the app', () {
    testWidgets('the About sheet links each of them', (tester) async {
      await tester.pumpWidget(const DcfApp());
      await tester.pumpAndSettle();

      await tester.tap(find.byTooltip('About and disclaimer'));
      await tester.pumpAndSettle();

      expect(find.widgetWithText(TextButton, 'Privacy'), findsWidgets);
      expect(find.widgetWithText(TextButton, 'Terms of use'), findsWidgets);
      expect(find.byKey(const Key('about-send-feedback')), findsOneWidget);
      expect(find.byKey(const Key('about-report-problem')), findsOneWidget);
    });
  });
}
