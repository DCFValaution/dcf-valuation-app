# Working on this project

Standing rules. They exist because each one has already cost something.

## Session

- **Start:** `git pull`, then `git status` — confirm a clean tree before
  touching anything. A dirty tree means the last session here ended
  without pushing, and that work may already have been redone on the
  other laptop.
- **End:** commit and push. Every time, even mid-task. An unpushed commit
  on a laptop nobody is sitting at is the one thing the two-machine
  routine cannot recover from.

## Propose before building

Say what you intend and show the effect **before** writing it, for
anything that changes:

- a published figure or the model behind it,
- wording a user sees,
- legal or privacy text.

Show before/after numbers, or a screenshot. "I'll do X" is not a
proposal; the measured difference is.

Ordinary refactors, tests and tooling do not need this.

## Secrets

- Never commit them.
- Never print the contents of the keystore, `app/android/key.properties`,
  or any token — paths and key *names* only.
- **Never invent the SEC contact address.** `PUBLIC_DATA_CONTACT` is set
  by hand in the Render dashboard and is deliberately uncommitted.

## Before pushing

```powershell
bash tools/check_release_ready.sh
```

Then confirm both:

- the committed default backend URL is `https://dcf-valuation-api.onrender.com`
  (`app/lib/valuation_api.dart`),
- `gh auth status` shows **DCFValaution** as the active account — there is
  a second account that has been active by accident before.

`flutter analyze` clean and both suites passing, always.

## Tests must be real

- **Mutation-test new behaviour.** Break the code the test covers,
  confirm the test goes red, put it back. A test that passes against a
  broken implementation is worse than none.
- **Record equivalent mutants** in a comment rather than writing a test
  that cannot fail. If a mutation changes nothing observable, say why in
  the code so nobody later "closes the gap" with a fake assertion.
- **Check production-shaped data, not just tidy fixtures.** Most faults
  here were invisible against clean inputs: 52/53-week year-ends, filers
  that tag nothing, a provider field that got retired.

## After pushing

- Verify on the live site in a real browser. A 200 is not a rendered
  page, and the asset being right is not the page being right.
- Run the canary:

```powershell
python -I tools/canary.py
```

## Machine etiquette

- One build at a time.
- Do not stop or restart processes the user is running, and do not use
  the emulator while they are.

## Honesty rules for the app

- **Nothing on screen that isn't true.** If a figure cannot be computed
  honestly, refuse — never show a wrong one.
- **A gap in our data is described as our source's gap**, never as the
  company's fault.
- Plain English. Em dashes, not spaced hyphens (`test_prose_dashes.py`
  enforces this).
- Every assumption says where it came from.

## Context

| File | For |
|---|---|
| `PARKED.md` | Real problems found and deliberately left, with why. Read before "discovering" one. |
| `PLAY_RELEASE.md` | What must be true before release and redone after. Several fail silently months later. |
| `SOURCES.md` | Where every figure comes from, what the licence allows, open **lawyer question** markers. |
| `SETUP_SECOND_MACHINE.md` | Tool versions, untracked files, logins, the two-laptop routine, and the January handover of the release machine. |
| `TERMS.md`, `PRIVACY.md` | Published at `/terms` and `/privacy`. Maintainer notes sit **below** `<!-- public-end -->` and are never served — read them before changing a word. |

`git log --oneline -15` is usually faster than the diff: the commit
messages carry the reasoning, not just the change.
