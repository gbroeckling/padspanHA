# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Pages that keep working after they are left (graphics review 2026-12-05, items 11 and 12, and D3).

- Traceback left any way but the menu (the status dot to Health, Locate, a link, a view's own link) kept playing into
  its detached map and, back on Traceback, held the screen on the view before it: its hold is let go wherever another
  view is drawn (panel.js _viewDrawn, traceback.js leave), and it holds the screen against the poll only.
- Health's RSSI capture card asked document.body.contains(card), false inside the panel's shadow root: it never updated.

Run through the real views under node (tests/js/dom_shim.mjs, tests/js/traceback_harness.mjs). Skipped without node.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_HARNESS = _ROOT / "tests" / "js" / "traceback_harness.mjs"
_SHIM = _ROOT / "tests" / "js" / "dom_shim.mjs"
_NODE = shutil.which("node")

needs_node = pytest.mark.skipif(_NODE is None, reason="node is not installed")


def _src(rel: str) -> str:
    return (_WWW / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


def _method(src: str, head: str) -> str:
    i = src.index(f"\n  {head}{{")
    return src[i:src.index("\n  }\n", i)]


def _node(script: str) -> dict:
    res = subprocess.run([_NODE, "--input-type=module", "-e", script + "\nconsole.log(JSON.stringify(out));\n"],
                         capture_output=True, text=True, encoding="utf-8", timeout=90, cwd=str(_ROOT))
    assert res.returncode == 0, f"node failed:\n{res.stderr[-3000:]}"
    return json.loads(res.stdout.strip().splitlines()[-1])


_TB_PRELUDE = """
import { pathToFileURL } from 'node:url';
import { readFileSync } from 'node:fs';
const H = await import(pathToFileURL(%(harness)s).href);
const out = {};
const settle = async () => { for (let i = 0; i < 6; i++) { await H.flush(); await new Promise(r => globalThis._realSetTimeout(r, 5)); } };
const all = (n, acc = []) => { for (const c of n.children || []) { acc.push(c); all(c, acc); } return acc; };
const PANEL = readFileSync(%(panel)s, "utf-8").replace(/\\r\\n/g, "\\n");
const method = (head) => { const i = PANEL.indexOf("\\n  " + head + "{"); return PANEL.slice(i, PANEL.indexOf("\\n  }\\n", i)).slice(head.length + 4); };
const frames = Array.from({ length: 40 }, (_, i) => ({ ts: 1000 + i, o: [{ k: "a", r: "Kitchen", x_m: 1 + i / 10, y_m: 1, f: "main" }] }));
const wsCall = (t) => t === "padspan_ha/traceback_get" ? { frames, range: { start: 1000, end: 1040, count: 40 } }
  : t === "padspan_ha/traceback_objects" ? { objects: [] } : { days: [], dwell: {}, entries: {}, occupancy: {}, objects: {} };
""" % {"harness": json.dumps(str(_HARNESS)), "panel": json.dumps(str(_WWW / "panel.js"))}


@needs_node
def test_traceback_lets_go_when_another_view_is_drawn():
    """Left by the status dot (Health), Locate (Overview), a ?follow= link or a view's own link, Traceback kept
    playing into its detached map (about 17 % of the main thread) and kept its hold: back on Traceback, every render
    was refused and the page kept the view before it. Each of those ways sets state.view and renders; the panel's one
    place that sees a view drawn after another (_viewDrawn, first thing in _renderCurrentView) now calls Traceback's
    leave(), whatever changed the view."""
    out = _node(_TB_PRELUDE + """
const { ctx } = H.makeCtx({ wsCall });
const outer = H.TB.render(ctx);
await settle();
const tb = ctx.state._traceback;
all(outer).find(n => n.title === "Play").click();
out.playing = tb.playing === true && tb.active === true && !!tb._animTimer;
const asked = tb._animTimer;
// The panel: Traceback was the view last drawn; something set another view and drew it.
const panel = { state: ctx.state, _visitView: "traceback" };
const viewDrawn = new Function("VIEWS", method("_viewDrawn()")).bind(panel, { traceback: H.TB });
ctx.state.view = "health";
viewDrawn();
out.stopped = tb.playing === false && tb._animTimer === null;
out.cancelled = H.rafQueue[asked - 1] === null;
out.released = tb.active === false;
out.visit = panel._visitView === "health";
// Ticks already queued end themselves.
const f0 = tb.frameIdx;
for (const f of H.rafQueue.splice(0).filter(Boolean)) f(performance.now() + 60000);
out.noTick = tb.frameIdx === f0;
""")
    assert out == {"playing": True, "stopped": True, "cancelled": True, "released": True, "visit": True,
                   "noTick": True}, out


def test_traceback_holds_the_screen_against_the_poll_only():
    """The guard read only "active and on Traceback": a user's render (the menu, a tap, a link) was refused too."""
    panel = _src("panel.js")
    render = _method(panel, "_renderCurrentView(fromPoll)")
    assert 'if(fromPoll && this.state._traceback?.active && this.state.view === "traceback") return;' in render
    assert not re.search(r"if\(\s*this\.state\._traceback\?\.active", render)
    # Every view change is seen where it is drawn, before any guard can return.
    assert render.index("this._viewDrawn();") < render.index("_traceback?.active")
    # No per-exit copies left: the menu's _leaveView no longer reaches into Traceback's state.
    assert "_traceback" not in _method(panel, "_leaveView(id)")


def test_traceback_playback_is_cancelled_as_an_animation_frame():
    """_switchView stopped Traceback's playback with clearInterval on a requestAnimationFrame id."""
    panel = _src("panel.js")
    tb = _src("views/traceback.js")
    assert not re.search(r"clearInterval\([^)]*_animTimer", panel + tb)
    assert "cancelAnimationFrame(tb._animTimer)" in tb[tb.index("function _endPlayback(tb)"):tb.index("export function leave(")]


_HEALTH = """
import { pathToFileURL } from 'node:url';
const { install, flush } = await import(pathToFileURL(%(shim)s).href);
install(globalThis);
const out = {};
const ticks = [], cleared = [];
globalThis.setInterval = (fn, ms) => { ticks.push({ fn, ms }); return ticks.length; };
globalThis.clearInterval = (id) => { cleared.push(id); };
const el = (tag, attrs = {}, children = []) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v; else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of Array.isArray(children) ? children : [children]) {
    if (c !== null && c !== undefined && c !== false) n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
};
const noop = () => {};
const loose = (o) => new Proxy(o, { get: (t, k) => (k in t ? t[k] : noop) });
const asked = [];
const ctx = {
  hass: { states: {}, user: { is_admin: true } },
  state: { view: "health", dataMode: "live", timing: {}, settings: { rssi_capture_enabled: true }, model: { floors: [], areas: [] },
           maps: { list: [] }, live: { snapshot: { rooms: [{ name: "Kitchen" }], objects: { list: [] }, ble: { radios: [] } } } },
  helpers: loose({ el, esc: (s) => String(s ?? ""), helpBtn: () => el("button", {}, "?"), radioShortId: (s) => s, errorText: String }),
  actions: loose({ wsCall: async () => ({}), callWS: async (m) => { asked.push(m.type);
    return m.type === "padspan_ha/capture_status" ? { recording: true, ends_ts: Date.now() / 1000 + 60, frames: 3, objects: 1, bytes: 10 }
      : m.type === "padspan_ha/capture_list" ? { sessions: [] }
      : m.type === "padspan_ha/fabric_health" ? { summary: { healthy: true, passed: 0, failed: 0, total: 0 }, checks: [], scanners: [] } : {}; } }),
  toast: noop,
};
const settle = async () => { for (let i = 0; i < 6; i++) { await flush(); await new Promise(r => globalThis._realSetTimeout(r, 5)); } };
const H = await import(pathToFileURL(%(health)s).href);
// Drawn as the panel draws it: inside a shadow root, never under document.body.
const root = H.render(ctx);
await settle();
const all = (n, acc = []) => { for (const c of n.children || []) { acc.push(c); all(c, acc); } return acc; };
const status = () => all(root).find(n => /^(Recording|Not recording|…)/.test(String(n.textContent || "")) && !(n.children || []).length);
const reads = () => asked.filter(t => t === "padspan_ha/capture_status").length;
out.firstRead = reads();
out.status = String(status() && status().textContent).slice(0, 9);
const capture = ticks.filter(x => x.ms === 5000);
out.ticking = capture.length === 1;
const id = ticks.indexOf(capture[0]) + 1, tick = capture[0].fn;
await tick(); await settle();
out.tickRead = reads();
// Left: the card is no longer on the page. The tick ends its timer and asks nothing.
const card = status().parentNode;
card.isConnected = false;
await tick(); await settle();
out.afterLeave = reads();
out.cleared = cleared.includes(id);
""" % {"shim": json.dumps(str(_SHIM)), "health": json.dumps(str(_WWW / "views" / "health.js"))}


@needs_node
def test_the_rssi_capture_card_updates_inside_the_panel():
    """The card asked document.body.contains(card) on its first read, false inside the panel's shadow root: the status
    stayed "…", Mark room stayed disabled, and the 5 s timer ended itself on its first tick."""
    out = _node(_HEALTH)
    assert out == {"firstRead": 1, "status": "Recording", "ticking": True, "tickRead": 2, "afterLeave": 2,
                   "cleared": True}, out
    assert "document.body.contains(card))" not in _src("views/health.js")


@needs_node
def test_endless_animations_are_the_running_infinite_ones():
    """What Traceback holds and Training rests (iso_motion.js endlessAnimations): a running animation with infinite
    iterations; never a finite one (a glide, a one-shot entrance), nor one already paused or finished."""
    out = _node("""
import { pathToFileURL } from 'node:url';
const M = await import(pathToFileURL(%s).href);
const a = (name, iterations, playState = "running") => ({ name, playState, effect: { getTiming: () => ({ iterations }) } });
let asked = null;
const root = { getAnimations: (o) => { asked = o; return [a("ring", Infinity), a("glide", 1), a("held", Infinity, "paused"),
  a("done", 3, "finished"), a("pulse", Infinity), { name: "bare", playState: "running" }]; } };
const out = { got: M.endlessAnimations(root).map(x => x.name), subtree: !!(asked && asked.subtree),
  none: M.endlessAnimations({}).length + M.endlessAnimations(null).length };
""" % json.dumps(str(_WWW / "views" / "iso_motion.js")))
    assert out == {"got": ["ring", "pulse"], "subtree": True, "none": 0}, out


# ── Traceback holds still while paused (graphics review 2026-12-05, D3, the owner's pick) ──────────────────────────
# In a real browser on the public demo built from this checkout (tests/gfx_browser.py; skipped without Playwright and
# Chrome, as in CI). The demo's fake Home Assistant keeps no history, so the page is handed a short one: three
# people walking between the house's rooms, placed in metres (the sample house has no metre gauge of its own).
from tests.gfx_browser import gfx_browser, gfx_demo  # noqa: E402,F401  (the shared browser fixtures)

_TB_HISTORY = """() => {
  const app = window.__demo.app, m = app.state.model || {}, now = Date.now() / 1000;
  if (!m.world_gauge) m.world_gauge = { m_per_unit: 0.02 };
  const spots = Object.entries(m.room_geometry_m || {}).filter(([, g]) => g && g.floor_id && (g.points_m || []).length)
    .map(([r, g]) => ({ r, f: g.floor_id, x: g.points_m.reduce((a, p) => a + p[0], 0) / g.points_m.length,
                        y: g.points_m.reduce((a, p) => a + p[1], 0) / g.points_m.length })).slice(0, 4);
  const frames = Array.from({ length: 120 }, (_, i) => ({ ts: now - 600 + i * 5, o: [0, 1, 2].map(k => {
    const a = spots[(k + Math.floor(i / 30)) % spots.length], b = spots[(k + Math.floor(i / 30) + 1) % spots.length], u = (i % 30) / 30;
    return { k: "demo:walker" + k, n: "Walker " + k, r: (u < 0.5 ? a : b).r, f: a.f, x_m: a.x + (b.x - a.x) * u, y_m: a.y + (b.y - a.y) * u };
  }) }));
  const own = app._callWS.bind(app);
  app._callWS = (p) => p.type === "padspan_ha/traceback_get" ? Promise.resolve({ frames, matched: frames.length, range: { start: frames[0].ts, end: now, count: frames.length } })
    : p.type === "padspan_ha/traceback_objects" ? Promise.resolve({ objects: [], range: { start: frames[0].ts, end: now, count: frames.length } })
    : p.type === "padspan_ha/model_get" ? own(p).then(r => ({ world_gauge: { m_per_unit: 0.02 }, ...r })) : own(p);
  return spots.length;
}"""

# A button by its title (Play, Pause), else by the start of its words.
_TB_PRESS = """(t) => { const all = [...window.__demo.app.shadowRoot.querySelectorAll('button')];
  const b = all.find(b => b.title === t) || all.find(b => b.textContent.trim().startsWith(t));
  if (b) b.click(); return !!b; }"""


# Traceback's map: the card (views/traceback.js mapDiv) its own map's <svg> is drawn in, and Full house activity's
# Atlas frame in its place; looked up afresh each time, as a render may draw the view anew. Whether each <svg> there
# has its clock held.
_TB_MAP = """() => { const card = [...window.__demo.app.shadowRoot.querySelectorAll('div')]
    .find(d => d.style.overflow === 'auto' && d.style.padding === '8px' && d.style.background && d.querySelector(':scope > svg'));
  return card ? [...card.querySelectorAll(':scope > svg')].map(s => s.animationsPaused()) : []; }"""


def _state(G, pg) -> dict:
    e = G.endless_animations(pg)
    return {"loops": sum(e["smil"].values()) + sum(e["css"].values()), "held": pg.evaluate(_TB_MAP)}


def test_traceback_holds_still_while_paused(gfx_demo):
    """Paused (or not yet played), Traceback's trails marched and its rings pulsed: 31-44 % of the main thread.
    Now nothing loops while paused and its map's clock is held, on its own map and on Full house activity's Atlas
    frame; Play brings the motion back as it was."""
    G = gfx_demo.G
    pg, errors = G.open_demo(gfx_demo.browser, gfx_demo.base, "page=panel&view=overview")
    try:
        pg.wait_for_timeout(2000)
        assert pg.evaluate(_TB_HISTORY) >= 2
        G.nav(pg, "Traceback")
        pg.wait_for_timeout(2500)
        got = {"opened": _state(G, pg)}
        assert pg.evaluate(_TB_PRESS, "Play")
        pg.wait_for_timeout(1500)
        got["playing"] = _state(G, pg)
        assert pg.evaluate(_TB_PRESS, "Pause")
        pg.wait_for_timeout(500)
        got["paused"] = _state(G, pg)
        assert pg.evaluate(_TB_PRESS, "🏠 Full house activity")
        pg.wait_for_timeout(2500)
        got["house_paused"] = _state(G, pg)
        assert pg.evaluate(_TB_PRESS, "Play")
        pg.wait_for_timeout(1500)
        got["house_playing"] = _state(G, pg)
        assert not errors, errors
        for k in ("opened", "paused", "house_paused"):
            assert got[k]["loops"] == 0 and got[k]["held"] and all(got[k]["held"]), got
        for k in ("playing", "house_playing"):
            assert got[k]["held"] and not any(got[k]["held"]), got
        assert got["playing"]["loops"] > 0, got
    finally:
        pg.context.close()
