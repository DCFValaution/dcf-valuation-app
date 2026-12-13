import 'package:flutter/material.dart';

import 'legal_documents.dart';
import 'theme.dart';
import 'ui.dart';

/// A full page for one legal document, reachable at its own URL.
///
/// WHY A PAGE AND NOT ONLY A SHEET. The app already showed both documents
/// in bottom sheets, and that remains the route most readers take. But
/// Play requires a working privacy policy URL, and a URL that renders the
/// Value tab is not one: before this, /privacy returned HTTP 200 with
/// byte-identical content to / and /delete, because the static host
/// rewrites every path to index.html and only /delete had a route inside
/// the app. Anything checking for a 200 passed while a human saw the
/// wrong screen. PLAY_RELEASE.md names that exact trap for /delete; this
/// is the same trap, one door along.
class LegalPage extends StatelessWidget {
  const LegalPage({super.key, required this.document, this.onFinished});

  final LegalDocument document;

  /// Where "Back to Intrinsic" goes. Null leaves it out, which is correct
  /// on the web page: it is its own destination, arrived at by URL.
  final VoidCallback? onFinished;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(document.title)),
      body: SafeArea(
        child: FutureBuilder<String>(
          future: loadLegalDocument(document),
          builder: (context, snap) {
            if (snap.hasError) {
              // Saying so, rather than showing an empty page that looks
              // like a policy promising nothing.
              return Padding(
                padding: const EdgeInsets.all(AppSpacing.xxl),
                child: Callout(
                  key: const Key('legal-load-failed'),
                  tone: Tone.caution,
                  text: 'This document could not be loaded. It is also in '
                      'the app, under About and disclaimer.',
                ),
              );
            }
            if (!snap.hasData) {
              return const Center(
                child: Padding(
                  padding: EdgeInsets.all(AppSpacing.xxxl),
                  child: SizedBox.square(
                    dimension: 24,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  ),
                ),
              );
            }
            return _Document(
              key: const Key('legal-document'),
              markdown: snap.data!,
              pageTitle: document.title,
              onFinished: onFinished,
            );
          },
        ),
      ),
    );
  }
}

class _Document extends StatelessWidget {
  const _Document({
    super.key,
    required this.markdown,
    required this.pageTitle,
    this.onFinished,
  });

  final String markdown;

  /// What the app bar says, so the document's own first heading is not
  /// rendered underneath a copy of itself.
  final String pageTitle;

  final VoidCallback? onFinished;

  @override
  Widget build(BuildContext context) {
    final blocks = parseLegalMarkdown(markdown);

    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.xl,
        AppSpacing.lg,
        AppSpacing.xl,
        AppSpacing.xxxl,
      ),
      child: Center(
        child: ConstrainedBox(
          // A legal document read on a desktop browser at full width is a
          // line of text 1,600 pixels long, which nobody finishes.
          constraints: const BoxConstraints(maxWidth: 680),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              for (final block in blocks)
                _block(context, block, pageTitle),
              if (onFinished != null) ...[
                const SizedBox(height: AppSpacing.xxl),
                TextButton(
                  key: const Key('legal-back'),
                  onPressed: onFinished,
                  child: const Text('Back to Intrinsic'),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

Widget _block(BuildContext context, DocBlock block, String pageTitle) {
    final text = context.text;
    final colors = context.colors;

    Widget rich(String source, TextStyle? style) {
      return SelectableText.rich(
        TextSpan(
          children: [
            for (final (run, bold) in inlineRuns(source))
              TextSpan(
                text: run,
                style: bold
                    ? style?.copyWith(fontWeight: FontWeight.w700)
                    : style,
              ),
          ],
        ),
      );
    }

    return switch (block.kind) {
      // The app bar already carries the title; the document repeats it
      // as its first heading because a markdown file has to start with
      // one. Rendering both put "Terms of use" on screen twice, once
      // above the other.
      BlockKind.h1 when block.text.trim() == pageTitle =>
        const SizedBox.shrink(),
      BlockKind.h1 => Padding(
          padding: const EdgeInsets.only(bottom: AppSpacing.lg),
          child: Text(block.text, style: text.headlineMedium),
        ),
      BlockKind.h2 => Padding(
          padding: const EdgeInsets.only(
              top: AppSpacing.xxl, bottom: AppSpacing.md),
          child: Text(block.text, style: text.titleLarge),
        ),
      BlockKind.h3 => Padding(
          padding: const EdgeInsets.only(
              top: AppSpacing.xl, bottom: AppSpacing.sm),
          child: Text(block.text, style: text.titleMedium),
        ),
      BlockKind.paragraph => Padding(
          padding: const EdgeInsets.only(bottom: AppSpacing.lg),
          child: rich(block.text, text.bodyMedium),
        ),
      BlockKind.bullet => Padding(
          padding: const EdgeInsets.only(
              left: AppSpacing.md, bottom: AppSpacing.md),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('\u2022  ', style: text.bodyMedium),
              Expanded(child: rich(block.text, text.bodyMedium)),
            ],
          ),
        ),
      BlockKind.quote => Container(
          margin: const EdgeInsets.only(bottom: AppSpacing.lg),
          padding: const EdgeInsets.fromLTRB(
              AppSpacing.lg, AppSpacing.md, AppSpacing.lg, AppSpacing.md),
          decoration: BoxDecoration(
            border: Border(
              left: BorderSide(color: colors.hairline, width: 3),
            ),
          ),
          child: rich(block.text,
              text.bodySmall?.copyWith(color: colors.textSecondary)),
        ),
      // Rendered as stacked rows rather than a grid: a two-column table of
      // sentences becomes unreadable at 360dp, and these documents use
      // tables as label-and-reason lists rather than as data.
      BlockKind.tableRow => Padding(
          padding: const EdgeInsets.only(bottom: AppSpacing.md),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              for (final (i, cell) in block.cells.indexed)
                if (cell.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 2),
                    child: rich(
                      cell,
                      i == 0
                          ? text.bodyMedium
                              ?.copyWith(fontWeight: FontWeight.w600)
                          : text.bodySmall
                              ?.copyWith(color: colors.textSecondary),
                    ),
                  ),
            ],
          ),
        ),
      BlockKind.rule => Padding(
          padding: const EdgeInsets.only(bottom: AppSpacing.md),
          child: Divider(color: colors.hairline, height: 1),
        ),
    };
  }
}
