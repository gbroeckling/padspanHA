# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The regrouped Atlas on a wall in 3D, in a real browser (tests/gfx_browser.py's public demo built from this checkout;
skipped without Playwright and Chrome, as in CI).

The coordinator's rule (2026-12-25): on a wall the first touch only wakes the controls, so the house must not move
when they fade or come back: a person reaching for a light would see it slide under their finger. Live Aboard frames
the house ONCE, clear of every control that could show over something a tap reaches (live_aboard.js frameFor,
steadyBoxes), and the foot row fading or coming back leaves the camera exactly where it was. Whatever frame that is,
nothing a tap reaches lies under the foot row (Live Aboard's own picking: _room, _pick).
"""

from __future__ import annotations

from tests.gfx_browser import gfx_browser, gfx_demo  # noqa: F401  (the shared browser fixtures)

_DEEP = "const all = []; const walk = (r) => { for (const n of r.querySelectorAll('*')) { all.push(n); if (n.shadowRoot) walk(n.shadowRoot); } }; walk(document);"
_CAM = "async () => { const url = performance.getEntriesByType('resource').map(e => e.name).find(n => /\\/views\\/live_aboard\\.js/.test(n));" \
       " const LA = await import(url); const st = LA.liveAboardSlot('atlas')._state(); return { radius: st.cam.radius, target: st.cam.target, steady: st.steady }; }"
_WALL = "(on) => { " + _DEEP + " const app = all.find(n => n.localName === 'padspan-lights-app'); if (on) app.setAttribute('data-wall-active', ''); else app.removeAttribute('data-wall-active'); return app.hasAttribute('data-wall'); }"
_UNDER_FOOT = "async () => { " + _DEEP + r"""
  const foot = all.find(n => n.hasAttribute && n.hasAttribute('data-homes-foot')); if (!foot) return null;
  const b = foot.getBoundingClientRect(); if (!(b.width > 0)) return null;
  const url = performance.getEntriesByType('resource').map(e => e.name).find(n => /\/views\/live_aboard\.js/.test(n));
  const s = (await import(url)).liveAboardSlot('atlas'); const hits = [];
  for (let x = b.left; x <= b.right; x += 6) for (let y = b.top; y <= b.bottom; y += 6) {
    const r = s._room(x, y), p = s._pick(x, y); if (r) hits.push('room:' + r.name); if (p && p.hit) hits.push(String(p.hit)); }
  return { box: [b.left, b.top, b.width, b.height], hits: [...new Set(hits)] }; }"""


def test_the_house_keeps_one_frame_on_a_wall_whether_its_controls_show_or_fade(gfx_demo):
    ctx = gfx_demo.browser.new_context(viewport={"width": 1264, "height": 621}, locale="en-US", has_touch=True, device_scale_factor=1.5)
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append("pageerror " + str(e)[:300]))
    try:
        pg.goto(gfx_demo.base + "index.html?page=atlas3d&kiosk=1&layout=homes")
        pg.wait_for_selector("html[data-demo-ready]", timeout=30000)
        pg.wait_for_timeout(9000)
        assert pg.evaluate(_WALL, True), "not a wall"
        pg.wait_for_timeout(1500)
        awake = pg.evaluate(_CAM)
        under = pg.evaluate(_UNDER_FOOT)
        assert under, "no foot row on the regrouped wall in 3D"
        assert awake["steady"] and any(x["box"] == "foot" for x in awake["steady"]), awake["steady"]
        assert not under["hits"], ("something a tap reaches lies under the foot row", under, awake["steady"])
        pg.evaluate(_WALL, False)                                       # nobody at the wall: the foot row fades
        pg.wait_for_timeout(2500)
        idle = pg.evaluate(_CAM)
        pg.evaluate(_WALL, True)                                        # a touch: it comes back
        pg.wait_for_timeout(2500)
        again = pg.evaluate(_CAM)
        for got in (idle, again):
            assert got["radius"] == awake["radius"] and got["target"] == awake["target"], ("the house moved with the fade", awake, got)
        assert not errors, errors
    finally:
        ctx.close()
