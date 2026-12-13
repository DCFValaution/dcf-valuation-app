import 'package:flutter/services.dart' show rootBundle;

import 'delete_account_page.dart' show normalisePath;

/// The two documents a reader is owed, served as their own pages.
///
/// WHY THESE ARE FILES AND NOT DART STRINGS. The canonical text lives in
/// PRIVACY.md and TERMS.md at the root of the repository, because that is
/// what PLAY_RELEASE.md points at, what gets reviewed, and what a
/// maintainer edits. Copying either into a Dart constant would create a
/// second text that can disagree with the first, and a privacy policy
/// that disagrees with itself is worse than one that is merely hard to
/// find. `tools/sync_legal_assets.sh` copies them under assets/legal/,
/// and `test/legal_documents_test.dart` fails when a copy is stale.
enum LegalDocument {
  privacy('assets/legal/PRIVACY.md', 'Privacy', '/privacy'),
  terms('assets/legal/TERMS.md', 'Terms of use', '/terms');

  const LegalDocument(this.asset, this.title, this.path);

  final String asset;
  final String title;
  final String path;
}

/// Everything after this marker is for whoever maintains the app and is
/// NOT published.
///
/// PRIVACY.md ends with notes for the Play data-safety form and
/// instructions for Play reviewers; TERMS.md ends with notes on decisions
/// taken while drafting. None of that is a privacy policy or a term of
/// use, and a reader who followed a link expecting one should not be
/// handed the other. The marker is checked by a test, in both directions:
/// that it exists, and that what follows it never reaches a page.
const String kPublicEndMarker = '<!-- public-end -->';

/// The published part of a document, as text.
String publicPartOf(String markdown) {
  final cut = markdown.indexOf(kPublicEndMarker);
  return (cut < 0 ? markdown : markdown.substring(0, cut)).trimRight();
}

/// Which document a path asks for, or null for none of them.
///
/// Tolerant of the trailing slash and of case for the same reason
/// [isDeleteRoute] is: a privacy URL is typed by hand off a store listing
/// far more often than it is clicked.
LegalDocument? legalRouteFor(String path) {
  final wanted = normalisePath(path);
  for (final doc in LegalDocument.values) {
    if (wanted == doc.path) return doc;
  }
  return null;
}

Future<String> loadLegalDocument(LegalDocument doc) async {
  return publicPartOf(await rootBundle.loadString(doc.asset));
}

/// What a block of the document is, for rendering.
enum BlockKind { h1, h2, h3, paragraph, bullet, quote, tableRow, rule }

class DocBlock {
  const DocBlock(this.kind, this.text, {this.cells = const []});

  final BlockKind kind;
  final String text;

  /// For [BlockKind.tableRow]: the row's cells, already trimmed.
  final List<String> cells;
}

/// A deliberately small Markdown reader: only what these two documents
/// actually use.
///
/// Not a dependency, and not a general parser. flutter_markdown would
/// bring a package and a styling surface for a job that is six block
/// types, and a general parser would silently accept constructs the
/// documents do not contain - which is how a legal page ends up rendering
/// something nobody reviewed. What it does not understand, it shows as
/// plain text rather than dropping, because losing a sentence out of a
/// privacy policy is the one failure that must not happen quietly.
List<DocBlock> parseLegalMarkdown(String markdown) {
  final blocks = <DocBlock>[];
  final paragraph = StringBuffer();

  void flush() {
    final text = paragraph.toString().trim();
    if (text.isNotEmpty) blocks.add(DocBlock(BlockKind.paragraph, text));
    paragraph.clear();
  }

  for (final rawLine in markdown.split('\n')) {
    final line = rawLine.trimRight();
    final trimmed = line.trim();

    if (trimmed.isEmpty) {
      flush();
      continue;
    }
    if (trimmed.startsWith('### ')) {
      flush();
      blocks.add(DocBlock(BlockKind.h3, trimmed.substring(4).trim()));
    } else if (trimmed.startsWith('## ')) {
      flush();
      blocks.add(DocBlock(BlockKind.h2, trimmed.substring(3).trim()));
    } else if (trimmed.startsWith('# ')) {
      flush();
      blocks.add(DocBlock(BlockKind.h1, trimmed.substring(2).trim()));
    } else if (trimmed.startsWith('> ')) {
      flush();
      blocks.add(DocBlock(BlockKind.quote, trimmed.substring(2).trim()));
    } else if (trimmed.startsWith('- ')) {
      flush();
      blocks.add(DocBlock(BlockKind.bullet, trimmed.substring(2).trim()));
    } else if (trimmed.startsWith('|')) {
      flush();
      final cells = trimmed
          .split('|')
          .map((c) => c.trim())
          .toList();
      // A leading and a trailing empty cell from the outer pipes.
      if (cells.isNotEmpty && cells.first.isEmpty) cells.removeAt(0);
      if (cells.isNotEmpty && cells.last.isEmpty) cells.removeLast();
      // The |---|---| separator row is punctuation, not content.
      final isSeparator = cells.isNotEmpty &&
          cells.every((c) => c.isNotEmpty && RegExp(r'^:?-+:?$').hasMatch(c));
      if (isSeparator) {
        blocks.add(const DocBlock(BlockKind.rule, ''));
      } else if (cells.any((c) => c.isNotEmpty)) {
        blocks.add(DocBlock(BlockKind.tableRow, cells.join(' - '),
            cells: cells));
      }
    } else {
      // A paragraph continues across single newlines, as Markdown says.
      if (paragraph.isNotEmpty) paragraph.write(' ');
      paragraph.write(trimmed);
    }
  }
  flush();
  return blocks;
}

/// Splits a line into runs, flagging the ones that were `**bold**`.
///
/// Both documents lead their paragraphs with a bold sentence, and losing
/// that would flatten them into undifferentiated text.
List<(String, bool)> inlineRuns(String text) {
  final runs = <(String, bool)>[];
  var rest = text;
  while (true) {
    final open = rest.indexOf('**');
    if (open < 0) break;
    final close = rest.indexOf('**', open + 2);
    if (close < 0) break;
    if (open > 0) runs.add((rest.substring(0, open), false));
    runs.add((rest.substring(open + 2, close), true));
    rest = rest.substring(close + 2);
  }
  if (rest.isNotEmpty) runs.add((rest, false));
  return runs.isEmpty ? [(text, false)] : runs;
}
