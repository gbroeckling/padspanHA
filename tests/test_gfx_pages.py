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
    """The guard read only "active and on Traceback": a user's render (the menu, a tap, a link) was refused too.
    Every render but a poll's goes through now, the panel's wake-up too (_wakeUp: the window getting the focus back,
    the page shown again, a phone app returning), so drawing Traceback again must keep its playhead and read nothing
    (the next test)."""
    panel = _src("panel.js")
    render = _method(panel, "_renderCurrentView(fromPoll)")
    assert 'if(fromPoll && this.state._traceback?.active && this.state.view === "traceback") return;' in render
    assert not re.search(r"if\(\s*this\.state\._traceback\?\.active", render)
    # Every view change is seen where it is drawn, before any guard can return.
    assert render.index("this._viewDrawn();") < render.index("_traceback?.active")
    # No per-exit copies left: the menu's _leaveView no longer reaches into Traceback's state.
    assert "_traceback" not in _method(panel, "_leaveView(id)")
    # The wake-up draws the view as a user's render does (not a poll's), so the guard lets it through.
    assert "this._scheduleRender();" in _method(panel, "_wakeUp(source)")


@needs_node
def test_traceback_drawn_again_keeps_its_playhead_and_reads_nothing():
    """Drawn again while on screen (the wake-up's render), Traceback read the whole history again and put the
    playhead back on the first frame: 20 -> 0, the backend's reads 2 -> 4 (the review's probe), and its Distance
    Traveled card read its window again. Now a render with the same window, object and Full house activity draws the
    frames it has where the playhead is; another window reads again and keeps the playhead at its moment; a read that
    fails keeps the frames; a new visit reads again."""
    out = _node(_TB_PRELUDE + """
const { ctx, calls } = H.makeCtx({ wsCall });
H.TB.render(ctx);
await settle();
const tb = ctx.state._traceback;
const reads = () => calls.filter(c => c.type.startsWith("padspan_ha/traceback_")).length;
out.first = [tb.frames.length, tb.frameIdx, reads()];
tb.frameIdx = 20;
let again = H.TB.render(ctx);                                   // drawn again, not a poll
await settle();
const scrub = all(again).find(n => n.id === "tb-scrubber");
out.redraw = [tb.frameIdx, reads(), scrub ? String(scrub.value) : null];
tb.rangePreset = 900;                                           // another window: read again, at the same moment
H.TB.render(ctx);
await settle();
out.window = [tb.frameIdx, reads()];
const ws = ctx.actions.wsCall;
ctx.actions.wsCall = async () => { throw new Error("a blip"); };
tb.rangePreset = 1800;                                          // a read that fails
H.TB.render(ctx);
await settle();
out.failed = [tb.frames.length, tb.frameIdx];
ctx.actions.wsCall = ws;
tb.rangePreset = 900;
H.TB.leave(ctx.state);                                          // left, then a new visit
H.TB.render(ctx);
await settle();
out.visit = [tb.frameIdx, reads()];
""")
    # Reads: the playback's two (the frames, the objects) and the Distance Traveled card's one, which keeps its
    # last read of the same window for a redraw too.
    assert out == {"first": [40, 0, 3], "redraw": [20, 3, "20"], "window": [20, 5], "failed": [40, 20],
                   "visit": [20, 8]}, out



