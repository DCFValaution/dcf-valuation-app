#!/usr/bin/env bash
# Refuse to build a release while a placeholder is still in it.
#
# WHY THIS IS A BUILD STEP AND NOT A TEST. An assertion that the feedback
# address is real would be red from the moment the feature lands until
# somebody fills it in, and a suite with one known-red test is a suite
# whose next genuine failure gets waved past. A build that will not run
# cannot be ignored.
#
# Run by the release APK build and by the web build. Exits non-zero and
# says exactly which line to change.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fail=0

note() { echo "RELEASE BLOCKED: $*" >&2; fail=1; }

# 1. The feedback address. Same two rules as looksLikePlaceholder() in
#    app/lib/feedback.dart, applied to the source so this needs no
#    Flutter toolchain to run.
address="$(grep -oP "(?<=^const String kFeedbackEmail = ')[^']+" \
  "$here/app/lib/feedback.dart" || true)"
if [ -z "$address" ]; then
  note "could not read kFeedbackEmail from app/lib/feedback.dart"
elif [[ "$address" == *REPLACE_ME* || "$address" == *example.com ]]; then
  note "the feedback address is still a placeholder ($address).
  Set kFeedbackEmail in app/lib/feedback.dart to the real project address.
  Until then, every 'Send feedback' tap opens a mail app addressed to
  nowhere, and a reader would be the one to discover it."
fi

# 2. The terms' contact line, which is published at /terms.
if grep -q 'CONTACT_EMAIL_PLACEHOLDER' "$here/TERMS.md"; then
  note "TERMS.md still contains CONTACT_EMAIL_PLACEHOLDER.
  A published terms of use whose contact section is a placeholder is worse
  than one with no contact section."
fi

# 3. The version const and the pubspec must agree, because the version is
#    what a bug report identifies the build by. Also covered by
#    app/test/feedback_test.dart; repeated here so a release cannot be cut
#    without the check even if the suite was skipped.
declared="$(grep -oP '(?<=^version: ).*' "$here/app/pubspec.yaml" | tr -d '[:space:]')"
compiled="$(grep -oP "(?<=^const String kAppVersion = ')[^']+" \
  "$here/app/lib/feedback.dart" || true)"
if [ "$declared" != "$compiled" ]; then
  note "kAppVersion ($compiled) does not match pubspec.yaml ($declared)."
fi

if [ "$fail" -ne 0 ]; then
  echo "" >&2
  echo "Nothing was built." >&2
  exit 1
fi
echo "Release checks passed (version $declared, feedback to $address)"
