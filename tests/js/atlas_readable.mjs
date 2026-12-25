// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Atlas readable and reachable, nothing moved (UI review 2026-12-24, step 1), run for real under the DOM shim on
// the sidebar's display card (lights_map.js) and the map-alone view (atlas_screen.js):
//
//   words      every rail button says what it is under its icon (Filter, Presets, View, Announce, Live Aboard, Show,
//              Hide; › alone "Controls"), its title and label kept; the map-alone view's own button is no ☰ and
//              says "Controls"
//   drawer     Escape puts an open drawer away (it did not), the press counted by drawer (atlas_rail:<drawer>)
//   filter     a device type picked: "Showing: Motion only" on the map, its ✕ is All again (counted); none for All
//   dimmed     a tap on a device the type dims says why, in Live Aboard's words (counted)
//   zoom       ⚙'s read-out says the zoom as it is (it said 100 % whatever the zoom)
//   wheel      the plain wheel scrolls the page as ever (nothing taken); ctrl or ⌘ + the wheel (a trackpad's pinch)
//              zooms the flat map, stepped by how far it turned, within − and +'s limits, and is always the map's,
//              at a limit too (never the browser's page zoom); a zoom past a limit is never turned back (counted once)
//   badge      the numbered floor badge carries its floor's name, for screen readers and as its tip
//
// usage: atlas_readable.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: atlas_readable.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);
const kept = new Map();
globalThis.localStorage = { getItem: (k) => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => kept.set(k, String(v)), removeItem: (k) => kept.delete(k) };
// The window's key listeners (the shim drops them), and one key pressed with nothing focused.
const winL = [];
const capOf = (o) => o === true || !!(o && o.capture);
globalThis.addEventListener = (t, fn, o) => { winL.push({ t, fn, cap: capOf(o) }); };
globalThis.removeEventListener = (t, fn, o) => { const i = winL.findIndex((l) => l.t === t && l.fn === fn && l.cap === capOf(o)); if (i >= 0) winL.splice(i, 1); };
const key = (k) => {
  let stopped = false;
  const e = { type: "keydown", key: k, target: document.body, composedPath: () => [document.body], stopPropagation() { stopped = true; }, preventDefault() {}, defaultPrevented: false };
  for (const l of winL.filter((l) => l.t === "keydown" && l.cap)) { l.fn(e); if (stopped) break; }
  if (!stopped) for (const l of winL.filter((l) => l.t === "keydown" && !l.cap)) l.fn(e);
  return stopped;
};
// On the page or not, through the tree (the shim has no isConnected of its own).
const proto = Object.getPrototypeOf(document.createElement("div"));
const topOf = (n) => { while (n.parentNode) n = n.parentNode; return n; };
Object.defineProperty(proto, "isConnected", { configurable: true, get() { return topOf(this) === document; } });
proto.getRootNode = function () { return topOf(this); };

const LM = await import(pathToFileURL(join(WWW, "views", "lights_map.js")).href);
const SCREEN = await import(pathToFileURL(join(WWW, "views", "atlas_screen.js")).href);
const ISO = await import(pathToFileURL(join(WWW, "views", "iso_lights.js")).href);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; } };

// ── the house: two floors, a light on each, a motion sensor ─────────────────
const NOW = Date.UTC(2026, 11, 24, 12);
const S = (state, attributes) => ({ state, attributes, last_changed: new Date(NOW - 3600e3).toISOString(), last_updated: new Date(NOW - 3600e3).toISOString() });
const STATES = {
  "light.kitchen": S("on", { friendly_name: "Kitchen pots", brightness: 200, supported_color_modes: ["brightness"] }),
  "light.office":  S("on", { friendly_name: "Office light", brightness: 120 }),
  "binary_sensor.hall_motion": S("off", { friendly_name: "Hall motion", device_class: "motion" }),
};
const AREAS = { "light.kitchen": "Kitchen", "light.office": "Office", "binary_sensor.hall_motion": "Kitchen" };
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }, { id: "upper", name: "Upper", level: 1 }],
  room_geometry_m: { Kitchen: rect("main", 0, 0, 6, 4), Office: rect("upper", 0, 0, 10, 8) },
  light_positions_m: { "light.kitchen": { x_m: 3, y_m: 2, floor_id: "main" }, "light.office": { x_m: 5, y_m: 4, floor_id: "upper" },
                       "binary_sensor.hall_motion": { x_m: 1, y_m: 1, floor_id: "main" } },
};
const L = (() => {
  const all = LM.gatherLights(STATES, AREAS, undefined, "pro", undefined, undefined, undefined, undefined, NOW);
  const byEid = Object.fromEntries(all.map(l => [l.entity_id, l])), byRoom = {};
  for (const l of all) (byRoom[l.area_name] = byRoom[l.area_name] || []).push(l);
  return { byEid, byRoom };
})();
function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of (Array.isArray(children) ? children : [children])) {
    if (c === null || c === undefined) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}