@needs_node
def test_a_traceback_revisit_draws_its_own_read_not_the_last_visits():
    """The review's B1: a revisit's first read still under way, a redraw landed (the focus coming back, the language
    landing, the snapshot read again on leaving the Overview). Its key still matched the last visit's, so it drew the
    last visit's 40 frames ("1 / 40") while tb.frames got the new 60, which went to the page it replaced; the Distance
    Traveled card showed the last visit's read the same way. Now a redraw waits for the read under way, and leaving
    lets the card's read (up to 4000 frames) go."""
    out = _node(_TB_PRELUDE + """
const { ctx, calls } = H.makeCtx({ wsCall });
H.TB.render(ctx);
await settle();
const tb = ctx.state._traceback;
H.TB.leave(ctx.state);
out.letGo = ctx.state._distRead === null && !("_tracebackPolled" in ctx.state);
// The revisit's reads are held until released: 60 frames of a newcomer, who walks.
const fresh = Array.from({ length: 60 }, (_, i) => ({ ts: 2000 + i, o: [{ k: "b", n: "Newcomer", r: "Kitchen", x_m: 1 + i, y_m: 1, f: "main" }] }));
let release;
const gate = new Promise((r) => { release = r; });
ctx.actions.wsCall = async (type, data) => {
  calls.push({ type, data });
  await gate;
  return type === "padspan_ha/traceback_get" ? { frames: fresh, range: { start: 2000, end: 2060, count: 60 } }
    : type === "padspan_ha/traceback_objects" ? { objects: [] } : {};
};
const runTimers = () => { for (const tm of H.timerQueue.splice(0).filter(Boolean)) tm.fn(...tm.a); };
const tick = async () => { for (let i = 0; i < 5; i++) await new Promise(r => globalThis._realSetTimeout(r, 1)); };
H.TB.render(ctx);                    // the revisit: its reads start, and are held
await tick(); runTimers(); await tick();
const again = H.TB.render(ctx);      // drawn again while they run
await tick(); runTimers(); await tick();
release();
await settle();
const lbl = all(again).find(n => n.id === "tb-progress-lbl");
out.playback = [tb.frames.length, lbl ? lbl.textContent : null];
out.dist = again.textContent.includes("Newcomer");
""")
    assert out == {"letGo": True, "playback": [60, "1 / 60"], "dist": True}, out


@needs_node
def test_a_new_traceback_window_starts_at_its_first_frame():
    """The review's B2: since a load keeps the playhead's moment, a new window kept it too: "5 min" played to the end,
    then "1 hr", and the playhead landed near the end; after Load of a past range it sat on the last frame and Play
    did nothing. A range button, Go and Load start at the first frame; the object filter keeps the moment."""
    out = _node(_TB_PRELUDE + """
const { ctx } = H.makeCtx({ wsCall });
const outer = H.TB.render(ctx);
await settle();
const tb = ctx.state._traceback;
const btn = (text) => all(outer).find(n => n.tagName === "BUTTON" && n.textContent === text);
const rangeRow = () => btn("1 hr").parentNode;
tb.frameIdx = 39;                                     // played to the end
btn("1 hr").click();
await settle();
out.preset = tb.frameIdx;
tb.frameIdx = 30;
const box = all(rangeRow()).find(n => n.tagName === "INPUT");
box.value = "7";
all(rangeRow()).find(n => n.tagName === "BUTTON" && n.textContent === "Go").click();
await settle();
out.go = tb.frameIdx;
tb.frameIdx = 30;
const load = btn("Load");
const [from, to] = all(load.parentNode).filter(n => n.tagName === "INPUT");
from.value = "2026-01-01T10:00"; to.value = "2026-01-01T11:00";
load.click();
await settle();
out.load = tb.frameIdx;
tb.frameIdx = 20;                                     // another object keeps the moment
const sel = all(outer).find(n => n.tagName === "SELECT");
sel.value = "";
sel.dispatchEvent({ type: "change" });
await settle();
out.filter = tb.frameIdx;
""")
    assert out == {"preset": 0, "go": 0, "load": 0, "filter": 20}, out


@needs_node
def test_full_house_activity_switched_reads_nothing_on_a_redraw():
    """The review's C3: the load key held Full house activity, but switching it reads nothing (its history is a read
    of its own), so the next redraw read the frames again for nothing."""
    out = _node(_TB_PRELUDE + """
const { ctx, calls } = H.makeCtx({ wsCall });
const outer = H.TB.render(ctx);
await settle();
const reads = () => calls.filter(c => c.type.startsWith("padspan_ha/traceback_")).length;
const before = reads();
all(outer).find(n => n.tagName === "BUTTON" && String(n.textContent).includes("Full house activity")).click();
await settle();
out.on = ctx.state._traceback.house.on;
H.TB.render(ctx);                                     // drawn again
await settle();
out.reads = reads() - before;
""")
    assert out == {"on": True, "reads": 0}, out


