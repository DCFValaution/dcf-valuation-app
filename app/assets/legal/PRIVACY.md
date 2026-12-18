# Privacy

Last updated: 13 December 2026.

## The policy

**You can value up to three companies without an account.** Changing the
assumptions on a valuation and exporting it to a spreadsheet never need
one either. After those three, carrying on needs a Google sign-in, which
is free.

**Signing in is offered in several places:** on the first screen, in the
Account tab, when you save a company to a watchlist or save a valuation,
and when the three free valuations have been used up. You can decline
every one of them and carry on with everything that does not need an
account.

**Not signing in is not the same as being unknown to us.** The app keeps
an anonymous identifier for your installation and counts valuations
against it, which is how the three can be free per installation. The next
two paragraphs set out exactly what that holds.

**Intrinsic is intended for adults (18 and over).** The app does not ask
your age and we have no way to check it, so that is a condition of use
rather than something we enforce.

**If you do not sign in,** the app creates an anonymous account for your
installation the first time it opens.

An anonymous account holds no name, no email address and nothing that
identifies you as a person. It is a random identifier belonging to that
copy of the app on that device. We use it for exactly one thing: counting
the free valuations, so that the first three can be free per installation
rather than per network address — and a network address is shared by a
household, an office or a whole campus, so counting that way would have
meant one person using up everybody else's.

**What an anonymous installation stores, in full:** the identifier, how
many valuations have been made, the dates, and which company was valued on
which day. That last one exists so that reopening the same company,
dragging a slider or switching between views does not count again. Nothing
else: no watchlist, no saved valuations — those need an account, and the
database rules refuse them to an anonymous one rather than merely not
offering them.

Reinstalling the app, or clearing its data, ends that anonymous account
and starts a new one. We cannot connect the two, and we do not try: there
is deliberately no device fingerprint here.

**If you sign in,** you sign in with Google. We never see or hold your
password — Google verifies you and gives us a token. From that token we
keep two things: the account identifier Google assigns you, and your email
address. We do not keep your name, your profile photo, your language or
anything else Google offers us.

**What we then store, in full:**

| | |
|---|---|
| Your Google account identifier | So your saved work can be found again |
| Your email address | So the account screen can show whose account it is |
| Your watchlist | The ticker symbols you added, and each one's last value and price as your own device last saw them |
| Your saved valuations | The name you gave each one and the assumptions you set |
| Two timestamps | When the account was created, and when it was last used |
| Your valuation count | How many valuations have been made, the dates, and which company on which day — the same counter an anonymous installation has, which simply carries on being yours after you sign in |

That is the whole list. We do not store prices, filings, computed
valuations beyond the one figure kept for comparison, your IP address
against your account, any device identifier, or any record of what you
looked at.

**Signing in links, it does not start again.** When you sign in to an
anonymous installation, the identifier it already had BECOMES your
account's identifier. Nothing new is created and nothing is copied across,
which is why the valuations you made before signing in are already
counted as yours afterwards.

The one exception is signing in to a Google account you already had with
us. There is nothing to link in that case — you simply sign in to the
account you have — and the anonymous identifier and its counter are
deleted at that moment.

**Where it is held.** Your account and saved work are stored in Google
Firestore, in Singapore (Google Cloud region asia-southeast1). Google
processes it on our behalf and under our instructions; it is not used for Google's own purposes, and it is not
shared with anyone else. We do not sell data, and there is nobody to sell
it to.

**No tracking.** No analytics — including no Google Analytics, which was
deliberately left switched off when the Firebase project was created. No
advertising, no tracking of any kind, no marketing email. Your data is
never used to train any AI model. Nothing in the app sets a cookie today;
the paragraph above says when that will change.

**What the app keeps on your own device.** Your sign-in session, so that
signing in once is enough, and two settings: whether you have seen the
welcome screen, and whether you have dismissed the card explaining how to
read a result. On the web these are held in the browser's own storage for
this site. None of it is sent to us, and none of it is used to recognise
you anywhere else.

**Deleting your account.** Open Account and choose **Delete account and
all data**. You can also do it without the app, at
https://intrinsic-web.onrender.com/delete. Either removes your account,
your watchlist, your saved valuations and your valuation counter. The
deletion happens as the request runs rather than being queued for later,
and we keep no backups of our own, so there is no second copy of your
data sitting somewhere waiting to be deleted. Google may hold short-lived
internal copies as part of how its database deletes data, which is
outside our control. It cannot be undone, and the app keeps working
afterwards — signed out, exactly as it does for someone who never signed
in.

