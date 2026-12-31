"""A licence gate must always answer "then what?".

Until 2026-08-24 none of them did. The light-placement refusal said "Light
placement needs PadSpan Bright Pro or PadSpan Pro" with no price and no link;
the Lights tab pointed at "Settings → PadSpan Pro", a surface that does not
exist; and the ONLY licence-key field in the entire panel was a `prompt()`
inside the Forensics toggle, so someone who bought Pro to place lights had to
enable an unrelated recording feature to activate their key.

The invariant these tests hold: every user-facing refusal names both where to
put a key and where to get one, and both come from one definition.
"""
from __future__ import annotations

import pathlib
import re

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_CC = _ROOT / "custom_components" / "padspan_ha"
_VIEWS = _CC / "www" / "padspan-ha" / "views"

BUY_URL = "https://padspan.traks.ca/#pro"
# The canonical path, as editions.js defines it (with the arrow as an escape).
LICENCE_PATH_BITS = ("Settings", "Features", "PadSpan licence")


def _read(p: pathlib.Path) -> str:
    return p.read_text(encoding="utf-8")


def test_editions_owns_the_purchase_constants() -> None:
    """One definition, so a gate cannot drift from the page that sells the key."""
    s = _read(_VIEWS / "editions.js")
    for name in ("BUY_URL", "LIGHTS_URL", "PRO_PRICE", "LICENCE_PATH"):
        assert re.search(rf"export const {name}\s*=", s), f"editions.js no longer exports {name}"
    assert BUY_URL in s, "editions.js BUY_URL is not the purchase page"


def test_the_server_refusal_says_where_to_go() -> None:
    """The backend is the real gate; its message is what a scripted client sees."""
    s = _read(_CC / "ws_fabric.py")
    assert "_PRO_REQUIRED_MSG" in s, "the shared refusal constant is gone"
    msg = re.search(r"_PRO_REQUIRED_MSG = \((.*?)\)", s, re.S)
    assert msg, "could not read _PRO_REQUIRED_MSG"
    body = msg.group(1)
    assert BUY_URL in body, "the refusal does not say where to get a key"
    for bit in LICENCE_PATH_BITS:
        assert bit in body, f"the refusal does not name the licence card ({bit!r} missing)"

    # Every gate must use the constant rather than repeating a literal, so
    # they can never say different things: placing a light, un-placing it,
    # and (2026-10-05) setting only its height.
    literals = s.count('"Light placement needs PadSpan Bright Pro or PadSpan Pro"')
    assert literals == 0, "a gate is still using its own literal message"
    assert s.count('"pro_required", _PRO_REQUIRED_MSG)') == 3, (
        "expected exactly the three light-placement gates to use the shared message")


def test_no_view_points_at_a_licence_surface_that_does_not_exist() -> None:
    """'Settings → PadSpan Pro' was never a real place. It must not come back."""
    for p in sorted(_VIEWS.glob("*.js")):
        s = _read(p)
        assert "Settings → PadSpan Pro" not in s, f"{p.name} points at a surface that does not exist"
        assert "Settings → PadSpan Pro" not in s, f"{p.name} points at a surface that does not exist"


def test_the_licence_card_exists_and_is_rendered() -> None:
    """It must not go back to living inside the Forensics toggle."""
    s = _read(_VIEWS / "settings.js")
    assert "function _settingsLicence(" in s, "the licence card is gone"
    assert "_settingsLicence(ctx, el)" in s, "the licence card is never rendered"
    # It must offer both actions: enter a key, and buy one.
    card = s[s.index("function _settingsLicence("):]
    card = card[:card.index("\nfunction ")] if "\nfunction " in card else card
    assert "forensics_license_activate" in card, "the card cannot activate a key"
    assert "buyLink(s, PRO_ITEMS.year, lang)" in card, "the card does not link to the purchase page"


