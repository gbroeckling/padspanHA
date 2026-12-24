// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The view a hand left in Live Aboard, kept in this browser (views/live_aboard.js
// "the view kept"; the owner, 2026-12-22: "when the atlas house is rotated, that
// rotation is lost everytime the browser is restarted"), run for real inside
// the real 3D view under the DOM shim with a stub GL, a page load being a slot
// released and made again over the same browser storage:
//
//   reload    a drag on Mapping's builder is the view it opens on next time;
//             the Atlas's sidebar opens on its home, turned as it was left,
//             and a home set by hand stays as it was set
//   house     a view kept looking at a spot off the house as it is now: the
//             house framed whole, turned as it was left
//   floors    a floor's view comes back from this browser when the owner
//             picks that floor again; kept by the floor's name, so a floor
//             deleted under it changes nothing and a renamed one has none; a
//             flight to another floor (◎ Find, the director) never jumps to
//             that floor's kept view first
//   wall      a wall keeps no hand's view: going home by itself it rests on
//             the Atlas's angle, or its Set as home view
//   app       the iPhone app's page, laid out as a wall, keeps a hand's view
//             as a phone does
//   own       PadSpan's own moves (going home, a flight, Edgecut's framing, a
//             walk) are never kept; Edgecut opens at the kept turn, framed by
//             itself
//   throttle  written at most once a second while a hand is down on the
//             house, and as it lifts; a wheel step or a bar press (no lift to
//             wait for) as it happens
//
// usage: live_aboard_kept_view.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import * as shim from "./dom_shim.mjs";
import { installStubGL } from "./stub_gl.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: live_aboard_kept_view.mjs <www/padspan-ha dir>"); process.exit(2); }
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
installStubGL();
// The frames' clock is the harness's own (tests/test_live_aboard_view.py); later() moves it.
let clockOff = 0;
const clock0 = performance.now(), date0 = Date.now();
performance.now = () => clock0 + clockOff;
Date.now = () => date0 + clockOff;
const shimRaf = globalThis.requestAnimationFrame;
globalThis.requestAnimationFrame = (fn) => shimRaf(() => fn(performance.now()));
const settle = async (rounds = 14) => { await shim.flush(rounds); await new Promise(r => globalThis._realSetTimeout(r, 0)); };
async function later(ms, rounds = 8){ clockOff += ms; await settle(rounds); }

const url = (p) => pathToFileURL(join(WWW, p)).href;
const LA = await import(url("views/live_aboard.js"));
const LM = await import(url("views/lights_map.js"));

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => {
  try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; }
};
const near = (a, b, eps = 1e-6) => Math.abs(a - b) <= eps;
const sameCam = (a, b, eps = 1e-6) => near(a.theta, b.theta, eps) && near(a.phi, b.phi, eps) && near(a.radius, b.radius, eps)
  && a.target.every((v, i) => near(v, b.target[i], eps));

// ── a small house ───────────────────────────────────────────────────────────
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }],
  floor_elevations: { main: 0 },
  room_geometry_m: { Kitchen: rect("main", 0, 0, 6, 4), Hall: rect("main", 6, 0, 10, 4) },
  light_positions_m: { "light.kitchen_ceiling": { x_m: 3, y_m: 2, floor_id: "main" } },
  rf_barriers_m: [], scanner_positions_m: {}, scanners: {},
};
const STATES = { "light.kitchen_ceiling": { entity_id: "light.kitchen_ceiling", state: "on", attributes: { friendly_name: "Kitchen ceiling", brightness: 200 } } };
const LBE = Object.fromEntries(LM.gatherLights(STATES, {}, {}, "pro", {}, {}, {}, {}, Date.now()).map(l => [l.entity_id, l]));

// ── this browser's storage (lights_map.js _laPrefs: localStorage), and the writes to it ──
const store = new Map(), writes = [];
const prefs = { get: (k) => store.get(k) ?? null, set: (k, v) => { writes.push(k); store.set(k, String(v)); } };
const kept = (slotKey) => JSON.parse(store.get(`cam_${slotKey}`) || "null");

