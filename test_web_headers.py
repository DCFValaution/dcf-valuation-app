"""The static site's response headers, as render.yaml asks for them.

WHAT THESE GUARD, AND WHAT THEY CANNOT
--------------------------------------
These read render.yaml. They prove what the blueprint ASKS FOR, which is
not the same as what the site SENDS: as at 17 December 2026 the headers
block in render.yaml is not in effect at all, because the static site is
not Blueprint-managed. Only

    curl -sI https://intrinsic-web.onrender.com/

shows what a browser actually receives, and no test here can stand in
for it.

They are still worth having. The headers below are the ones where a
plausible-looking edit breaks sign-in or quietly removes a protection,
and the file is edited by hand.
"""
from __future__ import annotations

import io
import os

import pytest
import yaml

RENDER_YAML = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "render.yaml")


def _static_site() -> dict:
    with io.open(RENDER_YAML, encoding="utf-8") as fh:
        blueprint = yaml.safe_load(fh)
    service, = [s for s in blueprint["services"]
                if s.get("name") == "intrinsic-web"]
    return service


def _headers() -> dict[str, str]:
    """Name to value, newlines folded out, last rule for a name winning."""
    found: dict[str, str] = {}
    for rule in _static_site().get("headers", []):
        found[rule["name"]] = " ".join(rule["value"].split())
    return found


def _csp_directives() -> dict[str, list[str]]:
    policy = _headers()["Content-Security-Policy-Report-Only"]
    directives: dict[str, list[str]] = {}
    for clause in policy.split(";"):
        parts = clause.split()
        if parts:
            directives[parts[0]] = parts[1:]
    return directives


class TestNoCrossOriginOpenerPolicyIsSent:
    """Measured on production, not reasoned about. Do not add it back.

    This header was live on 18 December 2026 for about an hour, set to
    `same-origin-allow-popups` - the value every guide recommends when a
    site needs pop-up sign-in to work. One real Google sign-in, measured
    with it and then without it, same person and same flow:

                                         with it    without it
        "would block the window.closed"      14             2
        "would block the window.close"        2             2
        TimeoutException 0:01:00            yes            no

    The timeout is the finding. The console messages are not ours:
    accounts.google.com serves its own
    `Cross-Origin-Opener-Policy-Report-Only: same-origin`, and Chrome's
    "would block" is report-only phrasing, so those lines are Google's
    policy reporting on itself. Four survive the removal and always
    would have.

    What this header did was make `window.closed` genuinely unreadable.
    Firebase polls it to notice the pop-up going away; unable to read
    it, the SDK polled for the full minute and fell through to the app's
    own sixty-second timeout. The count of 14 is a symptom of that
    polling, not its cause - which is why removing the header removed
    the delay and left the messages.

    The header was never fixing anything: the default, unsafe-none,
    already allows the pop-up. It was insurance against a platform
    default changing one day, and it charged a minute per sign-in for
    it.

    So the test is that NO COOP is sent, and both values that have been
    tried are named, because the next person to reach for this will
    reach for one of them.
    """

    def test_no_coop_is_sent(self):
        assert "Cross-Origin-Opener-Policy" not in _headers(), (
            "Sending any COOP costs a sixty-second timeout on every "
            "Google sign-in. See the comment where it used to be in "
            "render.yaml. If a platform default forces the issue, "
            "`unsafe-none` is the value to set - not "
            "`same-origin-allow-popups`.")

    def test_the_clickjacking_cover_does_not_depend_on_it(self):
        """COOP is sometimes credited with what X-Frame-Options does.

        Removing COOP must not quietly remove the embedding protection
        along with it, so this pins the thing that actually carries it.
        """
        assert _headers()["X-Frame-Options"] == "DENY"


class TestTheContentSecurityPolicyIsStillReportOnly:
    """An enforcing CSP is a decision, not an edit.

    One sat in this file from the day the static site was added, naming
    neither the Firebase auth frame nor the Google identity endpoints. It
    never broke anything only because it never reached a browser. The
    moment the service is linked to the blueprint it would have, and
    sign-in would have stopped working with no deploy of the app itself
    to blame.
    """

    def test_no_enforcing_policy_is_served(self):
        assert "Content-Security-Policy" not in _headers(), (
            "An enforcing Content-Security-Policy is a sign-off, not a "
            "rename of the report-only one. It needs a sign-in test "
            "against the live site behind it first.")

    def test_a_report_only_policy_is_served(self):
        assert "Content-Security-Policy-Report-Only" in _headers()


class TestThePolicyNamesWhatSignInNeeds:
    """Every origin here was observed, not reasoned about.

    tools/serve_web.py serves this policy to a real release build. The
    first run reported a violation for a script nothing in the source
    tree references directly - Google Identity Services, pulled in by the
    sign-in button at runtime. The rest were confirmed the same way.
    """

    @pytest.mark.parametrize("directive,origin", [
        # The sign-in button's own loader. The one the first run found.
        ("script-src", "https://accounts.google.com"),
        # Firebase's SDK, served from gstatic.
        ("script-src", "https://www.gstatic.com"),
        # The token exchange behind a completed sign-in.
        ("connect-src", "https://identitytoolkit.googleapis.com"),
        ("connect-src", "https://securetoken.googleapis.com"),
        # The watchlist and saved valuations.
        ("connect-src", "https://firestore.googleapis.com"),
        # The API, without which nothing is valued.
        ("connect-src", "https://dcf-valuation-api.onrender.com"),
        # The auth helper iframe the SDK creates on the authDomain.
        ("frame-src", "https://intrinsic-e3abf.firebaseapp.com"),
    ])
    def test_the_origin_is_allowed(self, directive, origin):
        assert origin in _csp_directives()[directive]

    def test_the_auth_frame_is_not_left_to_default_src(self):
        """`default-src 'self'` alone blocks the Firebase auth iframe.

        frame-src falls back to default-src when it is absent, so leaving
        it out is not neutral - it is a deny. This is what the old
        enforcing policy did.
        """
        assert "frame-src" in _csp_directives()

    def test_wasm_is_allowed_or_canvaskit_cannot_start(self):
        assert "'wasm-unsafe-eval'" in _csp_directives()["script-src"]


