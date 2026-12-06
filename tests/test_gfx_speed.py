# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The speed check: idle pages stay idle, listeners don't pile up, reduce motion is still.

Graphics review 2026-12-05, stage 0, test 5 (90-proposal.md section 5), in a real browser on the public
demo built from this checkout (tools/demo: the real panel over a fake Home Assistant, a fictional
house; Chrome's own counters, so Chromium only). Its parts and what each gates:

  * idle under 10 ms of main-thread work a second on the Overview and the flat Atlas: item 2 (beta
    G2, looping SVG animations moved from SMIL to CSS). Both fail today (SMIL runs on the main thread
    every frame: the reviewers measured 15-77 %), so each is a strict xfail naming G2;
  * the listeners on window and document don't grow over a tour of the pages: item 12 (beta G8,
    pages that run for weeks). Pure Live adds two window listeners per visit today (its cleanup in
    views/purelive.js never runs), so it is a strict xfail naming G8;
  * no endless animation under prefers-reduced-motion on the Overview, the flat Atlas and Pure Live:
    item 10 (decision D2; the 2D part ships with G2, Pure Live's with G6). All three fail today, so
    each is a strict xfail naming D2;
  * each animation G2 moves to CSS runs on the compositor (settles the reviewers' split over the lamp
    pools and air bars): MOVED is empty until G2 adds its keyframes, so that check skips naming G2;
    the trace that decides it (gfx_harness.trace_animations) is held now on a page of its own.

The busy figure is the quietest of three 3-second windows, so another program's burst on a shared
machine doesn't count against a page. The suite's CI has no browser, so this runs on a developer's machine.
"""

from __future__ import annotations

import pytest

from tests.gfx_browser import gfx_demo  # noqa: F401  (the shared browser fixture, with the demo built)

IDLE_MS = 10            # ms of main-thread work per second, at most, with nothing changing
PAGES = {"overview": "page=panel&view=overview", "atlas_flat": "page=atlas", "purelive": "page=panel&view=purelive"}
TOUR = ["Live Tracker", "Follow", "Mapping", "Training", "Traceback", "Health", "Overview"]
# The CSS animations G2 moves off SMIL, by page (their keyframe names), each to run on the compositor.
MOVED: dict[str, list[str]] = {"overview": [], "atlas_flat": []}


@pytest.mark.parametrize("page", [
    pytest.param("overview", marks=pytest.mark.xfail(strict=True, reason="G2 (item 2): the Overview's radio blink (a radio in active scan, views/overview.js) is SMIL, on the main thread every frame")),
    pytest.param("atlas_flat", marks=pytest.mark.xfail(strict=True, reason="G2 (item 2): the flat Atlas's lamp pools breathe in SMIL (views/iso_lights.js), on the main thread every frame")),
])
def test_an_idle_page_stays_idle(gfx_demo, page):
    G = gfx_demo.G
    pg, errors = G.open_demo(gfx_demo.browser, gfx_demo.base, PAGES[page])
    try:
        pg.wait_for_timeout(5000)                 # drawn, its first poll in
        busy = G.busy_ms_per_s(pg)
        assert not errors, errors
        assert busy < IDLE_MS, f"{page}: {busy} ms of main-thread work a second with nothing changing (at most {IDLE_MS}); endless: {G.endless_animations(pg)}"
    finally:
        pg.context.close()


@pytest.mark.xfail(strict=True, reason="G8 (item 12, pages that run for weeks): Pure Live adds two window listeners per visit "
                                       "(its cleanup never runs: render() drops the old container without preactRender(null, old))")
def test_listeners_do_not_grow_over_a_tour(gfx_demo):
    G = gfx_demo.G
    pg, errors = G.open_demo(gfx_demo.browser, gfx_demo.base, PAGES["overview"], init=G.LISTENERS)
    try:
        pg.wait_for_timeout(3000)
        rounds = []
        for _ in range(3):
            for label in TOUR:
                G.nav(pg, label)
                pg.wait_for_timeout(1200)
            rounds.append(G.listeners(pg))
        assert not errors, errors
        grew = {k: [r["by"].get(k, 0) for r in rounds] for k in set().union(*(r["by"] for r in rounds))
                if len({r["by"].get(k, 0) for r in rounds[1:]} | {rounds[0]["by"].get(k, 0)}) > 1}
        assert rounds[2]["total"] == rounds[0]["total"], f"listeners on window and document after each tour {[r['total'] for r in rounds]}: {grew}"
    finally:
        pg.context.close()


@pytest.mark.parametrize("page", [
    pytest.param("overview", marks=pytest.mark.xfail(strict=True, reason="D2 (item 10; the 2D part ships with G2): the Overview's radio blink ignores reduce motion")),
    pytest.param("atlas_flat", marks=pytest.mark.xfail(strict=True, reason="D2 (item 10; the 2D part ships with G2): the flat Atlas's lamp pools ignore reduce motion")),
    pytest.param("purelive", marks=pytest.mark.xfail(strict=True, reason="D2 (item 10; Pure Live's part ships with G6): its sonar rings and the map's radio blink ignore reduce motion")),
])
def test_no_endless_animation_under_reduce_motion(gfx_demo, page):
    G = gfx_demo.G
    pg, errors = G.open_demo(gfx_demo.browser, gfx_demo.base, PAGES[page], reduced_motion="reduce")
    try:
        pg.wait_for_timeout(4000)
        endless = G.endless_animations(pg)
        assert not errors, errors
        assert not endless["smil"] and not endless["css"], f"{page} under prefers-reduced-motion: reduce still loops {endless}"
    finally:
        pg.context.close()


def test_the_compositor_check_tells_the_compositor_from_the_main_thread(gfx_demo):
    """The trace the moved-animation check reads: an opacity fade runs on the compositor, a width
    animation on the main thread (the same split the reviewers measured: 84 against 0.7 ms a second)."""
    G, browser = gfx_demo.G, gfx_demo.browser
    pg = browser.new_page()
    try:
        page = """<!doctype html><style>@keyframes gfxfade { to { opacity: .2 } } @keyframes gfxwide { to { width: 90px } }
          #a { width: 40px; height: 40px; background: #2d6a4f; animation: gfxfade 1s linear infinite }
          #b { width: 10px; height: 40px; background: #2d6a4f; animation: gfxwide 1s linear infinite }</style><div id=a></div><div id=b></div>"""
        found = {a["name"]: a for a in G.trace_animations(browser, pg, lambda: (pg.set_content(page), pg.wait_for_timeout(1200)))}
        assert found["gfxfade"]["composited"], found
        assert not found["gfxwide"]["composited"] and found["gfxwide"]["why"] == ["width"], found
    finally:
        pg.close()


@pytest.mark.parametrize("page", ["overview", "atlas_flat"])
def test_each_moved_animation_runs_on_the_compositor(gfx_demo, page):
    if not MOVED[page]:
        pytest.skip("G2 (item 2) has moved no SMIL loop to CSS yet: it lists its keyframes in MOVED, and this checks each runs on the compositor")
    G, browser = gfx_demo.G, gfx_demo.browser
    ctx = browser.new_context(viewport={"width": 1600, "height": 900}, locale="en-US")
    pg = ctx.new_page()
    try:
        anims = G.trace_animations(browser, pg, lambda: (pg.goto(gfx_demo.base + "index.html?" + PAGES[page]),
                                                         pg.wait_for_selector("html[data-demo-ready]", timeout=30000),
                                                         pg.wait_for_timeout(5000)))
        seen = {a["name"] for a in anims}
        off = [a for a in anims if a["name"] in MOVED[page] and not a["composited"]]
        assert not off, f"{page}: moved animations on the main thread: {off}"
        assert set(MOVED[page]) <= seen, f"{page}: {sorted(set(MOVED[page]) - seen)} never ran (seen: {sorted(seen)})"
    finally:
        ctx.close()
