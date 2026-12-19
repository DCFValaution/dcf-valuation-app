# Setting up a second machine

Written for working on this project from two laptops **at the same time in
life, one at a time in practice** — not for migrating off the first one.
Machine A stays the one that *builds* releases. Both machines hold a copy
of the upload key, because a key that exists in one place only is one disk
failure from ending the app — see §b.

Throughout, **machine A** is the existing laptop (the one this file was
written on) and **machine B** is the new one. Section 3 is the handover
for when that swaps, planned for January 2027.

Everything here was read off machine A, the tool versions on 14 December
2026 and the untracked-file inventory on 19 December 2026. Where a
version is a "match this" rather than a "roughly this", it says so and
says why.

---

## 1. Tool versions

### Match these exactly

| Tool | Version on machine A | Check with |
|---|---|---|
| Flutter | 3.47.2 (stable) | `flutter --version` |
| Dart | 3.13.2 (comes with Flutter) | `dart --version` |
| Android SDK platform | android-36 | `flutter doctor -v` |
| Android build-tools | 36.1.0 | `flutter doctor -v` |
| Java (JBR) | OpenJDK 21.0.8, bundled with Android Studio | `flutter doctor -v` |

**Why exactly.** Flutter and Dart move together, and a different Dart
version changes what `flutter analyze` complains about — which matters
here because a clean analyze is a standing rule for this project. The
Android build-tools version is baked into the Gradle build; a mismatch
shows up as a build failure rather than a wrong binary, so it is loud,
but it still costs an afternoon.

**Do not install a separate JDK.** Flutter is pointed at the JBR that
ships inside Android Studio:

```
C:\Program Files\Android\Android Studio\jbr
```

`java -version` on a plain shell returns "command not found" on machine A
and that is correct — nothing should be on `PATH`. If `flutter doctor`
cannot find it on machine B, set it explicitly rather than installing a
JDK:

```powershell
flutter config --jdk-dir="C:\Program Files\Android\Android Studio\jbr"
```

### Match the minor version

| Tool | Version on machine A | Check with |
|---|---|---|
| Python | 3.14.6 | `python --version` |
| Node | v24.20.0 | `node --version` |
| npm | 11.19.0 | `npm --version` |

Python 3.14.x is what the backend's pinned dependencies were resolved
against; `requirements.txt` pins exact versions precisely so a deploy
cannot drift, and the same pins have to install on machine B. A different
3.14.x patch is fine. A different minor version (3.13, 3.15) is not —
pandas and yfinance wheels are built per minor version.

Node is only needed for the Firebase emulator and `firebase-tools`;
nothing in the app or the API is built with it.

### Any recent version

| Tool | Version on machine A | Check with |
|---|---|---|
| `gh` (GitHub CLI) | 2.101.0 | `gh --version` |
| `firebase-tools` | not installed on machine A | `firebase --version` |

**`firebase-tools` is not installed on machine A.** That is not an
oversight to copy — it means nothing in the day-to-day loop needs it. It
is needed only for deploying Firestore rules or running the emulator
(`firebase/` holds the rules and `firebase.json`). Install it on machine B
only when you reach for it:

```powershell
npm install -g firebase-tools
```

### Checking the lot at once

```powershell
flutter --version; python --version; node --version; gh --version; flutter doctor -v
```

---

## 2. Files machine B needs that are not in git

**None of these are reproduced here, and none of them should ever be
pasted into a chat, an issue, or a commit.** This section says what the
file is, where it lives, and how to get it there.

### a. The debug keystore — needed

| | |
|---|---|
| Path on machine A | `C:\Users\User\.android\debug.keystore` |
| Path on machine B | `C:\Users\<you>\.android\debug.keystore` |
| Secret? | **No.** Its password is the public constant `android`, and it signs nothing anyone trusts. |
| Needed for | Google sign-in on **debug** builds. |

Android generates a fresh debug keystore on first build, so machine B
will have *a* debug keystore without you doing anything — just not the
same one. Firebase authorises sign-in by the signing certificate's SHA-1,
so a different debug key means Google sign-in fails on machine B with a
developer error while everything else works.

**Copy the file across.** Both machines then share one debug certificate,
which means one SHA-1 in Firebase and nothing to register when machine B
is set up. Copy it before the first build on machine B, or Android will
have generated its own and you will be overwriting it.

