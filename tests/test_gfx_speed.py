# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The speed check: idle pages stay idle, listeners don't pile up, reduce motion is still.

Graphics review 2026-12-05, stage 0, test 5 (90-proposal.md section 5), in a real browser on the public
demo built from this checkout (tools/demo: the real panel over a fake Home Assistant, a fictional
house; Chrome's own counters, so Chromium only). Its parts and what each gates:

  * idle under 10 ms of main-thread work a second on the Overview and the flat Atlas: item 2 (beta
    G2, looping SVG animations moved from SMIL to CSS, which the compositor runs; as SMIL they ran on
    the main thread every frame: 66 and 143 ms a second on the demo before G2, 9 and 2 after);
  * the listeners on window and document don't grow over a tour of the pages: item 12 (beta G8,
    pages that run for weeks). Pure Live adds two window listeners per visit today (its cleanup in
    views/purelive.js never runs), so it is a strict xfail naming G8;
  * no endless animation under prefers-reduced-motion on the Overview, the flat Atlas, Pure Live and
    the 3D Atlas (the harness page, the fixture house as it is): neither SMIL nor CSS loops nor a
    requestAnimationFrame loop (three.js's frames, a canvas; gfx_harness.RAF): item 10 (decision D2;
    the 2D part shipped with G2, Pure Live's and the 3D part ship with G6, so those two are strict
    xfails naming D2);
  * each animation G2 moved to CSS runs on the compositor (settles the reviewers' split over the lamp
    pools and air bars): MOVED names the keyframes each demo page runs (the Overview's active radios
    blink, the flat Atlas's lamps pool); the trace that decides it (gfx_harness.trace_animations) is
    held on a page of its own, as is the listener count (gfx_harness.LISTENERS).

  * polls that redo no work (items 3 and 8, beta G3): under the 3D Atlas the hidden flat map is not
    drawn (its stage untouched, its SMIL paused) and is drawn as it is now when the Map button brings it
    back; a flat wall's poll does not search its fit again (atlas_fit.bestLayout, 30-55 ms a poll).

The busy figure is the quietest of three 3-second windows, so another program's burst on a shared
machine doesn't count against a page. The suite's CI has no browser, so this runs on a developer's machine.
"""

from __future__ import annotations

import pytest

from tests.gfx_browser import gfx, gfx_browser, gfx_demo  # noqa: F401  (the shared browser fixtures: the harness page, the demo built)

IDLE_MS = 10            # ms of main-thread work per second, at most, with nothing changing
RAF_MAX = 5             # requestAnimationFrame callbacks a second, at most, at rest (the 2D pages run 0-2; a loop 60)
PAGES = {"overview": "page=panel&view=overview", "atlas_flat": "page=atlas", "purelive": "page=panel&view=purelive"}
TOUR = ["Live Tracker", "Follow", "Mapping", "Training", "Traceback", "Health", "Overview"]
# The CSS animations G2 moved off SMIL (styles.css), by page (their keyframe names, those the demo's page
# runs), each to run on the compositor.
MOVED: dict[str, list[str]] = {"overview": ["lv-loop-blink"], "atlas_flat": ["lv-loop-pool"]}


@pytest.mark.parametrize("page", ["overview", "atlas_flat"])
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
    "overview",
    "atlas_flat",
    pytest.param("purelive", marks=pytest.mark.xfail(strict=True, reason="D2 (item 10; Pure Live's part ships with G6): its sonar rings ignore reduce motion (the map's radio blink follows it since G2)")),
    pytest.param("atlas_3d", marks=pytest.mark.xfail(strict=True, reason="D2 (item 10; the 3D part ships with G6): the Den's ceiling fan still turns under "
                                                                        "reduce motion, so the 3D view draws every frame (60 a second)")),
])
def test_no_endless_animation_under_reduce_motion(request, page):
    if page == "atlas_3d":
        h = request.getfixturevalue("gfx")
        pg, errors = h.open_3d("quality=high&sky=sunny&smoke=0", reduced_motion="reduce", init=h.G.RAF)
    else:
        h = request.getfixturevalue("gfx_demo")
        pg, errors = h.G.open_demo(h.browser, h.base, PAGES[page], reduced_motion="reduce", init=h.G.RAF)
    G = h.G
    try:
        pg.wait_for_timeout(4000)
        endless, raf = G.endless_animations(pg), G.raf_per_s(pg)
        assert not errors, errors
        assert not endless["smil"] and not endless["css"] and raf <= RAF_MAX,             f"{page} under prefers-reduced-motion: reduce still loops {endless}, {raf} animation frames a second (at most {RAF_MAX})"
    finally:
        pg.context.close()


def test_the_listener_count_follows_remove_abort_and_once(gfx_demo):
    """The count the tour reads: a listener leaves it when removed, when its signal aborts and after a
    {once} listener has run, so a page that cleans up that way isn't counted as growing."""
    G = gfx_demo.G
    pg = gfx_demo.browser.new_page()
    try:
        pg.evaluate(G.LISTENERS)
        got = pg.evaluate("""() => { const n = () => window.__gfxListeners().total, out = [n()], f = () => {}, g = () => {}, ac = new AbortController();
          window.addEventListener('resize', f); window.addEventListener('resize', f); out.push(n());
          window.removeEventListener('resize', f); out.push(n());
          document.addEventListener('keydown', g, { signal: ac.signal }); out.push(n()); ac.abort(); out.push(n());
          window.addEventListener('gfxping', g, { once: true }); out.push(n()); window.dispatchEvent(new Event('gfxping')); out.push(n());
          return out; }""")
        assert got == [0, 1, 0, 1, 0, 1, 0], got
    finally:
        pg.close()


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


# The demo's Atlas stage, wherever its shadow roots put it (a page has one Atlas).
_STAGE = """() => { const roots = [document], walk = (r) => { for (const e of r.querySelectorAll('*')) if (e.shadowRoot) { roots.push(e.shadowRoot); walk(e.shadowRoot); } };
  walk(document); for (const r of roots) { const s = r.querySelector('.lv-stage'); if (s) return s; } return null; }"""


def test_the_flat_map_under_3d_is_not_drawn_until_it_shows(gfx_demo):
    """Item 3 (G3): while Live Aboard covers the stage, a poll draws nothing into the flat map under it and its
    SMIL is paused; the Map button shows it drawn as the house is now, its loops running."""
    G = gfx_demo.G
    pg, errors = G.open_demo(gfx_demo.browser, gfx_demo.base, "page=atlas3d")
    try:
        pg.wait_for_timeout(6000)
        st = pg.evaluate(f"""() => {{ const s = ({_STAGE})(); window.__gfxStage = s; window.__gfxMut = 0;
          if (s) new MutationObserver((ms) => {{ window.__gfxMut += ms.length; }}).observe(s, {{ subtree: true, childList: true, characterData: true }});
          const svg = s && s.querySelector('svg');
          return {{ stage: !!s, hidden: !!s && s.style.display === 'none', paused: !!svg && svg.animationsPaused() }}; }}""")
        if st["stage"] and not st["hidden"]:
            pytest.skip("Live Aboard did not start on this machine (the flat map shows)")
        cpu = G.cpu_ms(pg, 11000, ["buildIsoSVG", "drawStageSvg"])       # two polls at least
        mut = pg.evaluate("() => window.__gfxMut")
        assert st["paused"] and mut == 0 and cpu["buildIsoSVG"] == 0, f"the hidden flat map was drawn: {st}, {mut} changes, {cpu}"
        ok = pg.evaluate("""() => { const roots = [document], walk = (r) => { for (const e of r.querySelectorAll('*')) if (e.shadowRoot) { roots.push(e.shadowRoot); walk(e.shadowRoot); } };
          walk(document); for (const r of roots) for (const b of r.querySelectorAll('button')) if (b.textContent.trim() === 'Map') { b.click(); return true; } return false; }""")
        pg.wait_for_timeout(1500)
        back = pg.evaluate("""() => { const s = window.__gfxStage, svg = s.querySelector('svg');
          return { shown: s.style.display !== 'none', drawn: window.__gfxMut, paused: svg.animationsPaused(), markers: s.querySelectorAll('.lhex').length }; }""")
        assert not errors, errors
        assert ok and back["shown"] and back["drawn"] > 0 and not back["paused"] and back["markers"] > 0, back
    finally:
        pg.context.close()


def test_a_flat_wall_poll_does_not_search_its_fit_again(gfx_demo):
    """Item 8 (G3): the wall's fill check (lights_map checkFill) keeps its best arrangement for the frame, the gaps
    and the stage's size; a poll no longer runs atlas_fit.bestLayout's search (30-55 ms a poll before)."""
    G = gfx_demo.G
    ctx = gfx_demo.browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5, locale="en-US")
    pg = ctx.new_page()
    try:
        pg.goto(gfx_demo.base + "index.html?page=atlas&kiosk=1")
        pg.wait_for_selector("html[data-demo-ready]", timeout=30000)
        pg.wait_for_timeout(6000)
        cpu = G.cpu_ms(pg, 11000, ["bestLayout", "buildIsoSVG"])
        assert cpu["buildIsoSVG"] > 0, f"no poll drew the wall in 11 s: {cpu}"
        assert cpu["bestLayout"] == 0, f"a poll searched the wall's fit again: {cpu}"
    finally:
        ctx.close()