class TestTheProtectionsThatDoNotDependOnTheCsp:
    """What still holds while the policy is report-only.

    A report-only policy enforces nothing, `frame-ancestors` included -
    so the clickjacking protection rests entirely on X-Frame-Options.
    Removing it on the grounds that the CSP covers it would leave the
    site embeddable.
    """

    def test_embedding_is_refused(self):
        assert _headers()["X-Frame-Options"] == "DENY"

    def test_sniffing_is_refused(self):
        assert _headers()["X-Content-Type-Options"] == "nosniff"

    def test_a_referrer_policy_is_set(self):
        assert _headers()["Referrer-Policy"] in {
            "strict-origin-when-cross-origin", "no-referrer",
            "same-origin", "strict-origin"}

    @pytest.mark.parametrize("feature", [
        "camera", "microphone", "geolocation"])
    def test_the_feature_is_turned_off(self, feature):
        assert f"{feature}=()" in _headers()["Permissions-Policy"]


class TestHstsIsLeftToRender:
    """Deliberately absent, and the reason belongs in a test.

    Render sends `max-age=315360000; includeSubdomains; preload` on this
    host already - ten years. Anything added here could only match that
    or weaken it, and a second HSTS header is a way to get the weaker of
    the two honoured. The `preload` directive is also an assertion about
    onrender.com, which is Render's domain, not ours.

    A custom domain later changes this: that domain gets no HSTS from
    anyone until we send it, and then it belongs here.
    """

    def test_no_weaker_hsts_is_added(self):
        assert "Strict-Transport-Security" not in _headers()


class TestTheLocalRigServesWhatThisFileAsks:
    """The rig had its own copy of this list, and the copy went stale.

    tools/serve_web.py existed to reproduce production's headers against
    a real build. Its hardcoded list omitted the Content-Security-Policy
    entirely, so the single header most able to break the app was the one
    header it could not test. It reads render.yaml now, and this fails if
    anyone copies the list back.
    """

    def test_every_header_reaches_the_rig(self):
        import tools.serve_web as rig
        served = rig.headers_from_render_yaml(RENDER_YAML)
        expected = {name: value for name, value in _headers().items()
                    if name.lower() not in rig.SKIP}
        assert served == expected

    def test_the_policy_is_one_line_when_served(self):
        """A folded YAML scalar carries newlines. A header cannot."""
        import tools.serve_web as rig
        served = rig.headers_from_render_yaml(RENDER_YAML)
        for name, value in served.items():
            assert "\n" not in value, name


class TestTheCoopFlagCanStillReproduceBothFailures:
    """The rig is now the only place a COOP exists.

    render.yaml sends none, so `--coop` is the only way left to put one
    in front of a real build and watch what it does. If the flag stops
    working, the evidence behind removing the header stops being
    reproducible, and the next person has only a comment to go on.

    Driven through the real command line rather than by calling main(),
    because the bug this guards against was an ordering one: --coop was
    applied after --print-headers had already returned, so the two
    together printed a list the rig would not actually serve.
    """

    def _print_headers(self, *extra: str) -> dict[str, str]:
        import subprocess
        import sys
        here = os.path.dirname(os.path.abspath(__file__))
        out = subprocess.run(
            [sys.executable, "-I", os.path.join("tools", "serve_web.py"),
             "--print-headers", *extra],
            cwd=here, capture_output=True, text=True, timeout=120,
            errors="replace")
        assert out.returncode == 0, out.stderr
        found = {}
        for line in out.stdout.splitlines():
            if ": " in line:
                name, value = line.split(": ", 1)
                found[name] = value
        return found

    def test_by_default_it_sends_no_coop(self):
        assert "Cross-Origin-Opener-Policy" not in self._print_headers()

    def test_it_can_reproduce_the_severed_opener(self):
        served = self._print_headers("--coop", "same-origin")
        assert served["Cross-Origin-Opener-Policy"] == "same-origin"

    def test_it_can_reproduce_the_sixty_second_timeout(self):
        served = self._print_headers(
            "--coop", "same-origin-allow-popups")
        assert (served["Cross-Origin-Opener-Policy"]
                == "same-origin-allow-popups")

    def test_none_sends_nothing(self):
        served = self._print_headers("--coop", "none")
        assert "Cross-Origin-Opener-Policy" not in served

    def test_the_flag_does_not_disturb_the_other_headers(self):
        plain = self._print_headers()
        with_coop = self._print_headers("--coop", "same-origin")
        del with_coop["Cross-Origin-Opener-Policy"]
        assert with_coop == plain
