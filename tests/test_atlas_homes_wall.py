# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The regrouped Atlas in a real browser: on a wall in 3D, the flat Layers' notes, the keyboard (tests/gfx_browser.py's public demo built from this checkout;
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


_LAYERS_NOTES = "() => { " + _DEEP + r"""
  const P = all.find(n => n.getAttribute && n.getAttribute('data-homes-panel') === 'layers'); if (!P) return null;
  const out = {};
  for (const r of P.querySelectorAll('[data-line]')) { const k = r.getAttribute('data-line'), s = P.querySelector('[data-setup="' + k + '"]');
    out[k] = { setup: s ? s.textContent : null, in3d: !!r.querySelector('.lv-homes-where') }; }
  return out; }"""
_PRESS = "(sel) => { " + _DEEP + " const n = all.find(x => x.matches && x.matches(sel)); if (!n) return false; n.click(); return true; }"


def test_the_flat_layers_say_what_3d_says_of_its_lines_on_a_first_visit(gfx_demo):
    """Review C-6, the leftover: on the flat map, Layers' lines only 3D draws carry 3D's own "not set up" note in a
    browser that has never shown 3D (Live Aboard's readyFor, from the map and the 3D file alone), the same as 3D says
    of them once it shows."""
    ctx = gfx_demo.browser.new_context(viewport={"width": 1600, "height": 900}, locale="en-US")
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append("pageerror " + str(e)[:300]))
    try:
        pg.goto(gfx_demo.base + "index.html?page=atlas&layout=homes")
        pg.wait_for_selector("html[data-demo-ready]", timeout=30000)
        pg.wait_for_timeout(4000)
        assert not pg.evaluate("() => Object.keys(localStorage).filter(k => /said3d/.test(k))"), "a first visit keeps no word of 3D"
        assert pg.evaluate(_PRESS, '[data-home="layers"]')
        flat = None
        for _ in range(20):                                     # Live Aboard's module and the 3D file come in, then it draws again
            pg.wait_for_timeout(500)
            flat = pg.evaluate(_LAYERS_NOTES)
            if flat and any(v["setup"] for v in flat.values()):
                break
        assert pg.evaluate(_PRESS, '[data-homes-look] > button:last-child'), "no 3D button"
        pg.wait_for_timeout(6000)
        if not pg.evaluate(_PRESS, '[data-home="layers"]') or not pg.evaluate(_LAYERS_NOTES):
            pg.evaluate(_PRESS, '[data-home="layers"]')
        pg.wait_for_timeout(1500)
        d3 = pg.evaluate(_LAYERS_NOTES)
        assert flat and d3
        only3d = [k for k, v in flat.items() if v["in3d"] and k in d3]
        said_flat = {k: flat[k]["setup"] for k in only3d}
        said_3d = {k: d3[k]["setup"] for k in only3d}
        assert any(said_3d.values()), ("the demo's 3D says nothing is missing: nothing to compare", said_3d)
        assert said_flat == said_3d, (said_flat, said_3d)
        assert not errors, errors
    finally:
        ctx.close()


_FOCUS = r"""() => { let a = document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement;
  if (!a || !a.closest) return null;
  const g = a.closest('[data-homes-rail]') ? 'rail' : a.closest('[data-homes-panel]') ? 'panel' : a.closest('[data-homes-edge]') ? 'edge'
    : a.closest('[data-homes-foot]') ? 'foot' : a.closest('.lv-homes-menu') ? 'menu' : a.closest('.lv-mapcard') ? 'map' : 'page';
  return [g, a.getAttribute('data-home') || a.getAttribute('data-line') || (a.textContent || '').trim().slice(0, 24)]; }"""


