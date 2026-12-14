// The privacy policy and the terms, as served pages.
//
// Before this, https://intrinsic-web.onrender.com/privacy returned HTTP
// 200 with bytes identical to / and /delete. The static host rewrites
// every path to index.html, and only /delete had a matching route inside
// the app, so /privacy rendered the Value tab. Anything checking for a
// 200 was satisfied; a human saw the wrong screen. Play requires a
// working privacy policy URL.
//
// Two things therefore have to hold and both are checked here: the routes
// exist, and the published text stops before the maintainer's notes.

import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:dcf_app/feedback.dart';
import 'package:dcf_app/legal_documents.dart';
import 'package:dcf_app/legal_page.dart';
import 'package:dcf_app/main.dart';

void main() {
  group('the routes', () {
    test('each document has one', () {
      expect(legalRouteFor('/privacy'), LegalDocument.privacy);
      expect(legalRouteFor('/terms'), LegalDocument.terms);
    });

    test('a trailing slash and odd casing still arrive', () {
      // These URLs get typed by hand off a store listing far more often
      // than they get clicked.
      for (final path in ['/privacy/', '/Privacy', '/PRIVACY/', ' /privacy ']) {
        expect(legalRouteFor(path), LegalDocument.privacy, reason: path);
      }
    });

    test('nothing else is claimed', () {
      for (final path in ['/', '/delete', '/value', '/privacy-policy', '']) {
        expect(legalRouteFor(path), isNull, reason: path);
      }
    });

    testWidgets('/privacy renders the policy and not the Value tab',
        (tester) async {
      await tester.pumpWidget(const DcfApp(path: '/privacy'));
      await tester.pumpAndSettle();

      expect(find.byType(LegalPage), findsOneWidget);
      // The regression in one line: the app shell must not be what a
      // reader at this URL sees.
      expect(find.byType(TextField), findsNothing,
          reason: 'the ticker field means this is the Value tab');
      expect(find.textContaining('three companies without an account'), findsWidgets);
    });

    testWidgets('/terms renders the terms', (tester) async {
      await tester.pumpWidget(const DcfApp(path: '/terms'));
      await tester.pumpAndSettle();

      expect(find.byType(LegalPage), findsOneWidget);
      expect(find.byType(TextField), findsNothing);
      expect(find.textContaining('educational tool'), findsWidgets);
    });

    testWidgets('/delete still works', (tester) async {
      // The route that already existed, so the new matcher cannot have
      // taken it over.
      await tester.pumpWidget(const DcfApp(path: '/delete'));
      await tester.pumpAndSettle();
      expect(find.byType(LegalPage), findsNothing);
    });
  });

  group('the asset copies', () {
    // The canonical text is at the repository root; tools/
    // sync_legal_assets.sh copies it under assets/legal/. A stale copy
    // means the deployed page serves text nobody reviewed.
    for (final doc in LegalDocument.values) {
      test('${doc.asset} matches the file at the root', () {
        final name = doc.asset.split('/').last;
        final root = File('../$name');
        final copy = File(doc.asset);
        expect(root.existsSync(), isTrue, reason: '${root.path} is missing');
        expect(copy.existsSync(), isTrue,
            reason: '${copy.path} is missing - run tools/sync_legal_assets.sh');
        expect(
          copy.readAsStringSync().replaceAll('\r\n', '\n'),
          root.readAsStringSync().replaceAll('\r\n', '\n'),
          reason: '$name has drifted from its copy. Run '
              'tools/sync_legal_assets.sh.',
        );
      });
    }
  });

  group('what is published and what is not', () {
    test('both documents carry the marker', () {
      for (final doc in LegalDocument.values) {
        expect(File(doc.asset).readAsStringSync(), contains(kPublicEndMarker),
            reason: '${doc.asset} has no $kPublicEndMarker, so all of it '
                'would be published');
      }
    });

    // WHY THIS EXISTS. `parseLegalMarkdown` understands six block forms
    // and exactly one inline form. Anything else in the source does not
    // fail, does not warn, and is not dropped: it is PRINTED, punctuation
    // and all. A reader at /privacy met "Open Account and choose *Delete
    // account and all data*", backticks around a URL, and a paragraph
    // whose entire content was "---".
    //
    // Nothing in the suite could have caught it, because every other test
    // asks what the text SAYS and this is about what it LOOKS like. So
    // the rule is stated here instead: the published part of a legal
    // document may contain only markup the parser renders.
    group('the published text uses only markup the parser renders', () {
      const unsupported = <String, String>{
        'inline code spans': r'`[^`]+`',
        'single-asterisk emphasis': r'(?<![*\w])\*(?!\*)[^*]+?\*(?!\*)',
        'underscore emphasis': r'(?<![\w_])_[^_\n]+_(?![\w_])',
        'inline links': r'\[[^\]]+\]\([^)]+\)',
        'autolinks': r'<https?://[^>]+>',
        // ^ and $ below are per line, hence multiLine on the RegExp.
        'numbered lists': r'^\s*\d+\.\s',
        'horizontal rules': r'^-{3,}\s*$',
      };

      for (final doc in LegalDocument.values) {
        final published =
            publicPartOf(File(doc.asset).readAsStringSync());

        unsupported.forEach((what, pattern) {
          test('${doc.asset} has no $what', () {
            final offenders = RegExp(pattern, dotAll: true, multiLine: true)
                .allMatches(published)
                .map((m) => m.group(0)!.replaceAll(RegExp(r'\s+'), ' '))
                .toList();

            expect(offenders, isEmpty,
                reason: 'the parser prints this rather than rendering it; '
                    'write it as plain text or **bold**');
          });
        });
      }

      test('bold is still used, so the rule above has not banned it all',
          () {
        // Without this, deleting every ** from both documents would pass
        // the whole group above.
        for (final doc in LegalDocument.values) {
          final published =
              publicPartOf(File(doc.asset).readAsStringSync());
          expect(RegExp(r'\*\*[^*]+\*\*').hasMatch(published), isTrue,
              reason: '${doc.asset} lost its bold leads');
        }
      });
    });

    test("the privacy page stops before the reviewers' instructions", () {
      final published = publicPartOf(
          File(LegalDocument.privacy.asset).readAsStringSync());
      expect(published, contains('three companies without an account'));
      // These are operational notes, not a privacy policy.
      expect(published, isNot(contains('data-safety form')));
      expect(published, isNot(contains('for Play reviewers')));
      expect(published, isNot(contains('test Google account')));
    });

    test('the terms page stops before the drafting notes', () {
      final published =
          publicPartOf(File(LegalDocument.terms.asset).readAsStringSync());
      expect(published, contains('Governing law'));
      expect(published, isNot(contains('not part of the published terms')));
      expect(published, isNot(contains('maintainer')));
    });

    test('a document with no marker is published whole, not emptied', () {
      // Losing a privacy policy to a missing marker would be the worse
      // failure of the two.
      expect(publicPartOf('# Policy\n\nAll of it.'),
          '# Policy\n\nAll of it.');
    });
  });

  group('the markdown reader', () {
    test('headings, paragraphs, bullets and quotes', () {
      final blocks = parseLegalMarkdown(
          '# One\n\n## Two\n\n### Three\n\nA para.\n\n- A bullet\n\n> A quote');
      expect(blocks.map((b) => b.kind), [
        BlockKind.h1,
        BlockKind.h2,
        BlockKind.h3,
        BlockKind.paragraph,
        BlockKind.bullet,
        BlockKind.quote,
      ]);
    });

    test('a paragraph joins across single newlines', () {
      final blocks = parseLegalMarkdown('One line\nand its continuation.');
      expect(blocks.single.text, 'One line and its continuation.');
    });

    test('a table row keeps its cells and drops the separator', () {
      final blocks = parseLegalMarkdown(
          '| Thing | Why |\n|---|---|\n| Email | To show whose account |');
      expect(blocks.map((b) => b.kind),
          [BlockKind.tableRow, BlockKind.rule, BlockKind.tableRow]);
      expect(blocks.last.cells, ['Email', 'To show whose account']);
    });

    test('an all-empty row is dropped', () {
      // PRIVACY.md opens a table with "| | |".
      expect(parseLegalMarkdown('| | |'), isEmpty);
    });

    test('bold runs are found, and the text is never lost', () {
      final runs = inlineRuns('**Lead sentence.** Then the rest.');
      expect(runs.first, ('Lead sentence.', true));
      expect(runs.map((r) => r.$1).join(), 'Lead sentence. Then the rest.');
    });

    test('an unclosed bold marker keeps its text', () {
      // Dropping a sentence out of a privacy policy is the one failure
      // that must not happen quietly.
      final runs = inlineRuns('An **unclosed run');
      expect(runs.map((r) => r.$1).join(), 'An **unclosed run');
    });

    test('every line of the real policy reaches a block', () {
      final text =
          publicPartOf(File(LegalDocument.privacy.asset).readAsStringSync());
      final blocks = parseLegalMarkdown(text);
      final rendered = blocks.map((b) => b.text).join(' ');
      // A sentence from each section, so a parser that silently ate one
      // is caught.
      for (final phrase in [
        'three companies without an account',
        'anonymous account',
        'Feedback and problem reports',
      ]) {
        expect(rendered, contains(phrase), reason: phrase);
      }
    });
  });

  group('what a reader at the published URL is shown', () {
    // The marker test above proves publicPartOf CUTS at the marker. It
    // says nothing about what is on the published side of it, and for
    // months the published side of PRIVACY.md opened with a note about
    // which Dart function mirrors the file, followed by the text that
    // used to be wrong, with the policy itself third.
    const maintainerOnly = [
      'app/lib/',
      'app/test/',
      '.dart',
      'showPrivacySheet',
      'data-safety form',
      'Play reviewers',
      'for maintainers',
    ];

    for (final file in ['../PRIVACY.md', '../TERMS.md']) {
      test('$file publishes no maintainer material', () {
        final public = publicPartOf(File(file).readAsStringSync());
        for (final term in maintainerOnly) {
          expect(public, isNot(contains(term)),
              reason: '"$term" would be on the page a reader opens');
        }
      });

      test('$file opens with the document, not with notes about it', () {
        final public = publicPartOf(File(file).readAsStringSync());
        final headings =
            public.split('\n').where((l) => l.startsWith('## ')).toList();
        expect(headings, isNotEmpty);
        expect(headings.first, anyOf(contains('policy'), contains('What')),
            reason: 'the first section a reader meets is '
                '"${headings.first}"');
      });

      test('$file carries a date, which Play asks for', () {
        final public = publicPartOf(File(file).readAsStringSync());
        expect(public, contains('Last updated:'));
      });

      test('$file tells a reader how to reach us', () {
        // A privacy policy with no contact for a data question is a
        // policy that answers every question except "who do I ask".
        final public = publicPartOf(File(file).readAsStringSync());
        expect(public, contains(kFeedbackEmail),
            reason: 'the published document names no address');
        expect(public, isNot(contains('PLACEHOLDER')));
      });
    }
  });
}
