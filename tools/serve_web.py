"""Serve the built web app the way Render serves it.

WHY THIS EXISTS
---------------
`flutter run -d chrome` serves through its own development server, which
sends none of the headers production sends. So a problem that only
appears under one of them cannot be reproduced there, and a fix cannot
be confirmed there either.

Cross-Origin-Opener-Policy is the one that has actually bitten, twice
and in opposite directions: `same-origin` severs the sign-in pop-up's
opener link, and `same-origin-allow-popups` keeps it but still blocks
Chrome's `window.closed` read, which costs a sixty-second timeout on
every sign-in. render.yaml now sends no COOP at all - see the long
comment where it used to be - so `--coop` below is how you put one back
for a test without putting it on the live site.

This serves `app/build/web` with the headers from `render.yaml`, read out
of that file rather than copied into this one, so what you test locally
cannot drift from what the static site is configured to do. It is a test
rig, not a server: single-threaded, no caching, no TLS.

    python tools/serve_web.py            # http://localhost:8090
    python tools/serve_web.py --port 9000
    python tools/serve_web.py --coop same-origin             # opener severed
    python tools/serve_web.py --coop same-origin-allow-popups  # 60s timeout
    python tools/serve_web.py --print-headers       # show them and exit

NOTE: this rig serves what render.yaml ASKS FOR, which is the point of
it, and not necessarily what production sends - the static site is not
Blueprint-managed, so its headers are entered by hand in the dashboard
and the two can drift. `curl -sI https://intrinsic-web.onrender.com/` is
the only way to see what a browser actually receives.

Build first:

    cd app
    flutter build web --release --dart-define=BACKEND_BASE_URL=http://localhost:8000
"""
from __future__ import annotations

import argparse
import functools
import io
import http.server
import os
import socketserver
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "..", "app", "build", "web")

RENDER_YAML = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "..", "render.yaml")

# Headers this rig does not send, whatever render.yaml says.
#
# Cache-Control is replaced with `no-store` below: pinning an old build
# during testing is the one thing a test rig must never do, and the
# production value is a CDN concern this rig has no CDN for.
SKIP = {"cache-control"}


def headers_from_render_yaml(path: str = RENDER_YAML) -> "dict[str, str]":
    """The intrinsic-web headers, read out of render.yaml.

    Read rather than copied: a hardcoded second copy is a copy that goes
    stale, and this rig exists to reproduce production's headers. It once
    held its own list that omitted the Content-Security-Policy entirely,
    so the one header most able to break the app was the one header that
    could not be tested here.

    A later `path` for the same header wins, which is what Render does.
    """
    import yaml
    with io.open(path, encoding="utf-8") as fh:
        blueprint = yaml.safe_load(fh)
    service, = [s for s in blueprint["services"]
                if s.get("name") == "intrinsic-web"]
    found: dict[str, str] = {}
    for rule in service.get("headers", []):
        if rule["name"].lower() in SKIP:
            continue
        # A folded YAML scalar arrives with newlines; a header is one line.
        found[rule["name"]] = " ".join(rule["value"].split())
    return found


HEADERS = headers_from_render_yaml()
COOP = "Cross-Origin-Opener-Policy"


class Handler(http.server.SimpleHTTPRequestHandler):
    """Adds the production headers, and serves a single-page app."""

    coop = HEADERS.get(COOP, "")

    def end_headers(self) -> None:
        for name, value in HEADERS.items():
            if name == COOP:
                value = self.coop
            self.send_header(name, value)
        # Never let a browser pin an old build during testing.
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_head(self):
        # Every unknown path is index.html, the same rewrite render.yaml
        # does - or a reload on /delete would 404.
        path = self.translate_path(self.path)
        if not os.path.exists(path) and not self.path.startswith("/_"):
            self.path = "/index.html"
        return super().send_head()

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("  %s\n" % (fmt % args))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument(
        "--print-headers", action="store_true",
        help="Print the headers read from render.yaml and exit.")
    parser.add_argument(
        "--coop", default=None,
        help="Cross-Origin-Opener-Policy to send, on top of whatever "
             "render.yaml asks for. render.yaml deliberately sends none, "
             "so by default neither does this. Pass `same-origin` to "
             "reproduce the pop-up losing its opener, or "
             "`same-origin-allow-popups` to reproduce the sixty-second "
             "sign-in timeout that took it out of render.yaml.")
    args = parser.parse_args()

    # --coop ADDS the header rather than overriding one, since
    # render.yaml no longer carries it.
    #
    # The `none` branch is unreachable as things stand, and deliberately
    # kept: with no COOP in render.yaml there is nothing for it to
    # remove, so replacing it with `pass` changes nothing observable and
    # no test can tell the two apart. It earns its place by stopping
    # `--coop none` from sending the literal string "none" as a header
    # value if COOP ever returns to render.yaml, which is the only state
    # in which the branch does anything.
    if args.coop is not None:
        if args.coop.lower() == "none":
            HEADERS.pop(COOP, None)
        else:
            HEADERS[COOP] = args.coop
            Handler.coop = args.coop

    if args.print_headers:
        for name, value in HEADERS.items():
            print(f"{name}: {value}")
        return

    root = os.path.normpath(ROOT)
    if not os.path.isdir(root):
        sys.exit(f"No build at {root}.\nBuild it first:\n"
                 "  cd app\n"
                 "  flutter build web --release "
                 "--dart-define=BACKEND_BASE_URL=http://localhost:8000")

    socketserver.TCPServer.allow_reuse_address = True
    handler = functools.partial(Handler, directory=root)
    with socketserver.TCPServer(("127.0.0.1", args.port), handler) as httpd:
        print(f"Serving {root}")
        print(f"  http://localhost:{args.port}")
        for name in HEADERS:
            print(f"  {name}")
        print(f"  {COOP}: {HEADERS.get(COOP, '(not sent)')}")
        print("Ctrl-C to stop.")
        httpd.serve_forever()


if __name__ == "__main__":
    main()