const host = document.createElement("padspan-lights-app");
const shadow = document.createElement("#shadow-root");
shadow.host = host;
document.body.appendChild(host);
host.appendChild(shadow);
const P = (o) => ({ model: MODEL, floors: MODEL.floors, lightsByEid: LBE, hidden: new Set(), topFloorIds: null, quality: "low",
  telemetry: () => {}, onTouch: () => {}, states: STATES, config: null, bearing: 0, saveNorth: null, useApi: () => null, haStartedMs: 0,
  load: async () => ({ data: { schema: 1, pieces: {}, lights: {}, openings: {}, devices: {}, figures: {} } }),
  edit: null, furnish: null, floorSteps: null, prefs,
  showcase: { key: "classic", theme: {} }, look3d: "atlas", atlasLook: { on: false, key: "classic", theme: {} }, codes: { showcase: false },
  settings3d: { atlas_3d_enabled: true }, admin: true, ...o });
function inTree(n, top){ for (let x = n; x; x = x.parentNode) if (x === top) return true; return false; }
/** A page load: the screen's slot made again over the same storage, shown, and drawn. house: floorHouse's, its
 *  floors and floor chips as the host has them at each poll. */
async function load(key, o = {}, house = null){
  LA.releaseLiveAboardSlot(key);
  const slot = LA.liveAboardSlot(key);
  const poll = () => {
    const c = document.createElement("div"), stage = document.createElement("div");
    c.appendChild(stage);
    const content = shadow.children.find(n => n.className === "content") || shadow.appendChild(Object.assign(document.createElement("div"), { className: "content" }));
    content.replaceChildren(c);
    return slot.attach(stage, P({ ...o, ...(house ? house.o() : {}) }));
  };
  if (house) house.poll = poll;
  poll();
  if (slot.element && !slot.element.getRootNode) slot.element.getRootNode = () => (inTree(slot.element, shadow) ? shadow : slot.element);
  poll();
  await settle(30);
  await later(50, 20);
  return slot;
}
const camOf = (slot) => { const c = slot._state().cam; return { theta: c.theta, phi: c.phi, radius: c.radius, target: c.target }; };
/** A drag on the house, as a browser sends it: the window's capture listeners, then the canvas's own. */
function drag(slot, dx, dy, steps = 10){
  const canvas = slot._state().canvas;
  const fire = (type, x, y) => {
    const ev = { type, pointerId: 3, pointerType: "mouse", clientX: x, clientY: y, button: 0, buttons: type === "pointerup" ? 0 : 1, isPrimary: true,
                 shiftKey: false, ctrlKey: false, metaKey: false, timeStamp: performance.now(), target: canvas, preventDefault(){}, stopPropagation(){} };
    for (const fn of [...(lists.window[type] || [])]) fn(ev);
    canvas.dispatchEvent(ev);
  };
  fire("pointerdown", 300, 300);
  for (let i = 1; i <= steps; i++) fire("pointermove", 300 + dx * i / steps, 300 + dy * i / steps);
  fire("pointerup", 300 + dx, 300 + dy);
}