def test_the_keyboard_goes_rail_panel_map_column_and_escape_gives_back_the_rail_button(gfx_demo):
    """Review C-8: Tab follows the order things stand (the rail, an open panel, the map, the edge's column), and Escape
    puts the open panel away and gives the keyboard back the rail button that opened it."""
    ctx = gfx_demo.browser.new_context(viewport={"width": 1600, "height": 900}, locale="en-US")
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append("pageerror " + str(e)[:300]))
    try:
        pg.goto(gfx_demo.base + "index.html?page=atlas&layout=homes")
        pg.wait_for_selector("html[data-demo-ready]", timeout=30000)
        pg.wait_for_timeout(4000)
        pg.evaluate("() => { " + _DEEP + " all.find(n => n.getAttribute && n.getAttribute('data-home') === 'layers').focus(); }")
        seen = [pg.evaluate(_FOCUS)]
        for _ in range(40):
            pg.keyboard.press("Tab")
            seen.append(pg.evaluate(_FOCUS))
            if seen[-1] is None or seen[-1][0] == "page":
                break
        groups = [g for g, _w in seen if g]
        order = [g for i, g in enumerate(groups) if i == 0 or g != groups[i - 1]]
        assert order[:3] == ["rail", "map", "edge"], seen
        assert "rail" not in groups[groups.index("map"):], seen          # the rail never comes after the map
        # Back again, from the page after the card: the edge's column, the map, the rail, then the page before it.
        back = []
        for _ in range(40):
            pg.keyboard.press("Shift+Tab")
            back.append(pg.evaluate(_FOCUS))
            if back[-1] is None or (back[-1][0] == "page" and len(back) > 1):
                break
        bg = [g for g, _w in back if g]
        border = [g for i, g in enumerate(bg) if i == 0 or g != bg[i - 1]]
        assert border == ["edge", "map", "rail", "page"], back
        # A panel opened from its rail button comes right after the rail; Escape closes it and gives the button back.
        pg.evaluate("() => { " + _DEEP + " all.find(n => n.getAttribute && n.getAttribute('data-home') === 'layers').focus(); }")
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(500)
        rail_left = []
        for _ in range(6):
            pg.keyboard.press("Tab")
            rail_left.append(pg.evaluate(_FOCUS))
            if rail_left[-1][0] != "rail":
                break
        assert rail_left[-1][0] == "panel", rail_left
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
        assert not pg.evaluate("() => { " + _DEEP + " return all.some(n => n.getAttribute && n.getAttribute('data-homes-panel')); }"), "Escape left the panel open"
        assert pg.evaluate(_FOCUS) == ["rail", "layers"], pg.evaluate(_FOCUS)
        assert not errors, errors
    finally:
        ctx.close()


_EMERG_HELD = "(cls) => { " + _DEEP + r""" const b = all.find(n => n.classList && n.classList.contains(cls)); if (!b) return false;
  window.__psOldAnchor = b.closest('.lv-emerg-anchor'); b.focus(); return true; }"""
_EMERG_NOW = r"""(cls) => { let a = document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement;
  return { rebuilt: !window.__psOldAnchor.isConnected, held: !!(a && a.classList && a.classList.contains(cls) && a.isConnected) }; }"""


def test_the_poll_building_the_alarm_button_again_keeps_the_keyboard_on_it(gfx_demo):
    """The flake behind the keyboard case above: the poll builds the alarm and emergency button again (lights_panel.js
    _emergencyOverlay, every render), and a keyboard on its ring or its centre fell to the page, so the next Shift+Tab
    left the map without the rail. The same control is focused again in the new button, in every layout."""
    ctx = gfx_demo.browser.new_context(viewport={"width": 1600, "height": 900}, locale="en-US")
    pg = ctx.new_page()
    try:
        for query in ("index.html?page=atlas&layout=homes", "index.html?page=atlas"):
            pg.goto(gfx_demo.base + query)
            pg.wait_for_selector("html[data-demo-ready]", timeout=30000)
            for cls in ("lv-emerg-ring", "lv-emerg-btn"):
                assert pg.evaluate(_EMERG_HELD, cls), (query, cls, "no alarm button in the demo")
                pg.wait_for_function("() => window.__psOldAnchor && !window.__psOldAnchor.isConnected", timeout=20000)   # a poll built it again
                assert pg.evaluate(_EMERG_NOW, cls) == {"rebuilt": True, "held": True}, (query, cls)
    finally:
        ctx.close()


