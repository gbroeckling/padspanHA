# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Pure Live keeps moving people after a visit to the Overview.

Graphics review 2026-12-05, item 1 (beta G1, live maps that stop moving): Pure Live builds its map with
the Overview's own render and kept calling the updater that render left on ctx.state; every Overview
draw overwrote it, so after one visit to the Overview tab Pure Live's poll moved the dots on the
Overview's map, no longer on screen, and its own people stood still (audit 13, OP-2: 0 updates over 3
polls). Each map now carries its own updater on its own element (views/overview.js, data-padspan-poll).

In a real browser on the public demo built from this checkout (the real panel over a fake Home
Assistant whose people walk): Live Tracker, the Overview, Live Tracker again, then polls as the panel
runs them (the snapshot read, the poll render); Pure Live's own map must change between them. The suite's CI has no browser, so this runs on a developer's machine.
"""

from __future__ import annotations

from tests.gfx_browser import gfx_browser, gfx_demo  # noqa: F401  (the shared browser fixtures: the demo built)

# Pure Live's map (its viewport holds the Overview's map element) and its people: the objects layer.
LIVE_OBJECTS = """() => { const r = window.__demo.app.shadowRoot;
  const m = r && r.querySelector('.pl-viewport-inner [data-padspan-map]'), g = m && m.querySelector('#iso-objects');
  return g ? g.innerHTML : null; }"""
# A poll as the panel runs it in Live mode (panel.js _pollTick): the snapshot read, then the poll render.
POLL = """async () => { const a = window.__demo.app; await a._getLiveSnapshot(); a._renderCurrentView(true); }"""


def _wait_for_live_map(pg) -> str:
    pg.wait_for_function(LIVE_OBJECTS.replace("return g ? g.innerHTML : null;", "return !!(g && g.children.length);"), timeout=20000)
    return pg.evaluate(LIVE_OBJECTS)


def test_pure_live_keeps_moving_people_after_a_visit_to_the_overview(gfx_demo):
    G = gfx_demo.G
    pg, errors = G.open_demo(gfx_demo.browser, gfx_demo.base, "page=panel&view=overview")
    try:
        pg.wait_for_timeout(2500)
        # The demo hands the panel a new connection every 3 s, which the panel takes for a reconnect and
        # reads the house's model again, so Pure Live draws a new map on every visit. A house's model
        # changes only when it is edited: held here, as in a house, so Pure Live keeps its map.
        # And the Overview's Pins on, so the map draws every named device where it is, people among them.
        pg.evaluate("() => { const a = window.__demo.app; a._getModel = async () => {}; a.state._overviewPersistentPins = true; }")
        G.nav(pg, "Live Tracker")
        _wait_for_live_map(pg)
        G.nav(pg, "Overview")
        pg.wait_for_function("() => !!window.__demo.app.shadowRoot.querySelector('[data-padspan-map] #iso-objects')", timeout=20000)
        G.nav(pg, "Live Tracker")
        seen = [_wait_for_live_map(pg)]
        for _ in range(3):
            pg.wait_for_timeout(4000)                 # the walkers walk on (a poll every 5 s)
            pg.evaluate(POLL)
            pg.wait_for_timeout(1200)                 # the glide (900 ms) ends
            seen.append(pg.evaluate(LIVE_OBJECTS))
        moved = sum(1 for a, b in zip(seen, seen[1:]) if a != b)
        assert not errors, errors
        assert moved >= 2, f"Pure Live's people moved on {moved} of 3 polls after a visit to the Overview (want 2 or more)"
    finally:
        pg.context.close()
