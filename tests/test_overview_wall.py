# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Overview as a wall screen (the owner, 2026-12-13: "maybe a wall computer version for higher res displays,
learn or share from atlas"; by form "Both, one beta").

/padspan-ha?kiosk=1 at the plain wall mode's tier, as the Atlas's wall: the Atlas's own wall mode
(views/wall_mode.js), Home Assistant's sidebar gone, no cards or banners, the map and a column of People in building
and the counts (views/overview.js, run in tests/js/overview_gap.mjs "wall:"), the toolbar fading after 30 s. The
layout itself is run in the harness; what the panel decides is held here.
"""

from __future__ import annotations

from pathlib import Path

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"


def _src(rel: str) -> str:
    return (_WWW / rel).read_text(encoding="utf-8")


def _method(src: str, head: str) -> str:
    i = src.index(f"  {head}{{")
    return src[i:src.index("\n  }\n", i)]


def test_the_overview_is_a_wall_only_on_a_kiosk_at_the_walls_tier_and_never_under_the_atlas() -> None:
    p = _src("panel.js")
    on = _method(p, "_ovWallOn()")
    assert 'st.kioskMode && st.view === "overview"' in on
    assert "EDITIONS.tierAtLeast(EDITIONS.currentTier(st.settings), EDITIONS.wallTier(st.settings))" in on
    assert "VIEWS.overview.atlasHomeOn(this._ctx())" in on, "an embedded Atlas is never a wall"
    assert 'this.setAttribute("data-wall", "");' in on and 'this.removeAttribute("data-wall");' in on
    assert "HA_SIDEBAR.toggleHaSidebar(this, this._hass)" in on and "!this._wallHidHa" in on
    assert 'faded: ".ov-wall-fade"' in on and "this._wallMode.on();" in on
    # Below Pro the plain wall has no night dimming, shift or Fully Kiosk, as the Atlas's.
    assert '{ ...p, dim: 0, shift: false, cycle: 0, fully: false }' in _method(p, "_wallParams()")
    assert "if (this._wallMode) this._wallMode.disconnect();" in p.split("disconnectedCallback(){", 1)[1][:200]


def test_a_wall_shows_no_cards_or_banners() -> None:
    p = _src("panel.js")
    assert "this._ovWallOn();" in _method(p, "_renderCurrentView(fromPoll)")
    assert 'this.state.view === "overview" && !_fqDue && !this.state._ovWall' in p
    assert '!this.state._onboardingDismissed && this.state.view === "overview" && !_fqDue && !this.state._ovWall' in p
    assert "if(!this.state._bleBannerDismissed && !this.state._ovWall){" in p


def test_only_real_input_keeps_a_wall_awake() -> None:
    """The panel's keep-alive dispatches synthetic pointer events every 30 s; they kept the Overview's wall awake for
    good, so its controls never faded (found on the owner's house twin, 2026-12-13)."""
    wm = _src("views/wall_mode.js")
    assert "if(e && e.isTrusted === false) return;" in wm
    assert "new EvType(name, {bubbles:true, composed:true, cancelable:true})" in _src("panel.js"), "the keep-alive still there"


def test_the_walls_css() -> None:
    css = _src("styles.css")
    assert ":host([data-wall]) .ov-wall-hide{display:none!important}" in css
    assert ":host([data-wall]:not([data-wall-active])) .ov-wall-fade{opacity:0;pointer-events:none}" in css
    assert ".ov-wall-side{width:300px;zoom:var(--wall-ui,1);" in css
    assert ".ov-wall-map svg[data-ann-k]{max-height:calc(100vh - 20px * var(--wall-ui,1))}" in css