// ── a reload ────────────────────────────────────────────────────────────────
await tryCase("reload: a turn by hand on Mapping's builder is the view it opens on next time", async () => {
  let slot = await load("kept-b", { mapOnly: false });
  const fitted = camOf(slot), none = kept("kept-b");
  drag(slot, 140, -30);
  await settle();
  const left = camOf(slot), k = kept("kept-b");
  slot = await load("kept-b", { mapOnly: false });
  const back = camOf(slot);
  check("reload: a turn by hand on Mapping's builder is the view it opens on next time",
    none === null && !near(left.theta, fitted.theta, 1e-3) && k && near(k.theta, left.theta) && sameCam(k.cams.all, left) && sameCam(back, left),
    { fitted, left, k, back });
});
await tryCase("reload: the Atlas's sidebar opens on its home turned as it was left; a home set by hand stays as it was set", async () => {
  let slot = await load("kept-a", { mapOnly: true });
  const home0 = camOf(slot);
  drag(slot, -160, 20);
  await settle();
  const left = camOf(slot);
  slot = await load("kept-a", { mapOnly: true });
  const back = camOf(slot);
  // A home set by hand (Views ▾ → Set as home), at another turn: the sidebar opens on it, as it always did.
  slot._look(2.2, 0.8, back.target, back.radius * 1.4);
  slot._panel().setHome();
  const set = camOf(slot);
  drag(slot, 90, 0);
  await settle();
  slot = await load("kept-a", { mapOnly: true });
  const atHome = camOf(slot);
  check("reload: the Atlas's sidebar opens on its home turned as it was left; a home set by hand stays as it was set",
    !near(left.theta, home0.theta, 1e-3) && near(back.theta, left.theta) && near(back.phi, left.phi) && !near(back.theta, home0.theta, 1e-3)
    && near(atHome.theta, set.theta) && near(atHome.radius, set.radius),
    { home0, left, back, set, atHome });
});

// ── the house changed ───────────────────────────────────────────────────────
await tryCase("house: a view kept looking off the house as it is now: framed whole, turned as it was left", async () => {
  store.set("cam_kept-c", JSON.stringify({ theta: 1.25, phi: 0.7, cams: { all: { theta: 1.25, phi: 0.7, radius: 4, target: [400, 0, -300] } } }));
  const slot = await load("kept-c", { mapOnly: false });
  const c = camOf(slot);
  check("house: a view kept looking off the house as it is now: framed whole, turned as it was left",
    near(c.theta, 1.25) && near(c.phi, 0.7) && c.target[0] > -3 && c.target[0] < 13 && c.target[2] > -3 && c.target[2] < 7 && c.radius > 4, c);
});

