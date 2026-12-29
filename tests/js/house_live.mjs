// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Every open screen reads the house again when any device saves it (house_rev.py, views/house_live.js), RUN:
//
//   watch     the first revision a page hears is what it opened with; the same one again is nothing; a new one tells
//             the page once, WAIT ms after the last of a burst, never later than LONGEST after the first
//   page      sawPush dispatches the two window events once per change, and ignores what is no revision; a hidden
//             page is told once it is shown again, once however many saves came meanwhile
//   shared    push_subscription.js sharedSubscription: two views of a page joining with the same function (the panel
//             and the Atlas its Overview embeds both hand sawPush) are two joins: one leaving leaves the other subscribed
//   panel     panel.js's own _houseChanged and _midTask, lifted out of panel.js by text (as poll_settings_throttle.mjs
//             does): the plans and the model read again and drawn only when they changed; mid-task (an edit in
//             Mapping, a drag, Calibration) nothing is read until the first poll after it
//
// usage: house_live.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: bool}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: house_live.mjs <www/padspan-ha dir>"); process.exit(2); }
const events = [];
globalThis.window = { dispatchEvent: (ev) => { events.push(ev.type); return true; } };

const HL = await import(pathToFileURL(join(WWW, "views", "house_live.js")).href);
const cases = {}, failures = [];
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
// A clock of the test's own: the watch's timers run when the test moves it on, never by how busy the machine is.
const clock = { now: 0, timers: [] };
const real = { setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout, now: Date.now };
globalThis.setTimeout = (fn, ms) => { const t = { fn, at: clock.now + ms }; clock.timers.push(t); return t; };
globalThis.clearTimeout = (t) => { clock.timers = clock.timers.filter(x => x !== t); };
Date.now = () => clock.now;
function advance(ms) {
  const end = clock.now + ms;
  for (;;) {
    clock.timers.sort((a, b) => a.at - b.at);
    const t = clock.timers[0];
    if (!t || t.at > end) break;
    clock.timers.shift();
    clock.now = t.at;
    t.fn();
  }
  clock.now = end;
}

// ── watch ─────────────────────────────────────────────────────────────────────
{
  let fired = 0;
  const w = HL.houseWatch(() => { fired++; });
  const first = w.saw("a1-0"), same = w.saw("a1-0");
  advance(60000);
  const quiet = fired;
  const moved = w.saw("a1-1");
  advance(1900);
  const early = fired;                                   // inside the wait: not yet
  advance(100);
  const once = fired;
  w.saw("a1-2"); advance(1500); w.saw("a1-3"); advance(1500); w.saw("a1-4");
  advance(1999);
  const burstEarly = fired;                              // 5 s of saves, each inside the last one's wait
  advance(1);
  const burst = fired;
  check("watch: the first revision is what the page opened with, the same one again is nothing",
    first === false && same === false && quiet === 0, { first, same, quiet });
  check("watch: a new revision tells the page once, 2 s after it", moved === true && early === 0 && once === 1 && !w.pending(),
    { moved, early, once });
  check("watch: a burst of saves is told once, 2 s after the last", burstEarly === 1 && burst === 2, { burstEarly, burst });
  // Saves that keep coming (every second, for a minute) are told every 10 s, never held off for good.
  const at = [];
  const w2 = HL.houseWatch(() => { at.push(clock.now); });
  w2.saw("b-0");
  const t0 = clock.now;
  for (let i = 1; i <= 60; i++) { w2.saw(`b-${i}`); advance(1000); }
  advance(5000);
  check("watch: saves that never stop are still told, 10 s after the first of each round",
    at.length === 6 && at[0] - t0 === 10000 && at.every((t, i) => !i || t - at[i - 1] === 10000), { at: at.map(t => t - t0) });
  check("watch: the defaults are about two seconds and ten at most", HL.WAIT_MS === 2000 && HL.LONGEST_MS === 10000,
    { WAIT_MS: HL.WAIT_MS, LONGEST_MS: HL.LONGEST_MS });
}

