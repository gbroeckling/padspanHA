// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Live Aboard's ⋯ list, "Show on this screen" (views/live_aboard_show.js),
// run for real inside the real 3D view under the DOM shim with a stub GL, on
// a small house with one of everything the list names:
//
//   button    ⋯ beside the compass, clear of it; the list opens grouped, the
//             alarms ticked and greyed; it closes on ✕, Escape, a tap
//             elsewhere and the idle flight home
//   prefs     a tick is this screen's (prefs, show_<screen>); back at the
//             house's own it is forgotten; nothing of the house is written
//   hide      each line hides what it names and nothing else: lights,
//             strips, fans, readouts, locks, motion's three parts, doors,
//             windows, garage doors, railings, names, outlines, receivers,
//             tags, people, codes, rain, the theme; an alarm never
//   setup     a line this house hasn't set up says so, and "Set it up" goes
//             there through the host (Settings → Atlas → Outdoor weather);
//             ready, a line never says so; no way there, it names the place
//   people    people off for the house: ticking them takes an administrator
//             to the switch (Views ▾ → Show people, marked); anyone else is
//             told an administrator turns it on
//   reset     Back to house defaults forgets every tick, trails and roof too
//   report    each count is a word of the closed list, sent as it happens
//   rest      a poll rebuilds nothing because of the list; at rest no frames
//
// usage: live_aboard_show.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...], lists }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import * as shim from "./dom_shim.mjs";
import { installStubGL } from "./stub_gl.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: live_aboard_show.mjs <www/padspan-ha dir>"); process.exit(2); }
shim.install();
{
  const NP = globalThis.Node.prototype, ap = NP.appendChild, ib = NP.insertBefore, rc = NP.removeChild;
  const leave = (c) => { const p = c && c.parentNode; if (p && p.children) { const i = p.children.indexOf(c); if (i >= 0) p.children.splice(i, 1); } };
  NP.appendChild = function(c){ leave(c); return ap.call(this, c); };
  NP.insertBefore = function(c, ref){ leave(c); return ib.call(this, c, ref); };
  NP.removeChild = function(c){ const r = rc.call(this, c); if (c && c.parentNode === this) c.parentNode = null; return r; };
}
const lists = { window: {}, document: {} };
const listen = (key) => ({
  add: (t, fn) => { (lists[key][t] ||= []).push(fn); },
  remove: (t, fn) => { lists[key][t] = (lists[key][t] || []).filter(f => f !== fn); },
});
const W = listen("window"), Dc = listen("document");
globalThis.addEventListener = W.add; globalThis.removeEventListener = W.remove;
document.addEventListener = Dc.add; document.removeEventListener = Dc.remove;
const fire = (key, type, e) => { for (const fn of [...(lists[key][type] || [])]) fn({ type, ...e }); };
installStubGL();

let clockOff = 0;
const clock0 = performance.now(), date0 = Date.now();
performance.now = () => clock0 + clockOff;
Date.now = () => date0 + clockOff;
const shimRaf = globalThis.requestAnimationFrame;
globalThis.requestAnimationFrame = (fn) => shimRaf(() => fn(performance.now()));
const pendingFrames = () => shim.rafQueue.filter(Boolean).length;

const url = (p) => pathToFileURL(join(WWW, p)).href;
const LA = await import(url("views/live_aboard.js"));
const SHOW = await import(url("views/live_aboard_show.js"));
const HOUSE = await import(url("views/live_aboard_house.js"));
const FO = await import(url("first_open.js"));
const LM = await import(url("views/lights_map.js"));

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => {
  try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; }
};
const settle = async (rounds = 14) => { await shim.flush(rounds); await new Promise(r => globalThis._realSetTimeout(r, 0)); };
async function later(ms, rounds = 8){ clockOff += ms; await settle(rounds); }

// ── a small house with one of everything ────────────────────────────────────
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const ago = (min) => new Date(date0 - min * 60e3).toISOString();
const MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }, { id: "up", name: "Upstairs", level: 1 }],
  floor_elevations: { main: 0, up: 2.8 },
  room_geometry_m: { Kitchen: rect("main", 0, 0, 6, 4), Hall: rect("main", 6, 0, 10, 4), Loft: rect("up", 0, 0, 5, 4), Deck: rect("up", 5, 0, 8, 4) },
  light_positions_m: {
    "light.kitchen_ceiling": { x_m: 3, y_m: 2, floor_id: "main" },
    "light.kitchen_strip": { x_m: 1, y_m: 3.8, floor_id: "main", width_cm: 200, height_cm: 10 },
    "fan.hall_fan": { x_m: 8, y_m: 2, floor_id: "main" },
    "binary_sensor.hall_motion": { x_m: 9, y_m: 1, floor_id: "main" },
    "sensor.hall_temp": { x_m: 7, y_m: 3, floor_id: "main" },
    "lock.back": { x_m: 0.2, y_m: 2, floor_id: "main" },
    "binary_sensor.kitchen_leak": { x_m: 5, y_m: 3, floor_id: "main" },
  },
  rf_barriers_m: [
    { id: "b_door", name: "Back door", material: "wood", floor_id: "main", points_m: [[1, 0], [2, 0]], linked_entity_id: "binary_sensor.back_door" },
    { id: "b_win", name: "Kitchen window", material: "glass", floor_id: "main", points_m: [[3, 0], [5, 0]], linked_entity_id: "binary_sensor.kitchen_window" },
    { id: "b_plain", name: "Hall door", material: "wood", floor_id: "main", points_m: [[6, 1], [6, 2]] },
  ],
  scanner_positions_m: { "AA:BB:CC:DD:EE:01": { x_m: 2, y_m: 1, floor_id: "main", z_m: 2.2 } },
  scanners: {},
};
const BASE = {
  "binary_sensor.back_door": { state: "off", attributes: { friendly_name: "Back door", device_class: "door" } },
  "binary_sensor.kitchen_window": { state: "off", attributes: { friendly_name: "Kitchen window", device_class: "window" } },
  "light.kitchen_ceiling": { state: "on", attributes: { friendly_name: "Kitchen ceiling light", brightness: 200 } },
  "light.kitchen_strip": { state: "on", attributes: { friendly_name: "Kitchen LED strip", brightness: 200 } },
  "fan.hall_fan": { state: "off", attributes: { friendly_name: "Hall fan" } },
  "binary_sensor.hall_motion": { state: "on", attributes: { friendly_name: "Hall motion", device_class: "motion" }, last_changed: ago(1) },
  "sensor.hall_temp": { state: "21.4", attributes: { friendly_name: "Hall temp", device_class: "temperature", unit_of_measurement: "°C" }, last_updated: ago(5) },
  "lock.back": { state: "locked", attributes: { friendly_name: "Back lock" } },
  "binary_sensor.kitchen_leak": { state: "off", attributes: { friendly_name: "Kitchen leak", device_class: "moisture" } },
  "person.alex": { state: "home", attributes: { friendly_name: "Alex", device_trackers: [] } },
  "media_player.tv": { state: "playing", attributes: { friendly_name: "TV" } },
};
// Furniture (the 3D file): a sofa, a TV that is a device, and stairs up.
const piece = (id, kind, x, y, eid, params = {}) => ({ id, recipe: { kind, params, colors: [], width_m: 1, depth_m: 0.8, height_m: 0.9 },
  origin: "build", label: "", floor_id: "main", x_m: x, y_m: y, z_m: 0, rotation: 0, entity_id: eid, entity_reg_id: null });
