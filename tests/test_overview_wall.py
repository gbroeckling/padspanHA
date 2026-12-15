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


def test_the_wall_is_for_a_wide_landscape_screen_follows_the_poll_and_does_not_turn() -> None:
    """Review 2026-12-13: a phone or an upright tablet on ?kiosk=1 keeps the Overview as it was; night dimming follows
    the sun on an Overview nobody touches (its poll, not a full render); ?wall_rotate is the Atlas's."""
    p = _src("panel.js")
    on = _method(p, "_ovWallOn()")
    assert "const wide = (window.innerWidth || 0) >= 1024 && (window.innerWidth || 0) >= (window.innerHeight || 0);" in on
    assert 'st.kioskMode && st.view === "overview" && wide' in on
    assert 'window.addEventListener("resize", this._ovWallResize);' in on
    assert "rotate: 0 }" in _method(p, "_wallParams()")
    polled = _method(p, "_overviewPolled()")
    assert "this._ovWallOn();" in polled and "if (!!this.state._ovWall !== was) this._scheduleRender();" in polled
    assert 'window.removeEventListener("resize", this._ovWallResize)' in p.split("disconnectedCallback(){", 1)[1][:400]
    assert "ctx.state.settings.overview_2d_mode && !ovWall" in _src("views/overview.js"), "a wall draws the stacked house"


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


def test_save_keeps_fit_to_screens_arrangement() -> None:
    """Fit to screen often sets L/R far past the old ±120 (floors side by side): the live setter keeps 60-420 and
    ±520, the Atlas's fit range, as the sliders now do; beyond that it is clamped (review, 2026-12-13)."""
    from tests.test_follow_one_key import send
    got = send({"overview_iso_floor_gap": 420, "overview_iso_horiz_gap": -360}, {})
    assert got["error"] is None
    assert got["data"]["overview_iso_floor_gap"] == 420 and got["data"]["overview_iso_horiz_gap"] == -360
    got = send({"overview_iso_floor_gap": 999, "overview_iso_horiz_gap": -999}, {})
    assert got["data"]["overview_iso_floor_gap"] == 420 and got["data"]["overview_iso_horiz_gap"] == -520


def test_every_slider_of_the_saved_spacing_has_the_same_range() -> None:
    """The Overview, Calibration (twice), the Atlas, Pure Live and Traceback edit the same saved Gap and L/R."""
    for rel, n in (("views/overview.js", 1), ("views/calibration.js", 2), ("views/lights_map.js", 1), ("views/traceback.js", 1)):
        src = _src(rel)
        assert src.count('max="420"') + src.count('max = "420"') == n, rel
        assert src.count('min="-520"') + src.count('min = "-520"') == n, rel
    pl = _src("views/purelive.js")
    assert 'min="60" max="420" step="10" value=${gap}' in pl and 'min="-520" max="520" step="10" value=${lr}' in pl
