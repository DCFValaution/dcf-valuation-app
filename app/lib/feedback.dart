import 'package:flutter/foundation.dart';
import 'package:url_launcher/url_launcher.dart';

import 'release_log.dart';

/// Where feedback goes.
///
/// PLACEHOLDER UNTIL IT IS NOT. `test/feedback_test.dart` fails while this
/// is still the placeholder, so it cannot reach a release by accident -
/// which is the whole reason it is a named constant rather than a string
/// typed into three screens.
const String kFeedbackEmail = 'intrinsic.app.contact@gmail.com';

/// Whether *any* address is still a stand-in.
///
/// Separate from the constant so it can be tested against both answers.
/// `tools/check_release_ready.sh` applies the same two rules to the
/// source file, because the hard stop belongs in the build rather than in
/// a test that would sit red until somebody filled the address in.
bool looksLikePlaceholder(String address) =>
    address.contains('REPLACE_ME') || address.endsWith('example.com');

/// True while nobody has filled this app's address in.
bool get feedbackAddressIsPlaceholder => looksLikePlaceholder(kFeedbackEmail);

/// The app's version, as the store and the user see it.
///
/// A CONST, NOT A PLUGIN. package_info_plus would read it from the
/// installed bundle, which sounds more honest and is not: this value is
/// compiled into the same artifact it describes, so a sideloaded old APK
/// reports the old version either way. The const costs no dependency, and
/// `test/feedback_test.dart` reads pubspec.yaml and fails when the two
/// drift - the same arrangement the glossary uses to stay true.
const String kAppVersion = '1.0.41+42';

/// Android, iOS, web - what a bug report needs to know to be actionable.
///
/// Read from the framework rather than passed in, because every caller
/// would pass the same thing and one of them would eventually pass it
/// wrong.
String get platformLabel {
  if (kIsWeb) return 'web';
  return defaultTargetPlatform.name;
}

/// WHAT GOES IN A FEEDBACK EMAIL, and nothing else.
///
/// Three facts, all about the software and none about the person: the
/// version, the platform, and - for a problem report - what was on screen.
/// No account identifier, no email address, no device id, no uid, no
/// locale. If a reader wants us to know who they are they can type it;
/// PRIVACY.md says this, and `test/feedback_test.dart` checks the body
/// against a list of things that must never appear in it.
///
/// The subject carries the ticker so a mailbox can be sorted by it without
/// opening anything.
class FeedbackDraft {
  const FeedbackDraft({
    required this.subject,
    required this.body,
  });

  final String subject;
  final String body;

  /// Plain feedback: no ticker, no figure, nothing situational.
  factory FeedbackDraft.general() {
    return FeedbackDraft(
      subject: 'Intrinsic feedback',
      body: _footer(),
    );
  }

  /// A problem report, optionally about the company on screen.
  factory FeedbackDraft.problem({String? ticker, String? figure}) {
    final about = (ticker == null || ticker.trim().isEmpty)
        ? null
        : ticker.trim().toUpperCase();
    return FeedbackDraft(
      subject: about == null
          ? 'Intrinsic problem report'
          : 'Intrinsic problem report: $about',
      body: _footer(ticker: about, figure: figure),
    );
  }

  /// The blank line and the prompt come FIRST, so the cursor lands where
  /// the reader is meant to type rather than after a block of machine
  /// detail they have to scroll past.
  static String _footer({String? ticker, String? figure}) {
    final lines = <String>[
      'What happened, and what you expected instead:',
      '',
      '',
      '---',
      'The lines below help us reproduce it. Delete anything you would '
          'rather not send.',
      'Version: $kAppVersion',
      'Platform: $platformLabel',
    ];
    if (ticker != null) lines.add('Company on screen: $ticker');
    if (figure != null && figure.trim().isNotEmpty) {
      lines.add('Figure shown: ${figure.trim()}');
    }
    return lines.join('\n');
  }

  Uri get mailto => Uri(
        scheme: 'mailto',
        path: kFeedbackEmail,
        query: Uri(queryParameters: {
          'subject': subject,
          'body': body,
        }).query,
      );
}

/// Whether a mail app opened.
///
/// False is NOT an error. A web browser with no mail handler registered
/// simply does nothing, and on that path the caller shows the address to
/// copy instead - which is the only useful thing left to do and better
/// than an error about a thing the reader cannot fix.
Future<bool> openFeedbackEmail(FeedbackDraft draft) =>
    feedbackLauncher(draft.mailto);

/// How a mailto: is handed to the platform.
///
/// A SEAM, because url_launcher is a plugin and a plugin does not answer
/// under `testWidgets`: its platform channel never resolves without
/// `runAsync`, so the await above simply hangs and the fallback sheet is
/// never reached. A test that cannot reach the fallback cannot test the
/// fallback, which is the only part of this with any behaviour in it.
///
/// It also makes the OTHER path testable - a mail app that does open, and
/// therefore no sheet - which nothing could assert while the only way to
/// fail was for the plugin to be absent.
@visibleForTesting
Future<bool> Function(Uri) feedbackLauncher = _launchWithPlugin;

/// What [feedbackLauncher] starts out as, so a test's teardown can
/// put it back rather than leaving the next test with its stub.
@visibleForTesting
const Future<bool> Function(Uri) realFeedbackLauncherForTests =
    _launchWithPlugin;

Future<bool> _launchWithPlugin(Uri mailto) async {
  try {
    final opened = await launchUrl(
      mailto,
      mode: LaunchMode.externalApplication,
    );
    logStep('feedback', opened ? 'mail app opened' : 'no mail handler');
    return opened;
  } catch (e, stack) {
    // Platform channel missing, no handler, a browser that refuses the
    // scheme. All of them mean the same thing to the caller.
    logFailure('feedback mailto', e, stack);
    return false;
  }
}