**How long the counter is kept.** As long as the account. The per-day,
per-company records are not removed on a timer: they are deleted with the
account, along with the counter itself. An anonymous installation's
counter is deleted when you sign in to an account you already had, and
otherwise simply ends when the installation does.

**A daily count per network, held as a hash.** Alongside the per-
installation allowance there is a cap on how many signed-out valuations
come from one network address in a day. To count them we need to tell two
addresses apart; we do not need to know what they are. So the address is
never stored: it is converted to an unreversible hash using a random key
that exists only in the server's memory and is thrown away whenever the
server restarts. The hashes are held in memory only, never written to
disk, reset every day, and cannot be matched against any address or
against each other after a restart. Signing in removes you from this
count entirely.

**Checking that the app is the app, on Android.** Requests from the
Android app carry an attestation from Google's Firebase App Check, which
tells our server that the request came from a genuine copy of the app
rather than from a script. It uses Google Play Integrity, and it reports
on the app and the device, not on you. It exists because the free
allowance would otherwise be trivial to take at scale.

**The web version does not do this yet.** App Check is not switched on
for the web build. When it is, it will use Google reCAPTCHA Enterprise,
which does set a cookie and does see your IP address. This paragraph will
be updated to say so before that happens, not after.

**Deleting the app does not delete your data.** Uninstalling removes the
app and the signed-in session from your device; the copy on our servers
stays until you ask for it to be deleted. If you have uninstalled the app
and want your data gone, use the web link above.

**Getting a copy.** Account → **Download my data** gives you everything
we hold about you as a JSON file. There is no form and no wait.

**Where the figures come from.** Company financials come from a
third-party market data provider; we request them from our own server, so
your device never contacts them and they never see you. The web version
loads its graphics engine and the Roboto font from Google's content
network, which means Google's servers see your IP address when the page
loads, as they would for any site using those files. They set no cookies.

**Hosting and logs.** The app and its server run on Render. Like any web
host, Render keeps standard server logs, which include IP addresses. Those
logs are not linked to any account.

**Asking us about any of this.** Questions about this policy, or about
the data held about you, go to intrinsic.app.contact@gmail.com. You do
not need an account to ask, and you do not need to explain why. Deleting
your account does not require asking us at all — the app and the web link
above both do it without us.


**Feedback and problem reports are whatever you choose to type.** The
app can open your own mail app with a message already started. That
message contains the app version, whether you are on Android or the web,
and — if you are reporting a problem with a valuation — the ticker and
the figure that were on your screen. Nothing else: no account identifier, no
email address, no device identifier. The draft is in your mail app before
it is sent, so you can read it, delete any line you would rather not
send, and add whatever you want us to know. We only receive it if you
press send, and we see whatever your own email shows a recipient, which
includes the address you send from.


<!-- public-end -->

## Why this file exists, and how it stays true

The canonical text. The in-app sheet (`showPrivacySheet` in
`app/lib/main.dart`) and the published policy page are both this, so
they cannot drift apart; `app/test/privacy_claims_test.dart` fails if
they do.

The Firestore location is `asia-southeast1` (Singapore), chosen when
the project was created. It cannot be changed afterwards, which is why
the policy names it rather than saying "our servers".

Everything from the marker above is for maintainers and must never
reach the published page. It used to sit at the TOP of this file,
which meant a reader arriving at /privacy was shown a note about a
Dart function, then the text that USED to be wrong, and only then the
policy itself.

## What changed, and why the old text could not stand

The first line of the previous policy was:

> Intrinsic has no accounts, no sign-in and no database. We do not ask who
> you are and have no way to know.

Optional accounts make all four clauses false. A policy that is false in
its opening sentence is worse than no policy, so this is a rewrite of that
paragraph and an addition of four more — not a footnote.

Everything the old policy promised about people who **do not** sign in is
unchanged and still true, and the new text says so explicitly rather than
leaving a reader to infer it.

### The 13 December 2026 review

Four of the corrections were the same fault as above: a sentence that was
true when written and was not re-checked when the code moved.

- **"Accounts are optional, and everything works without one."** The free
  allowance made that false: three valuations in, an account is required.
  The opening now states the allowance, lists where signing in is offered
  (it said "one place only", and there are five), and says plainly that
  not signing in still means an anonymous identifier exists.
