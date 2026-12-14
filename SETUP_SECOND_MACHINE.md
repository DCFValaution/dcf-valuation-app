# Setting up a second machine

Written for working on this project from two laptops **at the same time in
life, one at a time in practice** — not for migrating off the first one.
The first machine stays the one that builds releases and holds the upload
key.

Throughout, **machine A** is the existing laptop (the one this file was
written on) and **machine B** is the new one.

Everything here was read off machine A on 14 December 2026. Where a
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

Two ways out, and **the second is better**:

1. **Copy the file across.** Both machines then share one debug
   certificate. Simple, and it means one SHA-1 in Firebase forever.

2. **Add machine B's own SHA-1 to Firebase.** Leave each machine with its
   own debug key and register both. Better because copying a keystore
   around is a habit worth not forming, and because a Firebase project
   can hold as many debug SHA-1s as you like.

   Read machine B's fingerprint:

   ```powershell
   & "C:\Program Files\Android\Android Studio\jbr\bin\keytool" -list -v -keystore "$env:USERPROFILE\.android\debug.keystore" -alias androiddebugkey -storepass android -keypass android
   ```

   Take the `SHA1:` line, then in the Firebase console → Project settings
   → Your apps → the Android app → **Add fingerprint**.

   For reference, machine A's debug SHA-1 is already registered:
   `FD:C8:3F:4E:DF:38:76:E8:8D:64:83:8A:0B:74:D4:85:41:DB:EC:B3`. If
   sign-in works on machine A and not on B, a missing fingerprint is the
   first thing to check.

**After adding a fingerprint**, re-download `google-services.json` from
the Firebase console only if the console tells you to — the file *is* in
git (`app/android/app/google-services.json`), so replacing it is a commit
and should be a deliberate one.

### b. Release signing — **not** needed on machine B

| | |
|---|---|
| `app/android/key.properties` | Holds the store password, key password, alias and the path to the `.jks`. **Secret.** |
| `C:\Users\User\keys\intrinsic-upload.jks` | The upload key itself. **Secret, and irreplaceable.** |

**The plan is that release builds happen on machine A only**, so neither
of these should be copied to machine B. That is a deliberate choice, not
an inconvenience: the upload key cannot be regenerated, and a Play
listing signed with a different key cannot be updated. One machine, one
copy, fewer places to lose it from.

`app/android/key.properties` is git-ignored.
`app/android/key.properties.example` is committed beside it and holds the
same four keys with no values — machine B does not need to fill it in
unless the plan changes.

If the plan ever does change, the key is backed up the way you chose to
back it up; this file deliberately does not say where, and you should not
write it here either.

**Release builds on machine B will fail without these**, which is the
intended behaviour. A debug build and the whole test suite do not touch
them.

### c. `app/android/local.properties` — generated, not copied

Git-ignored, and rebuilt automatically by the first Flutter build on
machine B. It holds `sdk.dir` and `flutter.sdk` as absolute paths, so
copying it from machine A would point machine B at folders that do not
exist. **Let it generate.**

### d. Nothing else

There is no `.env`, no API key file, and no local config beyond the
above. The backend needs no credentials — market data comes from Yahoo
via `yfinance`, which is unauthenticated, and `PUBLIC_DATA_CONTACT` is
set in the Render dashboard rather than locally. Local test runs do not
need it: EDGAR is simply not asked without one, which every affected test
accounts for.

`.claude/`, `__pycache__/`, `app/build/`, `app/.dart_tool/`,
`firebase/node_modules/` and the Gradle wrapper jar are all git-ignored
build or tool output. None of it transfers.

---

## 3. Logins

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
automate or delegate.** Section 4 ends with it.

### Claude Code

Sign in through the app on machine B with the same account. Nothing in
the repo configures it and nothing needs copying — no `CLAUDE.md` exists
in this project, so a session on machine B starts from the repo docs
listed in section 6.

---

## 4. Fresh setup, start to finish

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

## 5. The two-machine routine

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

## 6. For a fresh Claude Code session on machine B

A new session starts with none of this conversation. These documents are
where the context lives, in the order worth reading them:

| Read | For |
|---|---|
| `README.md` | What the project is, how to run the API and the tests, how it deploys. 131 lines; read it all. |
| `PARKED.md` | **The most important one.** Things found while working on something else, judged real, and left on purpose — each entry says what was observed and why it was parked. 1300 lines, so skim the headings and read what is relevant. Picking something up does not mean rediscovering it. |
| `PLAY_RELEASE.md` | What has to be true before the first public release and what has to be redone after it. 832 lines. Several of these fail silently months later, which is why they are written down. |
| `SOURCES.md` | Where every figure comes from and what the licence permits. Includes the open **lawyer question** markers and the record of the Damodaran permission — which is verbal, undocumented, and deliberately not relied on by the public terms. |
| `CHANGELOG.md` | What changed, written for the people who use the app rather than the people who build it. Good for "what did the last fortnight actually ship". |
| `TERMS.md`, `PRIVACY.md` | The published legal text, served at `/terms` and `/privacy`. Both carry maintainer notes **below** a `<!-- public-end -->` marker that are never served — read those notes before changing a word of either. |
| `GLOSSARY_DRAFT.md` | The wording record for the tap-to-explain glossary. The code is the source of truth; this says why each entry reads as it does. |
| `DESIGN_PROPOSAL.md` | The account screen and free-allowance proposal. **Partly built since it was written** — treat it as history, not as a spec. |

### Standing rules a new session needs to be told

These are not in a `CLAUDE.md` — there isn't one — so they have to be
said at the start of a session, or moved into one:

- `flutter analyze` stays clean and all tests pass before anything is
  committed.
- Nothing is committed or deployed without being asked.
- Before every push: confirm the committed default backend URL is the
  Render URL, and that `gh` is authenticated as **DCFValaution**.
- Tests are verified real by mutation testing — change the code the test
  covers, confirm the test goes red, put it back. A test that passes
  against a broken implementation is worse than no test.
- Behaviour changes are proposed before they are built.
- Never invent an SEC contact address; `PUBLIC_DATA_CONTACT` is set by
  hand in the Render dashboard and is deliberately not committed.
- The keystore and its passwords are never committed and never typed into
  a chat.

### What a session should check first

```powershell
git log --oneline -15
```

The commit messages on this project are long and carry the reasoning — in
most cases reading the last fifteen is faster than reading the diff, and
tells you what was decided as well as what changed.
