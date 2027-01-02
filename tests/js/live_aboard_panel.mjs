// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Live Aboard on the wall panel, and the people in it
// (views/live_aboard_panel.js, live_aboard_tracked.js, atlas_aboard.js,
// live_aboard_people.js), run for real inside the real 3D view under the DOM
// shim with a stub GL, on a house shaped like the owner's (a basement of five
// rooms under a main floor of eleven, five rooms upstairs over part of it):
//
//   homefloor  with no home set and Explode off, the floor with the most
//              rooms of its own: the main floor here, never All; with
//              Explode on (the sidebar's own), every floor
//   home       the sidebar opens on every floor, pulled apart, with the bars
//              aside (a browser that turned Explode off: on the main floor,
//              as before); Views ▾ → Set as home keeps the camera and floor
//              in this browser, and a new view opens there; a floor chosen
//              by hand is never taken back as the map arrives
//   idle       untouched for the setting's time (60 s), it flies back home,
//              closing the menu and a card, the bars aside (nobody is there);
//              touched, the wait starts again; off (0), never
//   hold       never while Edit or Furnish is open, a card or sheet the Atlas
//              opened is up, or full screen was asked for by hand; it goes
//              once they are gone
//   carries    what is picked for a person places them, whatever the names
//              say; a thing picked for two stays with the first, and the
//              other is told (the People & devices screen too, which saves
//              it at once in the settings)
//   roomonly   someone known only by their room stands in its middle,
//              nudged apart from another there, dimmed, "room only" on their
//              card, in Live Aboard and on the flat map alike
//   pinned     a tag pinned on the map stands at its pin whatever it reads
//   switches   Show people and Show tags & scanners in Views ▾: an admin's
//              tap saves the setting; anyone else sees it on or off
//   follow     Follow keeps the camera on someone as they walk, on the
//              capped clock; a touch lets go
//   chip       "4 home", each tap the next person, their floor at the top
//   rest       nothing moving: no frames, no timer
//
// usage: live_aboard_panel.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import * as shim from "./dom_shim.mjs";
import { installStubGL } from "./stub_gl.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: live_aboard_panel.mjs <www/padspan-ha dir>"); process.exit(2); }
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
const PANEL = await import(url("views/live_aboard_panel.js"));
const TR = await import(url("views/live_aboard_tracked.js"));
const AB = await import(url("views/atlas_aboard.js"));
const ISO = await import(url("views/iso_lights.js"));
const PEOPLE = await import(url("views/live_aboard_people.js"));

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => {
  try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; }
};
const settle = async (rounds = 14) => { await shim.flush(rounds); await new Promise(r => globalThis._realSetTimeout(r, 0)); };
async function later(ms, rounds = 8){ clockOff += ms; await settle(rounds); }
const near = (a, b, e = 1e-3) => Array.isArray(a) ? a.every((v, i) => Math.abs(v - b[i]) < e) : Math.abs(a - b) < e;

// ── the house: like the owner's, by its numbers (no names of his) ────────────────
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const ROOMS = {};
// The main floor: eleven rooms across 22 × 10 m (the Den at its east end).
const MAIN = [[0, 0, 5.5, 5], [5.5, 0, 11, 5], [11, 0, 16.5, 5], [0, 5, 5.5, 10], [5.5, 5, 11, 10], [11, 5, 16.5, 10],
              [16.5, 0, 19, 5], [19, 0, 22, 5], [16.5, 5, 19, 10], [19, 5, 22, 7.5], [19, 7.5, 22, 10]];
MAIN.forEach((r, i) => { ROOMS[i === 10 ? "Den" : i === 0 ? "Kitchen" : `Main ${i + 1}`] = rect("main", ...r); });
// Upstairs: five rooms over the west half; the basement: five under it all.
[[0, 0, 5.5, 5], [5.5, 0, 11, 5], [0, 5, 4, 10], [4, 5, 8, 10], [8, 5, 11, 10]].forEach((r, i) => { ROOMS[`Up ${i + 1}`] = rect("upper", ...r); });
[[0, 0, 5, 10], [5, 0, 10, 10], [10, 0, 15, 10], [15, 0, 19, 10], [19, 0, 22, 10]].forEach((r, i) => { ROOMS[`Low ${i + 1}`] = rect("basement", ...r); });
const MODEL = {
  floors: [{ id: "basement", name: "Basement", level: 0, floor_to_floor_m: 3 }, { id: "main", name: "Main", level: 1, floor_to_floor_m: 2.3 },
           { id: "upper", name: "Upper", level: 2 }],
  room_geometry_m: ROOMS, rf_barriers_m: [], light_positions_m: {}, scanner_positions_m: {}, scanners: {},
  // A tag pinned on the map (fabric_beacon_position_set): the fridge's.
  beacon_positions_m: { "ble:fridge": { x_m: 2, y_m: 2, floor_id: "main", room: "Kitchen", kind: "ble", label: "Fridge tag" } },
};
const STATES = {
  "person.alice": { state: "home", last_changed: new Date(date0 - 3600e3).toISOString(), attributes: { friendly_name: "Alice", device_trackers: ["device_tracker.alice_phone"] } },
  "person.bob": { state: "home", attributes: { friendly_name: "Bob", device_trackers: ["device_tracker.bob"] } },
  "person.cara": { state: "home", attributes: { friendly_name: "Cara", device_trackers: ["device_tracker.cara"] } },
  "person.dan": { state: "home", attributes: { friendly_name: "Dan", device_trackers: [] } },
  "person.eve": { state: "home", attributes: { friendly_name: "Eve", device_trackers: [] } },
};
const OBJ = (key, kind, x, y, floor_id, more = {}) => ({ key, kind, x_m: x, y_m: y, floor_id, ...more });
const SNAP = (over = {}) => ({ objects: { list: [
  OBJ("irk:alice", "private_ble", 3, 2, "main", { private_ble_name: "Alice's phone", linked_entities: ["device_tracker.alice_phone"], room: "Kitchen", age_s: 2, ...(over.alice || {}) }),
  OBJ("entity:device_tracker.bob", "entity", null, null, null, { name: "Bob's phone", room: "Den", linked_entities: ["device_tracker.bob"], identified: true }),
  OBJ("entity:device_tracker.cara", "entity", null, null, null, { name: "Cara's phone", room: "Den", linked_entities: ["device_tracker.cara"], identified: true }),
  OBJ("ble:keys", "ble", 4, 4, "upper", { user_label: "Keys", room: "Up 1", age_s: 5 }),
  OBJ("ble:fridge", "ble", 5, 5, "main", { user_label: "Fridge tag", room: "Kitchen", age_s: 1, knn_confidence: 0.2, ...(over.fridge || {}) }),
  OBJ("ble:watch", "ble", 8, 2, "main", { user_label: "Watch", room: "Main 2", age_s: 9 }),
  OBJ("ble:plug", "ble", 9, 9, "main", {}),
] } });
const CARRIES = { "person.dan": ["ble:keys"], "person.eve": ["ble:keys"] };

// ── the host: the sidebar's, its floor chips, its settings ──────────────────
const IDS = ["basement", "main", "upper"], NAMES = ["Basement", "Main", "Upper"];
const H = { top: null, calls: [], saved: [], snap: SNAP(), settings: null, admin: true, furnish: null, edit: null, kiosk: false, sent: [] };
const store = new Map();
const prefs = { get: (k) => store.get(k) ?? null, set: (k, v) => store.set(k, String(v)) };
const host = document.createElement("padspan-lights-app");
const shadow = document.createElement("#shadow-root");
shadow.host = host;
document.body.appendChild(host);
host.appendChild(shadow);
const steps = () => ({ names: NAMES, zs: ["0", "1", "2"], at: H.top === null ? 2 : IDS.indexOf(H.top), all: H.top === null,
  go: (i) => { H.calls.push(["go", i]); H.top = i < 0 ? null : IDS[i]; poll(); } });