@needs_node
def test_a_rolling_traceback_window_moves_with_the_clock():
    """The review's C4: a rolling window ("last 5 min") kept its first read for as long as it was open, so its live
    edge never moved. A read older than a tenth of its window, and at least a minute, is stale: the poll reads it
    again in place, keeping the playhead's moment, and so does a redraw. Fresh, nothing is read; a fixed window never
    goes stale; the Distance Traveled card (4 hours) reads again on a redraw once its read is 24 minutes old."""
    panel = _src("panel.js")
    assert 'else if(_view === "traceback" && typeof this.state._tracebackPolled === "function"){' in panel
    out = _node(_TB_PRELUDE + """
const { ctx, calls } = H.makeCtx({ wsCall });
const real = Date.now, t0 = real();
const at = (s) => { Date.now = () => t0 + s * 1000; };
H.TB.render(ctx);
await settle();
const tb = ctx.state._traceback;
const reads = () => calls.filter(c => c.type === "padspan_ha/traceback_get");
const play = () => reads().filter(c => c.data.end_ts - c.data.start_ts < 3600).length;
const dist = () => reads().filter(c => c.data.end_ts - c.data.start_ts >= 3600).length;
tb.frameIdx = 20;
const p0 = play(), d0 = dist();
at(50); ctx.state._tracebackPolled(); await settle();
out.fresh = play() - p0;
at(61); ctx.state._tracebackPolled(); await settle();
out.stale = [play() - p0, tb.frameIdx];
at(70); ctx.state._tracebackPolled(); await settle();
out.again = play() - p0;
at(140); H.TB.render(ctx); await settle();               // a redraw of a stale window reads too
out.redraw = [play() - p0, tb.frameIdx, dist() - d0];
at(140 + 25 * 60); H.TB.render(ctx); await settle();
out.distStale = dist() - d0;
tb.startTs = (t0 / 1000) - 3600; tb.endTs = t0 / 1000;      // a fixed window
H.TB.render(ctx); await settle();
const p1 = play();
at(86400); ctx.state._tracebackPolled(); H.TB.render(ctx); await settle();
out.fixed = play() - p1;
Date.now = real;
""")
    assert out == {"fresh": 0, "stale": [1, 20], "again": 1, "redraw": [2, 20, 0], "distStale": 1, "fixed": 0}, out


# A clock the test moves (at(s): s seconds on), a history with a frame every 10 s over whatever window is asked, and
# the poll's hook called at a moment (poll(s): the playback's reads it made).
_TB_CLOCK = """
const real = Date.now, t0 = real();
const at = (s) => { Date.now = () => t0 + s * 1000; };
const rolling = (t, d) => {
  if (t === "padspan_ha/traceback_get") {
    const fr = [];
    for (let ts = Math.ceil(d.start_ts / 10) * 10; ts <= d.end_ts; ts += 10) fr.push({ ts, o: [{ k: "a", r: "Kitchen", x_m: 1, y_m: 1, f: "main" }] });
    return { frames: fr, range: { start: d.start_ts, end: d.end_ts, count: fr.length } };
  }
  return t === "padspan_ha/traceback_objects" ? { objects: [] } : t === "padspan_ha/vacation_log_get" ? { actions: [], periods: [] }
    : { days: [], dwell: {}, entries: {}, occupancy: {}, objects: {} };
};
const plays = (calls) => calls.filter(c => c.type === "padspan_ha/traceback_get" && c.data.end_ts - c.data.start_ts < 3600).length;
const pollAt = (ctx, calls) => async (s) => { at(s); const p0 = plays(calls); ctx.state._tracebackPolled(); await settle(); return plays(calls) - p0; };
"""