```powershell
Copy-Item "\\machine-a\Users\User\.android\debug.keystore" "$env:USERPROFILE\.android\debug.keystore"
```

Any transfer does — a USB stick, OneDrive, anything you would move an
ordinary file with. It is not a secret.

Then confirm both machines agree, which is the only thing that actually
matters:

```powershell
& "C:\Program Files\Android\Android Studio\jbr\bin\keytool" -list -v -keystore "$env:USERPROFILE\.android\debug.keystore" -alias androiddebugkey -storepass android -keypass android
```

The `SHA1:` line must read
`FD:C8:3F:4E:DF:38:76:E8:8D:64:83:8A:0B:74:D4:85:41:DB:EC:B3`, which is
machine A's and is already registered in Firebase. If it reads anything
else, machine B generated its own keystore and the copy did not take.

**The alternative, if you ever want it.** Leave each machine with its own
debug key and add machine B's SHA-1 to Firebase as well — console →
Project settings → Your apps → the Android app → **Add fingerprint**. A
project can hold as many debug fingerprints as you like. It avoids moving
a keystore around, at the cost of a step that has to be remembered on
every new machine and a sign-in failure that looks like a code bug when
it is forgotten. Machine B's own fingerprint comes from the same `keytool`
command above, run on machine B.

**If sign-in works on machine A and not on B**, a certificate mismatch is
the first thing to check, whichever of the two routes you took.

**After adding a fingerprint**, re-download `google-services.json` from
the Firebase console only if the console tells you to — the file *is* in
git (`app/android/app/google-services.json`), so replacing it is a commit
and should be a deliberate one.

### b. Release signing — copied to machine B, but not used there

| | |
|---|---|
| `app/android/key.properties` | Store password, key password, alias, and the path to the `.jks`. **Secret.** |
| `C:\Users\User\keys\intrinsic-upload.jks` | The upload key itself. **Secret, and irreplaceable.** |

Two separate decisions here, and keeping them apart is the point.

**Where release builds happen: machine A, for now.** One machine builds
the thing that goes to Play. Not because machine B could not, but because
two machines producing release builds is two places to get the version
code wrong from, and `tools/check_release_ready.sh` only checks the
machine it runs on.

**Where the key lives: both machines.** The upload key cannot be
regenerated, and a Play listing signed with a different key cannot be
updated — so the failure that matters is not a key leaking, it is a key
lost. One copy on one laptop is one disk failure away from a listing that
can never be updated again. So machine B keeps a copy, offline, as a
backup.

Copy both to machine B at the same paths relative to its own user folder:

| From machine A | To machine B |
|---|---|
| `C:\Users\User\keys\intrinsic-upload.jks` | `C:\Users\<you>\keys\intrinsic-upload.jks` |
| `C:\Users\User\dcf-valuation-app\app\android\key.properties` | the same path under machine B's clone |

Then **edit `storeFile=` in machine B's copy** to its own absolute path,
forward slashes and all. It is the one line that cannot be copied as-is.

