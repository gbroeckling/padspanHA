# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Faster first open in a real browser (graphics review 2026-12-05, item 9; tests/test_first_open.py holds the code).

On the public demo built from this checkout (tools/demo: the real panel over a fake Home Assistant, a fictional
house), for the Overview, the flat Atlas and the 3D Atlas:
  * the page names its first screen's files (views/first_open.js) and each named file is fetched once: a preload
    at any other address than the import's (another stamp, another path) is a second fetch of the same file;
  * no PadSpan file is fetched twice, under any address;
  * the page draws with no error in the console; the Overview then opens Live Tracker the same way.
The suite's CI has no browser, so this runs on a developer's machine.
"""

from __future__ import annotations

import collections

import pytest

from tests.gfx_browser import gfx_browser, gfx_demo  # noqa: F401  (the shared browser fixtures: the demo built)

PAGES = {"overview": "page=panel&view=overview", "atlas_flat": "page=atlas", "atlas_3d": "page=atlas3d"}
DRAWN = {
    "overview": """() => { const a = window.__demo && window.__demo.app; const c = a && a.shadowRoot && a.shadowRoot.querySelector('#content');
        return !!(c && [...c.querySelectorAll('svg, canvas')].find(x => x.getBoundingClientRect().width > 300)); }""",
    "atlas_flat": """() => { const roots = [document]; for (let i = 0; i < roots.length; i++) for (const e of roots[i].querySelectorAll('*')) if (e.shadowRoot) roots.push(e.shadowRoot);
        return roots.slice(1).some(r => [...r.querySelectorAll('svg')].some(x => x.getBoundingClientRect().width > 300)); }""",
    # The first WebGL draw call (FIRST_GL, below): the 3D view's first frame.
    "atlas_3d": "() => !!window.__firstGL",
}
FIRST_GL = """(() => { for (const C of [window.WebGLRenderingContext, window.WebGL2RenderingContext]) { if (!C) continue;
  for (const f of ['drawElements', 'drawArrays']) { const o = C.prototype[f];
    C.prototype[f] = function (...a) { window.__firstGL = window.__firstGL || performance.now(); return o.apply(this, a); }; } } })();"""


@pytest.mark.parametrize("page", list(PAGES))
def test_first_open_fetches_each_file_once_and_draws_cleanly(gfx_demo, page):
    G = gfx_demo.G
    ctx = gfx_demo.browser.new_context(viewport={"width": 1280, "height": 720}, locale="en-US")
    ctx.add_init_script(script=FIRST_GL)
    pg = ctx.new_page()
    fetched: list[str] = []
    errors: list[str] = []
    pg.on("request", lambda r: fetched.append(r.url))
    pg.on("pageerror", lambda e: errors.append("pageerror " + str(e)[:300]))
    pg.on("console", lambda m: errors.append(m.type + ": " + m.text[:300]) if m.type == "error" else None)
    try:
        pg.goto(gfx_demo.base + "index.html?" + PAGES[page])
        pg.wait_for_selector("html[data-demo-ready]", timeout=30000)
        try:
            pg.wait_for_function(DRAWN[page], timeout=40000)
        except Exception:                                                  # noqa: BLE001 — said below
            if page == "atlas_3d":
                pytest.skip("no 3D frame on this machine (no WebGL, or a GPU the view finds too slow)")
            raise AssertionError(f"{page}: nothing drawn in 40 s; errors {errors}")
        pg.wait_for_timeout(3000)                     # the later views, after the first draw
        own = [u for u in fetched if "/padspan_ha_static/padspan-ha/" in u and u.split("?")[0].endswith(".js")]
        named = pg.evaluate("() => [...document.querySelectorAll('link[rel=modulepreload]')].map(l => l.href)")
        assert named, f"{page}: no file named up front"
        twice = {u: n for u, n in collections.Counter(u.split("?")[0] for u in own).items() if n > 1}
        assert not twice, f"{page}: {len(twice)} files fetched more than once, e.g. {list(twice)[:3]}"
        missed = [u for u in named if u not in own]
        assert not missed, f"{page}: named up front at an address no import asked for (fetched twice or for nothing): {missed[:5]}"
        if page == "overview":
            G.nav(pg, "Live Tracker")
            pg.wait_for_timeout(2500)
        assert not errors, f"{page}: {errors}"
    finally:
        ctx.close()
