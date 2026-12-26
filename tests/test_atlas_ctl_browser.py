# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Atlas's control counts in a real browser (tests/gfx_browser.py's public demo built from this checkout; skipped
without Playwright and Chrome, as in CI).

The opt-in report counts each press on the Atlas by what it changes, under the layout the page draws
(lights_panel.js _ctl, atlas_ctl:<layout>:<word>). The review of 2026-12-25 found two holes no test reached: Live
Aboard's own menus were never handed the counter (B-1), and the flat map's ⛶ counted nothing outside the regrouped
layout (B-2). Each press here must be counted exactly once, under the right layout word, and nothing else with it.
"""

from __future__ import annotations

import pytest

from tests.gfx_browser import gfx_browser, gfx_demo  # noqa: F401  (the shared browser fixtures)

_APP = ("const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } };"
        " walk(document); const app = all.find(n => n.localName === 'padspan-lights-app');")
# The report on in this page only (the demo's own settings say off, and their poll would say so again).
_REPORT_ON = "() => { " + _APP + " Object.defineProperty(app.state, '_telemetryOn', { get: () => true, set(){}, configurable: true });" \
             " app._ctlQ = null; return app._layoutInUse(); }"
_QUEUE = "() => { " + _APP + " return { ...(app._ctlQ || {}) }; }"
_FLUSH = "() => { " + _APP + " const sent = []; const ws = app._ws; app._ws = (m) => { sent.push(m); return Promise.resolve({}); };" \
         " try { app._ctlFlush(); } finally { app._ws = ws; } return sent; }"


def _open(gfx_demo, query: str, wait_ms: int):
    ctx = gfx_demo.browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US")
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append("pageerror " + str(e)[:300]))
    pg.goto(gfx_demo.base + "index.html?" + query)
    pg.wait_for_selector("html[data-demo-ready]", timeout=30000)
    pg.wait_for_timeout(wait_ms)
    # The demo's own bar over the page's top (not PadSpan's) would take a press meant for a menu row under it: it keeps
    # its place and stops taking presses.
    pg.add_style_tag(content="#demo-bar{visibility:hidden!important;pointer-events:none!important}")
    return ctx, pg, errors


def _pick(pg, button: str, menu: str, row: str) -> None:
    pg.locator(button).first.click()
    pg.locator(menu).get_by_text(row, exact=True).first.click()
    pg.wait_for_timeout(400)


def test_live_aboards_menu_picks_are_counted_once_under_the_layout_drawn(gfx_demo):
    """B-1: in 3D, a Walls ▾ pick and a Go to ▾ pick in the regrouped layout, and a Views ▾ pick in the rail layout."""
    ctx, pg, errors = _open(gfx_demo, "page=atlas3d&layout=homes", 9000)
    try:
        assert pg.evaluate(_REPORT_ON) == "homes"
        _pick(pg, "[data-homes-walls]", ".lv-homes-menu", "Glass")
        _pick(pg, "[data-homes-goto]", ".lv-homes-menu", "Whole house")
        assert pg.evaluate(_QUEUE) == {"atlas_ctl:homes:menu:walls": 1, "atlas_ctl:homes:walls:glass": 1,
                                       "atlas_ctl:homes:menu:goto": 1, "atlas_ctl:homes:goto:whole_house": 1}
        sent = pg.evaluate(_FLUSH)
        assert len(sent) == 1 and sent[0]["type"] == "padspan_ha/telemetry_event" and sent[0]["counts"]["atlas_ctl:homes:walls:glass"] == 1
        assert not errors, errors
    finally:
        ctx.close()
    ctx, pg, errors = _open(gfx_demo, "page=atlas3d&layout=rail", 9000)
    try:
        # The demo's 3D page opens with the map alone: its ☰ Controls brings Live Aboard's bar back.
        pg.locator(".la3d-solo").first.click()
        pg.wait_for_timeout(600)
        assert pg.evaluate(_REPORT_ON) == "rail"
        # The wide bar's Views ▾, or on a bar too narrow for it, View ▾ (both list Whole house).
        wide = pg.locator("[data-la3d-saved] button").first.is_visible()
        _pick(pg, "[data-la3d-saved] button" if wide else "[data-la3d-view] button", ".la3d-menu", "Whole house")
        # The menu counted as it opens (once), the place it went once; nothing under another layout's word.
        assert pg.evaluate(_QUEUE) == {f"atlas_ctl:rail:menu:{'views' if wide else 'view_3d'}": 1, "atlas_ctl:rail:goto:whole_house": 1}
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.parametrize("layout", ["classic", "rail", "homes"])
def test_the_flat_maps_full_screen_is_one_press_in_every_layout(gfx_demo, layout):
    """B-2: the ⛶ in classic and rail (counted only for a real press), This screen → Full screen in the regrouped layout
    (which clicks the same ⛶ itself: still one)."""
    ctx, pg, errors = _open(gfx_demo, f"page=atlas&layout={layout}", 4000)
    try:
        assert pg.evaluate(_REPORT_ON) == layout
        if layout == "homes":
            pg.locator('[data-home="screen"]').first.click()
            pg.wait_for_timeout(300)
            pg.evaluate(_REPORT_ON)                                   # the panel's own opening left out of the sum
            pg.locator('[data-homes-act="full"]').first.click()
        else:
            pg.locator(".lv-alone-full").first.click()
        pg.wait_for_timeout(400)
        assert pg.evaluate(_QUEUE) == {f"atlas_ctl:{layout}:screen:full": 1}
        assert not errors, errors
    finally:
        ctx.close()