def test_the_licence_card_names_the_lifetime_offer_while_it_lasts() -> None:
    """Design pass leftover, 2026-09-28: the licence card's buy button said
    nothing about the $89 CAD lifetime launch offer the site sells until
    October 31. One line under the buy button says it, wherever that button
    shows (no key, a trial, a lapsed key) and only until the offer ends. A
    licensed key, lifetime or yearly, has no buy button and no line. Run
    under node with the clock set, never read, so this passes after the date
    as well as before it (tests/js/licence_card.mjs)."""
    import json, shutil, subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    res = subprocess.run([node, str(pathlib.Path(__file__).parent / "js" / "licence_card.mjs"), str(_VIEWS)],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("{")]
    assert lines, res.stdout[-2000:] + res.stderr[-2000:]
    out = json.loads(lines[-1])
    assert not out["failures"] and res.returncode == 0, out["failures"]
    cases = out["cases"]
    line = "Or PadSpan Pro for life — $89 CAD, once, until November 30 (then $168 until December 15)."
    after = "Or PadSpan Pro for life — $168 CAD (about €108 / US$117), once, until December 15."
    passed = "Or two years for $85 CAD (about €55 / US$59)."
    # Each line buys one item: the licence server's Buy link (editions.js buyLink), lifetime while it is sold, then the pass.
    life = "https://traks.ca/license/?action=buy&item=padspan-pro-lifetime&from=app"
    two = "https://traks.ca/license/?action=buy&item=padspan-pro-2year&from=app"
    # From PRO_LIFETIME_FROM (the owner, 2026-12-31) Pro for life is on sale again for good, a Buy link of its own below
    # the pass's: the year, two years and life, each one line.
    standing = {"text": "Or PadSpan Pro for life — $235 CAD (about €152 / US$163), once.", "href": life, "target": "_blank"}
    for kind in ("nokey", "trial", "lapsed"):
        assert cases[f"{kind}_during"]["buy"], kind
        assert cases[f"{kind}_during"]["lifetime"] == {"text": line, "href": life}, (kind, cases[f"{kind}_during"])
        assert cases[f"{kind}_after"]["buy"] and cases[f"{kind}_after"]["lifetime"] == {"text": after, "href": life}, (kind, "from December 1: $168 until December 15")
        assert cases[f"{kind}_pass"]["buy"] and cases[f"{kind}_pass"]["lifetime"] == {"text": passed, "href": two}, (kind, "from December 16: the two-year pass")
        assert all(cases[f"{kind}_{day}"]["standing"] is None for day in ("during", "after", "pass")), kind
        assert cases[f"{kind}_standing"]["buy"] and cases[f"{kind}_standing"]["lifetime"] == {"text": passed, "href": two}, (kind, "the pass stays")
        assert cases[f"{kind}_standing"]["standing"] == standing, (kind, cases[f"{kind}_standing"])
    # An add-on key is offered Pro as a free install is, lifetime too (paid with its email, the key becomes lifetime).
    for kind in ("addons", "addons_lapsed"):
        assert cases[f"{kind}_standing"]["buy"] and cases[f"{kind}_standing"]["standing"] == standing, (kind, cases[f"{kind}_standing"])
    # A running bought key, lifetime or yearly, has no buy button and none of these lines, lifetime's included.
    for kind in ("annual", "lifetime"):
        for day in ("during", "after", "pass", "standing"):
            assert cases[f"{kind}_{day}"] == {"buy": False, "lifetime": None, "standing": None}, (kind, day, cases[f"{kind}_{day}"])


def test_the_lights_gate_offers_a_way_forward() -> None:
    s = _read(_VIEWS / "maps.js")
    i = s.find("Free lighting map. ")
    assert i > 0, "the free-lighting notice is gone"
    notice = s[i:i + 1400]   # the add-ons' lines (Advanced smart lighting, the Looks pack) before the link
    assert "_LIC_PATH" in notice, "the notice does not say where to enter a key"
    assert "_licBuyUrl(ctx.state.settings)" in notice, "the notice does not link to the purchase page"