_LOADED_LA ="() => performance.getEntriesByType('resource').some(e => /\\/views\\/live_aboard\\.js/.test(e.name))"
_LOOK_3D = "() => { " + _DEEP + r""" const b = all.find(n => n.matches && n.matches('[data-homes-look] > button:last-child'));
  const box = b && b.closest('.lv-homes-box'); return b ? { disabled: b.getAttribute('aria-disabled'), pressed: b.getAttribute('aria-pressed'),
  why: !!(box && box.querySelector('.lv-homes-why')) } : null; }"""


def test_the_3d_code_comes_for_the_layers_notes_only_and_a_failed_download_is_quiet(gfx_demo):
    """Review B3: This screen alone downloads nothing of 3D; the Layers panel on the flat map does (its 3D-only lines'
    notes), and a download that fails for them records no 3D failure: the 3D button stays as it was, and a press on it
    downloads again and shows 3D."""
    ctx = gfx_demo.browser.new_context(viewport={"width": 1600, "height": 900}, locale="en-US")
    pg = ctx.new_page()
    try:
        pg.goto(gfx_demo.base + "index.html?page=atlas&layout=homes")
        pg.wait_for_selector("html[data-demo-ready]", timeout=30000)
        pg.wait_for_timeout(3000)
        assert pg.evaluate(_PRESS, '[data-home="screen"]')
        pg.wait_for_timeout(4000)
        assert not pg.evaluate(_LOADED_LA), "This screen downloaded the 3D code"
        blocked: list[str] = []
        pg.route("**/views/live_aboard.js*", lambda route: (blocked.append(route.request.url), route.abort()))
        assert pg.evaluate(_PRESS, '[data-home="layers"]')
        pg.wait_for_timeout(4000)
        assert blocked, "Layers asked for nothing"
        look = pg.evaluate(_LOOK_3D)
        assert look and look["disabled"] is None and not look["why"], ("a failed download for the notes greyed 3D", look)
        assert pg.evaluate(_LAYERS_NOTES), "Layers shows its lines"
        pg.unroute("**/views/live_aboard.js*")
        pg.keyboard.press("Escape")
        assert pg.evaluate(_PRESS, '[data-homes-look] > button:last-child')
        for _ in range(30):
            pg.wait_for_timeout(500)
            look = pg.evaluate(_LOOK_3D)
            if look and look["pressed"] == "true" and pg.evaluate(_LOADED_LA):
                break
        assert look and look["pressed"] == "true" and look["disabled"] is None, ("3D did not come after the quiet failure", look)
    finally:
        ctx.close()


_FOCUS_LINE = r"""() => { let a = document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement;
  const r = a && a.closest ? a.closest('[data-line]') : null; return r ? [r.getAttribute('data-line'), a.tagName, a.getAttribute('aria-checked')] : (a ? [null, a.tagName] : null); }"""


def test_a_redrawn_panel_gives_the_keyboard_back_the_same_control(gfx_demo):
    """Review B5: a panel drawn again (a tick by Space, a set, a poll) puts the focus back on the same control, by what it
    is, not where it stood: rows that come or go above it (My own appearing) do not move it to another."""
    ctx = gfx_demo.browser.new_context(viewport={"width": 1600, "height": 900}, locale="en-US")
    pg = ctx.new_page()
    try:
        pg.goto(gfx_demo.base + "index.html?page=atlas&layout=homes")
        pg.wait_for_selector("html[data-demo-ready]", timeout=30000)
        pg.wait_for_timeout(3000)
        assert pg.evaluate(_PRESS, '[data-home="layers"]')
        pg.wait_for_timeout(1500)
        pg.evaluate("() => { " + _DEEP + " const r = all.find(n => n.getAttribute && n.getAttribute('data-line') === 'room_names'); (r.querySelector('[role=checkbox]') || r.querySelector('button')).focus(); }")
        first = pg.evaluate(_FOCUS_LINE)
        got = []
        for _ in range(3):                                      # unticked: My own comes above it; ticked again: it goes
            pg.keyboard.press("Space")
            pg.wait_for_timeout(600)
            got.append(pg.evaluate(_FOCUS_LINE))
        assert first and first[0] == "room_names", first
        assert all(g and g[0] == "room_names" for g in got), (first, got)
        assert [g[2] for g in got] != [got[0][2]] * 3, ("the tick did not change", got)
    finally:
        ctx.close()
