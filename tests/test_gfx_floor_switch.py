# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A floor switch on the sidebar builds no GPU program it already had.

Graphics review 2026-12-05, item 7 ("floor switch without a freeze", beta G5; audit 11, F2): going
between All and one floor with Explode on (the sidebar's default) rebuilds the house, and every rebuild
let go of the old house's materials before the new one was drawn, so three.js deleted their GPU
programs and the new house compiled the same ones again: 12 a switch on the owner's house, a freeze of
up to half a second. Now what a rebuild throws away is let go only once the new house is drawn, and its
materials one rebuild later (views/live_aboard.js retire / letGo; the motion, marks and weather layers
hand theirs over the same way).

In a real browser (tools/live_aboard_harness, the fixture house as the sidebar shows it, on High): one
floor, then All, once to warm up (a program the view had never needed, the roof's, is built the first
time it shows), then again: no program is linked, and the view still draws. The suite's CI has no
browser, so this runs on a developer's machine.
"""

from __future__ import annotations

import time

from tests.gfx_browser import gfx, gfx_browser  # noqa: F401  (the shared browser fixtures)

QUERY = "quality=high&sky=sunny&smoke=0&fans=0&maponly=1"
COUNT = """() => { const R = window.__gfx.R, gl = R.getContext(); window.__links = 0;
  if (gl.__counted) return; gl.__counted = true;
  const link = gl.linkProgram.bind(gl); gl.linkProgram = (p) => { window.__links++; link(p); }; }"""
PRESS = """(t) => { const b = [...document.querySelectorAll('button')].find(b => b.offsetParent && b.textContent.trim() === t);
  if (b) b.click(); return !!b; }"""


def _switch(G, pg, label: str) -> None:
    assert pg.evaluate(PRESS, label), f"no {label} button on the view's floor stepper"
    time.sleep(0.3)
    G.settle(pg)


def test_a_floor_switch_builds_no_program_it_had(gfx):
    G = gfx.G
    pg, errors = gfx.open_3d(QUERY, want="high")
    try:
        G.quiet(pg)
        G.settle(pg)
        pg.evaluate(COUNT)
        work0 = G.state(pg, "return s._state().work || null;")
        for label in ("▼", "All"):                     # the warm-up round
            _switch(G, pg, label)
        warm = pg.evaluate("() => window.__links")
        pg.evaluate("() => { window.__links = 0; }")
        frames = G.state(pg, "return s._state().frames;")
        for label in ("▼", "All", "▼", "All"):
            _switch(G, pg, label)
        links = pg.evaluate("() => window.__links")
        st = G.state(pg, "const t = s._state(); return {frames: t.frames, failed: t.failed || null, work: t.work || null};")
        assert st["frames"] > frames and not st["failed"], st
        if work0 and st["work"]:
            assert st["work"]["shells"] >= work0["shells"] + 4, f"the switches rebuilt nothing, so this proves nothing: {work0} -> {st['work']}"
        assert links == 0, f"{links} GPU programs linked again over two switches after the first ({warm} in it)"
        assert not errors, errors
    finally:
        pg.context.close()