const P = () => ({ model: MODEL, floors: MODEL.floors, lightsByEid: {}, hidden: new Set(), topFloorIds: H.top === null ? null : [H.top], quality: "low",
  telemetry: (n) => H.sent.push(n), onTouch: () => {}, states: STATES, config: {}, bearing: 0, saveNorth: null, useApi: () => null, kiosk: H.kiosk,
  haStartedMs: 0, load: async () => ({ data: { schema: 1, pieces: {}, lights: {}, openings: {}, devices: {}, figures: {} } }),
  edit: H.edit, furnish: H.furnish, mapOnly: true, floorSteps: steps(), prefs,
  setTopFloor: (fid) => { H.calls.push(["top", fid]); H.top = fid; poll(); },
  people: { snapshot: () => H.snap }, tags: { snapshot: () => H.snap },
  settings3d: H.settings, admin: H.admin, saveSetting: async (k, v) => { H.saved.push([k, v]); return true; }, tell: H.tell || null });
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
const btnByText = (t) => slot.element.querySelectorAll("button").find(b => b.textContent === t) || null;
const click = (b) => b && b.dispatchEvent({ type: "click", detail: 1, stopPropagation() {}, preventDefault() {} });
const touch = () => slot.element.dispatchEvent({ type: "pointerdown", stopPropagation() {}, preventDefault() {} });
const item = (k) => S().tracked.find(x => x.key === k) || null;
async function wheel(n){
  const cv = slot.element.querySelector("canvas");
  touch();
  for (let i = 0; i < Math.abs(n); i++) cv.dispatchEvent({ type: "wheel", clientX: 400, clientY: 300, deltaY: n > 0 ? -160 : 160, deltaMode: 0, stopPropagation() {}, preventDefault() {} });
  await settle();
}
const SET = (over = {}) => ({ atlas_3d_enabled: true, atlas_3d_people: true, atlas_3d_tags: true, atlas_3d_home_idle_s: 60, atlas_3d_carries: CARRIES, ...over });

// ── the floor with the most rooms ───────────────────────────────────────────
await tryCase("homefloor: the floor with the most rooms of its own, not All; a tie goes to the one that shows more", async () => {
  const fl = (id, elev) => ({ id, elev, outdoor: false });
  const F = { basement: fl("basement", 0), main: fl("main", 3), upper: fl("upper", 5.3) };
  const rooms = Object.values(ROOMS).map(g => ({ floor: F[g.floor_id], pts: g.points_m }));
  const got = PANEL.homeFloorOf(rooms);
  // A tie: two floors of two rooms; the upper one covers only half the lower.
  const tie = PANEL.homeFloorOf([{ floor: fl("a", 0), pts: rect("a", 0, 0, 4, 4).points_m }, { floor: fl("a", 0), pts: rect("a", 4, 0, 8, 4).points_m },
                                 { floor: fl("b", 3), pts: rect("b", 0, 0, 2, 4).points_m }, { floor: fl("b", 3), pts: rect("b", 2, 0, 4, 4).points_m }]);
  const outdoorOnly = PANEL.homeFloorOf([{ floor: { id: "out", elev: 0, outdoor: true }, pts: rect("out", 0, 0, 4, 4).points_m }]);
  check("homefloor: the floor with the most rooms of its own, not All; a tie goes to the one that shows more",
    got && got.id === "main" && got.own === 11 && tie && tie.id === "b" && tie.shows === 3 && outdoorOnly === null, { got, tie });
  // Pulled apart, nothing covers the rooms under an upper floor: every floor (one floor alone stays that floor).
  const apart = PANEL.homeStartOf(rooms, true), together = PANEL.homeStartOf(rooms, false);
  const one = PANEL.homeStartOf([{ floor: fl("a", 0), pts: rect("a", 0, 0, 4, 4).points_m }], true);
  check("homefloor: with Explode on, every floor (All); off, the floor with the most rooms; one floor, that floor",
    apart && apart.all === true && apart.id === null && together && together.id === "main" && one && one.id === "a" && !one.all, { apart, together, one });
});

// ── home: the sidebar opens on it; Set as home keeps it ─────────────────────
await tryCase("home: the sidebar opens on every floor pulled apart, the whole house, the bars aside, without being touched", async () => {
  H.settings = SET(); H.top = "main"; H.calls.length = 0;          // the host's floor chips left on Main
  await open("panel-home");
  const s = S(), calls = H.calls.map(c => c.join(":"));
  // The whole house leaves out tags and receivers (labels by zoom level); people still stand where they are.
  const kinds = (st, kind) => st.tracked.filter(x => x.kind === kind);
  const house = { beacons: kinds(s, "beacon").map(x => x.shown), people: kinds(s, "person").map(x => x.shown) };
  check("home: the whole house leaves out tags and receivers, never people",
    house.beacons.length > 0 && house.beacons.every(v => !v) && house.people.length > 0 && house.people.some(Boolean), house);
  check("home: the sidebar opens on every floor pulled apart, the whole house, the bars aside, without being touched",
    H.top === null && calls.includes("go:-1") && s.panel && s.panel.atHome && !s.panel.armed && s.levels.explode === 4 && s.levels.level === "house"
    && s.screen.bare && s.screen.cover && s.screen.fitR > 0 && near(s.cam.radius, s.screen.fitR, 1e-6) && !s.cam.moved,
    { calls, panel: s.panel, cam: s.cam, fitR: s.screen.fitR, levels: s.levels, screen: s.screen });
  // A floor chosen by hand (its tag) is kept as the floors come back together and the map arrives again.
  const tag = slot.element.querySelector('[data-la3d-ftag="upper"]');
  click(tag);
  await settle(30);
  poll(); await settle(10);
  const t = S();
  // Upper on top: the floors under it still show, and so do their tags.
  const upTags = t.tracked.filter(x => x.kind === "beacon").map(x => x.shown);
  check("home: one floor shows its tags again", upTags.length > 0 && upTags.every(Boolean), { upTags, level: t.levels.level });
  check("home: a floor chosen by hand is kept as the map arrives again: never taken back to the home",
    !!tag && H.top === "upper" && t.levels.explode === 0 && t.levels.level === "floor" && !t.panel.atHome && t.screen.fitR > 0
    && near(t.cam.radius, t.screen.fitR, 1e-6), { top: H.top, levels: t.levels, panel: t.panel, cam: t.cam, fitR: t.screen.fitR });
  LA.releaseLiveAboardSlot("panel-home");
  // A browser that turned Explode off: the floor with the most rooms, as before.
  store.set("explode", "0"); H.top = null; H.calls.length = 0;
  await open("panel-home");
  const off = S();
  store.delete("explode");
  check("home: a browser that turned Explode off opens on the floor with the most rooms (main), as before",
    H.top === "main" && off.levels.explode === 0 && off.panel.atHome && near(off.cam.radius, off.screen.fitR, 1e-6), { top: H.top, levels: off.levels });
  LA.releaseLiveAboardSlot("panel-home");
  H.top = null;
  await open("panel-home");
});
await tryCase("home: Views ▾ → Set as home keeps the camera and floor in this browser; a new view opens there", async () => {
  await wheel(3);
  H.calls.length = 0;
  steps().go(2);                                              // the floor chips: Upper on top
  await settle();
  const cam = { ...S().cam };
  click(btnByText("Views ▾"));
  const items = slot.element.querySelector(".la3d-menu").querySelectorAll("button").map(b => b.textContent);
  click(btnByText("Set as home"));
  const saved = JSON.parse(store.get("home_panel-home") || "null");
  const after = S().panel;
  LA.releaseLiveAboardSlot("panel-home");
  H.top = null;
  await open("panel-home");
  const again = S();
  check("home: Views ▾ → Set as home keeps the camera and floor in this browser; a new view opens there",
    items.includes("Home view") && items.includes("Set as home") && saved && saved.floor === "upper" && near(saved.radius, cam.radius)
    && near(saved.target, cam.target) && after.atHome && H.top === "upper" && near(again.cam.radius, cam.radius) && near(again.cam.theta, cam.theta)
    && near(again.cam.target, cam.target), { items, saved, cam, again: again.cam, top: H.top });
  // Forgotten with ×: the default home again.
  click(btnByText("Views ▾"));
  const x = slot.element.querySelector(".la3d-menu").querySelectorAll("button").find(b => b.title === 'Forget "Home view"');
  click(x);
  check("home: × beside Home view forgets it: back to the floor with the most rooms", x && JSON.parse(store.get("home_panel-home")) === null, null);
});