- **"The per-day, per-company records are removed after 60 days."**
  **This was never implemented.** `DESIGN_PROPOSAL.md` proposed it, the
  policy published it as fact, and nothing was built: there is no TTL
  policy on the `valued` subcollection and no pruning job. The markers
  carry only a `ticker` field, and `firestore.rules` enforces
  `onlyKeys(['ticker'])`, so a TTL policy could not be switched on
  without a schema change, a rules change, and a console action on the
  Firebase project. The claim has been removed rather than left standing.
  If the expiry is wanted, those three steps are what it takes.
- **"Gone from our systems, including backups, within 30 days."** There
  are no backups to be gone from. Nothing in this repository configures
  Firestore scheduled backups or point-in-time recovery. The sentence now
  says the deletion is immediate and that we keep no backups of our own.

  This note used to end by asking whoever read it next to check the
  Firebase console, since a backup schedule enabled there would not
  appear in this repository. **That check was done on 18 December 2026.
  The project is on the free Spark plan, where scheduled backups and
  point-in-time recovery cannot be enabled at all**, so the sentence is
  true by the plan and not merely by nobody having switched them on.

  This is what would make it false again: moving the project to the
  Blaze plan, and then enabling either feature. Neither shows up in this
  repository, so moving to Blaze is the moment to re-read this
  paragraph.
- **App Check "on the web uses reCAPTCHA Enterprise ... neither sets a
  cookie".** `tools/render_build_web.sh` passes no `RECAPTCHA_SITE_KEY`,
  so `kAppCheckConfigured` is false and App Check is not active on the
  web at all. reCAPTCHA Enterprise also does set a cookie. The paragraph
  now describes Android only and says what will change when the web
  provider is turned on — **which is a change to this file as well as to
  the build.**

Also added: the age limit, and what the app stores on the device itself
(the sign-in session, `welcome_answered`, `result_guide_dismissed`).

---


## Notes for the data-safety form

Not part of the published policy; kept here so the two cannot disagree.

**THE ANSWERS CHANGED WHEN ANONYMOUS ACCOUNTS LANDED.** Before, a reader
who never signed in gave us nothing, so every row was "optional". That is
no longer true: an anonymous identifier is created for every installation
on first launch, and the free-valuation counter is kept against it. The
rows below are the current answers, with the changed ones marked.

| Play Console question | Answer | Because |
|---|---|---|
| **User IDs** | Collected · not shared · **required** · linked to identity | **CHANGED.** Every installation gets an anonymous Firebase identifier, so this is no longer avoidable by not signing in. Purposes: *App functionality* AND *Fraud prevention, security and compliance* — the second because the counter and App Check exist to stop the free allowance being taken at scale |
| **App activity → App interactions** | Collected · not shared · **required** | **NEW.** How many valuations were made, on which dates, and which company on which day. Purposes: *App functionality* and *Fraud prevention, security and compliance* |
| Email address | Collected · not shared · **optional** · linked | Only on signing in. Account management, app functionality |
| Other user-generated content | Collected · not shared · optional | The watchlist and the saved valuations; an anonymous installation cannot have either |
| Approximate location / IP | **Not collected** | The per-network daily cap keeps an unreversible hash of the address in memory, keyed by a random value discarded on restart, never written to disk and reset daily. Render's own server logs do contain addresses, as any web host's do, and are not linked to an account |
| Any data used for tracking | **No** | No analytics SDK. App Check reports on the app and the device, not on a person, and is not used to track across apps or sites |
| Data encrypted in transit | **Yes** | HTTPS throughout; Firestore's own transport |
| Data processed ephemerally | **No** | The counter is stored, not computed and discarded |
| Users can request deletion | **Yes** | In-app, plus `https://intrinsic-web.onrender.com/delete`; both remove the counter too |
| Data collection is optional | **No** | **CHANGED.** The anonymous identifier is not optional, because the app cannot offer a per-installation free allowance without one |

Nothing became "shared". Nothing is sold, and there is still no analytics
SDK, no advertising identifier and no tracking.

---

## App access, for Play reviewers

**This answer changed too.** It used to be "all functionality is available
without special access". The fourth valuation is now behind a Google
sign-in, and Play requires working credentials for anything behind a
login.

Under **App content → App access**, add an instruction set:

> Name: Free valuation limit
>
> Valuing companies needs no account. The first three valuations are free
> and require no sign-in at all. The fourth shows a sign-in screen.
>
> To review it: value any three companies, then start a fourth — the
> sign-in screen appears — and sign in with the Google account below.

**You need a dedicated test Google account for this.** Create it yourself
and type its credentials straight into the Play Console; they are not in
this repository and must not be.
