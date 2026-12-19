# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Nothing floats over the phone's bottom bar (2026-12-18).

At 390 px wide the Atlas builder's first-visit guide card (maps.js _lightsTourCard, fixed 18 px from the bottom right)
lay over the bottom bar's Mapping, Calibration and More, so every tap on them landed on the card and seemed to do
nothing. On a phone (styles.css, the max-width 900px block that shows the bar) the card sits above the bar: its
bottom is at least the bar's height plus the card's own 18 px, and the safe area of a phone with a home indicator.
"""
from __future__ import annotations

import re
from pathlib import Path

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"


def _phone_block(css: str) -> str:
    """The max-width 900px block that shows the bottom bar."""
    for m in re.finditer(r"@media\s*\(max-width:\s*900px\)\s*\{", css):
        depth, i = 1, m.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(css[i], 0)
            i += 1
        block = css[m.end():i - 1]
        if re.search(r"\.mobile-bottom-nav\s*\{\s*display:\s*flex", block):
            return block
    raise AssertionError("no phone block shows the bottom bar")


def test_the_atlas_guide_card_sits_above_the_phones_bottom_bar() -> None:
    css = (_WWW / "styles.css").read_text(encoding="utf-8")
    bar = re.search(r"\.mobile-bottom-nav-btn\s*\{[^}]*min-height:\s*(\d+)px", css)
    assert bar, "the bottom bar's buttons give it its height"
    rule = re.search(r"\.ps-tour-card\s*\{\s*bottom:\s*calc\((\d+)px\s*\+\s*env\(safe-area-inset-bottom,\s*0px\)\)\s*!important\s*\}", _phone_block(css))
    assert rule, "on a phone the guide card's bottom clears the bar (the card's inline bottom is overridden)"
    assert int(rule.group(1)) >= int(bar.group(1)) + 1 + 18, (rule.group(1), bar.group(1))   # the bar, its top border, the card's gap
    maps = (_WWW / "views" / "maps.js").read_text(encoding="utf-8").replace("\r\n", "\n")
    card = maps[maps.index("function _lightsTourCard("):]
    card = card[:card.index("\n}\n")]
    assert re.search(r'el\("div", \{ class: "ps-tour-card", style:\s*\n?\s*"position:fixed;right:18px;bottom:18px;', card), \
        "the guide card carries the class the phone rule moves"