// ── idle: back home by itself ───────────────────────────────────────────────
await tryCase("idle: untouched for a minute it flies home, closing the menu and a card, the bars aside; touched, the wait starts again", async () => {
  await later(2000);
  click(btnByText("Views ▾"));
  click(btnByText("Home view"));
  await later(1000, 40);
  const home = { ...S().cam, top: H.top };
  await wheel(4);                                             // someone zooms in
  const moved = { ...S().cam };
  await later(40000);
  touch();                                                    // ...and touches it again 40 s later
  await later(40000);
  const notYet = { returns: S().panel.returns, armed: S().panel.armed };
  click(btnByText("Views ▾"));                                // a menu left open
  slot._panel().nextPerson();                                 // and a person's card
  const open1 = { menu: S().screen.menu, card: !!(S().use && S().use.card) };
  H.calls.length = 0;
  await later(61000, 20);
  await later(1000, 60);                                      // the flight
  const back = S();
  check("idle: untouched for a minute it flies home, closing the menu and a card, the bars aside; touched, the wait starts again",
    home.top === null && back.screen.bare && moved.radius < home.radius && notYet.returns === 0 && notYet.armed && open1.card
    && back.panel.returns === 1 && back.panel.atHome && !back.panel.armed && near(back.cam.radius, home.radius, 1e-3)
    && near(back.cam.target, home.target, 1e-3) && H.top === null && !back.screen.menu && !(back.use && back.use.card) && !back.screen.flying,
    { home, moved: moved.radius, notYet, open1, back: { panel: back.panel, cam: back.cam, use: back.use, menu: back.screen.menu, bare: back.screen.bare }, calls: H.calls });
});
await tryCase("idle: Off (0) never goes back; 5 min waits five minutes", async () => {
  H.settings = SET({ atlas_3d_home_idle_s: 0 }); poll();
  await wheel(3);
  await later(400000);
  const off = S().panel;
  H.settings = SET({ atlas_3d_home_idle_s: 300 }); poll();
  touch();
  await later(120000);
  const two = S().panel.returns;
  await later(181000); await later(1000, 60);
  const five = S().panel;
  H.settings = SET(); poll();
  check("idle: Off (0) never goes back; 5 min waits five minutes",
    off.returns === 1 && !off.armed && off.idleMs === 0 && two === 1 && five.returns === 2 && five.atHome, { off, two, five });
});

// ── hold: never while someone is busy with it ───────────────────────────────
async function heldBy(name, on, off){
  await wheel(3);
  const r0 = S().panel.returns;
  on();
  await later(70000);
  const held = S().panel.returns === r0 && !S().panel.atHome;
  off();
  await later(11000, 20); await later(1000, 60);
  const went = S().panel.returns === r0 + 1 && S().panel.atHome;
  return { name, held, went };
}
await tryCase("hold: never while Edit, Furnish, a card the Atlas opened or full screen by hand; once they are gone, it goes", async () => {
  const out = [];
  // A card or sheet the Atlas opened (they cover the page).
  const sheet = document.createElement("div");
  sheet.style.position = "fixed"; sheet.style.inset = "0";
  out.push(await heldBy("card", () => document.body.appendChild(sheet), () => sheet.remove()));
  // Furnish (Mapping → Furnish is open on this screen).
  out.push(await heldBy("furnish", () => { H.furnish = { callWS: async () => ({}), toast: () => {}, settings: H.settings, entities: {} }; poll(); },
                        () => { H.furnish = null; poll(); }));
  // Edit.
  H.edit = async () => ({ data: {} }); poll(); await settle();
  out.push(await heldBy("edit", () => { click(btnByText("Edit")); }, () => { click(btnByText("Done")); }));
  H.edit = null; poll();
  // Full screen, asked for by hand (the corners button).
  host.requestFullscreen = function(){ document.fullscreenElement = this; fire("document", "fullscreenchange", {}); return Promise.resolve(); };
  document.exitFullscreen = () => { document.fullscreenElement = null; fire("document", "fullscreenchange", {}); return Promise.resolve(); };
  document.fullscreenEnabled = true;
  poll();
  out.push(await heldBy("full", () => click(slot.element.querySelectorAll("button").find(b => b.getAttribute("aria-label") === "Full screen")),
                        () => { document.fullscreenElement = null; fire("document", "fullscreenchange", {}); }));
  delete host.requestFullscreen; delete document.exitFullscreen;
  check("hold: never while Edit, Furnish, a card the Atlas opened or full screen by hand; once they are gone, it goes",
    out.length === 4 && out.every(o => o.held && o.went), out);
});

