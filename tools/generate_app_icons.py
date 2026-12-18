"""Generates the app icons that flutter_launcher_icons does not.

WHAT GENERATES WHAT
-------------------
`dart run flutter_launcher_icons` (configured in app/pubspec.yaml) makes
the Android launcher icons: the legacy square mipmaps, the adaptive
foreground and monochrome drawables, and the adaptive-icon XML.

It does NOT make:

  * the ROUND legacy mipmaps. It rewrites ic_launcher.png at every
    density and leaves ic_launcher_round.png alone, so without this the
    round files keep whatever artwork they had - on 18 December 2026
    that was the old indigo mark, silently left behind by an icon change
    that looked complete.

  * the WEB icons. It can, but it builds the maskable icons from the
    same image as the ordinary ones. A maskable icon is cropped by the
    browser or launcher to whatever shape it likes, so its mark has to
    be the smaller foreground one. Using the full icon there gets the
    mark's edges shaved off on a circular mask.

So this script owns both, and takes its artwork from app/assets/branding
like the Dart side does.

THIS REPLACED tools/generate_app_icon.py, which drew the old mark with
PIL on #3A5BD9. That script would have overwritten every icon here if
anyone had run it after the rebrand.

Run:  python -I tools/generate_app_icons.py
      python -I tools/generate_app_icons.py --check    (verify, write nothing)
"""
from __future__ import annotations

import argparse
import pathlib
import sys

from PIL import Image, ImageDraw

ROOT = pathlib.Path(__file__).resolve().parents[1]
BRANDING = ROOT / "app" / "assets" / "branding"
RES = ROOT / "app" / "android" / "app" / "src" / "main" / "res"
WEB = ROOT / "app" / "web"

FULL = BRANDING / "intrinsic-icon-1024.png"
FOREGROUND = BRANDING / "intrinsic-icon-foreground-1024.png"

# The navy the artwork is drawn on, and the value pubspec.yaml gives
# flutter_launcher_icons for adaptive_icon_background. Three places have
# to agree on it; _check_background below is why that is not a comment.
NAVY = (10, 15, 31, 255)
NAVY_HEX = "#0A0F1F"

# Launchers that ask for a round icon get these. Sizes are the standard
# launcher icon sizes per density, the same ones the square mipmaps use.
ROUND_DENSITIES = {"mdpi": 48, "hdpi": 72, "xhdpi": 96,
                   "xxhdpi": 144, "xxxhdpi": 192}


def _load(path: pathlib.Path) -> Image.Image:
    if not path.exists():
        sys.exit(f"Missing artwork: {path}\n"
                 "The branding files live in app/assets/branding.")
    return Image.open(path).convert("RGBA")


def _check_background(full: Image.Image) -> None:
    """The artwork's own background must be the colour pubspec declares.

    If a redraw changes the navy and pubspec is not changed with it, the
    adaptive icon gets one colour behind the mark and the legacy icon
    another, and nothing fails - the two just stop matching on a device
    nobody is looking at.
    """
    corner = full.getpixel((0, 0))
    if corner != NAVY:
        sys.exit(
            f"{FULL.name} has a {corner} corner, not {NAVY} ({NAVY_HEX}).\n"
            "Either the artwork changed, or NAVY here and "
            "adaptive_icon_background in app/pubspec.yaml need changing "
            "to match it. All three have to agree.")


def _round_icon(full: Image.Image, size: int) -> Image.Image:
    """The full icon, circle-masked, for launchers that want a round one."""
    icon = full.resize((size, size), Image.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    # Antialias the circle by drawing it big and scaling down; a mask drawn
    # straight at 48px has visibly stepped edges.
    big = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(big).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    mask = big.resize((size, size), Image.LANCZOS)
    icon.putalpha(mask)
    return icon


def _maskable(foreground: Image.Image, size: int) -> Image.Image:
    """The foreground mark on a full-bleed navy field.

    Maskable means the browser may crop this to any shape, so it uses the
    smaller mark that is drawn to survive that, not the full icon.
    """
    canvas = Image.new("RGBA", foreground.size, NAVY)
    canvas.alpha_composite(foreground)
    return canvas.resize((size, size), Image.LANCZOS)


def _flat(full: Image.Image, size: int) -> Image.Image:
    """The full icon at a size, with no transparency anywhere.

    apple-touch-icon in particular must be opaque: iOS composites it on
    black, so a transparent corner shows as a black one behind its own
    rounding.
    """
    out = Image.new("RGBA", (size, size), NAVY)
    out.alpha_composite(full.resize((size, size), Image.LANCZOS))
    return out


def targets() -> "list[tuple[pathlib.Path, str, int]]":
    """(path, kind, size) for everything this script owns."""
    jobs: list[tuple[pathlib.Path, str, int]] = []
    for density, size in ROUND_DENSITIES.items():
        jobs.append((RES / f"mipmap-{density}" / "ic_launcher_round.png",
                     "round", size))
    jobs += [
        (WEB / "favicon.png", "flat", 32),
        (WEB / "icons" / "Icon-192.png", "flat", 192),
        (WEB / "icons" / "Icon-512.png", "flat", 512),
        (WEB / "icons" / "Icon-maskable-192.png", "maskable", 192),
        (WEB / "icons" / "Icon-maskable-512.png", "maskable", 512),
        (WEB / "icons" / "apple-touch-icon-180.png", "flat", 180),
    ]
    return jobs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true",
        help="Report what would change and write nothing. Exits non-zero "
             "if any icon is missing or out of date.")
    args = parser.parse_args()

    full = _load(FULL)
    foreground = _load(FOREGROUND)
    _check_background(full)

    build = {"round": lambda s: _round_icon(full, s),
             "maskable": lambda s: _maskable(foreground, s),
             "flat": lambda s: _flat(full, s)}

    stale = []
    for path, kind, size in targets():
        want = build[kind](size)
        if args.check:
            if not path.exists():
                stale.append(f"{path.relative_to(ROOT)} is missing")
                continue
            have = Image.open(path).convert("RGBA")
            if have.size != want.size or have.tobytes() != want.tobytes():
                stale.append(f"{path.relative_to(ROOT)} is out of date")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        want.save(path)
        print(f"  wrote {path.relative_to(ROOT)}  ({size}px, {kind})")

    if args.check:
        for line in stale:
            print(f"  {line}")
        if stale:
            print(f"\n{len(stale)} icon(s) need regenerating:\n"
                  "  python -I tools/generate_app_icons.py")
            return 1
        print(f"  all {len(targets())} icons match the branding artwork")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
