#!/usr/bin/env bash
# Copy the canonical legal documents into the Flutter asset bundle.
#
# They live at the repository root because that is what PLAY_RELEASE.md
# points at and what a maintainer edits, and Flutter will not bundle an
# asset from outside the package directory. So they are copied, not
# duplicated: app/test/legal_documents_test.dart compares the copy with
# the original and fails when they differ, which is what stops a policy
# being edited at the root and served stale from the app.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dest="$here/app/assets/legal"
mkdir -p "$dest"
for doc in PRIVACY.md TERMS.md; do
  cp "$here/$doc" "$dest/$doc"
  echo "synced $doc"
done