Being honest about the cost: this is now two copies of an irreplaceable
secret rather than one, and each machine is a place it can be taken
from. That is the trade — a lost key ends the app, a stolen key is
recoverable by [resetting the upload key with
Google](https://support.google.com/googleplay/android-developer/answer/9842756).
That asymmetry is why the backup wins.

Two things that follow:

- **Keep the backup out of anything that syncs.** Not OneDrive, not a
  repository folder, not a shared drive. A backup you can reach from a
  browser is not a backup, it is a second attack surface.
- **Do not build releases on machine B while machine A is the release
  machine**, even though it now can. See *Switching the release machine*
  below for the handover when that changes.

`app/android/key.properties` is git-ignored, matched at any path in the
tree, so a copy dropped elsewhere is still never committed.
`app/android/key.properties.example` is committed beside it with the same
four keys and no values.

### c. `app/android/local.properties` — generated, not copied

Git-ignored, and rebuilt by the first Flutter build on machine B. It
holds `sdk.dir` and `flutter.sdk` as absolute paths, so copying it from
machine A would point machine B at folders that do not exist. **Let it
generate.**

### d. The whole inventory

Everything in the working tree that git does not carry, as of 19 December
2026. Taken from `git status --ignored`, not from memory.

| Path | Secret | What machine B does |
|---|---|---|
| `C:\Users\User\keys\intrinsic-upload.jks` | **Yes** | Copy, as an offline backup — §b |
| `app/android/key.properties` | **Yes** | Copy and edit `storeFile=` — §b |
| `C:\Users\User\.android\debug.keystore` | No | Copy, before the first build — §a |
| `app/android/local.properties` | No | Nothing — generated — §c |
| `app/android/gradlew`, `gradlew.bat`, `gradle/wrapper/gradle-wrapper.jar` | No | Nothing. Ignored by Flutter's own template and regenerated by the Flutter tool. |
| `app/android/app/src/main/java/` | No | Nothing. Holds only Flutter's generated plugin registrant. The real Android source is Kotlin, and it **is** in git. |
| `.claude/settings.local.json`, `.claude/launch.json` | No, but machine-specific | Nothing. Claude Code writes its own, with machine B's paths and permissions. |
| `firebase/node_modules/` | No | `npm install` in `firebase/`, and only if you need the emulators. |
| `app/.idea/`, `app/*.iml`, `app/android/*.iml` | No | Nothing. Android Studio writes its own. |
| `app/build/`, `app/.dart_tool/`, `__pycache__/`, `.pytest_cache/` | No | Nothing. Build output, and over a gigabyte of it. |
| `firebase/firestore-debug.log`, `web-build-log.txt`, `strip-evidence/` | No | Nothing. Local run logs from machine A. |

**Nothing else exists.** No `.env`, no API key file, no service-account
JSON. The backend needs no credentials — market data comes from Yahoo via
`yfinance`, which is unauthenticated — and `PUBLIC_DATA_CONTACT` is set
in the Render dashboard, not locally. Local test runs do not need it:
EDGAR is simply not asked without one, which every affected test accounts
for.

What **is** in git, and so needs no transfer, is worth knowing too,
because all four look like the sort of thing that would be ignored:
`app/android/app/google-services.json`, `app/lib/firebase_options.dart`,
`firebase/.firebaserc` and `firebase/firestore.rules`. None holds a
secret — a Firebase config identifies the project, it does not authorise
anything — so they are committed deliberately. Replacing one is a commit,
and should be a deliberate one.

---

## 3. Switching the release machine

For January, when machine B becomes the machine that builds releases.
Nothing in the repository decides this; it is a habit plus one file, so
the handover is mostly about making the old habit impossible.

**Before anything, on machine A:** push. A release built from machine B
against an unpushed commit on machine A is a release of something no
record exists of.

1. **Confirm machine B can sign — by building, because nothing else
   checks it.** `tools/check_release_ready.sh` does *not* look at the
   keystore; it checks the version and the feedback address. The release
   build is the only check there is, so do it on a quiet day rather than
   on release day.

   `app/android/app/build.gradle.kts` fails a release build loudly when
   `key.properties` is missing, naming the file and what to do. What it
   does **not** catch as neatly is a `key.properties` that exists with a
   `storeFile=` pointing nowhere — that reaches Gradle as a file-not-found
   on the keystore, which is a less obvious message. So check the path
   resolves before you build:

   ```powershell
   Test-Path (Select-String -Path app\android\key.properties -Pattern '^storeFile=' | ForEach-Object { $_.Line -replace '^storeFile=','' })
   ```

   `True` means the path in the file points at a keystore that is really
   there. `False` is the line you forgot to edit.

2. **Build one release APK on machine B and check its signer**, before
   trusting it with a Play upload:

   ```powershell
   & "C:\Program Files\Android\Android Studio\jbr\bin\keytool" -printcert -jarfile app\build\app\outputs\flutter-apk\app-release.apk
   ```

   The owner must read
   `CN=Gautham Srinivasan, OU=Intrinsic, ..., C=SG` — the same identity
   machine A signs with. **Anything else and you must not upload it**: a
   Play listing signed with a different key cannot be updated, and the
   mistake is not reversible from the Play console.

3. **Check the version code**, which is the thing two release machines
   get wrong. Play rejects a build whose `versionCode` is not higher than
   the last one uploaded. It lives in `app/pubspec.yaml` as the number
   after the `+`, it **is** in git, so a pulled machine B has the right
   one — as long as you pulled.

4. **Then make machine A stop.** Move
   `C:\Users\User\keys\intrinsic-upload.jks` to wherever machine A's
   backup lives, out of the path `key.properties` names, so a release
   build on machine A fails loudly rather than quietly succeeding and
   producing a second APK for the same version. Keep the backup; move
   the working copy.

5. **Update this file** — swap "machine A" and "machine B" in the intro,
   §a, §b, §d and here. `PLAY_RELEASE.md` names no machine as of 19
   December 2026, so it needs nothing; check that it still does not.

The APK from step 2 is a test build. Delete it rather than leaving it
next to a real one.

---

---

## 4. Logins

### GitHub — must be `DCFValaution`

```powershell
gh auth login
```

Then confirm:

```powershell
gh auth status
```

It must print `Logged in to github.com account DCFValaution`. There is a
second account (`Gautham04-hash`) that has been the active one before by
accident; **a push from the wrong account is the failure mode this check
exists for**, and the preflight before every push includes it.

If both accounts are present, switch with:

```powershell
gh auth switch --user DCFValaution
```

### Firebase CLI — only when needed

```powershell
firebase login
```

Needed only to deploy Firestore rules or run the emulator. Day-to-day app
work does not touch it. Sign in with the account that owns the
`intrinsic-e3abf` project.

### Google sign-in on the emulator — yours to do

The app's own sign-in is a Google account signed in on the emulator or
device. **That is a password step and it is yours, not something to
automate or delegate.** Section 5 ends with it.

### Claude Code

Sign in through the app on machine B with the same account. Nothing in
the repo configures it and nothing needs copying — `CLAUDE.md` at the
repo root carries the standing rules into every session, and section 7
lists the rest of the context.

---

## 5. Fresh setup, start to finish

Run these in order. The last two steps are the ones that prove it worked.

### 1. Clone

```powershell
git clone https://github.com/DCFValaution/dcf-valuation-app.git
```

```powershell
cd dcf-valuation-app
```

### 2. Python

```powershell
pip install -r requirements.txt -r requirements-dev.txt
```

```powershell
python -m pytest -q
```

Expect roughly 2339 passed, 4 skipped, and **no failures**. The suite is
offline — Yahoo and EDGAR are both stubbed — so a failure here is a
toolchain problem, not a network one.

### 3. Flutter

```powershell
cd app; flutter pub get
```

```powershell
flutter analyze
```

`No issues found!` — anything else is a Dart version mismatch, so check
section 1 before debugging the code.

```powershell
flutter test
```

Expect roughly 1088 tests, all passing.

### 4. Preflight

```powershell
bash tools/check_release_ready.sh
```

Expect `Release checks passed (version 1.0.41+42, feedback to
intrinsic.app.contact@gmail.com)`. This script refuses a build while a
placeholder is still in the source, and it runs from the release APK
build and the web build — so it passing here means machine B could build
the web bundle if asked to.

It needs `bash`, which Git for Windows provides.

### 5. Confirm the backend URL and the account

```powershell
Select-String -Path app/lib/valuation_api.dart -Pattern "defaultValue: 'https"
```

Must show `https://dcf-valuation-api.onrender.com`.

```powershell
gh auth status
```

Must show `DCFValaution` as the active account.

### 6. Google sign-in on an emulator

This is the step that proves the Firebase side of machine B.

```powershell
flutter emulators --launch <emulator-id>
```

```powershell
cd app; flutter run
```

Then, in the running app: **Sign in with Google**, and complete it
yourself on the emulator. A Google account has to be signed in on the
emulator first (Settings → Passwords & accounts), which is also yours to
do.

**If sign-in fails with a developer error**, the cause is almost always
the debug SHA-1 missing from Firebase. Go back to section 2a. Everything
else in the app — valuing a company, dragging assumptions, exporting —
works signed out, so a sign-in failure does not block ordinary work while
you sort it out.

---

## 6. The two-machine routine

The whole risk is divergence: two laptops with different commits, or the
same file edited in two places. These five habits remove it.

### Before starting, on either machine

```powershell
git pull
```

```powershell
git status
```

**Confirm the tree is clean before you do anything else.** A dirty tree
at the start of a session means the last session on this machine ended
without pushing, and whatever is sitting there may already have been
redone on the other laptop. Stop and look at it rather than building on
top of it.

### Before stopping, on either machine

```powershell
git status
```

```powershell
git add -A; git commit; git push
```

**Push before you close the lid, every time**, even mid-task and even if
the work is unfinished. An unpushed commit on a laptop you are not
sitting at is the one thing this routine cannot recover from. A messy
work-in-progress commit that can be amended later is strictly better than
a clean one that only exists in one place.

If the work genuinely is not worth a commit on `main`, put it on a branch
and push that:

```powershell
git switch -c wip/<something>; git push -u origin HEAD
```

### Never work on both at once

Not "try not to" — **never**. Both laptops committing to `main` from the
same base produces a conflict that has to be resolved by hand across a
codebase where most files carry long explanatory comments, and those
conflicts are miserable to read. One laptop at a time, always ending in a
push.

### If a pull conflicts

It means something was committed on both sides. Nothing is lost, but
resolve it deliberately:

```powershell
git status
```

That lists the conflicted files. Then, for each one, open it and keep the
right content — the conflict markers show both sides. When a file is
done:

```powershell
git add <file>
```

And when all of them are:

```powershell
git commit
```

Three things worth knowing:

- **Do not reach for `git checkout --theirs` or `--ours` wholesale.** This
  codebase's value is largely in its comments and its tests; taking one
  side blindly throws away a side of both.
- **If the conflict is in a test file**, resolve it by keeping *both*
  tests where they test different things. Two tests that look similar are
  usually not duplicates here.
- **If you cannot tell which side is right**, `git merge --abort` puts
  you back where you started with nothing lost. Then look at both commits
  with `git log --oneline --graph` before trying again.

### If you forgot to push, and have already started on the other machine

Commit what you have on the machine you are on, push it, then go back to
the first laptop and rebase its unpushed work on top:

```powershell
git pull --rebase
```

Resolve as above. The rebase keeps the history linear, which matters here
because the commit messages carry most of the reasoning.

---

## 7. For a fresh Claude Code session on machine B

A new session starts with none of this conversation. These documents are
where the context lives, in the order worth reading them:

| Read | For |
|---|---|
| `CLAUDE.md` | The standing rules, and short. Read first. |
| `README.md` | What the project is, how to run the API and the tests, how it deploys. Read it all. |
| `PARKED.md` | **The most important one.** Things found while working on something else, judged real, and left on purpose — each entry says what was observed and why it was parked. 1300 lines, so skim the headings and read what is relevant. Picking something up does not mean rediscovering it. |
| `PLAY_RELEASE.md` | What has to be true before the first public release and what has to be redone after it. 832 lines. Several of these fail silently months later, which is why they are written down. |
| `SOURCES.md` | Where every figure comes from and what the licence permits. Includes the open **lawyer question** markers and the record of the Damodaran permission — which is verbal, undocumented, and deliberately not relied on by the public terms. |
| `CHANGELOG.md` | What changed, written for the people who use the app rather than the people who build it. Good for "what did the last fortnight actually ship". |
| `TERMS.md`, `PRIVACY.md` | The published legal text, served at `/terms` and `/privacy`. Both carry maintainer notes **below** a `<!-- public-end -->` marker that are never served — read those notes before changing a word of either. |
| `GLOSSARY_DRAFT.md` | The wording record for the tap-to-explain glossary. The code is the source of truth; this says why each entry reads as it does. |
| `DESIGN_PROPOSAL.md` | The account screen and free-allowance proposal. **Partly built since it was written** — treat it as history, not as a spec. |

### Standing rules

In `CLAUDE.md` at the repo root, so a fresh session on either machine
picks them up without being told: the pull-before/push-after loop,
propose-before-building, the secrets rules, the pre-push checks, what
makes a test real, the post-push verification, and the app's honesty
rules. Read it; it is short.

### What a session should check first

```powershell
git log --oneline -15
```

The commit messages on this project are long and carry the reasoning — in
most cases reading the last fifteen is faster than reading the diff, and
tells you what was decided as well as what changed.