@needs_node
def test_a_tapped_traceback_control_keeps_the_rolling_refresh():
    """The re-review's B1: the poll's refresh skipped whenever anything in the controls had the focus, and a browser
    (Chromium on Android, Fully Kiosk, desktop Chrome) leaves the focus on the button or slider it tapped: one tap on
    Jump to end, a step button, the scrubber or the speed slider stopped the live edge for good. Now only a control
    typed in (a time, the object list) or held down (the scrubber dragged) holds the refresh back."""
    out = _node(_TB_PRELUDE + _TB_CLOCK + """
const { ctx, calls } = H.makeCtx({ wsCall: rolling });
const outer = H.TB.render(ctx);
await settle();
const poll = pollAt(ctx, calls);
const ctrlCard = all(outer).find(n => n.className === "card" && /92400e/.test(n.style.cssText));
let focused = null;
ctrlCard.getRootNode = () => ({ activeElement: focused });
const find = (f) => all(ctrlCard).find(f);                       // the controls are built again on each refresh
focused = find(n => n.title === "Jump to end"); focused.click();
out.tapped = await poll(61);
focused = find(n => n.title === "Jump to end");
out.again = await poll(122);
focused = find(n => n.id === "tb-scrubber");                      // tapped and let go
out.scrubber = await poll(183);
focused = find(n => n.id === "tb-scrubber"); focused._active = true;
out.held = await poll(244);
focused = find(n => n.type === "datetime-local");                 // a time half typed in
out.typing = await poll(305);
focused = find(n => n.tagName === "SELECT");                      // the object list open
out.list = await poll(306);
focused = null;
out.free = await poll(307);
Date.now = real;
""")
    assert out == {"tapped": 1, "again": 1, "scrubber": 1, "held": 0, "typing": 0, "list": 0, "free": 1}, out


@needs_node
def test_a_failed_traceback_refresh_waits_its_turn():
    """The re-review's C1: a rolling window went stale from the last read that worked, so a refresh that kept failing
    (the link down) was tried on every poll, about every 5 s, each one streaming the whole day file twice. It is timed
    from the last read tried now: a failed one waits the same tenth of the window, and the frames stay."""
    out = _node(_TB_PRELUDE + _TB_CLOCK + """
const { ctx, calls } = H.makeCtx({ wsCall: rolling });
H.TB.render(ctx);
await settle();
const tb = ctx.state._traceback;
const poll = pollAt(ctx, calls);
const ws = ctx.actions.wsCall;
let down = true;
ctx.actions.wsCall = async (t, d) => { const r = await ws(t, d); if (down && t === "padspan_ha/traceback_get") throw new Error("a blip"); return r; };
const n0 = tb.frames.length;
out.down = [await poll(61), await poll(66), await poll(71), await poll(116), await poll(122)];
out.kept = tb.frames.length === n0;
down = false;
out.up = [await poll(170), await poll(183)];
Date.now = real;
""")
    assert out == {"down": [1, 0, 0, 0, 1], "kept": True, "up": [0, 1]}, out


@needs_node
def test_a_traceback_playhead_at_the_end_stays_at_the_end():
    """The re-review's C3: a playhead on the last frame kept its moment through a refresh, so on a rolling window it
    fell behind the live edge, and once its moment left the window it dropped to the first frame. The end stays the
    end now, as the start stays the start; a playhead in between keeps its moment."""
    out = _node(_TB_PRELUDE + _TB_CLOCK + """
const { ctx, calls } = H.makeCtx({ wsCall: rolling });
H.TB.render(ctx);
await settle();
const tb = ctx.state._traceback;
const poll = pollAt(ctx, calls);
tb.frameIdx = tb.frames.length - 1;
out.ends = [];
for (const s of [61, 122, 183, 244, 305, 366]) { await poll(s); out.ends.push(tb.frameIdx === tb.frames.length - 1 ? "end" : tb.frameIdx); }
tb.frameIdx = 10;
const ts = tb.frames[10].ts;
await poll(427);
out.between = tb.frames[tb.frameIdx].ts === ts && tb.frameIdx < tb.frames.length - 1;
Date.now = real;
""")
    assert out == {"ends": ["end"] * 6, "between": True}, out