const PIECES = { fur_00000001: piece("fur_00000001", "sofa", 2, 2, null), fur_00000002: piece("fur_00000002", "tv", 4, 3.5, "media_player.tv"),
                 fur_00000003: piece("fur_00000003", "stairs", 8.5, 2.5, null, { to_floor: "up" }) };
const STATES = Object.fromEntries(Object.entries(BASE).map(([eid, s]) => [eid, { entity_id: eid, last_changed: ago(600), last_updated: ago(600), ...s }]));
const LBE = Object.fromEntries(LM.gatherLights(STATES, {}, {}, "pro", {}, {}, {}, {}, date0).map(l => [l.entity_id, l]));

// ── the host: the sidebar's, with its settings ──────────────────────────────
const SENT = [];
let SCAN = null;                 // a scanned plan's furniture, beside the file (house3d_get's scan_pieces)
const H = { sent: [], went: [], toasts: [], settings: null, admin: true, weather: null, saved: [], audio: null, looks: null, asked: 0, top: null, roomLines: [] };
const store = new Map();
const prefs = { get: (k) => store.get(k) ?? null, set: (k, v) => store.set(k, String(v)) };
const host = document.createElement("padspan-lights-app");
const shadow = document.createElement("#shadow-root");
shadow.host = host;
document.body.appendChild(host);
host.appendChild(shadow);
const SNAP = { objects: { list: [{ key: "ble:keys", kind: "ble", x_m: 4, y_m: 2, floor_id: "main", user_label: "Keys", room: "Kitchen", age_s: 3 }] } };
const SET = (over = {}) => ({ atlas_3d_enabled: true, atlas_3d_people: true, atlas_3d_tags: true, atlas_3d_home_idle_s: 60, ...over });
const P = () => ({ model: MODEL, floors: MODEL.floors, lightsByEid: LBE, hidden: new Set(), topFloorIds: H.top || null, quality: "low",
  telemetry: (name) => { H.sent.push(name); SENT.push(name); }, onTouch: () => {}, states: STATES, config: {}, bearing: 0, saveNorth: null, useApi: () => null,
  haStartedMs: 0, load: async () => ({ data: { schema: 1, pieces: PIECES, lights: {}, openings: {}, devices: {}, figures: {} }, ...(SCAN ? { scan_pieces: SCAN } : {}) }),
  edit: null, furnish: null, mapOnly: true, floorSteps: null, prefs,
  weather: H.weather, weather3d: H.settings && H.settings.atlas_3d_weather,
  showcase: { key: "classic", theme: {} }, look3d: "atlas", atlasLook: { on: false, key: "classic", theme: {} },
  codes: { showcase: false },
  people: H.settings && H.settings.atlas_3d_people ? { snapshot: () => SNAP } : null,
  tags: H.settings && H.settings.atlas_3d_tags ? { snapshot: () => SNAP } : null,
  settings3d: H.settings, admin: H.admin, saveSetting: async (k, v) => { H.saved.push([k, v]); return true; },
  goTo: (t) => H.went.push(t), audio: H.audio, roomAudio: H.looks ? () => { H.asked++; return H.looks; } : null, roomLines: H.roomLines });
let slot = null;
function poll(){
  const c = document.createElement("div"), stage = document.createElement("div");
  c.appendChild(stage);
  const content = shadow.children.find(n => n.className === "content") || shadow.appendChild(Object.assign(document.createElement("div"), { className: "content" }));
  content.replaceChildren(c);
  return slot.attach(stage, P());
}
function inTree(n, top){ for (let x = n; x; x = x.parentNode) if (x === top) return true; return false; }
async function open(key){
  slot = LA.liveAboardSlot(key);
  poll();
  const el = slot.element;
  if (el && !el.getRootNode) el.getRootNode = () => (inTree(el, shadow) ? shadow : el);
  poll();
  await settle(30);
  return slot;
}
const S = () => slot._state();
const q = (sel) => slot.element.querySelector(sel);
const qa = (sel) => slot.element.querySelectorAll(sel);
const click = (b) => b && b.dispatchEvent({ type: "click", detail: 1, stopPropagation() {}, preventDefault() {}, composedPath: () => [b] });
const more = () => q("[data-la3d-more]");
const row = (key) => qa(".la3d-srow").find(r => r.getAttribute("data-show") === key) || null;
const tick = (key) => { const r = row(key); return r ? r.querySelector(".la3d-stick") : null; };
const ticked = (key) => { const t = tick(key); return t ? t.getAttribute("aria-checked") === "true" : null; };
const setupOf = (key) => qa(".la3d-setup").find(r => r.getAttribute("data-setup") === key) || null;
const showPref = () => JSON.parse(store.get("show_show-a") || "{}");
async function toggle(key){ click(tick(key)); await settle(); }

H.settings = SET();
await open("show-a");