// ── who carries what ────────────────────────────────────────────────────────
await tryCase("carries: picked, it places them whatever the names say; picked for two, the first keeps it and the other is told", async () => {
  const t = TR.trackedOf(SNAP());
  const none = Object.fromEntries(TR.peopleOf(STATES, t).map(p => [p.eid, p.at && p.at.key]));
  const P1 = TR.peopleOf(STATES, t, CARRIES), by = Object.fromEntries(P1.map(p => [p.eid, p]));
  // Picked over the matching: Alice's watch, not the phone behind her person.
  const P2 = Object.fromEntries(TR.peopleOf(STATES, t, { "person.alice": ["ble:watch"] }).map(p => [p.eid, p.at && p.at.key]));
  // Someone on the same tracker as one before is that same person (ws_occupancy's rule).
  const twin = TR.peopleOf({ ...STATES, "person.alice2": { state: "home", attributes: { friendly_name: "Alice's other", device_trackers: ["device_tracker.alice_phone"] } } }, t);
  check("carries: picked, it places them whatever the names say; picked for two, the first keeps it and the other is told",
    none["person.dan"] === null && none["person.alice"] === "irk:alice" && by["person.dan"].at.key === "ble:keys" && by["person.eve"].at === null
    && JSON.stringify(by["person.eve"].lost) === JSON.stringify([{ key: "ble:keys", keptBy: "person.dan" }]) && by["person.dan"].lost.length === 0
    && P2["person.alice"] === "ble:watch" && twin.find(p => p.eid === "person.alice2").at === null
    && TR.carriesOf({ "person.x": ["a", "a", 3], "light.y": ["b"], "person.z": [] })["person.x"].join() === "a"
    && Object.keys(TR.carriesOf({ "person.x": ["a"], "light.y": ["b"], "person.z": [] })).join() === "person.x",
    { none, by, P2 });
});
await tryCase("carries: People & devices picks from what PadSpan tracks, saves at once to the settings, and says who keeps a shared one", async () => {
  const sent = [], settings = { atlas_3d_carries: { ...CARRIES } };
  const callWS = async (m) => {
    if (m.type === "padspan_ha/live_snapshot") return { snapshot: SNAP() };
    if (m.type === "padspan_ha/model_get") return MODEL;
    if (m.type === "padspan_ha/house3d_get") return { data: { figures: {}, devices: {} }, writable: true };
    if (m.type === "padspan_ha/settings_set") { sent.push(m); return { settings: { atlas_3d_carries: m.atlas_3d_carries } }; }
    return { ready: false };
  };
  const m = PEOPLE.peopleMachine({ F: {}, callWS, hass: { states: STATES }, settings });
  await m.load(); await m.loadDevices();
  const things = m.things.map(x => x.id);
  const lost = m.lostOf("person.eve");
  m.editCarries("person.eve", "Eve");
  const picked = m.choices().map(x => x.id)[0];
  m.toggleCarry("ble:keys"); m.toggleCarry("ble:watch");
  m.setFilter("wat");
  const filtered = m.choices().map(x => x.id);
  const ok = await m.keepCarries();
  check("carries: People & devices picks from what PadSpan tracks, saves at once to the settings, and says who keeps a shared one",
    things.includes("ble:keys") && things.includes("entity:device_tracker.bob") && !things.includes("ble:plug")
    && lost.length === 1 && lost[0].name === "Dan" && lost[0].label === "Keys" && picked === "ble:keys"
    && JSON.stringify(filtered) === JSON.stringify(["ble:watch"]) && ok && sent.length === 1 && Object.keys(sent[0]).sort().join() === "atlas_3d_carries,type"
    && JSON.stringify(sent[0].atlas_3d_carries) === JSON.stringify({ "person.dan": ["ble:keys"], "person.eve": ["ble:watch"] })
    && settings.atlas_3d_carries["person.eve"][0] === "ble:watch" && m.lostOf("person.eve").length === 0 && m.step === "list",
    { things, lost, picked, filtered, sent, settings });
});

// ── people known only by their room, in both views ──────────────────────────
const FRAME = () => ISO.fabricFrame(MODEL, MODEL.floors, 150, 0);
function flat(slotKey, over = {}){
  const L = AB.liveLayer(slotKey), svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  L.draw({ stage: { querySelector: () => svg }, frame: FRAME(), frameKey: "150|0", model: MODEL, states: STATES, file: null, people: true, tags: true,
           hideNames: false, focused: () => true, outdoor: ISO.isOutdoorFloorId, home: () => document.body, carries: CARRIES, ...over }, H.snap);
  return L;
}
await tryCase("roomonly: in their room's middle, nudged apart from another there, dimmed, 'room only' on their card, in both views", async () => {
  H.snap = SNAP(); poll(); await settle();
  const want = TR.wantedOf({ model: MODEL, snapshot: H.snap, states: STATES, people: true, tags: true, carries: CARRIES });
  const w = Object.fromEntries(want.map(x => [x.key, x]));
  const bob = item("person.bob"), cara = item("person.cara"), alice = item("person.alice");
  const L = flat("panel-flat"), fs = Object.fromEntries(L.state().map(x => [x.key, x])), fr = FRAME();
  const iso = (k) => fr.iso(w[k].x, w[k].y, fr.levelOf(w[k].floor_id)).map(v => Number(v.toFixed(1)));
  const atOf = (k) => (fs[k] && fs[k].at ? fs[k].at.map(v => Number(v.toFixed(1))) : null);
  check("roomonly: in their room's middle, nudged apart from another there, dimmed, 'room only' on their card, in both views",
    w["person.bob"] && near([w["person.bob"].x, w["person.bob"].y], [20.5, 8.75]) && w["person.bob"].floor_id === "main" && w["person.bob"].dim
    && w["person.cara"].dim && near(Math.hypot(w["person.cara"].x - 20.5, w["person.cara"].y - 8.75), 0.6)
    && !w["person.alice"].dim && w["person.dan"] && !w["person.eve"]
    && bob && bob.dim && near(bob.opacity, TR.ROOM_ONLY_OPACITY) && near([bob.at[0], bob.at[2]], [20.5, 8.75]) && cara && cara.dim && !alice.dim && alice.opacity === 1
    && bob.card.lines.includes(TR.ROOM_ONLY_WORDS) && bob.card.lines[0] === "In Den" && !alice.card.lines.includes(TR.ROOM_ONLY_WORDS)
    && fs["person.bob"].dim && Number(fs["person.bob"].opacity) < 1 && fs["person.bob"].card.lines.includes(TR.ROOM_ONLY_WORDS) && !fs["person.alice"].dim
    && JSON.stringify(atOf("person.bob")) === JSON.stringify(iso("person.bob")) && JSON.stringify(atOf("person.cara")) === JSON.stringify(iso("person.cara"))
    && JSON.stringify(atOf("person.dan")) === JSON.stringify(iso("person.dan")),
    { want: want.filter(x => x.kind === "person").map(x => [x.key, x.x, x.y, x.floor_id, x.dim]), bob, cara, flat: L.state().filter(x => x.kind === "person") });
});

// ── a pinned tag stays put ──────────────────────────────────────────────────
await tryCase("pinned: a tag pinned on the map stands at its pin, reading after reading, in both views", async () => {
  H.snap = SNAP(); poll(); await settle();
  const a = item("beacon:ble:fridge");
  H.snap = SNAP({ fridge: { x_m: 7, y_m: 1, knn_confidence: 0.1 } }); poll(); await settle();
  const b = item("beacon:ble:fridge"), f0 = S().frames;
  await later(3000);
  const L = flat("panel-pin"), fl = L.state().find(x => x.key === "beacon:ble:fridge"), fr = FRAME();
  check("pinned: a tag pinned on the map stands at its pin, reading after reading, in both views",
    a && a.pinned && near([a.at[0], a.at[2]], [2, 2]) && !a.walking && b && near([b.at[0], b.at[2]], [2, 2]) && !b.walking && S().frames === f0
    && near(a.halo, TR.HALO_M[0]) && b.card.lines.includes("Pinned on the map: it stands at its pin") && b.card.lines.some(l => /reads it 5\.1 m from its pin/.test(l))
    && fl && JSON.stringify(fl.at.map(v => Number(v.toFixed(1)))) === JSON.stringify(fr.iso(2, 2, fr.levelOf("main")).map(v => Number(v.toFixed(1))))
    && item("beacon:ble:watch") && near([item("beacon:ble:watch").at[0], item("beacon:ble:watch").at[2]], [8, 2]), { a, b, fl });
});