@needs_node
def test_traceback_s_refresh_skips_a_hidden_tab_and_catches_its_errors():
    """The re-review's C4: the poll still runs in a hidden tab unless Optimize for scale is on, and the hook read the
    window there too; a refresh whose drawing threw was left as an unhandled rejection."""
    out = _node(_TB_PRELUDE + _TB_CLOCK + """
const unhandled = [];
process.on("unhandledRejection", (e) => unhandled.push(String(e)));
const { ctx, calls } = H.makeCtx({ wsCall: rolling });
const outer = H.TB.render(ctx);
await settle();
const poll = pollAt(ctx, calls);
document.visibilityState = "hidden";
out.hidden = await poll(61);
document.visibilityState = "visible";
out.shown = await poll(62);
// The map's isConnected is looked at by the hook, then again once the read lands: that second look throws here.
const mapDiv = all(outer).find(n => /background:#071008;padding:8px/.test(n.style.cssText));
let looks = 0;
Object.defineProperty(mapDiv, "isConnected", { configurable: true, get() { if (++looks > 1) throw new Error("drawing failed"); return true; } });
const logged = [], ce = console.error;
console.error = (...a) => logged.push(a.map(String).join(" "));
out.read = await poll(123);
console.error = ce;
out.caught = logged.some(l => l.includes("Traceback refresh failed") && l.includes("drawing failed"));
out.unhandled = unhandled;
delete document.visibilityState;
Date.now = real;
""")
    assert out == {"hidden": 0, "shown": 1, "read": 1, "caught": True, "unhandled": []}, out


@needs_node
def test_full_house_devices_keep_their_frames_while_a_rolling_window_is_read_again():
    """The re-review's C2: with Full house activity's 💡 Devices on, each refresh of a rolling window read the whole
    house's history again, and until it landed the frames were the beacons' alone and the map's devices had no
    states, so the device rings dropped out once a minute on a 5-minute window. The frames built with the devices,
    and the last history, stay until the new history lands. (The house read itself still runs once per refresh:
    reading only the new stretch would mean merging timelines, events and Vacation Mode's marks.)"""
    out = _node(_TB_PRELUDE + _TB_CLOCK + """
const door = { entity_id: "binary_sensor.front_door", state: "off", attributes: { friendly_name: "Front door", device_class: "door" } };
const held = [];                                                  // the house's history reads, answered on release()
const release = async () => { for (const r of held.splice(0)) r(); await settle(); };
const { ctx, calls } = H.makeCtx({ states: { "binary_sensor.front_door": door }, wsCall: rolling,
  callWS: (msg) => msg.type !== "history/history_during_period" ? {} : new Promise((r) => held.push(() => {
    const s = Date.parse(msg.start_time) / 1000;
    r({ "binary_sensor.front_door": [{ s: "off", lu: s }, { s: "on", lu: s + 125.5 }, { s: "off", lu: s + 155.5 }] });
  })) });
ctx.state._traceback = undefined;
const outer = H.TB.render(ctx);
const tb = ctx.state._traceback;
tb.house.on = true; tb.house.devices = true;
all(outer).find(n => n.getAttribute && n.getAttribute("data-mode") === "playback").click();
await settle();
await release();
const house = () => tb.frames.filter(f => f.house).length;
out.first = house();
const poll = pollAt(ctx, calls);
out.read = await poll(61);
out.during = [house(), tb.house.loading, !!tb.house.timeline, tb.house.events.length];
await release();
out.after = [house(), tb.house.loading, tb.frames[0].ts >= (t0 / 1000) + 61 - 300 - 10];
Date.now = real;
""")
    assert out == {"first": 2, "read": 1, "during": [2, True, True, 2], "after": [2, False, True]}, out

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