// ── floors ──────────────────────────────────────────────────────────────────
// Each floor's view is kept by the floor's name (live_aboard.js followFloor: a floor deleted renumbers the levels).
const FLOOR_ROOMS = { Den: rect("basement", 0, 0, 10, 4), Kitchen: rect("main", 0, 0, 6, 4), Hall: rect("main", 6, 0, 10, 4), Bed: rect("upper", 0, 0, 6, 4) };
const LAMP = { "light.bed_lamp": { entity_id: "light.bed_lamp", state: "on", attributes: { friendly_name: "Bed lamp", brightness: 200 } } };
const LBE_UP = Object.fromEntries(LM.gatherLights(LAMP, {}, {}, "pro", {}, {}, {}, {}, Date.now()).map(l => [l.entity_id, l]));
/** A house of `floors` ([id, name], lowest first) and the host's floor chips; top: the floor at the top (null: All). */
function floorHouse(floors){
  const h = { top: null, poll: null };
  const fl = floors.map(([id, name], level) => ({ id, name, level, floor_to_floor_m: 3 })), ids = fl.map(f => f.id);
  const model = { floors: fl, room_geometry_m: Object.fromEntries(Object.entries(FLOOR_ROOMS).filter(([, g]) => ids.includes(g.floor_id))),
    light_positions_m: ids.includes("upper") ? { "light.bed_lamp": { x_m: 3, y_m: 2, floor_id: "upper" } } : {},
    rf_barriers_m: [], scanner_positions_m: {}, scanners: {} };
  h.o = () => ({ model, floors: fl, lightsByEid: LBE_UP, states: LAMP, topFloorIds: h.top === null ? null : [h.top],
    // The floor chips (the owner's own switch), and the view asking for a floor (setTopFloor: a flight's).
    floorSteps: { names: fl.map(f => f.name), zs: fl.map(f => String(f.level)), at: h.top === null ? fl.length - 1 : ids.indexOf(h.top),
                  all: h.top === null, go: (i) => { h.top = i < 0 ? null : ids[i]; h.poll(); } },
    setTopFloor: (fid) => { h.top = String(fid); h.poll(); } });
  h.chip = (id) => h.o().floorSteps.go(id === null ? -1 : ids.indexOf(id));
  return h;
}
const onHouse = (c) => c.target[0] > -3 && c.target[0] < 13 && c.target[2] > -3 && c.target[2] < 7;
let upLeft = null;
await tryCase("floors: a floor's view left by hand comes back from this browser when the owner picks that floor again", async () => {
  const h = floorHouse([["basement", "Basement"], ["main", "Main"], ["upper", "Upper"]]);
  let slot = await load("kept-f", { mapOnly: false }, h);
  h.chip("upper"); await settle();
  drag(slot, 130, -20); await settle();
  upLeft = camOf(slot);
  const k = kept("kept-f");
  h.chip(null); await settle();
  slot = await load("kept-f", { mapOnly: false }, h);           // a restart, on All
  const opened = camOf(slot);
  h.chip("upper"); await settle();                             // the floor chips: Upper
  const back = camOf(slot);
  check("floors: a floor's view left by hand comes back from this browser when the owner picks that floor again",
    k && k.cams["floor:Upper"] && sameCam(k.cams["floor:Upper"], upLeft) && !sameCam(opened, upLeft, 1e-3) && sameCam(back, upLeft),
    { upLeft, k, opened, back });
});
await tryCase("floors: a floor deleted under it: Upper's view still comes back on Upper, and no floor takes another's", async () => {
  const h = floorHouse([["main", "Main"], ["upper", "Upper"]]);    // the basement deleted: Upper is the second level now
  const slot = await load("kept-f", { mapOnly: false }, h);
  h.chip("main"); await settle();
  const main = camOf(slot);
  h.chip("upper"); await settle();
  const up = camOf(slot);
  check("floors: a floor deleted under it: Upper's view still comes back on Upper, and no floor takes another's",
    upLeft && !sameCam(main, upLeft, 1e-3) && near(up.theta, upLeft.theta) && near(up.phi, upLeft.phi) && near(up.radius, upLeft.radius) && onHouse(up),
    { upLeft, main, up });
});
// ◎ Find, the director and a wet window's flight change the floor themselves (setTopFloor): only the owner's own
// floor switch puts a kept hand view back, so a flight never ends at an angle it jumped to first.
await tryCase("floors: a flight to a device on a hidden floor keeps the turn it has; the floor's kept view is not put back first", async () => {
  const h = floorHouse([["basement", "Basement"], ["main", "Main"], ["upper", "Upper"]]);
  h.top = "main";                                              // Upper hidden over it
  const slot = await load("kept-f", { mapOnly: false }, h);
  slot._look(2.4, 0.7, [5, 3, 2], 25);
  const before = camOf(slot);
  const went = slot.findDevice("light.bed_lamp");
  await settle(); await later(2500, 60);                      // the flight
  const after = camOf(slot);
  check("floors: a flight to a device on a hidden floor keeps the turn it has; the floor's kept view is not put back first",
    upLeft && went === true && h.top === "upper" && near(after.theta, before.theta) && !near(after.theta, upLeft.theta, 1e-3)
    && !sameCam(after, before, 1e-3),
    { went, top: h.top, before, after, upLeft });
});
await tryCase("floors: a floor renamed is a floor with no view kept: it stays as it is, and the old name's goes on no floor", async () => {
  const h = floorHouse([["basement", "Basement"], ["main", "Main"], ["upper", "Loft"]]);
  const slot = await load("kept-f", { mapOnly: false }, h);
  const opened = camOf(slot);
  h.chip("upper"); await settle();
  const loft = camOf(slot);
  h.chip("basement"); await settle();
  const low = camOf(slot);
  check("floors: a floor renamed is a floor with no view kept: it stays as it is, and the old name's goes on no floor",
    upLeft && sameCam(loft, opened) && !sameCam(loft, upLeft, 1e-3) && !sameCam(low, upLeft, 1e-3) && onHouse(loft),
    { upLeft, opened, loft, low });
});

