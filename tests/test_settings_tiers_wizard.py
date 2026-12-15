# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Free/Bright/Bright Pro/Pro onboarding wizard.

2026-09-09/10: "build a wizzard too" for the documentation/help-guide
pass, scoped (when asked which of the existing three guided wizards — Maps
setup, Calibration, the Lights builder tour — it should extend) to "Bright/Pro
onboarding": a dedicated, SEPARATE walkthrough of what each tier unlocks and
how to upgrade. Lives in settings.js, launched from the licence card rather
than auto-opened, matching the source-level pin style test_paywall_paths.py
already uses for this file (no established DOM-render harness for settings.js
to build a heavier test on).
"""

from __future__ import annotations

import pathlib
import re

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_VIEWS = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views"
_HELP = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "help_content.js"


def _read(p: pathlib.Path) -> str:
    return p.read_text(encoding="utf-8")


def test_the_wizard_has_exactly_the_three_scoped_steps():
    s = _read(_VIEWS / "settings.js")
    m = re.search(r"const TIERS_WIZARD_STEPS = \[(.*?)\];", s, re.S)
    assert m, "TIERS_WIZARD_STEPS is gone"
    body = m.group(1)
    for step_id in ("free", "ladder", "upgrade"):
        assert f'id: "{step_id}"' in body, f"wizard is missing its {step_id!r} step"
    assert body.count("{ n:") == 3, "the wizard must have exactly 3 steps"


def test_it_is_a_separate_state_key_from_the_other_three_wizards():
    """The owner: a SEPARATE wizard, not an extension of Maps/Calibration/the
    Lights tour — each of those already owns its own state key
    (_mapsWizard / _calibWizard / _lightsTour); this one must not collide."""
    s = _read(_VIEWS / "settings.js")
    assert "ctx.state._tiersWizard" in s
    for other in ("_mapsWizard", "_calibWizard", "_lightsTour"):
        assert f"ctx.state.{other} = " not in s, (
            f"the tiers wizard must not touch {other} — that's a different wizard's state")


def test_settings_features_short_circuits_to_the_wizard_when_open():
    s = _read(_VIEWS / "settings.js")
    i = s.index("function _settingsFeatures(")
    body = s[i:i + 300]
    assert "if (ctx.state._tiersWizard) return _tiersWizard(ctx);" in body, (
        "_settingsFeatures does not hand off to the wizard when it's open")


def test_the_licence_card_offers_a_way_to_launch_it():
    s = _read(_VIEWS / "settings.js")
    card = s[s.index("function _settingsLicence("):]
    card = card[:card.index("\nfunction _settingsFeatures(")]
    assert "_tiersWizard = { step: 1 }" in card, (
        "the licence card has no button that opens the tiers wizard")


def test_wizard_content_branches_on_this_installs_own_edition():
    """A Bright install must be told what a Pro key adds there; a full
    PadSpan HA install what Pro adds to it — never the wrong one. Bright Pro
    is no longer sold (the owner, 2026-12-05), so both name Pro's price."""
    s = _read(_VIEWS / "settings.js")
    ladder = s[s.index("function _tiersWizardLadder("):s.index("function _tiersWizardUpgrade(")]
    assert "isBright" in ladder
    assert "proPrice()" in ladder and "BRIGHT_PRICE" not in ladder and "brightProOpen" not in ladder, (
        "the ladder step must show Pro's price whichever branch is taken")


def test_wizard_prices_come_from_the_shared_editions_constants_not_literals():
    """The exact number ($45) is pinned once, in editions.js
    (tests/test_site_claims.py pins it against the real PayPal forms) —
    the wizard must reference the constant, not repeat the literal figure,
    so a price change can never drift between the site and this wizard.
    $35 and $12 were Bright Pro's and its changeover's, no longer sold."""
    s = _read(_VIEWS / "settings.js")
    wiz = s[s.index("const TIERS_WIZARD_STEPS"):s.index("// ── PadSpan licence")]
    for literal in ("$35", "$45", "$12"):
        assert literal not in wiz, f"the wizard hard-codes {literal!r} instead of using the shared constant"
    assert "proPrice()" in wiz, "the wizard never references proPrice()"


def test_no_panel_file_sells_bright_pro():
    """Bright Pro ($35) and the $12 changeover are no longer sold (the owner,
    2026-12-05): their prices, their sale window and the link to the site's
    #editions box are gone from the panel (tests/test_r1_licence.py runs the
    wizard a Bright install sees)."""
    for p in sorted(_VIEWS.parent.rglob("*.js")):
        s = _read(p)
        for name in ("BRIGHT_PRICE", "BRIGHT_UPGRADE_PRICE", "brightProOpen", "EDITIONS_URL", "#editions"):
            assert name not in s, (p.name, name)


def test_help_content_has_a_tiers_entry():
    s = _read(_HELP)
    assert "settings_tiers:" in s, "no settings_tiers help entry"
    entry = s[s.index("settings_tiers:"):]
    entry = entry[:entry.index("\n  },")]
    for word in ("PadSpan Bright", "PadSpan Pro", "PadSpan Bright Pro", "Forensics"):
        assert word in entry, f"the tiers help entry never mentions {word!r}"


def test_the_tiers_help_is_true_on_both_sides_of_the_free_basics():
    """The help can't read settings.free_basics (HELP is built once, at import), so the editions page says both sides
    of December 1: what a key adds either way, and that placement, the plain wall and the 3D house are free from then."""
    s = _read(_HELP)
    entry = s[s.index("settings_tiers:"):]
    entry = entry[:entry.index("\n  },")]
    assert "From December 1, 2026, light placement, the plain wall screen and the 3D house are free; before then they need a key too." in entry
    assert "before December 1, 2026, also light placement, the 3D house and the wall screen." in entry
    assert "Before December 1, 2026, light placement also goes read-only and the 3D house and the wall screen switch off; from then they stay, free." in entry
    # No sentence there says, without its date, that placement, the 3D house or the wall screen is what a key unlocks.
    assert "unlocks the paid features (light placement" not in entry and "The same light-placement unlock" not in entry


def test_the_wizard_help_button_points_at_the_new_entry():
    s = _read(_VIEWS / "settings.js")
    wiz = s[s.index("function _tiersWizard("):s.index("// ── PadSpan licence")]
    assert 'helpBtn("settings_tiers")' in wiz
