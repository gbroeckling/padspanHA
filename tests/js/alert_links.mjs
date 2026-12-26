// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The links alerts carry (alert_link.py), as panel.js reads them: at a page load, and while PadSpan is already open,
// when Home Assistant only changes the route and says so (location-changed). panel.js's own code, lifted and run here
// over a browser history that keeps each entry's state as a browser does. The Atlas page's ?card= is RUN in
// lights_panel_lifecycle.mjs.
//
// usage: alert_links.mjs <www/padspan-ha dir>; prints one JSON line: {case: true | what went wrong}

import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
install(globalThis);
const out = {};
const check = (name, ok, got) => { if (out[name] === undefined || out[name] === true) out[name] = ok ? true : got ?? false; };

const PANEL = readFileSync(join(WWW, "panel.js"), "utf-8").replace(/\r\n/g, "\n");
const between = (a, b) => { const i = PANEL.indexOf(a); return i < 0 ? "" : PANEL.slice(i, PANEL.indexOf(b, i)); };
const method = (head) => between(`\n  ${head}{`, "\n  }\n").slice(head.length + 4);
const VIEW_PATHS = Object.fromEntries([...between("const _VIEW_PATHS = {", "};").matchAll(/^\s+(\w+):\s+"(\.\/views\/[^"]+)"/gm)].map(m => [m[1], m[2]]));
const LOAD = between("    // ── URL deep-link", "    this.$(\"#complexityToggle\")");
// Whether this browser was sent off to scan by the room scan's walk-through (its note: views/rough_plan.js resumeNote).
const SCAN_WAITING = new Function("return " + between("function _scanWalkWaiting() {", "\n}\n") + "\n}")();
// Traceback's own leave(), as panel.js calls it once another view is drawn.
const TRACEBACK = await import(pathToFileURL(join(WWW, "views", "traceback.js")).href + "?b=1");

// The browser: one entry per navigation, each with its own state.
const entries = [{ url: "/padspan-ha", state: null }];
const cur = () => entries[entries.length - 1];
globalThis.location = { get href() { return "http://ha.local" + cur().url; }, get pathname() { return new URL(this.href).pathname; },
  get search() { return new URL(this.href).search; }, hash: "" };
globalThis.history = { get state() { return cur().state; },
  pushState(s, _t, url) { entries.push({ url, state: s }); },
  replaceState(s, _t, url) { cur().state = s; if (url) cur().url = url; } };

const make = (settings = {}) => {
  const p = { opened: [], state: { view: "overview", mapsTab: "lights", maps: {}, settings: { guest_tags_enabled: true, ...settings }, model: null },
    _settingsLoaded: true, _addon: () => false, _openUrlTargets() {}, _leaveKeySteps() {}, drawer: 0, _closeDrawer() { this.drawer += 1; },
    _telemetryEvent(w) { if (w.startsWith("tab:")) this.opened.push(w.slice(4)); }, _renderNav() {},
    // As _renderCurrentView: the view left lets go (_viewDrawn, Traceback's own leave()), Traceback keeps the screen
    // from the poll while it is active, and takes a link's window when it is drawn.
    _scheduleRender(fromPoll = false) {
      this._viewDrawn();
      const tb = this.state._traceback;
      if (fromPoll && tb && tb.active && this.state.view === "traceback") return;
      this.shown = this.state.view;
      if (this.shown === "traceback") { this.state._traceback = { ...tb, active: true, day: (this.state._tracebackPreset || tb || {}).start_ms ?? (tb || {}).day }; this.state._tracebackPreset = null; }
    } };
  p._openCountedView = new Function("VIEWS", "_loadView", "id", method("_openCountedView(id)")).bind(p, VIEW_PATHS, null);
  for (const head of ["_linkRead()", "_linkParts(q)", "_robotBuildLink(q)", "_robotRefitLink(q)", "_tracebackWindow(q)",
                      "_leaveView(id)", "_openLinkedView(id)"]) {
    p[head.slice(0, head.indexOf("("))] = new Function(head.slice(head.indexOf("(") + 1, -1), method(head));
  }
  p._keepsLinkedView = new Function("EDITIONS", "view", method("_keepsLinkedView(view)")).bind(p, null);
  p._viewDrawn = new Function("VIEWS", method("_viewDrawn()")).bind(p, { traceback: TRACEBACK });
  p._urlLinks = new Function("_VIEW_PATHS", method("_urlLinks()")).bind(p, VIEW_PATHS);
  p.load = new Function("_VIEW_PATHS", "_scanWalkWaiting", LOAD).bind(p, VIEW_PATHS, SCAN_WAITING);
  return p;
};
// Home Assistant's navigate(): a new entry, then location-changed.
const tap = (p, url) => { history.pushState(null, "", url); p._urlLinks(); };

{ // A page load with the link.
  const p = make();
  history.pushState(null, "", "/padspan-ha?view=guests");
  p.load();
  check("load-guests", p.state.view === "guests" && p._urlPinnedView === "guests", p.state);
  // Read once; and the same link tapped after the person went somewhere else, with the page still open.
  p._urlLinks();
  check("open-after-load", p.opened.length === 0, p.opened);
  p.state.view = "follow";
  tap(p, "/padspan-ha?view=guests");
  check("open-after-load", p.state.view === "guests" && p.opened.join() === "guests", p.opened);
}
{ // Tapped while PadSpan is open, twice, the address the same.
  const p = make();
  tap(p, "/padspan-ha");
  tap(p, "/padspan-ha?view=guests");
  check("open-guests", p.state.view === "guests" && p.opened.join() === "guests", p.opened);
  p.state.view = "settings";
  // A route change that follows no link (the same entry): the person stays where they went.
  p._urlLinks(); p._urlLinks();
  check("unrelated-route", p.state.view === "settings" && p.opened.length === 1, p.opened);
  tap(p, "/padspan-ha?view=guests");
  check("open-guests-again", p.state.view === "guests" && p.opened.length === 2 && location.search === "?view=guests", p.opened);
  // Home Assistant leaving for another page, the Atlas's among them: nothing here changes, and its entry is not marked.
  tap(p, "/padspan-lights?view=follow&card=robovac");
  check("other-page", p.state.view === "guests" && p.opened.length === 2 && history.state === null, { opened: p.opened, state: history.state });
}
for (const v of ["nonsense", "constructor", "", "toString"]) {
  const p = make();
  tap(p, `/padspan-ha?view=${v}`);
  check("unknown-view", p.state.view === "overview" && p.opened.length === 0, [v, p.opened]);
}
{ // A view this house doesn't have: the screen that is open stays, and stays the linked one.
  const p = make({ guest_tags_enabled: false });
  p._urlPinnedView = "overview";
  for (const v of ["guests", "forensics", "energy", "wifi"]) tap(p, `/padspan-ha?view=${v}`);
  check("not-there", p.state.view === "overview" && p.opened.length === 0 && p._urlPinnedView === "overview", p.opened);
}
{ // The rest of a ?view= link comes with it, as at a page load.
  const p = make();
  tap(p, "/padspan-ha?view=maps&tab=edit&receiver=AA%3ABB");
  check("tab", p.state.view === "maps" && p.state.mapsTab === "edit" && p.state.maps._openRadios?.source === "AA:BB", p.state);
  tap(p, "/padspan-ha?view=traceback&from=100&to=200");
  check("tab", p.opened.join() === "maps,traceback" && p.state._traceback.day === 100000, p.opened);
}
{ // From Traceback, which keeps the screen while it is active (review 3): the link's screen is drawn, and Traceback after it.
  const p = make();
  const menu = (id) => { p._leaveView(id); p.state.view = id; p._scheduleRender(); };
  menu("traceback");
  tap(p, "/padspan-ha?view=guests");
  check("from-traceback", p.shown === "guests" && p.state._traceback.active === false, { shown: p.shown, tb: p.state._traceback });
  menu("traceback");
  check("from-traceback", p.shown === "traceback", p.shown);
  // Yesterday at home's link while Traceback is open: its day, and the next day's.
  for (const day of [1, 2]) {
    tap(p, `/padspan-ha?view=traceback&from=${day}00&to=${day}50`);
    check("from-traceback", p.shown === "traceback" && p.state._traceback.day === day * 100000, { day, tb: p.state._traceback });
  }
  // Follow's from a running playback; a confirm open in Calibration; the guided Setup's step; the phone's menu drawer.
  Object.assign(p.state._traceback, { playing: true, _animTimer: 5 });
  tap(p, "/padspan-ha?follow=ps_1");
  check("from-traceback", p.shown === "follow" && p.state._traceback.playing === false && p.state._traceback._animTimer === null, p.state._traceback);
  Object.assign(p.state, { view: "calibration", _calibTune: { _confirming: true }, _calibBeacon: { _confirming: true }, _setupReturn: "rooms", _focus: {} });
  p.drawer = 0;
  tap(p, "/padspan-ha?view=guests");
  check("from-traceback", !p.state._calibTune._confirming && !p.state._calibBeacon._confirming && !p.state._setupReturn && !p.state._focus && p.drawer > 0, p.state);
}
{ // A Follow alert, twice for the same device.
  const p = make();
  for (const n of [1, 2]) {
    p.state.view = "guests"; p.state._followRequest = null;
    tap(p, "/padspan-ha?follow=ble%3AAA%3ABB%3ACC%3ADD%3AEE%3AFF");
    check("follow", p.state.view === "follow" && p.state._followRequest === "ble:AA:BB:CC:DD:EE:FF" && p.opened.length === n, p.opened);
  }
}

// Follow itself: a phone named by its PadSpan ID is found, and Send Test says which device it is for.
{
  const FOLLOW = await import(pathToFileURL(join(WWW, "views", "follow.js")).href);
  const el = (tag, attrs = {}, kids = []) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") n.className = v; else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
      else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
    }
    for (const c of Array.isArray(kids) ? kids : [kids]) if (c != null) n.appendChild(typeof c === "object" ? c : document.createTextNode(String(c)));
    return n;
  };
  const any = () => new Proxy(() => el("span"), { get: (_t, k) => (k === "then" ? undefined : any()) });
  const orAny = (o) => new Proxy(o, { get: (t, k) => (k in t ? t[k] : any()) });
  const phone = { key: "irk:secret", kind: "private_ble", address: "5A:00:00:00:00:01", padspan_id: "ps_1", user_label: "Phone", room: "Hall" };
  const keys = { key: "ble:x", address: "x", user_label: "Keys", padspan_id: "ps_2" };
  const sent = [], toasts = [];
  const state = { dataMode: "live", complexity: "basic", followedAddrs: new Set(), settings: {}, model: { areas: [], floors: [] },
    live: { snapshot: { objects: { list: [keys, phone] }, ble: { radios: [], advertisements: [] } } },
    _followRequest: "ps_1", _notifyServices: ["notify.mobile_app_pixel"],
    followAlertConfig: { "irk:secret": { notify_service: "notify.mobile_app_pixel" } } };
  const draw = () => FOLLOW.render({ state, toast: (m) => toasts.push(m), hass: { states: {}, user: { is_admin: true } },
    helpers: orAny({ el, esc: String, radioShortId: () => "", helpBtn: () => el("button") }),
    actions: orAny({ wsCall: async (type, d) => { sent.push([type, d]); return {}; } }) });
  let root = draw();
  check("follow-by-id", state.followAddr === "irk:secret" && toasts.length === 0, { addr: state.followAddr, toasts });
  // A link from before, by the device's key, its address or its name.
  for (const old of ["ble:x", "BLE:X", "x", "Keys"]) {
    state.followAddr = "irk:secret"; state._followRequest = old;
    draw();
    check("follow-old-link", state.followAddr === "ble:x" && toasts.length === 0, { old, addr: state.followAddr, toasts });
  }
  state.followAddr = "irk:secret";
  root = draw();
  root._all().find(n => n.localName === "button" && n.textContent === "Send Test")?.click();
  await new Promise(r => globalThis._realSetTimeout(r, 20));
  const test = sent.find(s => s[0] === "padspan_ha/notify_test");
  check("test-sends-key", !!test && test[1].key === "irk:secret"
    && JSON.stringify(test[1].recipients) === JSON.stringify([["notify.mobile_app_pixel", ""]]), sent);
}