// ── a wall ──────────────────────────────────────────────────────────────────
// Decided 2026-12-22: a wall rests on its Set as home view, else the Atlas's own angle; a passer-by's turn is never
// kept there, so it never changes where the wall goes back to, and the same browser's sidebar never opens on it.
await tryCase("wall: going home by itself after a hand turn: the Atlas's angle, or its Set as home view; nothing kept", async () => {
  const o = { mapOnly: true, kiosk: true, settings3d: { atlas_3d_enabled: true, atlas_3d_home_idle_s: 60 } };
  const touch = (slot) => slot.element.dispatchEvent({ type: "pointerdown", stopPropagation(){}, preventDefault(){} });
  const idleHome = async (slot) => { await later(61000, 20); await later(1500, 60); return camOf(slot); };
  let slot = await load("kept-w", o);
  const home0 = camOf(slot);
  touch(slot); drag(slot, 150, -25);
  await settle();
  const left = camOf(slot), back = await idleHome(slot), returns = slot._state().panel.returns;
  slot = await load("kept-w", o);                             // the wall's browser restarted
  const reopened = camOf(slot);
  // Views ▾ → Set as home on the wall: it goes back there, a hand turn since or not.
  slot._look(2.2, 0.8, reopened.target, reopened.radius * 1.3);
  slot._panel().setHome();
  const set = camOf(slot);
  touch(slot); drag(slot, -120, 15);
  await settle();
  const toSet = await idleHome(slot);
  check("wall: going home by itself after a hand turn: the Atlas's angle, or its Set as home view; nothing kept",
    !near(left.theta, home0.theta, 1e-3) && returns === 1 && near(back.theta, home0.theta) && near(back.phi, home0.phi)
    && near(reopened.theta, home0.theta) && near(reopened.phi, home0.phi) && kept("kept-w") === null
    && near(toSet.theta, set.theta) && near(toSet.radius, set.radius),
    { home0, left, back, returns, reopened, kept: kept("kept-w"), set, toSet });
});

// ── the iPhone app's page ───────────────────────────────────────────────────
// /padspan-app (lights_panel.js _app): the wall's full-screen layout (data-wall) and nothing leading off the page
// (kiosk), but a phone in a hand, not a wall (data-app, app): a turn by hand is kept and opened on, as on the sidebar.
await tryCase("app: the iPhone app's page keeps a hand's turn, as a phone does, though it is laid out as a wall", async () => {
  host.setAttribute("data-wall", ""); host.setAttribute("data-app", "");
  try {
    const o = { mapOnly: true, kiosk: true, app: true };
    let slot = await load("kept-p", o);
    const home0 = camOf(slot);
    drag(slot, -150, 20);
    await settle();
    const left = camOf(slot);
    slot = await load("kept-p", o);
    const back = camOf(slot), k = kept("kept-p");
    check("app: the iPhone app's page keeps a hand's turn, as a phone does, though it is laid out as a wall",
      !near(left.theta, home0.theta, 1e-3) && k !== null && near(back.theta, left.theta) && near(back.phi, left.phi),
      { home0, left, back, k });
  } finally { host.removeAttribute("data-wall"); host.removeAttribute("data-app"); }
});

