"""The app icons, and the things that can silently un-change them.

An icon change is unusually easy to half-do. Nothing fails to build,
no test turns red by itself, and the stale file is one most people
never look at - a round mipmap, a maskable web icon, a colour in a
second resource file. On 18 December 2026 the rebrand left all three
behind on the first pass.

So these check the two halves against each other: what the generators
would produce from app/assets/branding, and what is actually committed.
"""
from __future__ import annotations

import io
import json
import pathlib
import re
import subprocess
import sys

import pytest
import yaml
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent
BRANDING = ROOT / "app" / "assets" / "branding"
RES = ROOT / "app" / "android" / "app" / "src" / "main" / "res"
WEB = ROOT / "app" / "web"
NAVY_HEX = "#0A0F1F"
NAVY = (10, 15, 31, 255)


def _pubspec() -> dict:
    with io.open(ROOT / "app" / "pubspec.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


class TestTheCommittedIconsMatchTheArtwork:
    """The generator is the spec; the committed PNGs must agree with it.

    This is the one that catches a half-done icon change: regenerate in
    memory, compare to what is on disk, and fail on any difference.
    """

    def test_every_generated_icon_is_up_to_date(self):
        out = subprocess.run(
            [sys.executable, "-I",
             str(ROOT / "tools" / "generate_app_icons.py"), "--check"],
            capture_output=True, text=True, timeout=300, errors="replace")
        assert out.returncode == 0, (
            "Icons on disk do not match app/assets/branding:\n"
            + out.stdout + out.stderr)


class TestTheRoundIconsWereNotLeftBehind:
    """flutter_launcher_icons rewrites ic_launcher.png and not the round one.

    That is exactly how the old indigo mark survived a rebrand that
    looked complete: every square icon changed, every round one did not,
    and nothing referenced the round ones so nothing complained.
    """

    @pytest.mark.parametrize("density", [
        "mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"])
    def test_the_round_icon_is_on_the_new_background(self, density):
        path = RES / f"mipmap-{density}" / "ic_launcher_round.png"
        icon = Image.open(path).convert("RGBA")
        # Circle-masked, so the corner is transparent and the centre of
        # an edge is the new navy rather than the old indigo.
        edge = icon.getpixel((icon.width // 2, 1))
        assert edge[:3] == NAVY[:3], (
            f"{path.name} at {density} still carries the old artwork")

    @pytest.mark.parametrize("density", [
        "mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"])
    def test_the_old_mipmap_foreground_is_gone(self, density):
        """The adaptive XML points at @drawable now, not @mipmap.

        Leaving the mipmap copies behind means the next person to read
        the tree finds two foregrounds with different artwork and no way
        to tell which one is live.
        """
        assert not (RES / f"mipmap-{density}"
                    / "ic_launcher_foreground.png").exists()


class TestTheAdaptiveIconIsWiredCorrectly:

    def _xml(self, name: str) -> str:
        return io.open(RES / "mipmap-anydpi-v26" / name,
                       encoding="utf-8").read()

    def test_the_round_xml_matches_the_square_one(self):
        """They differ only in the comment at the top of the round one.

        The round XML pointed at the old foreground for as long as it
        existed, because the generator never touches it.
        """
        def body(text: str) -> str:
            return text[text.index("<adaptive-icon"):].strip()
        assert body(self._xml("ic_launcher_round.xml")) == \
            body(self._xml("ic_launcher.xml"))

    def test_the_monochrome_layer_survives(self):
        """Android 13 themed icons use it, and the old icon had one.

        Dropping `adaptive_icon_monochrome` from pubspec generates an
        XML without this and nothing says so.
        """
        assert "<monochrome" in self._xml("ic_launcher.xml")
        assert _pubspec()["flutter_launcher_icons"][
            "adaptive_icon_monochrome"]

    def test_the_foreground_is_not_inset_twice(self):
        """The artwork already carries 25% margins.

        The package's 16% default on top put the mark at 35.6% of the
        finished icon. Anything other than 0 here needs the artwork
        redrawn to fill its canvas first.
        """
        assert _pubspec()["flutter_launcher_icons"][
            "adaptive_icon_foreground_inset"] == 0


class TestOneBackgroundColourEverywhere:
    """Three files name this navy, and nothing makes them agree.

    Before this change two of them disagreed: values/colors.xml said
    #0A0F1F and values/ic_launcher_colors.xml still said #3A5BD9, both
    defining the same resource name.
    """

    def test_pubspec_names_the_navy(self):
        assert _pubspec()["flutter_launcher_icons"][
            "adaptive_icon_background"].upper() == NAVY_HEX

    def test_the_artwork_is_drawn_on_it(self):
        full = Image.open(
            BRANDING / "intrinsic-icon-1024.png").convert("RGBA")
        assert full.getpixel((0, 0)) == NAVY

    def test_exactly_one_resource_defines_the_background(self):
        defining = [p for p in (RES / "values").glob("*.xml")
                    if "ic_launcher_background" in
                    io.open(p, encoding="utf-8").read()]
        assert len(defining) == 1, (
            "Two resource files defining ic_launcher_background is a "
            f"duplicate resource, not a fallback: {defining}")

    def test_that_resource_holds_the_navy(self):
        text = io.open(RES / "values" / "colors.xml",
                       encoding="utf-8").read()
        found = re.search(
            r'name="ic_launcher_background">\s*(#[0-9A-Fa-f]{6})', text)
        assert found and found.group(1).upper() == NAVY_HEX

    def test_the_old_indigo_is_gone_from_the_icon_resources(self):
        for path in (RES / "values").glob("*.xml"):
            assert "#3A5BD9" not in io.open(path, encoding="utf-8").read()


class TestTheWebIconSet:

    def test_the_manifest_uses_the_new_colours(self):
        manifest = json.loads(
            io.open(WEB / "manifest.json", encoding="utf-8").read())
        assert manifest["background_color"].upper() == NAVY_HEX
        assert manifest["theme_color"].upper() == NAVY_HEX

    @pytest.mark.parametrize("name,size", [
        ("Icon-192.png", 192), ("Icon-512.png", 512),
        ("Icon-maskable-192.png", 192), ("Icon-maskable-512.png", 512),
        ("apple-touch-icon-180.png", 180)])
    def test_the_icon_is_the_right_size(self, name, size):
        assert Image.open(WEB / "icons" / name).size == (size, size)

    @pytest.mark.parametrize("name", [
        "Icon-192.png", "Icon-512.png", "apple-touch-icon-180.png"])
    def test_the_ordinary_icons_are_opaque(self, name):
        """iOS composites a transparent apple-touch-icon on black.

        The corner shows through its own rounding as a black notch, so
        these have to be fully opaque rather than merely looking it.
        """
        icon = Image.open(WEB / "icons" / name).convert("RGBA")
        assert icon.getchannel("A").getextrema() == (255, 255)

    @pytest.mark.parametrize("name", [
        "Icon-maskable-192.png", "Icon-maskable-512.png"])
    def test_the_maskable_mark_survives_a_circular_crop(self, name):
        """Maskable means the platform may crop to any shape.

        The safe zone is the circle of 80% diameter. The mark has to sit
        inside it, which is why these are built from the smaller
        foreground and not from the full icon.
        """
        icon = Image.open(WEB / "icons" / name).convert("RGBA")
        full = Image.open(
            BRANDING / "intrinsic-icon-foreground-1024.png").convert("RGBA")
        x0, y0, x1, y1 = full.getchannel("A").getbbox()
        w = full.width
        half = max(x1 - w / 2, w / 2 - x0, y1 - w / 2, w / 2 - y0)
        # Corner-to-centre distance of the mark, as a fraction of width.
        assert half / w <= 0.40, (
            "the mark reaches outside the maskable safe zone")
        assert icon.getpixel((1, 1))[:3] == NAVY[:3], (
            f"{name} must be full-bleed navy, not transparent")


class TestTheBrandingFilesAreNotShipped:
    """Source artwork, not runtime assets.

    app/assets/ is not bundled wholesale - pubspec lists files one at a
    time - so these stay out of the app unless somebody adds them. A
    1024px PNG in the bundle is dead weight on every install.
    """

    def test_no_branding_file_is_in_the_asset_bundle(self):
        assets = _pubspec()["flutter"].get("assets") or []
        assert not [a for a in assets if "branding" in a]

    def test_the_artwork_is_still_there_for_the_generators(self):
        for name in ("intrinsic-icon-1024.png",
                     "intrinsic-icon-foreground-1024.png"):
            assert (BRANDING / name).exists()