def test_traceback_holds_still_while_playing_under_reduce_motion(gfx_demo):
    """D2, follow the OS everywhere: where the screen's OS asks for reduced motion, Traceback's marching trails and
    pulsing rings hold still while it plays too, on its own map and on Full house activity's Atlas frame; the
    playback itself still steps through its frames."""
    G = gfx_demo.G
    pg, errors = G.open_demo(gfx_demo.browser, gfx_demo.base, "page=panel&view=overview", reduced_motion="reduce")
    try:
        pg.wait_for_timeout(2000)
        assert pg.evaluate(_TB_HISTORY) >= 2
        G.nav(pg, "Traceback")
        pg.wait_for_timeout(2500)
        # The furthest frame reached while playing (the demo's fake Home Assistant reconnects every few seconds, and the
        # view drawn again loads the window again from its start).
        pg.evaluate("""() => { window.__demo.app.state._traceback.playDurationS = 60;                    // a frame each half second
          window.__tbMax = 0; setInterval(() => { window.__tbMax = Math.max(window.__tbMax, window.__demo.app.state._traceback.frameIdx); }, 100); }""")
        frame = "() => { const m = window.__tbMax; window.__tbMax = 0; return m; }"
        assert pg.evaluate(_TB_PRESS, "Play")
        f0 = pg.evaluate(frame)
        pg.wait_for_timeout(4000)
        got = {"playing": _state(G, pg), "stepped": pg.evaluate(frame) > f0}
        assert pg.evaluate(_TB_PRESS, "Pause")
        assert pg.evaluate(_TB_PRESS, "🏠 Full house activity")
        pg.wait_for_timeout(1500)
        assert pg.evaluate(_TB_PRESS, "Play")
        f1 = pg.evaluate(frame)
        pg.wait_for_timeout(4000)
        got["house_playing"] = _state(G, pg)
        got["house_stepped"] = pg.evaluate(frame) > f1
        assert not errors, errors
        for k in ("playing", "house_playing"):
            assert got[k]["loops"] == 0 and got[k]["held"] and all(got[k]["held"]), got
        assert got["stepped"] and got["house_stepped"], got
    finally:
        pg.context.close()


# ── Reduce motion: Pure Live and Training (graphics review 2026-12-05, D2 "follow the OS everywhere") ────────────
# Only a screen whose OS asks for reduced motion changes; every other screen keeps today's motion.

_RUNNING_ENDLESS = """() => { const out = {}; for (const a of window.__demo.app.shadowRoot.getAnimations()) {
    const t = a.effect && a.effect.getComputedTiming(); if (!t || t.iterations !== Infinity || a.playState !== 'running') continue;
    const k = a.animationName || a.constructor.name; out[k] = (out[k] || 0) + 1; } return out; }"""


@pytest.mark.parametrize("motion", ["reduce", "no-preference"])
def test_pure_live_follows_reduce_motion(gfx_demo, motion):
    """Pure Live's endless CSS animations (the sonar rings, the poll bar, a followed device's glow, the Suspended
    banner) ran on every screen, and its fly-to glided. Under reduce motion they rest and the fly-to jumps; without
    it, as before. (The map's radio blink is the Overview's SMIL, the flat maps' change, not counted here.)"""
    G = gfx_demo.G
    pg, errors = G.open_demo(gfx_demo.browser, gfx_demo.base, "page=panel&view=purelive", reduced_motion=motion)
    try:
        pg.wait_for_timeout(3000)
        css = pg.evaluate(_RUNNING_ENDLESS)
        # A fly-to: where the map is right after the call (a glide moves it only on later frames).
        moved = pg.evaluate("""() => { const cam = window.__demo.app.state._pureLiveCamera, inner = window.__demo.app.shadowRoot.querySelector('.pl-viewport-inner');
          const before = inner.style.transform; cam.flyTo(40, 40, { scale: 2 }); return inner.style.transform !== before; }""")
        assert not errors, errors
        if motion == "reduce":
            assert css == {} and moved, (css, moved)
        else:
            assert css.get("pl-sonar-ring", 0) > 0 and not moved, (css, moved)
    finally:
        pg.context.close()