// ── the switches in Views ▾ ─────────────────────────────────────────────────
await tryCase("switches: Show people and Show tags & scanners in Views ▾, saved by an admin, shown on or off to anyone else", async () => {
  H.settings = SET({ atlas_3d_tags: false }); H.admin = true; H.saved.length = 0; poll();
  click(btnByText("Views ▾"));
  const people = btnByText("Show people: On"), tags = btnByText("Show tags & scanners: Off");
  const admin = { people: !!people && people.getAttribute("aria-checked") === "true" && !people.disabled, tags: !!tags && tags.getAttribute("aria-checked") === "false" };
  click(tags);
  await settle();
  const saved = H.saved.slice();
  H.admin = false; H.saved.length = 0; poll();
  click(btnByText("Views ▾"));
  const ro = btnByText("Show people: On");
  if (ro && !ro.disabled) click(ro);
  await settle();
  H.admin = true; H.settings = SET(); poll();
  check("switches: Show people and Show tags & scanners in Views ▾, saved by an admin, shown on or off to anyone else",
    admin.people && admin.tags && JSON.stringify(saved) === JSON.stringify([["atlas_3d_tags", true]]) && ro && ro.disabled && H.saved.length === 0,
    { admin, saved, ro: ro && ro.disabled, after: H.saved });
});

// ── the People chip ─────────────────────────────────────────────────────────
await tryCase("chip: '4 home' by the Motion chip; each tap the next person, their floor at the top", async () => {
  H.top = "basement"; poll(); await settle();
  const chip = slot.element.querySelector("[data-la3d-people]"), row = chip && chip.parentNode && chip.parentNode.parentNode;   // its line in the row
  const text = S().panel.chip.text;
  // In turn by name, from whoever was gone to last (the idle case went to one).
  const ORDER = ["person.alice", "person.bob", "person.cara", "person.dan"], from = ORDER.indexOf(S().panel.visited);
  const want = [1, 2, 3, 4, 5].map(i => ORDER[(from + i) % 4]);
  const seen = [];
  for (let i = 0; i < 5; i++) {
    H.calls.length = 0;
    click(chip.querySelectorAll("button")[0]);
    await later(1000, 40);
    seen.push([S().panel.visited, H.top, H.calls.filter(c => c[0] === "top").map(c => c[1]).join(), !!(S().use && S().use.card)]);
  }
  check("chip: '4 home' by the Motion chip; each tap the next person, their floor at the top",
    text === "People:4 home" && row && row.className === "la3d-chiprow" && row.querySelector("[data-la3d-motion]")
    && JSON.stringify(seen.map(s => s[0])) === JSON.stringify(want)
    && JSON.stringify(seen.map(s => s[1])) === JSON.stringify(want.map(k => (k === "person.dan" ? "upper" : "main")))
    && seen[0][2] === "main" && seen.every((s, i) => s[2] === (i && seen[i - 1][1] === s[1] ? "" : s[1])) && seen.every(s => s[3]), { text, want, seen });
});

// ── follow ──────────────────────────────────────────────────────────────────
await tryCase("follow: the camera keeps someone in the middle as they walk, on the capped clock; a touch lets go", async () => {
  H.top = "main"; H.snap = SNAP(); poll(); await settle();
  touch();
  const T = slot._panel().cardOf("person.alice", { title: "Alice", lines: [] });
  T.buttons[0].act();
  await later(1000, 40);                                       // the flight to her room
  for (let i = 0; i < 40; i++) await later(100, 3);            // the glide
  const there = { target: S().cam.target, follow: S().panel.follow, chip: S().panel.chip.text };
  H.snap = SNAP({ alice: { x_m: 6, y_m: 2 } }); poll(); await settle(4);   // she walks three metres east
  const f0 = S().frames, rate = S().liveMs;
  for (let i = 0; i < 60; i++) await later(100, 3);
  const walked = { target: S().cam.target, frames: S().frames - f0, gliding: S().panel.gliding };
  const f1 = S().frames;
  await later(20000, 12);
  const still = S().frames - f1;
  touch();
  const off = S().panel;
  check("follow: the camera keeps someone in the middle as they walk, on the capped clock; a touch lets go",
    there.follow && there.follow.key === "person.alice" && near(there.target, [3, 3 + 0.8, 2], 0.05) && there.chip === "Following AliceStop"
    && rate === TR.WALK_MS.low && near(walked.target, [6, 3 + 0.8, 2], 0.05) && walked.frames >= 20 && walked.frames <= 70 && !walked.gliding
    && still === 0 && !off.follow && off.chip.text === "People:4 home",
    { there, rate, walked, still, off: off.follow, chip: off.chip });
});