const COUNTED = [];
const newView = () => ({ floorGap: 150, horizGap: 0, focusIdx: 0, zoom: 1 });
// The sidebar's card (lights_panel.js): Pro's display layout, its rail with ★ (a saved look), 📢 and Live Aboard's 🏠.
function card(view, extra = {}) {
  const host = { el, view, floors: MODEL.floors, model: MODEL, byRoom: L.byRoom, hiddenEids: new Set(), lightsByEid: L.byEid, lightsLoading: false,
    tier: "pro", layoutV2: true, displayMode: true, codeChip: true, hitHalo: true, saveView: async () => {}, onHexesBuilt() {},
    screen: { slot: "readable", shownAt: 1 }, showcase: true, showcasePresets: [{ name: "Cozy" }], onApplyPreset() {},
    railActions: [{ icon: "📢", word: "Announce", title: "Announce in a room", onclick() {} }],
    house3d: { slot: "readable", settings: { atlas_3d_enabled: true }, telemetry() {} },
    onClassFilter() {}, classFilter: "all", count: (n) => COUNTED.push(n), toast() {}, ...extra };
  const c = LM.buildLightsMapCard(host);
  document.body.appendChild(c);
  const all = c._all();
  return { c, all, host, stage: all.find(n => n.className === "lv-stage"),
           rail: all.find(n => typeof n.className === "string" && n.className.startsWith("lv-rail")),
           drawers: all.filter(n => typeof n.className === "string" && /\blv-drawer\b/.test(n.className)) };
}
const click = (b) => b && b.dispatchEvent({ type: "click", detail: 1, stopPropagation() {}, preventDefault() {}, composedPath: () => [b] });
const iconOf = (b) => { const i = b.querySelector(".lv-railicon"); return i ? i.textContent : null; };
const wordOf = (b) => { const w = b.querySelector(".lv-railword"); return w ? w.textContent : null; };

await tryCase("words", async () => {
  const k = card(newView());
  const btns = k.rail.children;
  const faces = btns.map(b => [iconOf(b), wordOf(b), b.getAttribute("title"), b.getAttribute("aria-label")]);
  const want = { "☰": "Filter", "★": "Presets", "⚙": "View", "📢": "Announce", "🏠": "Live Aboard", "⋯": "Show", "‹": "Hide" };
  for (const [icon, word] of Object.entries(want)) {
    const f = faces.find(x => x[0] === icon);
    check("words", !!f && f[1] === word, { icon, word, faces });
  }
  const titled = { "☰": "Floors and device types", "★": "Presets — looks and whole house", "⚙": "Zoom and view options", "📢": "Announce in a room", "‹": "Hide the controls" };
  for (const [icon, title] of Object.entries(titled)) {
    const f = faces.find(x => x[0] === icon);
    check("words", !!f && f[2] === title && f[3] === title, { icon, title, f });
  }
  // ‹ hides the rail; alone, › says "Controls".
  const toggle = btns.find(b => iconOf(b) === "‹");
  click(toggle);
  check("words", iconOf(toggle) === "›" && wordOf(toggle) === "Controls" && toggle.getAttribute("aria-label") === "Show the controls", { icon: iconOf(toggle), word: wordOf(toggle) });
  // The map-alone view's own button: not the rail's ☰ (that is Filter), and its word.
  const c2 = el("div", { class: "card lv-mapcard" }), s2 = el("div", { class: "lv-stage" });
  c2.appendChild(s2);
  const sc = SCREEN.flatScreen({ slot: "readable-alone", card: c2, stage: s2, zoom: 1 });
  const solo = sc.anchor.children.find(n => n.className === "lv-alone-solo");
  check("words", !!solo && !solo.textContent.includes("☰") && wordOf(solo) === "Controls" && solo.getAttribute("aria-label") === "Show the controls",
    { text: solo && solo.textContent });
  SCREEN.dropFlatScreen("readable-alone");
  k.c.remove();
});

await tryCase("drawer", async () => {
  COUNTED.length = 0;
  const k = card(newView());
  const filter = k.rail.children.find(b => iconOf(b) === "☰");
  click(filter);
  const open = () => k.drawers.filter(d => /\bopen\b/.test(d.className)).length;
  const was = open();
  const took = key("Escape");
  check("drawer", was === 1 && took && open() === 0 && COUNTED.includes("atlas_rail:layers"), { was, took, now: open(), COUNTED });
  k.c.remove();
});