def test_pure_live_s_loops_run_where_the_setting_is_unknown():
    """Pure Live's loops were switched on only inside @media (prefers-reduced-motion: no-preference), which is false
    in a browser that doesn't know the feature (an old Android WebView, Fully Kiosk): there the poll bar, the sonar
    rings, a followed device's glow and the Suspended pulse stopped (the review's C4). They are base rules again, as
    styles.css's loops are, and a reduce rule alone takes them away. Only CSS animation rules: Pure Live's SVG
    containers are not touched."""
    src = _src("views/purelive.js")
    www = _WWW
    gate = re.compile(r"prefers-reduced-motion\s*:\s*no-preference")
    assert not [str(p.relative_to(www)) for p in www.rglob("*.js") if "vendor" not in p.parts and "lib" not in p.parts
                and gate.search(p.read_text(encoding="utf-8"))]
    assert not gate.search((www / "styles.css").read_text(encoding="utf-8"))
    for rule in (".pl-poll{height:2px;background:linear-gradient(90deg,#52b788,#5eead4);border-radius:1px;animation:pl-poll 5s linear infinite}",
                 "border:1.5px solid var(--sonar-color,#52b788);animation:pl-sonar-ring 2.5s ease-out infinite;pointer-events:none}",
                 ".pl-sonar::after{animation-delay:1.2s}",
                 "animation:pl-tracked-pulse 2.5s ease-in-out infinite;transition:transform .15s}",
                 ".pl-susp{animation:padspan-suspend-pulse 2s ease-in-out infinite}",
                 ".pl-susp-dot{animation:padspan-suspend-dot 1s ease-in-out infinite}"):
        assert src.count(rule) == 1, rule
    reduce = src[src.index("@media (prefers-reduced-motion: reduce){"):]
    reduce = reduce[:reduce.index("\n    }\n")]
    assert ".pl-poll,.pl-sonar::before,.pl-sonar::after,.pl-tracked-chip,.pl-susp,.pl-susp-dot{animation:none}" in reduce
    assert src.count("@media (prefers-reduced-motion") == 1

@pytest.mark.parametrize("motion", ["reduce", "no-preference"])
def test_training_diagrams_follow_reduce_motion(gfx_demo, motion):
    """46 of Training's 65 diagrams loop forever, and none asked about reduced motion. Under reduce motion each
    step's endless loops rest on the frame they open on, on every walkthrough's every step; without it, as before."""
    G = gfx_demo.G
    pg, errors = G.open_demo(gfx_demo.browser, gfx_demo.base, "page=panel&view=overview", reduced_motion=motion)
    try:
        pg.wait_for_timeout(2000)
        G.nav(pg, "Training")
        pg.wait_for_timeout(1500)
        # Every walkthrough's every step, as a person reaches them: its card in the list, then Next.
        got = pg.evaluate("""async () => {
          const app = window.__demo.app, root = app.shadowRoot, ts = app.state._training;
          const frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
          const cards = () => [...root.querySelectorAll('div')].filter(d => d.style.cursor === 'pointer' && / steps? →$/.test(d.lastElementChild ? d.lastElementChild.textContent : ''));
          const out = { walks: cards().length, steps: 0, looping: 0, resting: 0, off: 0 };
          for (let k = 0; k < out.walks; k++) {
            ts.walkId = null; app._scheduleRender(); await frame();
            cards()[k].click(); await frame();
            for (let guard = 0; guard < 30; guard++) {
              out.steps++;
              // A loop drawn in the last frame (the step, or a redraw of it: the demo hands the panel a new
              // connection every 3 s, and the panel draws the view again) rests on the next one: what still runs a
              // frame later, still on the page, loops.
              const endless = () => root.getAnimations().filter(a => a.effect.getComputedTiming().iterations === Infinity);
              const fresh = endless().filter(a => a.playState === 'running');
              if (fresh.length) await frame();
              out.looping += fresh.filter(a => a.playState === 'running' && a.effect.target && a.effect.target.isConnected).length;
              for (const a of endless()) {
                if (a.playState === 'paused') { out.resting++; if (a.currentTime !== 0) out.off++; }
              }
              const next = [...root.querySelectorAll('button')].find(b => b.textContent.trim() === 'Next →');
              if (!next) break;
              next.click(); await frame();
            }
          }
          return out; }""")
        assert not errors, errors
        assert got["walks"] >= 10 and got["steps"] >= 40, got
        if motion == "reduce":
            assert got["looping"] == 0 and got["resting"] > 0 and got["off"] == 0, got
        else:
            assert got["looping"] > 0 and got["resting"] == 0, got
    finally:
        pg.context.close()