// ── the review's fixes (2026-10-05) ─────────────────────────────────────────
const inPolyT = (x, y, P) => { let c = false; for (let i = 0, j = P.length - 1; i < P.length; j = i++) { const a = P[i], b = P[j]; if ((a[1] > y) !== (b[1] > y) && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) c = !c; } return c; };
await tryCase("carries: a tracker two people share places only the first; the other is still found by their own phone, and a person with picks never counts", async () => {
  const ST2 = {
    // Aaron has picks: his trackers (the tablet among them) count for nothing.
    "person.aaron": { state: "home", attributes: { friendly_name: "Aaron", device_trackers: ["device_tracker.tablet"] } },
    "person.alice": { state: "home", attributes: { friendly_name: "Alice", device_trackers: ["device_tracker.tablet"] } },
    "person.bob": { state: "home", attributes: { friendly_name: "Bob", device_trackers: ["device_tracker.bob_phone", "device_tracker.tablet"] } },
    // The phone two person entities share (pixel, remote): the first only, as before.
    "person.pixel": { state: "home", attributes: { friendly_name: "pixel", device_trackers: ["device_tracker.pixel_8_pro"] } },
    "person.remote": { state: "home", attributes: { friendly_name: "remote", device_trackers: ["device_tracker.pixel_8_pro"] } },
    "device_tracker.pixel_8_pro": { state: "home", attributes: { friendly_name: "Pixel 8 Pro" } },
  };
  const snap = { objects: { list: [
    OBJ("ble:tablet", "ble", 1, 1, "main", { user_label: "Tablet", linked_entities: ["device_tracker.tablet"] }),
    OBJ("irk:bob", "private_ble", 3, 3, "main", { linked_entities: ["device_tracker.bob_phone"] }),
    OBJ("irk:pixel", "private_ble", 4, 4, "main", { private_ble_name: "Pixel 8 Pro", linked_entities: ["device_tracker.pixel_8_pro"] }),
    OBJ("ble:aaronkeys", "ble", 5, 5, "main", { user_label: "Aaron's keys" }),
  ] } };
  const by = Object.fromEntries(TR.peopleOf(ST2, TR.trackedOf(snap), { "person.aaron": ["ble:aaronkeys"] }).map(p => [p.eid, p.at && p.at.key]));
  check("carries: a tracker two people share places only the first; the other is still found by their own phone, and a person with picks never counts",
    by["person.aaron"] === "ble:aaronkeys" && by["person.alice"] === "ble:tablet" && by["person.bob"] === "irk:bob"
    && by["person.pixel"] === "irk:pixel" && by["person.remote"] === null, by);
});
await tryCase("carries: People & devices leaves out people no longer in Home Assistant, and lets what they carried be forgotten", async () => {
  const sent = [], settings = { atlas_3d_carries: { "person.aaa_gone": ["ble:keys"], "person.dan": ["ble:keys"] } };
  const callWS = async (m) => {
    if (m.type === "padspan_ha/live_snapshot") return { snapshot: SNAP() };
    if (m.type === "padspan_ha/model_get") return MODEL;
    if (m.type === "padspan_ha/house3d_get") return { data: { figures: {}, devices: {} }, writable: true };
    if (m.type === "padspan_ha/settings_set") { sent.push(m); return { settings: { atlas_3d_carries: m.atlas_3d_carries } }; }
    return { ready: false };
  };
  const m = PEOPLE.peopleMachine({ F: {}, callWS, hass: { states: STATES }, settings });
  await m.load(); await m.loadDevices();
  const lost = m.lostOf("person.dan"), stale = m.unlinked();
  const ok = await m.forgetCarries("person.aaa_gone");
  check("carries: People & devices leaves out people no longer in Home Assistant, and lets what they carried be forgotten",
    lost.length === 0 && stale.includes("person.aaa_gone") && ok && sent.length === 1
    && JSON.stringify(sent[0].atlas_3d_carries) === JSON.stringify({ "person.dan": ["ble:keys"] }) && !m.unlinked().includes("person.aaa_gone"),
    { lost, stale, sent });
});
await tryCase("roomonly: in an L-shaped room they stand inside it, and apart from someone whose spot is known there", async () => {
  const L = [[0, 0], [6, 0], [6, 1], [1, 1], [1, 6], [0, 6]];
  const M2 = { ...MODEL, room_geometry_m: { Ell: { type: "poly", floor_id: "main", points_m: L } } };
  const mid = TR.roomMiddle(M2, "Ell");
  const ST3 = { "person.alice": STATES["person.alice"], "person.bob": STATES["person.bob"] };
  const snap = { objects: { list: [
    OBJ("irk:alice", "private_ble", mid ? mid.x : 0.5, mid ? mid.y : 0.5, "main", { linked_entities: ["device_tracker.alice_phone"], room: "Ell" }),
    OBJ("entity:device_tracker.bob", "entity", null, null, null, { room: "Ell", linked_entities: ["device_tracker.bob"] }),
  ] } };
  const w = Object.fromEntries(TR.wantedOf({ model: M2, snapshot: snap, states: ST3, people: true }).map(x => [x.key, x]));
  const b = w["person.bob"], a = w["person.alice"];
  check("roomonly: in an L-shaped room they stand inside it, and apart from someone whose spot is known there",
    mid && inPolyT(mid.x, mid.y, L) && b && b.dim && inPolyT(b.x, b.y, L) && a && Math.hypot(a.x - b.x, a.y - b.y) >= 0.5,
    { mid, b: b && [b.x, b.y], a: a && [a.x, a.y] });
});
await tryCase("roomonly: known only by a room, they stand in it only while they are home", async () => {
  const away = { ...STATES, "person.bob": { ...STATES["person.bob"], state: "not_home" }, "person.alice": { ...STATES["person.alice"], state: "not_home" } };
  const w = Object.fromEntries(TR.wantedOf({ model: MODEL, snapshot: SNAP(), states: away, people: true, carries: CARRIES }).map(x => [x.key, x]));
  check("roomonly: known only by a room, they stand in it only while they are home",
    !w["person.bob"] && w["person.cara"] && w["person.cara"].dim && w["person.alice"] && !w["person.alice"].dim, Object.keys(w));
});
await tryCase("idle: a touch anywhere on the page (an Atlas sheet, Home Assistant's own dialog) starts the wait again", async () => {
  H.top = "main"; H.snap = SNAP(); poll();
  slot._panel().goHome(); await later(1000, 60);
  await wheel(3);
  const r0 = S().panel.returns;
  await later(50000);
  fire("document", "pointerdown", { target: document.body });  // someone working in a sheet on the page
  await later(30000);
  const held = S().panel.returns === r0;
  await later(31000, 20); await later(1000, 60);
  check("idle: a touch anywhere on the page (an Atlas sheet, Home Assistant's own dialog) starts the wait again",
    held && S().panel.returns === r0 + 1 && S().panel.atHome, { held, returns: S().panel.returns, r0 });
});
await tryCase("hold: never back home while following someone; only a touch on the view lets go", async () => {
  touch();
  const r0 = S().panel.returns;
  slot._panel().follow("person.alice");
  await later(1000, 40);
  await later(70000);
  const kept = { returns: S().panel.returns, follow: S().panel.follow };
  touch();
  const off = S().panel.follow;
  await later(61000, 20); await later(1000, 60);
  check("hold: never back home while following someone; only a touch on the view lets go",
    kept.returns === r0 && kept.follow && kept.follow.key === "person.alice" && !off && S().panel.returns === r0 + 1, { kept, off, returns: S().panel.returns });
});
await tryCase("hold: a sheet the Atlas moved into the panel (full screen) holds it too", async () => {
  const sheet = document.createElement("div");
  sheet.style.position = "fixed"; sheet.style.inset = "0px";
  const out = await heldBy("panel sheet", () => shadow.appendChild(sheet), () => sheet.remove());
  check("hold: a sheet the Atlas moved into the panel (full screen) holds it too", out.held && out.went, out);
});

// ── rest ────────────────────────────────────────────────────────────────────
await tryCase("rest: at home and nothing moving, no frames and no timer", async () => {
  slot._panel().goHome();
  await later(1000, 60);
  const f0 = S().frames;
  await later(120000, 30);
  const s = S();
  check("rest: at home and nothing moving, no frames and no timer",
    s.frames === f0 && s.liveMs === 0 && !s.panel.armed && s.panel.atHome && pendingFrames() === 0, { frames: s.frames - f0, liveMs: s.liveMs, panel: s.panel });
});

// ── Tell a person on a person's card (views/tell.js; the host's tell) ───────
await tryCase("tell: off, a person's card is Follow alone and reads nothing; on, Tell… beside it, and the card says it opened", async () => {
  const base = { title: "Alice", lines: ["In Kitchen"] };
  const off = slot._panel().cardOf("person.alice", base);
  const opened = [], asked = [];
  H.tell = { open: (eid) => opened.push(eid), card: (eid, el) => asked.push([eid, el.textContent]) };
  poll(); await settle();
  const on = slot._panel().cardOf("person.alice", base);
  on.buttons[1].act();
  const next = slot._panel().nextPerson();                    // the People chip opens the next person's card
  H.tell = null; poll(); await settle();
  const again = slot._panel().cardOf("person.alice", base);
  check("tell: off, a person's card is Follow alone and reads nothing; on, Tell… beside it, and the card says it opened",
    Object.keys(off).sort().join() === "buttons,lines,title" && off.buttons.length === 1 && off.buttons[0].text === "Follow"
    && on.buttons.map(b => b.text).join() === "Follow,Tell…" && typeof on.opened === "function" && opened.join() === "person.alice"
    && asked.length === 1 && asked[0][0] === next && /Follow.*Tell…/.test(asked[0][1])
    && Object.keys(again).sort().join() === "buttons,lines,title" && again.buttons.length === 1,
    { off: Object.keys(off), on: on.buttons.map(b => b.text), opened, asked, again: Object.keys(again) });
});