// ── page ──────────────────────────────────────────────────────────────────────
{
  HL.sawPush({ rev: "p1-0" });
  HL.sawPush(null); HL.sawPush({}); HL.sawPush({ rev: 7 }); HL.sawPush({ rev: "" });
  HL.sawPush({ rev: "p1-0" });
  advance(60000);
  const none = [...events];
  HL.sawPush({ rev: "p1-1" });
  HL.sawPush({ rev: "p1-1" });                           // the embedded Atlas's listener hears the same push
  advance(1999);
  const waiting = [...events];
  advance(1);
  check("page: one change dispatches the 3D file's event and the house's once each, 2 s on; what is no revision is nothing",
    none.length === 0 && waiting.length === 0 && JSON.stringify(events) === JSON.stringify([HL.FILE_CHANGED, HL.HOUSE_CHANGED])
    && HL.FILE_CHANGED === "padspan-ha-house3d-changed" && HL.HOUSE_CHANGED === "padspan-ha-house-changed", { none, waiting, events });
}
// A hidden page (a phone's tab in the background): told when it is shown again, once.
{
  const docL = {};
  globalThis.document = { visibilityState: "hidden",
    addEventListener: (t, f) => { (docL[t] ||= []).push(f); }, removeEventListener: (t, f) => { docL[t] = (docL[t] || []).filter(x => x !== f); } };
  const show = (state) => { document.visibilityState = state; for (const f of [...(docL.visibilitychange || [])]) f({ type: "visibilitychange" }); };
  events.length = 0;
  HL.sawPush({ rev: "p1-2" }); advance(3000);
  HL.sawPush({ rev: "p1-3" }); advance(3000);
  const hidden = [...events];
  show("hidden");                                        // another change of state that is still hidden: nothing
  const stillHidden = [...events];
  show("visible");
  const shown = [...events];
  show("visible");
  check("page: a hidden page is told once it is shown again, once for every save meanwhile",
    hidden.length === 0 && stillHidden.length === 0 && JSON.stringify(shown) === JSON.stringify([HL.FILE_CHANGED, HL.HOUSE_CHANGED])
    && events.length === 2 && (docL.visibilitychange || []).length === 0, { hidden, stillHidden, shown, after: events });
  delete globalThis.document;
}
globalThis.setTimeout = real.setTimeout; globalThis.clearTimeout = real.clearTimeout; Date.now = real.now;

// ── shared ────────────────────────────────────────────────────────────────────
{
  const PS = await import(pathToFileURL(join(WWW, "views", "push_subscription.js")).href);
  const conn = { subs: 0, unsubs: 0, push: null, addEventListener() {}, removeEventListener() {},
    subscribeMessage(cb) { this.subs++; this.push = cb; return Promise.resolve(() => { this.unsubs++; this.push = null; }); } };
  const heard = [];
  const fn = (m) => heard.push(m.rev);
  const panelLeave = PS.sharedSubscription(conn, { type: "padspan_ha/house_rev" }, fn);
  await new Promise(r => setTimeout(r, 0));
  conn.push({ rev: "s-0" });
  const atlasLeave = PS.sharedSubscription(conn, { type: "padspan_ha/house_rev" }, fn);    // the same function
  await new Promise(r => setTimeout(r, 0));
  const replayed = [...heard];                           // the later join is handed the last push
  atlasLeave();
  atlasLeave();                                          // a second leave of the same join is nothing
  const live = conn.push !== null && conn.unsubs === 0;
  if (conn.push) conn.push({ rev: "s-1" });
  const after = [...heard];
  panelLeave();
  await new Promise(r => setTimeout(r, 0));
  const gone = conn.push === null && conn.unsubs === 1;
  // A join after every view let go subscribes afresh.
  const again = PS.sharedSubscription(conn, { type: "padspan_ha/house_rev" }, fn);
  await new Promise(r => setTimeout(r, 0));
  const fresh = conn.subs === 2 && conn.push !== null;
  if (conn.push) conn.push({ rev: "s-2" });
  again();
  check("shared: two joins with the same function are two: one leaving leaves the other subscribed and told",
    JSON.stringify(replayed) === '["s-0","s-0"]' && live && JSON.stringify(after) === '["s-0","s-0","s-1"]' && gone && fresh
    && heard[heard.length - 1] === "s-2", { replayed, live, after, gone, fresh, heard, subs: conn.subs, unsubs: conn.unsubs });
}
// A handle kept from before a re-subscribe (Home Assistant restarted: the socket dropped and "ready" came on the same
// connection), left after it: the page's subscription on the new socket stays for the view still there, and goes
// with the last one.
{
  const PS = await import(pathToFileURL(join(WWW, "views", "push_subscription.js")).href);
  const ready = [];
  const conn = { subs: 0, live: 0, push: null,
    addEventListener(t, f) { if (t === "ready") ready.push(f); }, removeEventListener(t, f) { const i = ready.indexOf(f); if (i >= 0) ready.splice(i, 1); },
    subscribeMessage(cb) { this.subs++; this.live++; this.push = cb; return Promise.resolve(() => { this.live--; this.push = null; }); } };
  const heard = [];
  const fn = (m) => heard.push(m.rev);
  const before = PS.sharedSubscription(conn, { type: "padspan_ha/house_rev" }, fn);    // kept from before the restart
  const other = PS.sharedSubscription(conn, { type: "padspan_ha/house_rev" }, fn);
  await new Promise(r => setTimeout(r, 0));
  conn.live = 0; conn.push = null;                       // the socket dropped: nothing to unsubscribe
  for (const f of [...ready]) f(conn);                   // reconnected: subscribed again on the new socket
  await new Promise(r => setTimeout(r, 0));
  const resubscribed = conn.subs === 2 && conn.live === 1;
  before();                                              // the old handle leaves after the re-subscribe
  const kept = conn.live === 1 && conn.push !== null;
  if (conn.push) conn.push({ rev: "r-1" });
  other();
  await new Promise(r => setTimeout(r, 0));
  // Every view gone: a new join is a new subscription, and the old handle (left already) can't take it down.
  const next = PS.sharedSubscription(conn, { type: "padspan_ha/house_rev" }, fn);
  await new Promise(r => setTimeout(r, 0));
  before();
  const nextLive = conn.live === 1 && conn.subs === 3;
  next();
  await new Promise(r => setTimeout(r, 0));
  check("shared: a handle kept from before a re-subscribe, left after it, leaves the subscription on the new socket to the view still there",
    resubscribed && kept && JSON.stringify(heard) === '["r-1"]' && nextLive && conn.live === 0 && ready.length === 0,
    { resubscribed, kept, heard, nextLive, live: conn.live, subs: conn.subs, ready: ready.length });
}