# ── Pages that run for weeks (graphics review 2026-12-05, item 12, beta G8) ───────────────────────────────────────

def test_mapping_lets_go_of_its_atlas_when_left(gfx_demo):
    """Left for the Overview, Mapping's Atlas card (some 11k page parts on a real house) stayed in memory for as long as
    the page stayed open: module-level holders kept the newest card for its surface (lights_map.js's 3D switch, a
    redraw, the weather overlay sitting in the stage) and the keyboard holder kept a guide box in it
    (dialog_keys.js). Now, the card left, nothing keeps it: garbage collection takes it."""
    G = gfx_demo.G
    pg, errors = G.open_demo(gfx_demo.browser, gfx_demo.base, "page=panel&view=overview")
    try:
        pg.wait_for_timeout(2000)
        G.nav(pg, "Mapping")
        pg.wait_for_timeout(1000)
        pg.evaluate("() => { const a = window.__demo.app; a.state.mapsTab = 'lights'; a._scheduleRender(); }")
        pg.wait_for_timeout(5000)
        parts = pg.evaluate("""() => { const stage = window.__demo.app.shadowRoot.querySelector('.lv-stage');
          window.__gfxStage = stage ? new WeakRef(stage) : null; return stage ? stage.querySelectorAll('*').length : 0; }""")
        assert parts > 200, parts                       # the Atlas was drawn
        G.nav(pg, "Overview")
        pg.wait_for_timeout(3000)
        cdp = pg.context.new_cdp_session(pg)
        for _ in range(3):
            cdp.send("HeapProfiler.collectGarbage")
        kept = pg.evaluate("() => !!window.__gfxStage.deref()")
        cdp.detach()
        assert not errors, errors
        assert not kept, "Mapping's Atlas stage is still held after leaving Mapping"
    finally:
        pg.context.close()


@needs_node
def test_keyboard_holders_off_the_page_are_let_go():
    """dialog_keys.js kept a box that left the page without closing (its view drawn over or left) until the next key
    or the next box: with it the view it sat in, and the window's keydown listener. prune() (panel.js, after each
    swap of its content) lets go of them; one still on the page stays."""
    out = _node("""
import { pathToFileURL } from 'node:url';
const { install } = await import(pathToFileURL(%(shim)s).href);
install(globalThis);
let listening = 0;
globalThis.addEventListener = (t) => { if (t === "keydown") listening++; };
globalThis.removeEventListener = (t) => { if (t === "keydown") listening--; };
const K = await import(pathToFileURL(%(keys)s).href);
const gone = document.createElement("div"), here = document.createElement("div");
gone.isConnected = here.isConnected = true;          // on the page (the shim has no isConnected of its own)
K.holdKeys(gone, { take: false }); K.holdKeys(here, { take: false });
const out = { held: K.held(), listening };
gone.isConnected = false;
K.prune(); out.afterOne = K.held(); out.stillListening = listening;
here.isConnected = false;
K.prune(); out.afterAll = K.held(); out.stopped = listening;
""" % {"shim": json.dumps(str(_SHIM)), "keys": json.dumps(str(_WWW / "views" / "dialog_keys.js"))})
    assert out == {"held": 2, "listening": 1, "afterOne": 1, "stillListening": 1, "afterAll": 0, "stopped": 0}, out