// ── idle on a wall: home by itself is the wall at rest, its bars shown ─────
await tryCase("idle: on a wall a pinch hides the bars; going home by itself shows them again, as the wall opens", async () => {
  LA.releaseLiveAboardSlot("panel-home");
  H.kiosk = true; H.settings = SET(); H.top = null; H.sent.length = 0;
  await open("panel-wall");
  const opened = S().screen.bare;
  await wheel(4);                                             // a visitor pinches in
  const pinched = S().screen.bare;
  await later(61000, 20); await later(1000, 60);              // a minute later it flies home by itself
  const back = S();
  const counted = H.sent.filter(n => n === "house3d_rest:bars_back").length;
  // Again: counted once a page load.
  await wheel(4); await later(61000, 20); await later(1000, 60);
  const twice = { bare: S().screen.bare, counted: H.sent.filter(n => n === "house3d_rest:bars_back").length };
  LA.releaseLiveAboardSlot("panel-wall");
  H.kiosk = false;
  check("idle: on a wall a pinch hides the bars; going home by itself shows them again, as the wall opens",
    opened === false && pinched === true && back.panel.returns >= 1 && back.panel.atHome && back.screen.bare === false && !back.screen.cover
    && counted === 1 && twice.bare === false && twice.counted === 1, { opened, pinched, back: { panel: back.panel, screen: back.screen }, counted, twice });
});

// ── corner: what the view opens keeps clear of the host's corner (the emergency button) ──
// The owner's wall (1264 px wide): Views ▾ opened with its top rows under the emergency button, and Walk's
// "✕ Stop walking", the only way out of Walk on touch, was mostly under it.
await tryCase("corner: on a wall, Views ▾ and Walk's Stop walking keep clear of the emergency button in the corner", async () => {
  H.kiosk = true; H.settings = SET(); H.top = null;
  await open("panel-corner");
  const R = (left, top, right, bottom) => () => ({ left, top, right, bottom, width: right - left, height: bottom - top, x: left, y: top });
  const dial = document.createElement("div");
  dial.className = "lv-emerg";
  dial.getBoundingClientRect = R(1178, 14, 1250, 86);
  shadow.appendChild(dial);
  slot.element.getBoundingClientRect = R(0, 0, 1264, 600);
  const views = btnByText("Views ▾");
  views.getBoundingClientRect = views.parentNode.getBoundingClientRect = R(1150, 560, 1230, 590);   // the menu opens from its segment
  const proto = Object.getPrototypeOf(document.createElement("div")), realRect = proto.getBoundingClientRect;
  proto.getBoundingClientRect = function(){
    if (this.className === "la3d-menu") return R(464, 100, 1256, 554)();
    if (this.className === "la3d-walkstop") return R(1080, 12, 1252, 56)();
    return realRect.call(this);
  };
  try {
    click(views);
    const m = slot.element.querySelector(".la3d-menu");
    const menu = m ? { bottom: m.style.bottom, maxHeight: m.style.maxHeight } : null;
    // Its top (the view's foot less its bottom and its height) at or below the button's foot and 8 px more.
    const top = menu ? 600 - parseFloat(menu.bottom) - parseFloat(menu.maxHeight) : null;
    click(views);
    click(btnByText("Walk"));
    await settle();
    const stop = slot.element.querySelector(".la3d-walkstop");
    const stopTop = stop ? stop.style.top : null;
    if (stop) click(stop);
    await settle();
    check("corner: on a wall, Views ▾ and Walk's Stop walking keep clear of the emergency button in the corner",
      menu && menu.bottom === "46px" && top !== null && top >= 86 + 8 && stopTop === "94px", { menu, top, stopTop });
  } finally {
    proto.getBoundingClientRect = realRect;
    dial.remove();
    LA.releaseLiveAboardSlot("panel-corner");
    H.kiosk = false;
  }
});

// ── the People chip with people in building (the wall's) ────────────────────
const BLD = (day = null) => ({ ...SNAP(), building: { total_estimate: 7, visitors_24h: day } });   // snapshot_builder's
await tryCase("chip: on a wall, people in building beside those drawn and the day's range, from the live snapshot, while counted", async () => {
  LA.releaseLiveAboardSlot("panel-home");
  H.kiosk = true; H.settings = SET({ visitors_24h_enabled: true }); H.top = null; H.snap = BLD();
  try {
    await open("panel-occ");
    await later(100, 20);
    const plain = S().panel.chip.text;
    H.snap = BLD({ at_least: 6, up_to: 14 });
    poll();
    await later(100, 20);
    const day = S().panel.chip.text, dayEl = slot.element.querySelector(".la3d-pday");
    // The tap still goes to each one drawn.
    const before = S().panel.visited;
    click(slot.element.querySelector("[data-la3d-home]"));
    await later(1000, 40);
    const went = S().panel.visited;
    check("chip: on a wall, people in building beside those drawn and the day's range, from the live snapshot, while counted",
      plain === "People:7 in building ·4 home" && day === "People:7 in building ·4 homeToday: at least 6, up to 14" && dayEl
      && went && went !== before, { plain, day, before, went });
  } finally {
    LA.releaseLiveAboardSlot("panel-occ");
    H.snap = SNAP();
  }
});
await tryCase("chip: a snapshot without the building's count says '{n} home' alone; with Show people off it is hidden", async () => {
  H.kiosk = true; H.settings = SET({ visitors_24h_enabled: true }); H.top = null; H.snap = SNAP();
  try {
    await open("panel-occ2");
    await later(100, 20);
    const none = S().panel.chip.text;
    LA.releaseLiveAboardSlot("panel-occ2");
    H.snap = BLD({ at_least: 6, up_to: 14 });
    H.settings = SET({ atlas_3d_people: false, visitors_24h_enabled: true });
    await open("panel-occ2");
    await later(100, 20);
    const off = S().panel.chip;
    check("chip: a snapshot without the building's count says '{n} home' alone; with Show people off it is hidden",
      none === "People:4 home" && off.shown === false, { none, off });
  } finally {
    LA.releaseLiveAboardSlot("panel-occ2");
    H.snap = SNAP(); H.kiosk = false; H.settings = SET();
  }
});
await tryCase("chip: with Count different people over the day off (the default) it says '{n} home' as before", async () => {
  H.kiosk = true; H.settings = SET(); H.top = null; H.snap = BLD({ at_least: 6, up_to: 14 });
  try {
    await open("panel-occ3");
    await later(100, 20);
    const off = S().panel.chip.text;
    H.settings = SET({ visitors_24h_enabled: true });                // switched on: the next card's settings
    poll();
    await later(100, 20);
    const on = S().panel.chip.text;
    check("chip: with Count different people over the day off (the default) it says '{n} home' as before",
      off === "People:4 home" && on === "People:7 in building ·4 homeToday: at least 6, up to 14", { off, on });
  } finally {
    LA.releaseLiveAboardSlot("panel-occ3");
    H.snap = SNAP(); H.kiosk = false; H.settings = SET();
  }
});

// ── the card of people in building over the day, from the chip's count ────────
// The building's timeline as visitor_log.timeline sends it: the last two hours, a gap, the busiest minute, a real count.
const TLINE = (nowS) => {
  const step = 300, start = Math.floor((nowS - 7200) / step) * step;
  const building = Array.from({ length: Math.floor((nowS - start) / step) + 1 }, (_, i) => (i === 5 || i === 6 ? null : 4 + (i === 12 ? 5 : 0)));
  return { step, start, building, known: building.map(b => (b === null ? null : 3)), peak: 9, peak_at: start + 12 * step + 60,
           since: start, full_day: false, counts: [{ at: Math.round(start + 13 * step), n: 8 }] };
};
const BLDT = () => ({ ...SNAP(), building: { total_estimate: 7, timeline: TLINE(Date.now() / 1000),
  visitors_24h: { at_least: 6, up_to: 14, since: Date.now() / 1000 - 7200, full_day: false, most: 6, most_at: Date.now() / 1000 - 3600,
    scale: 2, scale_by: null, scale_count: null, scale_at: null, total: null, total_at: null } } });