// ── PadSpan's own moves ─────────────────────────────────────────────────────
await tryCase("own: going home by itself, a flight and the harness's own look are never kept", async () => {
  const slot = await load("kept-a", { mapOnly: true });
  const before = store.get("cam_kept-a");
  slot._look(0.3, 0.6, [2, 0, 2], 9);                       // not a hand's
  slot._panel().goHome();
  await later(2000, 40);
  slot.wholeHouse();
  await later(2000, 40);
  check("own: going home by itself, a flight and the harness's own look are never kept", store.get("cam_kept-a") === before, { before, now: store.get("cam_kept-a") });
});
await tryCase("own: Edgecut opens at the kept turn and frames the house itself; its framing is not kept", async () => {
  const k0 = kept("kept-a");
  store.set("show_kept-e", JSON.stringify({ edgecut: true }));
  store.set("cam_kept-e", JSON.stringify({ theta: k0.theta, phi: k0.phi, cams: { all: { theta: k0.theta, phi: k0.phi, radius: 2.5, target: [1, 0, 1] } } }));
  const before = store.get("cam_kept-e");
  const slot = await load("kept-e", { mapOnly: true });
  await later(1000, 30);
  const s = slot._state(), c = camOf(slot);
  check("own: Edgecut opens at the kept turn and frames the house itself; its framing is not kept",
    s.edgecut && s.edgecut.on && near(c.theta, k0.theta, 1e-6) && !near(c.radius, 2.5, 1e-3) && store.get("cam_kept-e") === before,
    { edgecut: s.edgecut, c, kept: store.get("cam_kept-e") });
});
await tryCase("own: a walk's camera is never kept; back from it, the view is the hand's", async () => {
  const slot = await load("kept-b", { mapOnly: false });
  const before = store.get("cam_kept-b");
  const btn = slot.element.querySelector("[data-la3d-walk]"), b = btn && btn.querySelector("button");
  if (b) b.dispatchEvent({ type: "click", detail: 1, stopPropagation(){}, preventDefault(){} });
  await settle(); await later(50, 20);
  const walking = !!(slot._state().walk && slot._state().walk.on);
  drag(slot, 120, 10);
  await settle();
  const during = store.get("cam_kept-b");
  check("own: a walk's camera is never kept; back from it, the view is the hand's", walking && during === before, { walking, before, during });
  slot.detach();
});

// ── how often it is written ─────────────────────────────────────────────────
// The view has one timer only (the live read's clock), so nothing can write "a second later": a move with no lift to
// wait for is written as it happens, and the browser can be closed at any moment after it.
await tryCase("throttle: a quick wheel zoom and a bar press, with no hand to lift, are written as they happen", async () => {
  const slot = await load("kept-z", { mapOnly: false });
  const cv = slot._state().canvas, n = () => writes.filter(k => k === "cam_kept-z").length, n0 = n();
  for (let i = 0; i < 4; i++) cv.dispatchEvent({ type: "wheel", clientX: 400, clientY: 300, deltaY: -120, deltaMode: 0, stopPropagation(){}, preventDefault(){} });
  const zoomed = camOf(slot), afterWheel = kept("kept-z"), wheelWrites = n() - n0;
  const turn = slot.element.querySelectorAll("button").find(b => b.textContent === "⟳ 90°");
  turn.dispatchEvent({ type: "click", detail: 1, stopPropagation(){}, preventDefault(){} });
  const turned = camOf(slot), afterTurn = kept("kept-z");
  check("throttle: a quick wheel zoom and a bar press, with no hand to lift, are written as they happen",
    n0 === 0 && wheelWrites === 4 && sameCam(afterWheel.cams.all, zoomed) && !near(turned.theta, zoomed.theta, 1e-3)
    && near(afterTurn.theta, turned.theta) && sameCam(afterTurn.cams.all, turned, 1e-6),
    { n0, wheelWrites, afterWheel, zoomed, turned, afterTurn });
});
await tryCase("throttle: written at most once a second while a hand moves it, and as the hand lifts", async () => {
  const slot = await load("kept-t", { mapOnly: false });
  const n0 = writes.filter(k => k === "cam_kept-t").length;
  drag(slot, 200, 40, 30);                                   // 30 moves within the same instant
  await settle();
  const n1 = writes.filter(k => k === "cam_kept-t").length - n0, left = camOf(slot);
  check("throttle: written at most once a second while a hand moves it, and as the hand lifts",
    n0 === 0 && n1 === 2 && sameCam(kept("kept-t").cams.all, left), { n0, n1 });
});

for (const k of ["kept-a", "kept-b", "kept-c", "kept-e", "kept-f", "kept-t", "kept-w", "kept-z"]) LA.releaseLiveAboardSlot(k);
console.log(JSON.stringify({ cases, failures }));