{ // Back from the room-scanning app (2026-12-18): PadSpan opened again with no link lands on the walk-through, picking up
  // where it left (views/rough_plan.js reads `resume`); only while this browser's note holds; a link of another page wins.
  const note = (ms) => localStorage.setItem("padspan_scan_walk", JSON.stringify({ floor: "upper", until: Date.now() + ms }));
  note(60000);
  let p = make();
  history.pushState(null, "", "/padspan-ha");
  p.load();
  check("scan-resume-load", p.state.view === "maps" && p.state._roughPlan && p.state._roughPlan.walk === 0 && p.state._roughPlan.resume === true
    && !p.state._roughPlan.linked, p.state);
  p = make();
  history.pushState(null, "", "/padspan-ha?view=guests");
  p.load();
  check("scan-resume-load", p.state.view === "guests" && !p.state._roughPlan, p.state);
  // A wall screen (?kiosk=1, with no view) is never sent to the walk-through (review 2026-12-20).
  p = make();
  history.pushState(null, "", "/padspan-ha?kiosk=1");
  p.load();
  check("scan-no-resume-on-a-wall", p.state.kioskMode === true && p.state.view !== "maps" && !p.state._roughPlan, p.state);
  // The walk-through's own link, at a load and while PadSpan is open: it asks for the note too (step 1 without one).
  for (const how of ["load", "open"]) {
    p = make();
    if (how === "load") { history.pushState(null, "", "/padspan-ha?view=maps&guide=scan"); p.load(); }
    else { tap(p, "/padspan-ha"); tap(p, "/padspan-ha?view=maps&guide=scan"); }
    check("scan-resume-link", p.state.view === "maps" && p.state._roughPlan.walk === 0 && p.state._roughPlan.linked === true && p.state._roughPlan.resume === true, [how, p.state]);
  }
  // A note gone stale, or none: PadSpan opens where it always has.
  note(-1000);
  p = make();
  history.pushState(null, "", "/padspan-ha");
  p.load();
  check("scan-no-note", p.state.view === "overview" && !p.state._roughPlan, p.state);
  localStorage.removeItem("padspan_scan_walk");
  p = make();
  history.pushState(null, "", "/padspan-ha");
  p.load();
  check("scan-no-note", p.state.view === "overview" && !p.state._roughPlan, p.state);
}

process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