await tryCase("filter", async () => {
  COUNTED.length = 0;
  const picked = [];
  const k = card(newView(), { classFilter: "motion", onClassFilter: (c) => picked.push(c) });
  const sign = k.all.find(n => n.className === "lv-filter-sign");
  check("filter", !!sign && /Showing: Motion only/.test(sign.textContent), sign && sign.textContent);
  const x = sign && sign.children.find(n => n.className === "lv-filter-clear");
  click(x);
  check("filter", !!x && picked[0] === "all" && COUNTED.includes("atlas_filter:clear") && x.getAttribute("aria-label") === "Show all", { picked, COUNTED });
  k.c.remove();
  const none = card(newView(), { classFilter: "all" });
  check("filter", !none.all.some(n => n.className === "lv-filter-sign"), "no sign for All");
  none.c.remove();
});

await tryCase("dimmed", async () => {
  COUNTED.length = 0;
  const said = [];
  const stage = el("div", { class: "lv-stage" }), svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  stage.appendChild(svg);
  const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
  g.setAttribute("class", "lhex"); g.className = "lhex"; g.setAttribute("pointer-events", "none"); g.dataset.eid = "light.kitchen";
  g.getBoundingClientRect = () => ({ left: 100, top: 100, right: 120, bottom: 120, width: 20, height: 20 });
  svg.appendChild(g);
  stage._psDimmedWord = () => "Motion";
  stage._psCount = (n) => COUNTED.push(n);
  LM.wireUseSurface(stage, { lightsByEid: L.byEid, controlsFor: () => false, openRoom() {}, openFloor() {}, toggle() {}, toast: (m) => said.push(m) });
  svg.dispatchEvent({ type: "click", clientX: 300, clientY: 300, target: svg, stopPropagation() {}, preventDefault() {} });
  const away = said.length;
  svg.dispatchEvent({ type: "click", clientX: 110, clientY: 110, target: svg, stopPropagation() {}, preventDefault() {} });
  check("dimmed", away === 0 && said[0] === "Only Motion takes taps now: the rest is dimmed." && COUNTED.includes("atlas_filter:dimmed_tap"), { said, COUNTED });
});

await tryCase("zoom", async () => {
  const view = newView();
  const k = card(view);
  const btn = (title) => k.all.find(n => n.localName === "button" && n.getAttribute("title") === title);
  const mid = btn("Reset zoom");
  const was = mid && mid.textContent;
  click(btn("Zoom in")); click(btn("Zoom in"));
  const up = mid.textContent;
  click(btn("Zoom out")); click(btn("Zoom out")); click(btn("Zoom out"));
  const down = mid.textContent;
  click(mid);
  check("zoom", was === "100%" && up === "120%" && down === "90%" && mid.textContent === "100%" && view.zoom === 1, { was, up, down, reset: mid.textContent });
  k.c.remove();
});

await tryCase("wheel", async () => {
  COUNTED.length = 0;
  const view = newView();
  const k = card(view);
  const wheel = (deltaY, ctrlKey = true) => { let prevented = false; for (const f of (k.stage._listeners.wheel || [])) f({ type: "wheel", deltaY, deltaMode: 0, ctrlKey, metaKey: false, clientX: 50, clientY: 50, preventDefault() { prevented = true; } }); return prevented; };
  const had = (k.stage._listeners.wheel || []).length;
  const plain = wheel(-100, false), afterPlain = view.zoom;
  wheel(-100);
  const one = view.zoom;
  view.zoom = 1;
  wheel(-4);
  const pinch = view.zoom;
  for (let i = 0; i < 30; i++) wheel(-100);
  const top = view.zoom, atTop = wheel(-100);
  for (let i = 0; i < 60; i++) wheel(100);
  const bottom = view.zoom, atBottom = wheel(100);
  const sideways = wheel(0);
  view.zoom = 3.01;                                           // Edgecut's own zoom, past the buttons' 250 %
  wheel(-100);
  const past = view.zoom;
  check("wheel", had > 0 && !plain && afterPlain === 1 && one > 1.15 && one < 1.25 && pinch > 1 && pinch <= 1.01 && top === 2.5 && atTop
    && bottom === 0.4 && atBottom && past === 3.01
    && COUNTED.filter(n => n === "atlas_zoom:wheel").length === 1, { had, plain, afterPlain, one, pinch, top, atTop, bottom, atBottom, sideways, past, COUNTED });
  k.c.remove();
});

await tryCase("badge", async () => {
  const svg = ISO.buildIsoSVG(MODEL, {}, new Set(), null, 150, 0, {}, false, MODEL.floors, {});
  const badges = [...svg.matchAll(/<g class="lfloor"[^>]*>(<title>[^<]*<\/title>)?/g)].map(m => m[0]);
  check("badge", badges.length === 2 && badges.some(b => /aria-label="Main"/.test(b) && /<title>Main<\/title>/.test(b))
    && badges.some(b => /aria-label="Upper"/.test(b) && /<title>Upper<\/title>/.test(b)), badges);
});

console.log(JSON.stringify({ cases, failures }));