// ── the button and the list ─────────────────────────────────────────────────
await tryCase("button: ⋯ beside the compass, clear of it, and the list opens grouped with the alarms ticked and greyed", async () => {
  const b = more(), compass = q(".la3d-compass");
  click(b);
  await settle();
  const groups = qa(".la3d-sgrp").map(g => g.getAttribute("aria-label"));
  const keys = qa(".la3d-srow").map(r => r.getAttribute("data-show"));
  const alarm = tick("alarms");
  // This host hands in no scenes (Mapping's, say): no Scene row line (tests/js/scene_row.mjs has the sidebar's); nor
  // Audio, so no Audio line (its own case below); nor a room sheet's Shades and Thermostats (their own case too); nor
  // Energy, the robot vacuum's card or the Test emergency lighting button (offered through roomLines, as Shades and
  // Thermostats are). Nor Puzzle pieces: the flat Map's layout, never in the 3D look's list; nor Ripple's radio links,
  // drawn on the flat Map only.
  const want = SHOW.SHOW_ITEMS.filter(it => !it.later && !it.homes && !["scenes", "room_controls", "room_shades", "room_climate", "energy", "robot_vacuum", "robot_button", "emergency_button", "puzzle", "ripple_links"].includes(it.key)).map(it => it.key);
  check("button: ⋯ beside the compass, clear of it, and the list opens grouped with the alarms ticked and greyed",
    b && compass && b.parentNode === compass.parentNode && b.textContent === "⋯" && b.getAttribute("aria-expanded") === "true"
    && S().show.menu.open && groups.length === SHOW.SHOW_GROUPS.length && want.every(k => keys.includes(k)) && !keys.includes("scenes") && !keys.includes("puzzle")
    && alarm && alarm.getAttribute("aria-checked") === "true" && alarm.getAttribute("aria-disabled") === "true"
    && H.sent.includes("house3d_show:opened"),
    { groups, keys, sent: H.sent });
});
await tryCase("button: the list closes on ✕, Escape, a tap elsewhere, and the flight home", async () => {
  click(q(".la3d-sx")); await settle();
  const x = !S().show.menu.open;
  click(more()); await settle();
  fire("window", "keydown", { key: "Escape" }); await settle();
  const esc = !S().show.menu.open;
  click(more()); await settle();
  const canvas = q("canvas");
  fire("window", "pointerdown", { composedPath: () => [canvas, slot.element] }); await settle();
  const away = !S().show.menu.open;
  click(more()); await settle();
  slot._panel().goHome(); await settle();
  const home = !S().show.menu.open;
  check("button: the list closes on ✕, Escape, a tap elsewhere, and the flight home", x && esc && away && home, { x, esc, away, home });
});
await tryCase("button: an open list or menu sits over Vacation Mode's banner, which is on top again once it closes", async () => {
  // The banner (styles.css .lv-vacation) is pinned dead centre above the map
  // (z 40); while the list or Views ▾ is open the panel's element says so,
  // and the view's own rule puts the banner under its menus.
  const marked = () => host.hasAttribute("data-la3d-menu");
  const was = marked();
  click(more()); await settle();
  const list = marked();
  click(q(".la3d-sx")); await settle();
  const listShut = !marked();
  const views = qa("button").find(b => (b.textContent || "").startsWith("Views"));
  click(views); await settle();
  const menu = marked() && S().screen.menu;
  click(views); await settle();
  const menuShut = !marked() && !S().screen.menu;
  const css = qa("style").map(s => s.textContent).join("\n");
  const z = (re) => { const m = re.exec(css); return m ? Number(m[1]) : null; };
  const bannerZ = z(/:host\(\[data-la3d-menu\]\) \.lv-mapcard > \.lv-vacation\{z-index:(\d+)\}/);
  const menuZ = z(/\.la3d-menu\{position:absolute;z-index:(\d+)/), showZ = z(/\.la3d-show\{position:absolute;[^}]*?z-index:(\d+)/);
  check("button: an open list or menu sits over Vacation Mode's banner, which is on top again once it closes",
    !was && list && listShut && views && menu && menuShut && bannerZ !== null && bannerZ < menuZ && bannerZ < showZ,
    { was, list, listShut, views: !!views, menu, menuShut, bannerZ, menuZ, showZ });
});

await tryCase("button: in full screen an open list leaves Vacation Mode's banner over the map, not behind it", async () => {
  // Full screen, the view covers the panel (z COVER_Z) in its own layer, so
  // the banner's "under the menus" z 4 put it behind the map (2026-11-09).
  // While covered it stays over the map; the list's box is cut out of it.
  host.requestFullscreen = function(){ document.fullscreenElement = this; fire("document", "fullscreenchange", {}); return Promise.resolve(); };
  document.exitFullscreen = () => { document.fullscreenElement = null; fire("document", "fullscreenchange", {}); return Promise.resolve(); };
  document.fullscreenEnabled = true;
  click(q("[data-la3d-full]").querySelector("button")); await settle(2);
  const cover = S().screen.cover, coverZ = Number(slot.element.style.zIndex);
  click(more()); await settle();
  const css = qa("style").map(s => s.textContent).join("\n");
  const m = /:host\(\[data-la3d-menu\]\) \.lv-mapcard > \.lv-vacation\.lv-vacation\{z-index:(\d+)/.exec(css);
  click(q(".la3d-sx")); await settle();
  document.fullscreenElement = null; fire("document", "fullscreenchange", {}); await settle(2);
  const out = !S().screen.cover && !/\.lv-vacation\.lv-vacation/.test(qa("style").map(s => s.textContent).join("\n"));
  delete host.requestFullscreen; delete document.exitFullscreen;
  check("button: in full screen an open list leaves Vacation Mode's banner over the map, not behind it",
    cover && m && Number(m[1]) > coverZ && out, { cover, coverZ, bannerZ: m && Number(m[1]), out });
});

// ── a tick is this screen's ─────────────────────────────────────────────────
// "Tap a light to switch it" is on for every house (a tap switched a light
// before the line existed); a screen unticks it (a wall in a busy room), and
// ticked again it is forgotten (the house's own again). Counted like any line.
await tryCase("prefs: Tap a light to switch it is on for the house, in Lights; unticked it is this screen's, ticked again forgotten", async () => {
  click(more()); await settle();
  const grp = qa(".la3d-sgrp").find(g => g.getAttribute("aria-label") === "Lights");
  const inLights = !!grp && grp.querySelectorAll(".la3d-srow").some(r => r.getAttribute("data-show") === "light_taps");
  const first = { on: S().show.on.light_taps, ticked: ticked("light_taps"), text: row("light_taps").textContent, pref: showPref() };
  await toggle("light_taps");
  const off = { pref: showPref(), on: S().show.on.light_taps, ticked: ticked("light_taps"), dot: S().show.menu.changed };
  await toggle("light_taps");
  const back = { pref: showPref(), on: S().show.on.light_taps, ticked: ticked("light_taps"), dot: S().show.menu.changed };
  click(q(".la3d-sx")); await settle();
  check("prefs: Tap a light to switch it is on for the house, in Lights; unticked it is this screen's, ticked again forgotten",
    inLights && first.on === true && first.ticked === true && /Tap a light to switch it/.test(first.text) && /Here and on the flat Map/.test(first.text)
    && !("light_taps" in first.pref) && off.pref.light_taps === false && off.on === false && off.ticked === false && off.dot
    && !("light_taps" in back.pref) && back.on === true && back.ticked === true && !back.dot && !store.has("show_show-b")
    && H.sent.includes("house3d_show:hide:light_taps") && H.sent.includes("house3d_show:show:light_taps") && H.saved.length === 0,
    { inLights, first, off, back });
});
await tryCase("prefs: a tick is this screen's; back at the house's own it is forgotten; nothing of the house is written", async () => {
  click(more()); await settle();
  await toggle("motion_sensors");
  const off = { pref: showPref(), on: S().show.on.motion_sensors, ticked: ticked("motion_sensors"), dot: S().show.menu.changed };
  await toggle("motion_sensors");
  const back = { pref: showPref(), on: S().show.on.motion_sensors, ticked: ticked("motion_sensors"), dot: S().show.menu.changed };
  // Another screen of this browser is not touched.
  check("prefs: a tick is this screen's; back at the house's own it is forgotten; nothing of the house is written",
    off.pref.motion_sensors === false && off.on === false && off.ticked === false && off.dot
    && !("motion_sensors" in back.pref) && back.on === true && back.ticked === true && !back.dot && H.saved.length === 0 && !store.has("show_show-b"),
    { off, back, saved: H.saved });
});

// ── what each line hides ────────────────────────────────────────────────────
const fixtures = () => S().fixtures.map(f => f.eid).sort();
await tryCase("hide: lights, LED strips and fans each hide only their own fixtures", async () => {
  const all = fixtures();
  await toggle("lights");
  const noLights = fixtures();
  await toggle("strips");
  const noStrips = fixtures();
  await toggle("fans");
  const none = fixtures();
  await toggle("lights"); await toggle("strips"); await toggle("fans");
  const again = fixtures();
  check("hide: lights, LED strips and fans each hide only their own fixtures",
    all.join() === "fan.hall_fan,light.kitchen_ceiling,light.kitchen_strip" && noLights.join() === "fan.hall_fan,light.kitchen_strip"
    && noStrips.join() === "fan.hall_fan" && none.length === 0 && again.join() === all.join(), { all, noLights, noStrips, none, again });
});
await tryCase("hide: Light glow leaves the bulbs and takes the glow, pools and lamps away", async () => {
  await later(500, 30);
  const before = { halos: S().look.halos, lamps: S().lamps.length };
  await toggle("glow");
  await later(500, 30);
  const after = { halos: S().look.halos, lamps: S().lamps.length, fixtures: fixtures().length };
  await toggle("glow");
  check("hide: Light glow leaves the bulbs and takes the glow, pools and lamps away",
    before.halos > 0 && after.halos === 0 && after.lamps === 0 && after.fixtures === 3, { before, after });
});
await tryCase("hide: readouts and locks go; the leak alarm never does", async () => {
  const chips0 = S().chips.length, marks0 = S().marks.map(m => m.eid || m.kind);
  await toggle("readouts"); await toggle("locks");
  const chips1 = S().chips.length, marks1 = S().marks.map(m => m.eid || m.kind);
  // The alarm's line can't be unticked.
  click(tick("alarms")); await settle();
  const marks2 = S().marks.map(m => m.eid || m.kind);
  await toggle("readouts"); await toggle("locks");
  check("hide: readouts and locks go; the leak alarm never does",
    chips0 === 1 && chips1 === 0 && marks0.length === 2 && marks1.length === 1 && JSON.stringify(marks1).includes("leak") && marks2.length === 1
    && !("alarms" in showPref()), { chips0, chips1, marks0, marks1, marks2 });
});
await tryCase("hide: motion's three parts, each on its own; the Motion chip goes with motion in rooms", async () => {
  const L = () => S().motionLayer;
  await toggle("motion_sensors");
  const a = L().parts, shown = L().sensors.some(s => s.shown);
  await toggle("motion_sensors"); await toggle("motion_rooms");
  const b = { parts: L().parts, fill: L().patches.map(p => p.fill), chip: S().motionChip.shown };
  await toggle("motion_rooms"); await toggle("motion_reach");
  const c = L().parts;
  await toggle("motion_reach");
  await later(200, 20);
  check("hide: motion's three parts, each on its own; the Motion chip goes with motion in rooms",
    a.sensor === false && a.room && a.reach && !shown && b.parts.room === false && b.parts.sensor && b.fill.every(f => f === 0) && b.chip === false
    && c.reach === false && c.sensor && c.room && L().parts.room && S().motionChip.shown, { a, shown, b, c, chip: S().motionChip });
});
await tryCase("hide: doors, windows and railings go from the walls; the doorway stays open", async () => {
  const kinds = (pred) => S().show.walls.filter(pred).map(w => w.drawn);
  const d0 = kinds(w => w.kind === "door"), w0 = kinds(w => w.kind === "window");
  await toggle("doors");
  const d1 = kinds(w => w.kind === "door"), w1 = kinds(w => w.kind === "window");
  await toggle("windows");
  const w2 = kinds(w => w.kind === "window");
  await toggle("doors"); await toggle("windows");
  const d3 = kinds(w => w.kind === "door"), w3 = kinds(w => w.kind === "window");
  check("hide: doors, windows and railings go from the walls; the doorway stays open",
    d0.length >= 2 && d0.every(Boolean) && w0.length === 1 && w0[0] && d1.every(v => !v) && w1[0] && !w2[0] && d3.every(Boolean) && w3[0],
    { d0, w0, d1, w1, w2, d3, w3 });
});
await tryCase("hide: room names and outlines, receivers, tags, people, codes, rain and the theme", async () => {
  const tracked = () => S().tracked.map(t => t.kind).sort();
  const t0 = tracked();
  await toggle("radios");
  const noRadios = tracked();
  await toggle("tags");
  const noTags = tracked();
  await toggle("people");
  await toggle("radios"); await toggle("tags"); await toggle("people");
  const t3 = tracked();
  await toggle("room_names");
  await later(200, 20);
  const names = S().names.filter(n => n.shown).length;
  await toggle("room_names");
  await later(200, 20);
  const namesBack = S().names.filter(n => n.shown).length;
  await toggle("theme");
  const theme = S().look.key, stillOpen = S().show.menu.open;
  await toggle("theme");
  const themeBack = S().look.key;
  const codesOn = S().codes;
  await toggle("codes");
  const codesOff = S().codes;
  await toggle("codes");
  check("hide: room names and outlines, receivers, tags, people, codes, rain and the theme",
    t0.includes("scanner") && t0.includes("beacon") && !noRadios.includes("scanner") && noRadios.includes("beacon") && !noTags.includes("beacon")
    && JSON.stringify(t3) === JSON.stringify(t0) && names === 0 && namesBack > 0 && theme === "classic" && stillOpen && themeBack !== "classic" && codesOn.chips.length > 0 && codesOff.chips.length === 0,
    { t0, noRadios, noTags, t3, names, namesBack, theme, themeBack, codesOn, codesOff, stillOpen });
});

await tryCase("hide: railings, furniture, devices in furniture and stairs, room and floor outlines", async () => {
  const rails = () => S().show.walls.filter(w => w.kind === "rail").map(w => w.drawn);
  const pieces = () => S().pieces.map(x => x.id || x.key || JSON.stringify(x).slice(0, 20)).sort();
  const r0 = rails(), p0 = pieces(), e0 = S().show.edges, pl0 = S().show.plates;
  await toggle("railings");
  const r1 = rails();
  await toggle("furniture");
  const p1 = pieces();
  await toggle("devices");
  const p2 = pieces();
  await toggle("stairs");
  const p3 = pieces();
  await toggle("room_outlines"); await toggle("floor_outlines");
  const e1 = S().show.edges, pl1 = S().show.plates;
  for (const k of ["railings", "furniture", "devices", "stairs", "room_outlines", "floor_outlines"]) await toggle(k);
  check("hide: railings, furniture, devices in furniture and stairs, room and floor outlines",
    r0.length > 0 && r0.every(Boolean) && r1.every(v => !v) && p0.length === 3 && p1.length === 2 && p2.length === 1 && p3.length === 0
    && rails().every(Boolean) && pieces().length === 3 && e0.some(Boolean) && e1.every(v => !v) && pl0.length > 0 && pl0.every(Boolean) && pl1.every(v => !v)
    && S().show.edges.some(Boolean) && S().show.plates.every(Boolean), { r0, r1, p0, p1, p2, p3, e0, e1, pl0, pl1 });
});

// ── not set up ──────────────────────────────────────────────────────────────
await tryCase("setup: rain with no weather source says so, and Set it up goes to Settings → Atlas → Outdoor weather", async () => {
  H.sent.length = 0;
  const line = setupOf("rain");
  const text = line ? line.textContent : "";
  const ready = ["lights", "strips", "fans", "motion_sensors", "readouts", "locks", "doors", "windows", "radios", "tags", "people", "codes", "room_names"]
    .filter(k => setupOf(k));
  const seen = H.sent.filter(n => n === "house3d_show:setup_seen:rain").length;
  click(line && line.querySelector("button"));
  await settle();
  check("setup: rain with no weather source says so, and Set it up goes to Settings → Atlas → Outdoor weather",
    /Rain and snow aren't set up yet/.test(text) && /Set it up/.test(text) && ticked("rain") === null && ready.length === 0
    && H.went.length === 1 && H.went[0].view === "settings" && H.went[0].tab === "atlas" && H.went[0].part === "atlas_weather"
    && H.sent.includes("house3d_show:setup_go:rain") && !S().show.menu.open,
    { text, ready, went: H.went, sent: H.sent, seen });
  // Seen again on another opening: counted once a page load.
  click(more()); await settle();
  check("setup: a line seen is counted once a page load", SENT.filter(n => n === "house3d_show:setup_seen:rain").length === 1, SENT);
});
await tryCase("setup: with a weather source rain is ready and says nothing; with no way there the line names the place", async () => {
  H.weather = { settings: { atlas_weather_enabled: true, atlas_weather_condition_entity: "weather.home" }, states: { "weather.home": { state: "sunny" } }, entities: {} };
  poll(); await settle();
  click(more()); click(more()); await settle();
  const ready = !setupOf("rain") && ticked("rain") === true;
  H.weather = null;
  const goTo = P.goTo;
  const P0 = P;
  // A host with no way there (Basic): the line names the place, with no button.
  const saved = H.admin;
  slot.attach(document.createElement("div"), { ...P0(), goTo: null });
  poll();
  const p1 = { ...P0(), goTo: null };
  const c = document.createElement("div"), stage = document.createElement("div"); c.appendChild(stage);
  shadow.children.find(n => n.className === "content").replaceChildren(c);
  slot.attach(stage, p1); await settle();
  click(more()); click(more()); await settle();
  const line = setupOf("rain");
  const named = line ? line.textContent : "";
  const button = line ? !!line.querySelector("button") : null;
  H.admin = saved; void goTo;
  poll(); await settle();
  check("setup: with a weather source rain is ready and says nothing; with no way there the line names the place",
    ready && /Settings → Atlas → Outdoor weather/.test(named) && button === false, { ready, named, button });
});

// ── people off for the house ────────────────────────────────────────────────
await tryCase("people: off for the house, ticking People takes an administrator to the switch in Views ▾", async () => {
  H.settings = SET({ atlas_3d_people: false }); poll(); await settle();
  H.sent.length = 0;
  click(more()); click(more()); await settle();
  const line = setupOf("people") ? setupOf("people").textContent : "";
  click(tick("people")); await settle();
  const menu = q(".la3d-menu");
  const sw = menu ? menu.querySelectorAll("button").find(b => b.textContent.startsWith("Show people")) : null;
  check("people: off for the house, ticking People takes an administrator to the switch in Views ▾",
    /People are off for the whole house/.test(line) && !S().show.menu.open && !!sw && /fbbf24/.test(sw.style.outline || "")
    && H.sent.includes("house3d_show:permission:people") && H.saved.length === 0, { line, sw: sw && sw.textContent, sent: H.sent });
});
await tryCase("people: anyone else is told an administrator turns it on, and nothing opens", async () => {
  H.admin = false; poll(); await settle();
  click(q("[data-la3d-saved]").querySelector("button")); await settle();      // close the Views menu
  click(more()); await settle();
  const line = setupOf("people") ? setupOf("people").textContent : "";
  const btn = setupOf("people") ? setupOf("people").querySelector("button") : "none";
  const links = qa(".la3d-slink").length;
  click(tick("people")); await settle();
  const toast = q(".la3d-toast");
  H.admin = true; H.settings = SET(); poll(); await settle();
  check("people: anyone else is told an administrator turns it on, and nothing opens",
    /an administrator turns them on \(Views ▾, or View ▾ on a phone → Show people\)/.test(line) && !btn && links === 0 && toast && /administrator/.test(toast.textContent)
    && !q(".la3d-menu"), { line, toast: toast && toast.textContent });
});

// ── back to house defaults ──────────────────────────────────────────────────
await tryCase("reset: Back to house defaults forgets every tick, trails and roof too", async () => {
  if (!S().show.menu.open) { click(more()); await settle(); }
  await toggle("doors"); await toggle("lights"); await toggle("roof");
  const had = { pref: showPref(), roof: store.get("roof_show-a") };
  H.sent.length = 0;
  click(q(".la3d-sreset")); await settle();
  check("reset: Back to house defaults forgets every tick, trails and roof too",
    had.pref.doors === false && had.pref.lights === false && had.roof === "off" && Object.keys(showPref()).length === 0
    && store.get("roof_show-a") === "auto" && fixtures().length === 3 && S().show.walls.filter(w => w.kind === "door").every(w => w.drawn)
    && H.sent.includes("house3d_show:reset") && !S().show.menu.changed, { had, sent: H.sent });
});

// ── the report ──────────────────────────────────────────────────────────────
await tryCase("report: every count sent is a word of the closed list", async () => {
  // The 3D view's closed list: its words, its graphics counters (GFX_EVENTS), and how long it took to open
  // (client_load:atlas_3d, first_open.js), all on the backend's.
  const all = new Set([...HOUSE.HOUSE3D_EVENTS, ...HOUSE.GFX_EVENTS, ...FO.CLIENT_LOAD.map(b => `client_load:atlas_3d:${b}`)]);
  const sent = [...new Set(SENT)];
  check("report: every count sent is a word of the closed list",
    SHOW.SHOW_EVENTS.every(e => all.has(e)) && SENT.every(n => all.has(n)) && SENT.length > 10, { bad: sent.filter(n => !all.has(n)) });
});

// ── at rest ─────────────────────────────────────────────────────────────────
await tryCase("rest: with lines hidden a poll rebuilds nothing, and at rest no frames", async () => {
  await toggle("lights"); await toggle("doors"); await toggle("motion_sensors"); await toggle("readouts");
  click(q(".la3d-sx")); await settle();
  await later(1000, 40);
  const w0 = { ...S().work }, f0 = S().frames;
  for (let i = 0; i < 4; i++) { poll(); await later(5000, 10); }
  const w1 = S().work;
  await later(60000, 30);
  const s = S();
  check("rest: with lines hidden a poll rebuilds nothing, and at rest no frames",
    w1.shells === w0.shells && w1.lights === w0.lights && w1.sensors === w0.sensors && w1.reads === w0.reads
    && s.frames - f0 <= 4 && pendingFrames() === 0, { w0, w1, frames: s.frames - f0, liveMs: s.liveMs });
});

// ── a screen opened with ticks of its own ───────────────────────────────────
await tryCase("button: a screen opened with ticks of its own wears the dot from the start, in the accent, plainly", async () => {
  // A real wall screen, 2026-11-07: three lines unticked there, and no dot after a reload.
  store.set("show_show-c", JSON.stringify({ room_names: false, room_outlines: false, floor_outlines: false }));
  const a = slot;
  await open("show-c");
  const dot = S().show.menu.changed && more().classList.contains("la3d-changed");
  const css = qa("style").map(s => s.textContent).join("\n");
  const m = /\.la3d-more\.la3d-changed::after\{[^}]*?width:(\d+)px;height:(\d+)px;[^}]*?background:var\(--accent,#52b788\)/.exec(css);
  LA.releaseLiveAboardSlot("show-c");
  slot = a;
  check("button: a screen opened with ticks of its own wears the dot from the start, in the accent, plainly",
    dot && m && Number(m[1]) >= 14 && Number(m[2]) >= 14, { dot, css: m && m[0] });
});

// ── furniture from a phone's room scan (2026-11-16) ─────────────────────────────────────────────────────────────────
await tryCase("scan furniture: off unless a screen ticks it; ticked, the scan's pieces are drawn beside the file's; unticked, gone", async () => {
  const name = "scan furniture: off unless a screen ticks it; ticked, the scan's pieces are drawn beside the file's; unticked, gone";
  const ids = () => S().pieces.map(x => String(x.id || x.key || "")).sort();
  const a = slot;
  SCAN = { scan_m_0: { id: "scan_m_0", recipe: { kind: "table", params: {}, colors: [], width_m: 1.2, depth_m: 0.8, height_m: 0.75 }, origin: "scan", label: "Table",
                       library_id: null, submission_id: null, floor_id: PIECES.fur_00000001.floor_id, x_m: 6, y_m: 6, z_m: 0, rotation: 0, entity_id: null, entity_reg_id: null } };
  // One the house's own sofa already stands on: one thing in one place is drawn once (review 2026-11-16).
  SCAN.scan_m_1 = { ...SCAN.scan_m_0, id: "scan_m_1", x_m: PIECES.fur_00000001.x_m, y_m: PIECES.fur_00000001.y_m };
  await open("show-d"); await settle();
  const off = ids();                                   // the house's own: off (dflt false), though the scan has furniture
  click(more()); await settle();                       // the list, open
  const listed = !!row("scan_furniture") && ticked("scan_furniture") === false;
  await toggle("scan_furniture");
  const on = ids(), pref = JSON.parse(store.get("show_show-d") || "{}");
  await toggle("scan_furniture");
  const back = ids();
  LA.releaseLiveAboardSlot("show-d");
  SCAN = null; slot = a;
  check(name, listed && !off.includes("scan_m_0") && on.includes("scan_m_0") && off.every(i => on.includes(i)) && on.length === off.length + 1
    && !on.includes("scan_m_1") && pref.scan_furniture === true && !back.includes("scan_m_0") && SHOW.SHOW_ITEMS.find(i => i.key === "scan_furniture").dflt === false, { off, on, back, pref });
});

// ── Audio (the owner, 2026-11-25: "In the pulldown where you have room controls, that should say audio!!! And the
// setup card for audio should be accessible there"; his wall shows this look) ─────────────────────────────────────────
await tryCase("setup: Audio is listed where the host hands it, says Audio, and its Set up › opens the matching card, ticked or not", async () => {
  const name = "setup: Audio is listed where the host hands it, says Audio, and its Set up › opens the matching card, ticked or not";
  const opened = [];
  const listOpen = async () => { if (S().show.menu.open) { click(more()); await settle(); } click(more()); await settle(); };
  H.audio = null; poll(); await settle(); await listOpen();
  const none = !row("room_controls");
  // An administrator: the line, its words, and Set up › whatever the tick; the list closes, nothing is ticked by it.
  H.audio = { setup: () => opened.push("card") }; poll(); await settle(); await listOpen();
  const r = row("room_controls"), words = r && r.querySelector(".la3d-sname").textContent, link = r && r.querySelector(".la3d-slink");
  const said = [words, link && link.textContent, link && link.getAttribute("data-go"), ticked("room_controls")];
  click(link); await settle();
  const closed = !S().show.menu.open;
  await listOpen(); await toggle("room_controls");
  click(row("room_controls").querySelector(".la3d-slink")); await settle();
  const tickedNow = JSON.parse(store.get("show_show-a") || "{}").room_controls === true;
  // A wall's list (no way to Settings or Mapping) still has it: the card opens over the view, no page is left.
  const wasGo = H.admin; H.admin = false;
  const p1 = { ...P(), goTo: null, kiosk: true };
  const c = document.createElement("div"), stage = document.createElement("div"); c.appendChild(stage);
  shadow.children.find(n => n.className === "content").replaceChildren(c);
  slot.attach(stage, p1); await settle(); await listOpen();
  const wall = !!(row("room_controls") && row("room_controls").querySelector(".la3d-slink"));
  H.admin = wasGo;
  // Someone the host hands no setup (not an administrator): the line, no link.
  H.audio = { setup: null }; poll(); await settle(); await listOpen();
  const plain = !!row("room_controls") && !row("room_controls").querySelector(".la3d-slink");
  if (S().show.menu.open) { click(more()); await settle(); }
  store.delete("show_show-a"); H.audio = null; poll(); await settle();
  check(name, none && JSON.stringify(said) === JSON.stringify(["Audio", "Set up ›", "audio_setup", false]) && closed && tickedNow
    && JSON.stringify(opened) === JSON.stringify(["card", "card"]) && wall && plain, { none, said, closed, tickedNow, opened, wall, plain });
});

// ── A room sheet's Shades and Thermostats (the owner, 2026-11-26: "Shades should go with doors and Windows", "Thermostats
// in climate and air quality"): each listed only where the host hands its line, in its own group, off until ticked ──
await tryCase("setup: Shades and Thermostats are listed only where the host hands them, Shades with the doors and windows, Thermostats with the sensors, off until ticked", async () => {
  const name = "setup: Shades and Thermostats are listed only where the host hands them, Shades with the doors and windows, Thermostats with the sensors, off until ticked";
  const listOpen = async () => { if (S().show.menu.open) { click(more()); await settle(); } click(more()); await settle(); };
  const groupOf = (k) => { const r = row(k), g = r && r.closest(".la3d-sgrp"); return g && g.getAttribute("aria-label"); };
  H.roomLines = []; poll(); await settle(); await listOpen();
  const none = !row("room_shades") && !row("room_climate");
  H.roomLines = ["room_shades"]; poll(); await settle(); await listOpen();
  const shadesOnly = !!row("room_shades") && !row("room_climate");      // no Climate map: no Thermostats line
  H.roomLines = ["room_shades", "room_climate"]; poll(); await settle(); await listOpen();
  const both = [groupOf("room_shades"), groupOf("room_climate"), row("room_shades").querySelector(".la3d-sname").textContent,
    row("room_climate").querySelector(".la3d-sname").textContent, ticked("room_shades"), ticked("room_climate")];
  await toggle("room_shades");
  const kept = JSON.parse(store.get("show_show-a") || "{}").room_shades === true;
  if (S().show.menu.open) { click(more()); await settle(); }
  store.delete("show_show-a"); H.roomLines = []; poll(); await settle();
  check(name, none && shadesOnly && JSON.stringify(both) === JSON.stringify(["Doors, windows and locks", "Motion and sensors", "Shades", "Thermostats", false, false]) && kept,
    { none, shadesOnly, both, kept });
});

// ── Energy (the add-on, the owner, 2026-11-26): listed only where the host hands its line (the house has Energy on and
// the add-on), with the house's lines, off until ticked ──
await tryCase("setup: Energy is listed only where the host hands it, with the house's lines, off until ticked", async () => {
  const name = "setup: Energy is listed only where the host hands it, with the house's lines, off until ticked";
  const listOpen = async () => { if (S().show.menu.open) { click(more()); await settle(); } click(more()); await settle(); };
  const groupOf = (k) => { const r = row(k), g = r && r.closest(".la3d-sgrp"); return g && g.getAttribute("aria-label"); };
  H.roomLines = ["room_shades"]; poll(); await settle(); await listOpen();
  const none = !row("energy");
  H.roomLines = ["room_shades", "energy"]; poll(); await settle(); await listOpen();
  const said = [groupOf("energy"), row("energy") && row("energy").querySelector(".la3d-sname").textContent, ticked("energy")];
  await toggle("energy");
  const kept = JSON.parse(store.get("show_show-a") || "{}").energy === true;
  if (S().show.menu.open) { click(more()); await settle(); }
  store.delete("show_show-a"); H.roomLines = []; poll(); await settle();
  check(name, none && JSON.stringify(said) === JSON.stringify(["The house", "Energy", false]) && kept, { none, said, kept });
});

// ── The robot vacuum's card (the Robot vacuum add-on, the owner, 2026-11-27): listed only where the host hands its line
// (the house has Robot Vacuum Import on and the add-on), with the house's lines, off until ticked (the owner,
// 2026-11-30: "Too cluttery to have that full card showing all the time"), flat too ──
await tryCase("setup: the robot vacuum's card is listed only where the host hands it, with the house's lines, off until ticked", async () => {
  const name = "setup: the robot vacuum's card is listed only where the host hands it, with the house's lines, off until ticked";
  const listOpen = async () => { if (S().show.menu.open) { click(more()); await settle(); } click(more()); await settle(); };
  const groupOf = (k) => { const r = row(k), g = r && r.closest(".la3d-sgrp"); return g && g.getAttribute("aria-label"); };
  H.roomLines = ["room_shades"]; poll(); await settle(); await listOpen();
  const none = !row("robot_vacuum");
  H.roomLines = ["room_shades", "robot_vacuum"]; poll(); await settle(); await listOpen();
  const said = [groupOf("robot_vacuum"), row("robot_vacuum") && row("robot_vacuum").querySelector(".la3d-sname").textContent, ticked("robot_vacuum")];
  await toggle("robot_vacuum");
  const kept = JSON.parse(store.get("show_show-a") || "{}").robot_vacuum === true;
  if (S().show.menu.open) { click(more()); await settle(); }
  store.delete("show_show-a"); H.roomLines = []; poll(); await settle();
  const item = SHOW.SHOW_ITEMS.find(it => it.key === "robot_vacuum");
  const flat = !!item && item.flat === true && item.dflt === false && SHOW.FLAT_KEYS.includes("robot_vacuum") && SHOW.SHOW_KEYS.includes("robot_vacuum");
  check(name, none && JSON.stringify(said) === JSON.stringify(["The house", "Robovac", false]) && kept && flat, { none, said, kept, flat });
});

// ── The robot's round button (the owner, 2026-11-30: "it's the robovac button i wanted to be able to turn off in the
// pull down"): its own line, listed only where the host hands it, right after the card's, ticked until unticked, flat too ──
await tryCase("setup: the robot's round button has its own line, listed where the host hands it, after the card's, ticked until unticked", async () => {
  const name = "setup: the robot's round button has its own line, listed where the host hands it, after the card's, ticked until unticked";
  const listOpen = async () => { if (S().show.menu.open) { click(more()); await settle(); } click(more()); await settle(); };
  const groupOf = (k) => { const r = row(k), g = r && r.closest(".la3d-sgrp"); return g && g.getAttribute("aria-label"); };
  H.roomLines = ["room_shades", "robot_vacuum"]; poll(); await settle(); await listOpen();
  const none = !row("robot_button");
  H.roomLines = ["room_shades", "robot_vacuum", "robot_button"]; poll(); await settle(); await listOpen();
  const keys = qa(".la3d-srow").map(r => r.getAttribute("data-show"));
  const after = keys.indexOf("robot_button") === keys.indexOf("robot_vacuum") + 1;
  const said = [groupOf("robot_button"), row("robot_button") && row("robot_button").querySelector(".la3d-sname").textContent, ticked("robot_button")];
  await toggle("robot_button");
  const kept = JSON.parse(store.get("show_show-a") || "{}").robot_button === false;
  if (S().show.menu.open) { click(more()); await settle(); }
  store.delete("show_show-a"); H.roomLines = []; poll(); await settle();
  const item = SHOW.SHOW_ITEMS.find(it => it.key === "robot_button");
  const flat = !!item && item.flat === true && item.dflt === undefined && SHOW.FLAT_KEYS.includes("robot_button") && SHOW.SHOW_KEYS.includes("robot_button");
  check(name, none && after && JSON.stringify(said) === JSON.stringify(["The house", "Robovac button", true]) && kept && flat,
    { none, after, keys, said, kept, flat });
});

// ── Audio's speakers in 3D (the owner, 2026-11-25: "Yes, add them in 3D") ──────────────────────────────────────────
await tryCase("setup: Audio ticked, the flat map's speaker at a room's name in 3D: on, muted, none while off; a tap is the room's", async () => {
  const name = "setup: Audio ticked, the flat map's speaker at a room's name in 3D: on, muted, none while off; a tap is the room's";
  const listOpen = async () => { if (S().show.menu.open) { click(more()); await settle(); } click(more()); await settle(); };
  H.audio = { setup: () => {} }; H.looks = { Kitchen: "on", Loft: "muted", Hall: "on" }; H.asked = 0; H.top = ["main"];   // the main floor alone: its names and the Hall's readout show
  poll(); await settle();
  const off = S().audio.length, askedOff = H.asked;                       // not ticked: nothing drawn, the looks never asked
  await listOpen(); await toggle("room_controls");
  if (S().show.menu.open) { click(more()); await settle(); }
  poll(); await settle(); await later(200, 20);
  const on = S().audio.map(a => [a.room, a.look]).sort((a, b) => a[0].localeCompare(b[0]));
  const shown = S().audio.filter(a => a.shown).length;
  // Its own badge (the owner, 2026-11-25: it sat over the humidity, "so the humidity looks like a volume indicator"):
  // the Hall's (a readout chip under its name) touches neither, with the names shown and with them hidden (his wall).
  const apart = (a, b) => !a || !b || a[2] + 2 <= b[0] || b[2] + 2 <= a[0] || a[3] + 2 <= b[1] || b[3] + 2 <= a[1];
  const hallNamed = S().audio.find(a => a.room === "Hall") || {};
  await listOpen(); await toggle("room_names");
  if (S().show.menu.open) { click(more()); await settle(); }
  await later(200, 20);
  const hallBare = S().audio.find(a => a.room === "Hall") || {};
  await listOpen(); await toggle("room_names");
  if (S().show.menu.open) { click(more()); await settle(); }
  await later(200, 20);
  const badges = [hallNamed, hallBare].map(a => ({ box: a.box, chip: a.chip, name: a.name, shown: a.shown }));
  const ownSpot = !!(hallNamed.box && hallNamed.chip && hallNamed.name && hallBare.box && hallBare.chip && !hallBare.name)
    && [hallNamed, hallBare].every(a => apart(a.box, a.chip) && apart(a.box, a.name) && a.box[0] > a.chip[2]);
  // A tap on one: the room (its panel), never a light or a switch.
  const hb = (S().audio.find(a => a.room === "Hall") || {}).box;
  const r0 = slot.element.querySelector("canvas"), box = r0 && r0.getBoundingClientRect ? r0.getBoundingClientRect() : { left: 0, top: 0 };
  const hit = hb ? slot._pick(box.left + (hb[0] + hb[2]) / 2, box.top + (hb[1] + hb[3]) / 2) : null;
  // Only on the badge (2 px round it): 6 px off it, the press is what is there, never the speaker's.
  const beside = hb ? slot._pick(box.left + hb[2] + 6, box.top + (hb[1] + hb[3]) / 2) : null;
  // The players all off: nothing; and unticked again: nothing, the looks not asked.
  H.looks = { Kitchen: "on" }; poll(); await settle();
  const one = S().audio.map(a => a.room);
  H.looks = {}; poll(); await settle();
  const none = S().audio.length;
  H.looks = { Kitchen: "on" };
  await listOpen(); await toggle("room_controls");
  if (S().show.menu.open) { click(more()); await settle(); }
  const asked = H.asked; poll(); await settle();
  const unticked = S().audio.length, askedAfter = H.asked - asked;
  store.delete("show_show-a"); H.audio = null; H.looks = null; H.top = null; poll(); await settle();
  check(name, off === 0 && askedOff === 0 && JSON.stringify(on) === JSON.stringify([["Hall", "on"], ["Kitchen", "on"], ["Loft", "muted"]]) && shown >= 1
    && ownSpot && hit && hit.hit === "room:Hall" && hit.audio === true && !(beside && beside.audio) && JSON.stringify(one) === JSON.stringify(["Kitchen"]) && none === 0 && unticked === 0 && askedAfter === 0
    && SHOW.SHOW_ITEMS.find(i => i.key === "room_controls").dflt === false, { off, askedOff, on, shown, badges, hb, hit, beside, one, none, unticked, askedAfter });
});

// The classic layout (no ⋯ line: the host hands no audio): one switch, Settings → Atlas → Audio, the host's. The view
// draws what the host answers, whatever this screen's ⋯ ticks say, and nothing when it answers nothing.
await tryCase("setup: with no Audio line (the classic layout) the speakers follow the host's answer alone", async () => {
  const name = "setup: with no Audio line (the classic layout) the speakers follow the host's answer alone";
  store.set("show_show-a", JSON.stringify({ room_controls: false }));
  H.audio = null; H.looks = { Kitchen: "on" }; H.asked = 0; H.top = ["main"];
  poll(); await settle(); await later(200, 20);
  const drawn = S().audio.map(a => a.room), asked = H.asked;
  H.looks = {}; poll(); await settle();
  const none = S().audio.length;
  store.delete("show_show-a"); H.looks = null; H.top = null; poll(); await settle();
  check(name, JSON.stringify(drawn) === JSON.stringify(["Kitchen"]) && asked >= 1 && none === 0, { drawn, asked, none });
});

// ── a saved choice on its button (the owner's wall: roof Off, Roof lit) ────
await tryCase("prefs: a saved choice shows on its button from the first draw: Roof Off is not lit, and one tap lights it", async () => {
  store.set("roof_show-roof", "off");
  await open("show-roof");
  const rb = q("[data-la3d-roof]");
  const first = rb ? rb.getAttribute("aria-pressed") : null;
  click(rb); await settle();
  const after = { pressed: rb ? rb.getAttribute("aria-pressed") : null, saved: store.get("roof_show-roof") };
  click(rb); await settle();
  const again = { pressed: rb ? rb.getAttribute("aria-pressed") : null, saved: store.get("roof_show-roof") };
  LA.releaseLiveAboardSlot("show-roof");
  check("prefs: a saved choice shows on its button from the first draw: Roof Off is not lit, and one tap lights it",
    first === "false" && after.pressed === "true" && after.saved === "auto" && again.pressed === "false" && again.saved === "off",
    { first, after, again });
});

// ── the same notes from the data alone (the regrouped Atlas's flat Layers before 3D has shown: review C-6) ──
await tryCase("setup: worked out from the data alone, never drawn, the notes are the drawn view's own", async () => {
  H.settings = SET({ atlas_3d_weather: true });
  H.weather = null;
  await open("show-ready");
  const rows = slot.homes().rows().flatMap(g => g.rows), listed = rows.map(r => r.key);
  const drawn = rows.filter(r => r.setup).map(r => r.key).sort();
  const data = (await P().load()).data;
  // A screen that never drew 3D: its slot asked, nothing attached.
  const cold = LA.liveAboardSlot("show-ready-cold");
  const got = cold.readyFor(P(), data, null, false), keys = Object.keys(got).sort();
  // A house with no doors, windows, lock or stairs: those lines are not set up, said in the 3D view's own words.
  const bare = { ...MODEL, rf_barriers_m: [], light_positions_m: Object.fromEntries(Object.entries(MODEL.light_positions_m).filter(([e]) => !e.startsWith("lock."))) };
  const none = cold.readyFor({ ...P(), model: bare }, { ...data, pieces: {} }, null, false);
  const win = none && none.windows;
  LA.releaseLiveAboardSlot("show-ready");
  LA.releaseLiveAboardSlot("show-ready-cold");
  check("setup: worked out from the data alone, never drawn, the notes are the drawn view's own",
    drawn.length > 0 && JSON.stringify(keys.filter(k => listed.includes(k))) === JSON.stringify(drawn)
      && !keys.includes("windows") && !keys.includes("doors") && !keys.includes("locks")
      && none && ["doors", "windows", "locks", "stairs", "covers"].every(k => none[k]) && win && /window/i.test(win.text),
    { drawn, keys, none: none && Object.keys(none).sort(), win });
});

LA.releaseLiveAboardSlot("show-a");
console.log(JSON.stringify({ cases, failures, lists: { events: SHOW.SHOW_EVENTS, keys: SHOW.SHOW_KEYS } }));