// ── panel ─────────────────────────────────────────────────────────────────────
const src = readFileSync(join(WWW, "panel.js"), "utf8").replace(/\r\n/g, "\n");
function method(name) {
  const m = new RegExp(`^ {2}(?:async\\s+)?${name}\\s*\\(`, "m").exec(src);
  if (!m) throw new Error(`no method ${name}() in panel.js`);
  let depth = 0, j = src.indexOf("{", src.indexOf(")", m.index));
  for (let k = j; k < src.length; k++) {
    if (src[k] === "{") depth++;
    else if (src[k] === "}" && !--depth) return src.slice(m.index, k + 1);
  }
  throw new Error(`unbalanced ${name}()`);
}
// eslint-disable-next-line no-new-func
const P = new Function(`return { ${method("_houseChanged")}, ${method("_midTask")} };`)();
function page(view, extra = {}) {
  const calls = { maps: 0, model: 0, render: [] };
  const server = { maps: [{ id: "n1", name: "Main" }], model: { floors: [{ id: "main" }], room_geometry_m: { Kitchen: { points_m: [[0, 0], [1, 0], [1, 1]] } } } };
  const p = Object.assign(Object.create(P), {
    calls, server, _hass: {},
    state: { dataMode: "live", view, mapsTab: extra.mapsTab || "plans", maps: { list: structuredClone(server.maps), ...(extra.maps || {}) },
             model: structuredClone(server.model), ...(extra.state || {}) },
    _getMapsList: async () => { calls.maps++; p.state.maps.list = structuredClone(server.maps); },
    _getModel: async () => { calls.model++; p.state.model = structuredClone(server.model); },
    _scheduleRender: (fromPoll) => { calls.render.push(fromPoll); },
  });
  return p;
}
{
  const p = page("overview");
  await p._houseChanged();
  const same = { ...p.calls, render: [...p.calls.render] };
  p.server.model.room_geometry_m.Kitchen.points_m.push([0, 1]);         // another device took a scan's outline for the room
  await p._houseChanged();
  check("panel: the plans and the model are read again, and drawn (as a poll draws) only when they changed",
    same.maps === 1 && same.model === 1 && same.render.length === 0 && p.calls.maps === 2 && p.calls.model === 2
    && JSON.stringify(p.calls.render) === "[true]" && p.state.model.room_geometry_m.Kitchen.points_m.length === 4,
    { same, after: p.calls });
}
for (const [label, view, extra] of [["an edit in Mapping", "maps", { mapsTab: "edit" }], ["an upload in Mapping", "maps", { mapsTab: "upload" }],
                                     ["a plan being dragged", "maps", { maps: { _editDragging: true } }], ["Calibration", "calibration", {}]]) {
  const p = page(view, extra);
  p.server.maps.push({ id: "n2", name: "Upper" });
  await p._houseChanged();
  const held = { maps: p.calls.maps, model: p.calls.model, stale: p._houseStale, list: p.state.maps.list.length };
  if (view === "maps") { p.state.mapsTab = "plans"; p.state.maps._editDragging = false; } else p.state.view = "overview";
  await p._houseChanged();                                                // the first poll after (_pollTick)
  check(`panel: ${label} holds the read until it is over`,
    held.maps === 0 && held.model === 0 && held.stale === true && held.list === 1
    && p.calls.maps === 1 && p.state.maps.list.length === 2 && p._houseStale === false, { held, after: p.calls });
}
{
  const p = page("overview", { state: { dataMode: "sample" } });
  await p._houseChanged();
  check("panel: Sample mode's house is not the one that was saved: nothing is read", p.calls.maps === 0 && p.calls.model === 0, p.calls);
}
const tick = method("_pollTick");
check("panel: the poll reads a held change once the page is no longer mid-task, before Mapping's own tick returns",
  /if\(this\._houseStale && !this\._midTask\(\)\) this\._houseChanged\(\);/.test(tick)
  && tick.indexOf("this._houseStale") < tick.indexOf('if(this.state.view === "maps"){ await this._mappingAlarmTick(); return; }'), null);

process.stdout.write(JSON.stringify({ cases, failures }) + "\n", () => process.exit(failures.length ? 1 : 0));