const winTap = (path = []) => fire("window", "pointerdown", { composedPath: () => path });
await tryCase("chip: the count opens the day's card, the Overview's words over a graph; '{n} home' still goes to people; Today is text", async () => {
  LA.releaseLiveAboardSlot("panel-home");
  H.kiosk = true; H.settings = SET({ visitors_24h_enabled: true }); H.top = null; H.snap = BLDT();
  try {
    await open("panel-tl");
    await later(100, 20);
    const chipEl = slot.element.querySelector("[data-la3d-people]");
    const opens = chipEl.querySelectorAll("[data-la3d-occ]").map(b => b.textContent);
    const count = chipEl.querySelector(".la3d-pocc"), today = chipEl.querySelector(".la3d-pday");
    const aria = [count.getAttribute("aria-label"), count.getAttribute("aria-haspopup"), count.getAttribute("aria-expanded")];
    // The rain line is in the chip row, under the chips, by the row's layout.
    const row = slot.element.querySelector(".la3d-chiprow"), wetInRow = !!(row && row.querySelector(".la3d-wet"));
    click(count);
    await later(50, 10);
    const expandedNow = chipEl.querySelector(".la3d-pocc").getAttribute("aria-expanded");
    const card = S().panel.timeline, chipText = S().panel.chip.text;
    // "{n} home" goes to the next one drawn, as before; the card stays.
    const before = S().panel.visited;
    click(slot.element.querySelector("[data-la3d-home]"));
    await later(1000, 40);
    const went = S().panel.visited, still = !!S().panel.timeline;
    const g = card ? card.graph : "";
    check("chip: the count opens the day's card, the Overview's words over a graph; '{n} home' still goes to people; Today is text",
      opens.length === 1 && opens[0] === "7 in building" && today && today.localName === "span"
      && aria[0] === "7 in building: open the last 24 hours" && aria[1] === "dialog" && aria[2] === "false" && expandedNow === "true" && wetInRow
      && chipText === "People:7 in building ·4 homeToday: at least 6, up to 14"
      && card && card.text.includes("People in building") && card.text.includes("Different people since ")
      && card.text.includes("at least 6, up to 14")
      && card.text.includes("Each phone or watch heard beyond the house's own stands for about 2 people, until you record how many are here at a busy moment.")
      && card.text.includes("In the building since ") && card.text.includes("Known people") && card.text.includes("Highest count: 9 at ")
      && card.text.includes("In building: the chip's count") && card.text.includes("Your count")
      // 9 at the highest against at least 6: said as two measures.
      && card.text.includes("At least is the most that held for a quarter of an hour, so it can be below the graph's highest minute.")
      && !card.text.includes("Busiest") && (card.text.match(/Highest count: 9 at /g) || []).length === 1
      && g.startsWith("<svg") && g.includes("Highest count: 9 at ") && g.includes("Your count: 8 at ") && (g.match(/<circle/g) || []).length === 1
      && !/NaN|undefined/.test(g + card.text) && went && went !== before && still,
      { opens, aria, expandedNow, wetInRow, chipText, card, before, went, still });
  } finally {
    LA.releaseLiveAboardSlot("panel-tl");
  }
});
await tryCase("chip: the day's card closes by its ✕, Escape, a tap elsewhere, the count again, going home and counting off", async () => {
  H.kiosk = true; H.settings = SET({ visitors_24h_enabled: true }); H.top = null; H.snap = BLDT();
  try {
    await open("panel-tl2");
    await later(100, 20);
    const chipEl = () => slot.element.querySelector("[data-la3d-people]");
    const openIt = async (sel = ".la3d-pocc") => { click(chipEl().querySelector(sel)); await later(20, 6); return !!S().panel.timeline; };
    const got = {};
    got.x = [await openIt(), (click(slot.element.querySelector("[data-la3d-timeline]").querySelector(".la3d-cardx")), await later(20, 6), !S().panel.timeline)];
    got.esc = [await openIt(), (fire("window", "keydown", { key: "Escape" }), await later(20, 6), !S().panel.timeline)];
    const cardEl = await openIt() && slot.element.querySelector("[data-la3d-timeline]");
    winTap([cardEl]);                                          // a tap on the card itself keeps it
    const kept = !!S().panel.timeline;
    winTap([]);
    got.away = [kept, !S().panel.timeline];
    got.again = [await openIt(), (winTap([chipEl().querySelector(".la3d-pocc")]), click(chipEl().querySelector(".la3d-pocc")), await later(20, 6), !S().panel.timeline)];
    // Untouched for the setting's minute, the view goes home by itself, and the card goes with it.
    got.home = [await openIt()];
    touch();
    await later(61000, 30);
    got.home.push(!S().panel.timeline, S().panel.returns > 0);
    await openIt();
    H.settings = SET();                                        // counting off: the snapshot's building no longer counts
    poll();
    await later(100, 20);
    got.off = [!S().panel.timeline, S().panel.chip.text];
    // No building on the snapshot (an older server, counting just switched on): the card says when the timeline starts.
    H.settings = SET({ visitors_24h_enabled: true }); H.snap = { ...SNAP(), building: { total_estimate: 3, visitors_24h: null, timeline: null } };
    poll();
    await later(100, 20);
    await openIt();
    got.none = S().panel.timeline && S().panel.timeline.text;
    check("chip: the day's card closes by its ✕, Escape, a tap elsewhere, the count again, going home and counting off",
      got.x.every(Boolean) && got.esc.every(Boolean) && got.away.every(Boolean) && got.again.every(Boolean) && got.home.every(Boolean)
      && got.off[0] === true && got.off[1] === "People:4 home"
      && typeof got.none === "string" && got.none.includes("The timeline starts with the next minute's count.") && !got.none.includes("at least"), got);
  } finally {
    LA.releaseLiveAboardSlot("panel-tl2");
    H.snap = SNAP(); H.kiosk = false; H.settings = SET();
  }
});
await tryCase("chip: the day's graph draws a gap where nothing was counted, flat steps, and no number it was not given", async () => {
  const nowS = 1767000000 + 7200, tl = TLINE(nowS);
  const g = PANEL.timelineSvg(tl, nowS);
  const lines = (g.match(/<path d="([^"]+)" fill="none" stroke="#14a899"/) || [])[1] || "";
  const young = PANEL.timelineSvg({ ...tl, full_day: true }, nowS);
  // At a phone's width it is drawn at that width, not scaled down: its 12 px words stay 12 px, fewer time labels.
  const phone = PANEL.timelineSvg({ ...tl, full_day: true }, nowS, 300), wide = young;
  const labels = (x) => (x.match(/font-size="12">\d{1,2}:\d{2}/g) || []).length;
  check("chip: the day's graph draws a gap where nothing was counted, flat steps, and no number it was not given",
    (lines.match(/M/g) || []).length === 2 && !/NaN|undefined|Infinity/.test(g)
      && (g.match(/<title>/g) || []).length === tl.building.filter(b => b !== null).length + 2       // each bucket, the count, the highest
      && g.includes(">10<") && !g.includes(">12<") && young !== g && !/NaN|undefined/.test(young)
      && phone.startsWith('<svg viewBox="0 0 300 220" width="300" height="220"') && wide.startsWith('<svg viewBox="0 0 544 220" width="544"')
      && labels(phone) >= 2 && labels(phone) < labels(wide),
    { lines: lines.slice(0, 200), phone: labels(phone), wide: labels(wide) });
});

LA.releaseLiveAboardSlot("panel-home");
console.log(JSON.stringify({ cases, failures }));
