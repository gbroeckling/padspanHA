// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Atlas's drawers and its other devices in Live Aboard
// (views/live_aboard_marks.js, with views/live_aboard.js and the shared card,
// views/lights_map.js), run for real under the DOM shim with a stub GL
// (tests/js/stub_gl.mjs):
//
//   class    ☰'s class chips: with a class picked, every other class fades
//            (its glow, its readout chip, its room's tint) and takes no
//            taps, by the Atlas's own class test; "All" is as before
//   find     ◎ Find active flies to the device the Atlas picks (a tripped
//            motion sensor first), showing its floor first when the chips
//            hide it; from the card's own button too
//   zoom     ⚙'s − and + step the camera out and in, 100% is the
//            whole-house fit, and the label says the zoom against it; the
//            flat map's own zoom is left alone
//   layout   Mapping's Layout & view: Spacing and L / R step aside while
//            Live Aboard shows; Save view keeps the camera in its Views,
//            Reset view goes to the whole house; on the flat map, as today (two taps there: it saves every screen's view)
//   flood    a leak sensor: a quiet puck dry; wet or latched, the Atlas's
//            alarm (rings across its room, the floor tinted, its word over
//            everything), moving only while it alarms
//   lock     a lock on the wall nearest its spot, coloured by state as the
//            Atlas's glyph; a tap and a hold go through the use api
//   door     a door sensor placed as a point draws nothing (as on the
//            Atlas); one linked to a barrier stays its opening
//   codes    the Atlas's code chips at room scale, in the theme's chip
//            colours; none at the whole house; none while codes are hidden
//   heights  a leak sensor and a lock at a default by kind, and at the 3D
//            file's stored height
//   taps     ⋯ "Tap a light to switch it" on the Atlas tab (mapOnly): on
//            unless this screen unticks it (then no light switches, a lock as
//            ever); Mapping's builder neither lists it nor changes; a light is
//            pressed where it shows (a sconce on a cut-away wall by its glow
//            on the floor), wins over a chip within its reach and loses
//            outside it, and of two floors in line on screen the one in front
//            (or the chosen one) wins; a switch is the host's toggle, its
//            look flipped at once and back when Home Assistant refuses
//
// usage: live_aboard_controls.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import * as shim from "./dom_shim.mjs";
import { installStubGL } from "./stub_gl.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: live_aboard_controls.mjs <www/padspan-ha dir>"); process.exit(2); }
shim.install();
{
  const NP = globalThis.Node.prototype, ap = NP.appendChild, ib = NP.insertBefore, rc = NP.removeChild;
  const leave = (c) => { const p = c && c.parentNode; if (p && p.children) { const i = p.children.indexOf(c); if (i >= 0) p.children.splice(i, 1); } };
  NP.appendChild = function(c){ leave(c); return ap.call(this, c); };
  NP.insertBefore = function(c, ref){ leave(c); return ib.call(this, c, ref); };
  NP.removeChild = function(c){ const r = rc.call(this, c); if (c && c.parentNode === this) c.parentNode = null; return r; };
}
globalThis.sessionStorage = { _d: {}, getItem(k) { return this._d[k] ?? null; }, setItem(k, v) { this._d[k] = String(v); },
  removeItem(k) { delete this._d[k]; }, clear() { this._d = {}; } };
installStubGL();
let clockOff = 0;
// The frames' clock is this harness's own: it moves only when a case moves it (clockOff), never with how
// fast this machine runs (a machine busy with the whole suite read as a slow screen; live_aboard_view.mjs).
const clockAt = performance.now();
performance.now = () => clockAt + clockOff;
const shimRaf = globalThis.requestAnimationFrame;
globalThis.requestAnimationFrame = (fn) => shimRaf(() => fn(performance.now()));

const LA = await import(pathToFileURL(join(WWW, "views", "live_aboard.js")).href);
const LM = await import(pathToFileURL(join(WWW, "views", "lights_map.js")).href);
const MK = await import(pathToFileURL(join(WWW, "views", "live_aboard_marks.js")).href);
const { SHOWCASE_THEMES } = await import(pathToFileURL(join(WWW, "views", "iso_lights.js")).href);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => {
  try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; }
};
const settle = async (rounds = 14) => { await shim.flush(rounds); await new Promise(r => globalThis._realSetTimeout(r, 0)); };
const sleep = (ms) => new Promise(r => globalThis._realSetTimeout(r, ms));

// ── the house: a kitchen and a hall, a loft upstairs ────────────────────────
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }, { id: "up", name: "Upstairs", level: 1 }],
  floor_elevations: { main: 0, up: 2.8 },
  room_geometry_m: { Kitchen: rect("main", 0, 0, 6, 4), Hall: rect("main", 6.1, 0, 10, 4), Loft: rect("up", 0, 0, 5, 5) },
  rf_barriers_m: [{ id: "bar_front", name: "Front door", material: "wood", floor_id: "main", points_m: [[7, 0], [8, 0]],
                    linked_entity_id: "binary_sensor.front_door" }],
  light_positions_m: {
    "light.kitchen": { x_m: 3, y_m: 2, floor_id: "main" },
    "light.loft": { x_m: 2, y_m: 2, floor_id: "up" },
    "binary_sensor.hall_motion": { x_m: 8, y_m: 2, floor_id: "main" },
    "binary_sensor.loft_motion": { x_m: 3, y_m: 3, floor_id: "up" },
    "sensor.kitchen_temp": { x_m: 4, y_m: 3, floor_id: "main" },
    "binary_sensor.kitchen_leak": { x_m: 1, y_m: 1, floor_id: "main" },
    "binary_sensor.hall_leak": { x_m: 9, y_m: 3, floor_id: "main" },
    "binary_sensor.loft_leak": { x_m: 1, y_m: 4, floor_id: "up" },
    "lock.back": { x_m: 9.7, y_m: 2, floor_id: "main" },
    "binary_sensor.side_door": { x_m: 5, y_m: 0.3, floor_id: "main" },
  },
};
const FLOORS = MODEL.floors;
const NOW = Date.now();
const iso = (ms) => new Date(ms).toISOString();
const STATES0 = {
  "light.kitchen": { state: "on", attributes: { friendly_name: "Kitchen light", brightness: 220, rgb_color: [255, 200, 120] } },
  "light.loft": { state: "on", attributes: { friendly_name: "Loft light", brightness: 200 } },
  "binary_sensor.hall_motion": { state: "off", attributes: { friendly_name: "Hall motion", device_class: "motion" }, last_changed: iso(NOW - 3 * 3600e3) },
  "binary_sensor.loft_motion": { state: "on", attributes: { friendly_name: "Loft motion", device_class: "motion" }, last_changed: iso(NOW - 10e3) },
  "sensor.kitchen_temp": { state: "21", attributes: { friendly_name: "Kitchen temperature", device_class: "temperature", unit_of_measurement: "°C" },
                           last_changed: iso(NOW - 60e3) },
  "binary_sensor.kitchen_leak": { state: "off", attributes: { friendly_name: "Kitchen sink leak", device_class: "moisture" } },
  "binary_sensor.hall_leak": { state: "off", attributes: { friendly_name: "Hall leak", device_class: "moisture" } },
  "binary_sensor.loft_leak": { state: "off", attributes: { friendly_name: "Loft leak", device_class: "moisture" } },
  "lock.back": { state: "locked", attributes: { friendly_name: "Back door lock" } },
  "binary_sensor.side_door": { state: "on", attributes: { friendly_name: "Side door", device_class: "door" } },
  "binary_sensor.front_door": { state: "off", attributes: { friendly_name: "Front door", device_class: "door" } },
};
const AREAS = { "light.kitchen": "Kitchen", "light.loft": "Loft", "binary_sensor.hall_motion": "Hall", "binary_sensor.loft_motion": "Loft",
                "sensor.kitchen_temp": "Kitchen", "binary_sensor.kitchen_leak": "Kitchen", "binary_sensor.hall_leak": "Hall", "lock.back": "Hall" };
const records = (over = {}) => {
  const st = { ...STATES0 };
  for (const [k, v] of Object.entries(over)) st[k] = { ...st[k], ...v, attributes: { ...(st[k] || {}).attributes, ...(v.attributes || {}) } };
  const L = LM.gatherLights(Object.fromEntries(Object.entries(st).map(([k, v]) => [k, { entity_id: k, last_changed: v.last_changed || iso(NOW - 600e3), ...v }])),
    AREAS, {}, "pro", {}, {}, {}, {}, NOW);
  return Object.fromEntries(L.map(l => [l.entity_id, l]));
};
const LBE = records();
const calls = [];
// toggle resolves true once switched, as toggleEntity does (a tap is counted ok and ringed only then: review 2026-11-11).
const api = { toast(){}, toggle: (e) => { calls.push(["toggle", e]); return true; }, openRoom: (r) => calls.push(["openRoom", r]), openLights: (e) => calls.push(["openLights", e]), openFloor(){},
              openControls: (e) => calls.push(["openControls", e]), openActivity: (e) => calls.push(["openActivity", e]),
              controlsFor: (l) => (l && (l.isLock || l.dimmable) ? {} : null), lightsByEid: LBE, hass: null };
const DAY = { "sun.sun": { entity_id: "sun.sun", state: "above_horizon", attributes: { azimuth: 160, elevation: 40 } } };
const CLASSIC = { key: "classic", theme: SHOWCASE_THEMES.classic };
const P = (over = {}) => ({ model: MODEL, floors: FLOORS, lightsByEid: LBE, hidden: new Set(), topFloorIds: null, quality: "low",
  telemetry: () => {}, onTouch: () => {}, states: DAY, config: {}, bearing: 0, saveNorth: async () => true, useApi: () => api,
  haStartedMs: 0, load: async () => ({ data: {} }), edit: null, mapOnly: false, prefs: null, showcase: CLASSIC,
  classFilter: null, floodLatches: {}, codes: null, ...over });
function card(slot, over){
  const c = document.createElement("div"), stage = document.createElement("div");
  c.appendChild(stage);
  document.body.appendChild(c);
  const ok = slot.attach(stage, P(over));
  return { ok, stage, c };
}
const S = (slot) => slot._state();
const canvasOf = (slot) => slot.element.querySelector("canvas");
const ev = (type, x, y, extra = {}) => ({ type, button: 0, pointerType: "mouse", pointerId: 1, clientX: x, clientY: y, deltaMode: 0,
  stopPropagation() {}, preventDefault() {}, composedPath: () => [], ...extra });
async function newSlot(key, over){
  const slot = LA.liveAboardSlot(key);
  card(slot, over);
  await settle(30);
  return slot;
}
const markOf = (slot, eid) => S(slot).marks.find(m => m.eid === eid) || null;
const pickAt = (slot, eid) => { const at = slot._where({ eid }); return at ? slot._pick(at[0], at[1]) : null; };
const hitOf = (r) => (r && r.hit ? r.hit : null);

// ── class chips ─────────────────────────────────────────────────────────────
await tryCase("class: a picked class fades the rest and only its own take taps; All is as before", async () => {
  // Main alone: nothing upstairs stands over its devices.
  const slot = await newSlot("ctl-class", { topFloorIds: ["main"] });
  const atLight = slot._where({ eid: "light.kitchen" }), atLock = slot._where({ eid: "lock.back" });
  const all = { dimmed: S(slot).dimmed.length, halos: S(slot).look.halos, light: hitOf(slot._pick(...atLight)), lock: hitOf(slot._pick(...atLock)),
                faded: S(slot).chipsFaded.length, lockBody: markOf(slot, "lock.back").body };
  card(slot, { classFilter: "motion", topFloorIds: ["main"] });
  await settle();
  const st = S(slot);
  const motion = { dimmed: st.dimmed, halos: st.look.halos, light: hitOf(slot._pick(...atLight)), lock: hitOf(slot._pick(...atLock)),
                   hall: hitOf(pickAt(slot, "binary_sensor.hall_motion")), faded: st.chipsFaded,
                   leak: markOf(slot, "binary_sensor.kitchen_leak").dim, lockDim: markOf(slot, "lock.back").dim,
                   lockBody: markOf(slot, "lock.back").body };
  card(slot, { classFilter: "lock", topFloorIds: ["main"] });
  await settle();
  const lock = { light: hitOf(slot._pick(...atLight)), lock: hitOf(slot._pick(...atLock)), lockDim: markOf(slot, "lock.back").dim,
                 lockBody: markOf(slot, "lock.back").body, dimmed: S(slot).dimmed.length };
  card(slot, { classFilter: "all", topFloorIds: ["main"] });
  await settle();
  const back = { dimmed: S(slot).dimmed.length, halos: S(slot).look.halos, light: hitOf(slot._pick(...atLight)), faded: S(slot).chipsFaded.length,
                 lockBody: markOf(slot, "lock.back").body };
  LA.releaseLiveAboardSlot("ctl-class");
  check("class: a picked class fades the rest and only its own take taps; All is as before",
    all.dimmed === 0 && all.light === "device:light.kitchen" && all.lock === "device:lock.back" && all.faded === 0
    && motion.dimmed.includes("light.kitchen") && motion.dimmed.includes("light.loft") && motion.halos < all.halos * 0.3
    && motion.light !== "device:light.kitchen" && motion.lock !== "device:lock.back" && motion.hall === "device:binary_sensor.hall_motion"
    && motion.faded.includes("Kitchen") && motion.leak && motion.lockDim && motion.lockBody !== all.lockBody
    && lock.lock === "device:lock.back" && !lock.lockDim && lock.light !== "device:light.kitchen" && lock.lockBody === "#fbbf24"
    && back.dimmed === 0 && Math.abs(back.halos - all.halos) < 1e-6 && back.light === "device:light.kitchen" && back.faded === 0
    && back.lockBody === all.lockBody, { all, motion, lock, back });
});

// ── flood ───────────────────────────────────────────────────────────────────
await tryCase("flood: quiet dry; wet or latched, the Atlas's alarm, moving only while it alarms", async () => {
  // Nobody moving (a motion pulse draws for its first seconds too).
  const QUIET = { "binary_sensor.loft_motion": { state: "off", last_changed: iso(NOW - 3 * 3600e3) } };
  const slot = await newSlot("ctl-flood", { lightsByEid: records(QUIET) });
  await settle();
  const dry = { m: markOf(slot, "binary_sensor.kitchen_leak"), live: S(slot).liveMs, f0: S(slot).frames };
  await settle(20);
  dry.f1 = S(slot).frames;
  const wetLbe = records({ ...QUIET, "binary_sensor.kitchen_leak": { state: "on" } });
  card(slot, { lightsByEid: wetLbe });
  await settle(4);
  const wet = { m: markOf(slot, "binary_sensor.kitchen_leak"), live: S(slot).liveMs };
  const ph0 = wet.m.ripple.ph;
  clockOff += 700;
  await settle(6);
  wet.ph1 = markOf(slot, "binary_sensor.kitchen_leak").ripple.ph;
  // Dried, but its latch (flood_latch.py) is an hour old: still the alarm, one slower ripple.
  const latches = { "binary_sensor.hall_leak": { triggered_at: (Date.now() - 3600e3) / 1000, expires_at: (Date.now() - 3600e3) / 1000 + 172800 } };
  card(slot, { lightsByEid: records(QUIET), floodLatches: latches });
  await settle(4);
  const latched = { m: markOf(slot, "binary_sensor.hall_leak"), kitchen: markOf(slot, "binary_sensor.kitchen_leak"), live: S(slot).liveMs };
  // Three days old: over.
  card(slot, { lightsByEid: records(QUIET), floodLatches: { "binary_sensor.hall_leak": { triggered_at: (Date.now() - 3 * 86400e3) / 1000, expires_at: (Date.now() - 3 * 86400e3) / 1000 + 172800 } } });
  await settle(4);
  const old = { m: markOf(slot, "binary_sensor.hall_leak"), live: S(slot).liveMs, f0: S(slot).frames };
  await settle(20);
  old.f1 = S(slot).frames;
  // Wet on a floor the chips hide (upstairs, Main picked): no frames for it.
  const upOnly = card(slot, { lightsByEid: records({ ...QUIET, "binary_sensor.loft_leak": { state: "on" } }), topFloorIds: ["main"] });
  await settle(4);
  const hiddenFloor = { live: S(slot).liveMs, ok: upOnly.ok, alarm: markOf(slot, "binary_sensor.loft_leak").look.alarm,
                        shown: markOf(slot, "binary_sensor.loft_leak").shown };
  LA.releaseLiveAboardSlot("ctl-flood");
  check("flood: quiet dry; wet or latched, the Atlas's alarm, moving only while it alarms",
    dry.m && dry.m.kind === "flood" && dry.m.body === "#cfd8d3" && !dry.m.ripple.on && !dry.m.badge.on && dry.live === 0 && dry.f1 === dry.f0
    && dry.m.room === "Kitchen" && Math.abs(dry.m.at[1] - 0.02) < 0.02
    && wet.m.look.wet && wet.m.body === "#ef4444" && wet.m.ripple.on && wet.m.ripple.n === 3 && wet.m.badge.on && wet.m.badge.word === "WET"
    && wet.m.badge.onTop && wet.live > 0 && wet.ph1 !== ph0
    && latched.m.look.latched && latched.m.ripple.on && latched.m.ripple.n === 1 && latched.m.badge.word === "ALARM" && latched.live > 0
    && !latched.kitchen.look.alarm
    && !old.m.look.alarm && !old.m.ripple.on && old.live === 0 && old.f1 === old.f0
    && hiddenFloor.live === 0 && hiddenFloor.alarm && !hiddenFloor.shown, { dry, wet, latched, old, hiddenFloor });
});
await tryCase("flood: the Atlas's own rule — live wet or latched within two days", async () => {
  const now = Date.now(), l = { entity_id: "binary_sensor.x", state: "off", isFlood: true };
  const at = (ago) => ({ "binary_sensor.x": { triggered_at: (now - ago) / 1000, expires_at: (now - ago) / 1000 + 172800 } });
  const a = MK.floodLook(l, at(3600e3), now), b = MK.floodLook(l, at(47.9 * 3600e3), now), c = MK.floodLook(l, at(48.1 * 3600e3), now);
  const d = MK.floodLook({ ...l, state: "on" }, {}, now), e = MK.floodLook({ ...l, state: "unavailable" }, at(3600e3), now);
  const words = [LM.stateWordOf({ ...l, state: "on" }, {}).text, LM.stateWordOf(l, at(3600e3)).text, LM.stateWordOf(l, {}).text];
  check("flood: the Atlas's own rule — live wet or latched within two days",
    a.alarm && a.latched && a.word === "ALARM" && b.alarm && !c.alarm && c.word === "DRY" && d.alarm && d.wet && d.word === "WET"
    && d.ripple.n === 3 && a.ripple.n === 1 && e.alarm && e.none && JSON.stringify(words) === JSON.stringify([d.word, a.word, c.word]),
    { a, b, c, d, e, words });
  // Issue #112: held past its 2 days while still wet, it stays; a moisture sensor that is no leak sensor
  // (settings_get's {not_counted}) reads WET and its going wet is no alarm, but a latch it had from before
  // shows until it ends — the same rule on the Atlas, its index and the 3D house.
  const held = { "binary_sensor.x": { ...at(72 * 3600e3)["binary_sensor.x"], held: true } };
  const rain = { "binary_sensor.x": { not_counted: "weather_platform" } };
  const oldRain = { "binary_sensor.x": { ...at(3600e3)["binary_sensor.x"], not_counted: "rain_entity" } };
  const h = MK.floodLook(l, held, now), r = MK.floodLook({ ...l, state: "on" }, rain, now), o = MK.floodLook(l, oldRain, now);
  const rw = LM.stateWordOf({ ...l, state: "on" }, rain);
  check("flood: the Atlas's own rule — live wet or latched within two days",
    h.alarm && h.latched && h.word === "ALARM" && !r.alarm && r.wet && !r.ripple && r.word === "WET" && o.alarm && o.latched
    && MK.floodLook({ ...l, state: "on" }, oldRain, now).ripple.n === 1
    && rw.text === "WET" && !rw.lit && !rw.latched
    && LM.floodIsAlarming({ ...l, state: "off" }, held) && !LM.floodIsAlarming({ ...l, state: "on" }, rain)
    && LM.safetyAlerts([{ ...l, state: "on" }], { floodLatches: rain, nowMs: now }).length === 0
    && LM.mayMarkNotLeak({ ...l, state: "on", device_class: "moisture" }, {}, () => {})
    && !LM.mayMarkNotLeak({ ...l, state: "on", device_class: "smoke" }, {}, () => {})
    && !LM.mayMarkNotLeak({ ...l, state: "on", device_class: "moisture" }, {}, null)
    && !LM.mayMarkNotLeak({ ...l, state: "off", device_class: "moisture" }, {}, () => {}),
    { h, r, o, rw });
});

// ── lock ────────────────────────────────────────────────────────────────────
await tryCase("lock: on the wall nearest its spot, coloured by state; a tap and a hold go through the use api", async () => {
  const slot = await newSlot("ctl-lock");
  const looks = {};
  for (const st of ["locked", "unlocked", "jammed", "unavailable"]) {
    card(slot, { lightsByEid: records({ "lock.back": { state: st } }) });
    await settle(4);
    const m = markOf(slot, "lock.back");
    looks[st] = { state: m.look.state, body: m.body, wall: m.wall, at: m.at };
  }
  card(slot, {});
  await settle();
  const at = slot._where({ eid: "lock.back" }), cv = canvasOf(slot);
  calls.length = 0;
  cv.dispatchEvent(ev("pointerdown", at[0], at[1], { timeStamp: performance.now() }));
  cv.dispatchEvent(ev("pointerup", at[0], at[1], { timeStamp: performance.now() + 40 }));
  await settle(4);
  const tap = calls.slice();
  calls.length = 0;
  const t0 = performance.now();
  cv.dispatchEvent(ev("pointerdown", at[0], at[1], { timeStamp: t0 }));
  clockOff += 800;
  await settle(6);
  cv.dispatchEvent(ev("pointerup", at[0], at[1], { timeStamp: performance.now() }));
  await settle(4);
  const hold = calls.slice();
  LA.releaseLiveAboardSlot("ctl-lock");
  check("lock: on the wall nearest its spot, coloured by state; a tap and a hold go through the use api",
    looks.locked.body === "#fbbf24" && looks.unlocked.body === "#374151" && looks.jammed.body === "#374151" && looks.jammed.state === "jammed"
    && looks.unavailable.body === "#64748b" && looks.unavailable.state === "none" && looks.locked.wall
    && Math.abs(looks.locked.at[0] - 9.92) < 0.08 && Math.abs(looks.locked.at[1] - 1.0) < 0.01
    && JSON.stringify(tap) === JSON.stringify([["openControls", "lock.back"]]) && JSON.stringify(hold) === JSON.stringify([["openControls", "lock.back"]]),
    { looks, tap, hold });
});

// ── taps: ⋯ "Tap a light to switch it" ─────────────────────────────────────
const screenPrefs = (init = {}) => { const store = new Map(Object.entries(init)); return { store, get: (k) => store.get(k) ?? null, set: (k, v) => store.set(k, String(v)) }; };
async function tapAt(slot, p){
  const cv = canvasOf(slot);
  cv.dispatchEvent(ev("pointerdown", p[0], p[1], { timeStamp: performance.now() }));
  cv.dispatchEvent(ev("pointerup", p[0], p[1], { timeStamp: performance.now() + 40 }));
  await settle(4);
}
const listed = async (slot) => {
  const more = slot.element.querySelector("[data-la3d-more]");
  const hit = { type: "click", detail: 1, stopPropagation() {}, preventDefault() {}, composedPath: () => [more] };
  more.dispatchEvent(hit); await settle();
  const rows = S(slot).show.menu.rows;
  more.dispatchEvent(hit); await settle();
  return rows;
};
await tryCase("taps: on unless this screen unticks it (then no light switches, a lock as ever, a drag never); the builder neither lists it nor changes", async () => {
  const SENT = [];
  const prefs = screenPrefs();
  const over = { topFloorIds: ["main"], prefs, telemetry: (n) => SENT.push(n), mapOnly: true };
  const slot = await newSlot("ctl-taps", over);
  const at = slot._where({ eid: "light.kitchen" });
  calls.length = 0; await tapAt(slot, at);
  const on = calls.slice();
  const rows = await listed(slot);
  prefs.set("show_ctl-taps", JSON.stringify({ light_taps: false }));
  card(slot, over); await settle();
  calls.length = 0; await tapAt(slot, at);
  const off = calls.slice();
  calls.length = 0; await tapAt(slot, slot._where({ eid: "lock.back" }));
  const lock = calls.slice();
  prefs.set("show_ctl-taps", "{}");
  card(slot, over); await settle();
  calls.length = 0;
  const cv = canvasOf(slot), t0 = performance.now(), theta0 = S(slot).cam.theta;
  cv.dispatchEvent(ev("pointerdown", at[0], at[1], { timeStamp: t0 }));
  for (let i = 1; i <= 6; i++) cv.dispatchEvent(ev("pointermove", at[0] + i * 8, at[1], { timeStamp: t0 + i * 10 }));
  cv.dispatchEvent(ev("pointerup", at[0] + 48, at[1], { timeStamp: t0 + 80 }));
  await settle(4);
  const drag = { calls: calls.slice(), turned: S(slot).cam.theta !== theta0 };
  // Mapping's builder: the line is not offered, a pref left for it changes nothing.
  const bPrefs = screenPrefs({ "show_ctl-taps-m": JSON.stringify({ light_taps: false }) });
  const builder = await newSlot("ctl-taps-m", { topFloorIds: ["main"], prefs: bPrefs });
  const bRows = await listed(builder);
  calls.length = 0; await tapAt(builder, builder._where({ eid: "light.kitchen" }));
  const bTap = calls.slice();
  LA.releaseLiveAboardSlot("ctl-taps"); LA.releaseLiveAboardSlot("ctl-taps-m");
  check("taps: on unless this screen unticks it (then no light switches, a lock as ever, a drag never); the builder neither lists it nor changes",
    JSON.stringify(on) === JSON.stringify([["toggle", "light.kitchen"]]) && rows.includes("light_taps") && off.length === 0
    && JSON.stringify(lock) === JSON.stringify([["openControls", "lock.back"]]) && drag.calls.length === 0 && drag.turned
    && SENT.filter(n => n === "house3d_show:light_tap:ok").length === 1
    && !bRows.includes("light_taps") && bRows.includes("lights") && JSON.stringify(bTap) === JSON.stringify([["toggle", "light.kitchen"]]),
    { on, rows, off, lock, drag, bRows, bTap, sent: SENT.filter(n => n.includes("light_tap")) });
});
// 2026-11-13 ("make use more intuitive"): the nearest light takes a tap that lands on nothing, and a light
// switched says so with Undo.
await tryCase("aim: a tap on nothing goes to the nearest light within 60 px, not past it; the switch is said, with Undo; the builder as before", async () => {
  const over = { topFloorIds: ["main"], prefs: screenPrefs(), mapOnly: true };
  const slot = await newSlot("ctl-aim", over);
  const at = slot._where({ eid: "light.kitchen" });
  const spot = [[-45, 0], [45, 0], [0, 45], [0, -45]].map(d => [at[0] + d[0], at[1] + d[1]])
    .find(q => { const h = slot._pick(q[0], q[1]); return h && h.hit === "device:light.kitchen" && h.under.length === 0; }) || null;
  calls.length = 0; if (spot) await tapAt(slot, spot);
  const near = calls.slice();
  const line = slot.element.querySelector(".la3d-toast");
  const said = line ? line.textContent : null;
  calls.length = 0; if (line) { line.querySelector("button").click(); await settle(4); }
  const undone = calls.slice();
  const far = hitOf(slot._pick(at[0] - 90, at[1] - 70)) === "device:light.kitchen";
  const builder = await newSlot("ctl-aim-m", { topFloorIds: ["main"] });
  const b = builder._where({ eid: "light.kitchen" });
  const bNear = [[-45, 0], [45, 0], [0, 45], [0, -45]].some(d => hitOf(builder._pick(b[0] + d[0], b[1] + d[1])) === "device:light.kitchen");
  LA.releaseLiveAboardSlot("ctl-aim"); LA.releaseLiveAboardSlot("ctl-aim-m");
  check("aim: a tap on nothing goes to the nearest light within 60 px, not past it; the switch is said, with Undo; the builder as before",
    !!spot && JSON.stringify(near) === JSON.stringify([["toggle", "light.kitchen"]]) && /Kitchen light off/.test(said || "") && /Undo/.test(said || "")
    && JSON.stringify(undone) === JSON.stringify([["toggle", "light.kitchen"]]) && !far && !bNear, { spot, near, said, undone, far, bNear });
});
await tryCase("taps: a sconce on a cut-away wall is pressed where its glow lands on the floor (the builder: as before, not at all)", async () => {
  // 0.4 m from the Kitchen's wall at y = 0: within reach of it (live_aboard_house.js WALL_NEAR), so it hangs there.
  const over = { topFloorIds: ["main"], shapeOverrides: { "light.kitchen": "sconce" },
                 model: { ...MODEL, light_positions_m: { ...MODEL.light_positions_m, "light.kitchen": { x_m: 3, y_m: 0.4, floor_id: "main" } } } };
  const slot = await newSlot("ctl-sconce", { ...over, mapOnly: true }), builder = await newSlot("ctl-sconce-m", over);
  // Round the house until the wall it hangs on is the one cut away (the near side).
  const fxOf = (s) => S(s).fixtures.find(f => f.eid === "light.kitchen");
  let theta = null;
  for (let i = 0; i < 16 && theta === null; i++) {
    const t = i * Math.PI / 8;
    slot._look(t, 0.9, [3, 0.5, 2], 14); builder._look(t, 0.9, [3, 0.5, 2], 14); await settle();
    if (fxOf(slot).cut) theta = t;
  }
  const fx = fxOf(slot);
  const at = slot._where({ eid: "light.kitchen" });
  const hit = hitOf(slot._pick(at[0], at[1]));
  calls.length = 0; await tapAt(slot, at);
  const tap = calls.slice();
  const bAt = builder._where({ eid: "light.kitchen" }), bHit = hitOf(builder._pick(bAt[0], bAt[1]));
  LA.releaseLiveAboardSlot("ctl-sconce"); LA.releaseLiveAboardSlot("ctl-sconce-m");
  check("taps: a sconce on a cut-away wall is pressed where its glow lands on the floor (the builder: as before, not at all)",
    theta !== null && fx && fx.kind === "sconce" && fx.cut && hit === "device:light.kitchen" && JSON.stringify(tap) === JSON.stringify([["toggle", "light.kitchen"]])
    && bHit !== "device:light.kitchen", { theta, fx, hit, tap, bHit });
});
await tryCase("taps: a light within its reach wins over a chip; outside it, the chip; unticked, the chip as before", async () => {
  const prefs = screenPrefs();
  const over = { topFloorIds: ["main"], prefs, mapOnly: true };
  const slot = await newSlot("ctl-chip", over);
  const look = async () => { slot._look(0, 0.05, [3, 1.2, 2], 40); await settle(); };   // from above: the kitchen's chip just under its light
  await look();
  const chip = slot._where({ eid: "sensor.kitchen_temp" }), light = slot._where({ eid: "light.kitchen" });
  const grid = [];
  for (let dx = -60; dx <= 60; dx += 2) for (let dy = -40; dy <= 40; dy += 2) grid.push([chip[0] + dx, chip[1] + dy]);
  const near = (q) => Math.hypot(q[0] - light[0], q[1] - light[1]);
  const on = new Map(grid.map(q => [q.join(), hitOf(slot._pick(q[0], q[1]))]));
  prefs.set("show_ctl-chip", JSON.stringify({ light_taps: false }));
  card(slot, over); await look();
  const off = new Map(grid.map(q => [q.join(), hitOf(slot._pick(q[0], q[1]))]));
  const chipOff = grid.filter(q => off.get(q.join()) === "device:sensor.kitchen_temp");
  const inside = chipOff.filter(q => near(q) <= 20), outside = chipOff.filter(q => near(q) > 24);
  LA.releaseLiveAboardSlot("ctl-chip");
  check("taps: a light within its reach wins over a chip; outside it, the chip; unticked, the chip as before",
    inside.length > 0 && inside.every(q => on.get(q.join()) === "device:light.kitchen")
    && outside.length > 0 && outside.every(q => on.get(q.join()) === "device:sensor.kitchen_temp"),
    { chip, light, inside: inside.length, outside: outside.length, wrongIn: inside.filter(q => on.get(q.join()) !== "device:light.kitchen").slice(0, 3),
      wrongOut: outside.filter(q => on.get(q.join()) !== "device:sensor.kitchen_temp").slice(0, 3).map(q => [q, on.get(q.join())]) });
});
// ── ⋯ "Lights as buttons" ──────────────────────────────────────────────────
await tryCase("buttons: off unless ticked; then each light a button, two that overlap one with their count, a sensor and the floor their room", async () => {
  const SENT = [];
  const st = { ...STATES0, "light.far": { state: "off", attributes: { friendly_name: "Far light" } },
    "light.twin_a": { state: "off", attributes: { friendly_name: "Twin A" } }, "light.twin_b": { state: "on", attributes: { friendly_name: "Twin B" } } };
  const lbe = Object.fromEntries(LM.gatherLights(Object.fromEntries(Object.entries(st).map(([k, v]) => [k, { entity_id: k, last_changed: v.last_changed || iso(NOW - 600e3), ...v }])),
    { ...AREAS, "light.far": "Kitchen", "light.twin_a": "Hall", "light.twin_b": "Hall" }, {}, "pro", {}, {}, {}, {}, NOW).map(l => [l.entity_id, l]));
  const model = { ...MODEL, light_positions_m: { ...MODEL.light_positions_m, "light.far": { x_m: 1.2, y_m: 3, floor_id: "main" },
    "light.twin_a": { x_m: 7.5, y_m: 3, floor_id: "main" }, "light.twin_b": { x_m: 7.56, y_m: 3, floor_id: "main" } } };
  const prefs = screenPrefs();
  const over = { model, lightsByEid: lbe, topFloorIds: ["main"], prefs, telemetry: (n) => SENT.push(n), mapOnly: true, useApi: () => ({ ...api, lightsByEid: lbe }) };
  const slot = await newSlot("ctl-btn", over);
  const rows = await listed(slot);
  const before = { buttons: S(slot).use.buttons.length, far: hitOf(slot._pick(...slot._where({ eid: "light.far" }))) };
  const leak = slot._where({ eid: "binary_sensor.kitchen_leak" });
  calls.length = 0; await tapAt(slot, leak);
  const leakBefore = calls.slice();
  prefs.set("show_ctl-btn", JSON.stringify({ light_buttons: true }));
  card(slot, over); await settle();
  // Its button stands on the floor under it, not on the fixture up at the ceiling: pressed there.
  const fixture = slot._where({ eid: "light.far" });
  const far = slot._where({ button: "light.far" }), twin = slot._where({ button: "light.twin_a" });
  const below = far[1] - fixture[1], onFixture = hitOf(slot._pick(fixture[0], fixture[1]));
  calls.length = 0; await tapAt(slot, far);
  const tapFar = calls.slice(), btns = S(slot).use.buttons;
  // 12 px off the fixture: still the button's (its disc is 15 px), where the fixture itself was a few pixels.
  calls.length = 0; await tapAt(slot, [far[0] + 12, far[1]]);
  const tapNear = calls.slice();
  calls.length = 0; await tapAt(slot, twin);
  const tapTwin = calls.slice();
  calls.length = 0; await tapAt(slot, leak);
  // The room opens in its panel beside the house (live_aboard_rooms.js), not the host's sheet over the page.
  const tapLeak = calls.slice(), panelLeak = S(slot).rooms.panel.room;
  slot.element.querySelector(".la3d-room").querySelectorAll("button").find(b => b.textContent === "✕").dispatchEvent({ type: "click", stopPropagation(){} });
  // Bare floor, clear of every mark: the room's too.
  const bare = [[30, 0], [0, 30], [-30, 0], [0, -30], [40, 40], [-40, -40]].map(d => [leak[0] + d[0], leak[1] + d[1]])
    .find(q => hitOf(slot._pick(q[0], q[1])) === "room:Kitchen") || null;
  const floor = bare ? "room:Kitchen" : null;
  calls.length = 0; if (bare) await tapAt(slot, bare);
  const tapFloor = calls.slice(), panelFloor = S(slot).rooms.panel.room;
  // Mapping's builder: not offered, a pref left for it changes nothing.
  const bPrefs = screenPrefs({ "show_ctl-btn-m": JSON.stringify({ light_buttons: true }) });
  const builder = await newSlot("ctl-btn-m", { ...over, prefs: bPrefs, mapOnly: false });
  const bRows = await listed(builder), bButtons = S(builder).use.buttons.length;
  LA.releaseLiveAboardSlot("ctl-btn"); LA.releaseLiveAboardSlot("ctl-btn-m");
  const J = JSON.stringify;
  check("buttons: off unless ticked; then each light a button, two that overlap one with their count, a sensor and the floor their room",
    rows.includes("light_buttons") && before.buttons === 0 && before.far === "device:light.far" && J(leakBefore) === J([["toggle", "binary_sensor.kitchen_leak"]])
    && below > 22 && onFixture !== "device:light.far" && btns.every(b => b.stems === (b.words === "2" ? 2 : 1))
    && btns.length === 3 && btns.filter(b => b.words === "2" && b.on === "some").length === 1
    && btns.filter(b => b.words === "" && b.on === "all").length === 1 && btns.filter(b => b.words === "" && b.on === "none").length === 1
    && J(tapFar) === J([["toggle", "light.far"]]) && J(tapNear) === J([["toggle", "light.far"]])
    && J(tapTwin) === J([["openLights", ["light.twin_a", "light.twin_b"]]])
    && J(tapLeak) === "[]" && panelLeak === "Kitchen" && floor === "room:Kitchen" && J(tapFloor) === "[]" && panelFloor === "Kitchen"
    && SENT.filter(n => n === "house3d_show:button_tap:light").length === 2 && SENT.filter(n => n === "house3d_show:button_tap:several").length === 1
    && SENT.filter(n => n === "house3d_show:button_tap:room").length === 2
    && !bRows.includes("light_buttons") && bButtons === 0,
    { rows: rows.includes("light_buttons"), before, leakBefore, below, onFixture, btns, tapFar, tapNear, tapTwin, tapLeak, panelLeak, floor, tapFloor, panelFloor,
      bRows: bRows.includes("light_buttons"), bButtons,
      sent: SENT.filter(n => n.includes("button_tap")) });
});
// ── ⋯ "Rooms as light switches" (2026-11-14) ─────────────────────────
await tryCase("rooms: off unless ticked; then a room's floor switches its lights, a hold opens its sheet, and a dark house lights up at the first touch", async () => {
  const SENT = [], many = [];
  const NIGHT = { "sun.sun": { entity_id: "sun.sun", state: "below_horizon", attributes: { azimuth: 10, elevation: -30 } } };
  const prefs = screenPrefs(), rApi = { ...api, setMany: (eids, on) => many.push([[...eids].sort(), on]) };
  const over = { topFloorIds: ["main"], prefs, telemetry: (n) => SENT.push(n), mapOnly: true, useApi: () => rApi, states: NIGHT };
  const slot = await newSlot("ctl-room", over);
  const rows = await listed(slot);
  const keyOf = hitOf;
  const light = slot._where({ eid: "light.kitchen" });
  const before = { hit: keyOf(slot._pick(...light)), k: S(slot).night.k };
  prefs.set("show_ctl-room", JSON.stringify({ room_switch: true }));
  card(slot, over); await settle();
  // The room's floor, clear of every mark (a light itself is no target now: it is its room's).
  const leakAt = slot._where({ eid: "binary_sensor.kitchen_leak" });
  const floor = [[30, 0], [0, 30], [-30, 0], [0, -30], [40, 40], [-40, -40]].map(d => [leakAt[0] + d[0], leakAt[1] + d[1]])
    .find(q => keyOf(slot._pick(q[0], q[1])) === "room:Kitchen") || light;
  const hit = keyOf(slot._pick(...floor)), onLight = keyOf(slot._pick(...light));
  const agg = LM.roomAggregate(Object.values(LBE), "Kitchen"), lit = agg.all.filter(l => agg.lightEids.includes(l.entity_id) && l.state === "on").map(l => l.entity_id).sort();
  const want = lit.length ? [lit, false] : [[...agg.lightEids].sort(), true];
  // The house is dark: the first touch lights it up and switches nothing.
  calls.length = 0; await tapAt(slot, floor);
  const first = { many: many.length, calls: calls.length, k: S(slot).night.k };
  // Lit up, a tap on the room switches the room's lights together.
  await tapAt(slot, floor);
  const second = many.slice(), callsAfter = calls.slice();
  // A hold is the room's sheet.
  const cv = canvasOf(slot), t0 = performance.now();
  calls.length = 0; many.length = 0;
  cv.dispatchEvent(ev("pointerdown", floor[0], floor[1], { timeStamp: t0 }));
  clockOff += 800;
  await settle(6);
  cv.dispatchEvent(ev("pointerup", floor[0], floor[1], { timeStamp: performance.now() }));
  await settle(4);
  const hold = calls.slice(), holdMany = many.length, holdPanel = S(slot).rooms.panel.room;   // its panel beside the house
  // A sensor keeps its own tap.
  calls.length = 0; await tapAt(slot, slot._where({ eid: "binary_sensor.kitchen_leak" }));
  const leak = calls.slice();
  // Mapping's builder: not offered.
  const builder = await newSlot("ctl-room-m", { ...over, prefs: screenPrefs({ "show_ctl-room-m": JSON.stringify({ room_switch: true }) }), mapOnly: false });
  const bRows = await listed(builder), bHit = keyOf(slot._pick ? builder._pick(...builder._where({ eid: "light.kitchen" })) : null);
  LA.releaseLiveAboardSlot("ctl-room"); LA.releaseLiveAboardSlot("ctl-room-m");
  const J = JSON.stringify;
  check("rooms: off unless ticked; then a room's floor switches its lights, a hold opens its sheet, and a dark house lights up at the first touch",
    rows.includes("room_switch") && before.hit === "device:light.kitchen" && before.k > 0.9
    && hit === "room:Kitchen" && onLight !== "device:light.kitchen"
    && first.many === 0 && first.calls === 0 && first.k < 0.05
    && J(second) === J([want]) && callsAfter.length === 0
    && J(hold) === "[]" && holdPanel === "Kitchen" && holdMany === 0
    && J(leak) === J([["toggle", "binary_sensor.kitchen_leak"]])
    && SENT.filter(n => n === `house3d_show:room_tap:${want[1] ? "on" : "off"}`).length === 1
    && !bRows.includes("room_switch") && bHit === "device:light.kitchen",
    { rows: rows.includes("room_switch"), before, hit, onLight, first, second, want, callsAfter, hold, holdPanel, holdMany, leak, bHit,
      sent: SENT.filter(n => n.includes("room_tap")) });
});
// 2026-11-13 ("make use more intuitive"): while a tap switches lights, a light in reach beats a lock, a leak mark
// and a motion marker pressed on (a tap meant for a light found the sensor beside it); with no light in reach each
// answers as ever (the lock and the motion cases above). Before: review 2026-11-11 had only a chip lose to a light.
await tryCase("taps: a light in reach beats a lock, a leak mark and a motion marker pressed on; pressed on the light, the light", async () => {
  const out = {};
  let n = 0;
  for (const eid of ["lock.back", "binary_sensor.kitchen_leak", "binary_sensor.hall_motion"]) {
    const p = MODEL.light_positions_m[eid];
    const st = { ...STATES0, "light.near": { state: "off", attributes: { friendly_name: "Near light" } } };
    const lbe = Object.fromEntries(LM.gatherLights(Object.fromEntries(Object.entries(st).map(([k, v]) => [k, { entity_id: k, last_changed: v.last_changed || iso(NOW - 600e3), ...v }])),
      { ...AREAS, "light.near": AREAS[eid] }, {}, "pro", {}, {}, {}, {}, NOW).map(l => [l.entity_id, l]));
    const dx = eid === "lock.back" ? 0 : -0.3;                // the lock's mark sits off its point, on its door: the light over it
    const model = { ...MODEL, light_positions_m: { ...MODEL.light_positions_m, "light.near": { x_m: p.x_m + dx, y_m: p.y_m, floor_id: "main" } } };
    const key = "ctl-near-" + (n++);
    const slot = await newSlot(key, { model, lightsByEid: lbe, mapOnly: true, topFloorIds: ["main"] });
    slot._look(0, 0.05, [p.x_m, 1.2, p.y_m], 14); await settle();
    const a = slot._where({ eid }), b = slot._where({ eid: "light.near" });
    out[eid] = { a, b, apart: a && b ? Math.hypot(a[0] - b[0], a[1] - b[1]) : null, onIt: hitOf(slot._pick(a[0], a[1])), onLight: hitOf(slot._pick(b[0], b[1])) };
    LA.releaseLiveAboardSlot(key);
  }
  check("taps: a light in reach beats a lock, a leak mark and a motion marker pressed on; pressed on the light, the light",
    Object.entries(out).every(([eid, o]) => o.apart > 3 && o.apart <= 22 && o.onIt === "device:light.near" && o.onLight === "device:light.near"), out);
});
// Review 2026-11-11 (item 8): a tag and a person, pressed on, answer with a light 22 px away or less; pressed on the
// light, the light (the nearest under the finger, as for the lock, the leak mark and the motion marker above).
await tryCase("taps: a tag and a person pressed on answer, a light 22 px away or not; pressed on the light, the light", async () => {
  const out = {};
  const p = MODEL.light_positions_m["binary_sensor.kitchen_leak"];
  const OBJ = (key, kind, more) => ({ key, kind, x_m: p.x_m, y_m: p.y_m, floor_id: "main", age_s: 2, ...more });
  for (const [what, obj, opts] of [
    ["tag", OBJ("ble:keys", "ble", { user_label: "Keys", room: "Kitchen" }), (snap) => ({ tags: { snapshot: () => snap } })],
    ["person", OBJ("irk:pixel", "private_ble", { private_ble_name: "Pixel", linked_entities: ["device_tracker.pixel"] }), (snap) => ({ people: { snapshot: () => snap } })],
  ]) {
    const st = { ...STATES0, "light.near": { state: "off", attributes: { friendly_name: "Near light" } },
      "person.alex": { state: "home", attributes: { friendly_name: "Alex", device_trackers: ["device_tracker.pixel"] } } };
    const states = Object.fromEntries(Object.entries(st).map(([k, v]) => [k, { entity_id: k, last_changed: v.last_changed || iso(NOW - 600e3), ...v }]));
    const lbe = Object.fromEntries(LM.gatherLights(states, { ...AREAS, "light.near": AREAS["binary_sensor.kitchen_leak"] }, {}, "pro", {}, {}, {}, {}, NOW).map(l => [l.entity_id, l]));
    const model = { ...MODEL, light_positions_m: { ...MODEL.light_positions_m, "light.near": { x_m: p.x_m - 0.3, y_m: p.y_m, floor_id: "main" } } };
    const key = "ctl-near-" + what;
    const slot = await newSlot(key, { model, lightsByEid: lbe, mapOnly: true, topFloorIds: ["main"], states, ...opts({ objects: { list: [obj] } }) });
    slot._look(0, 0.05, [p.x_m, 1.2, p.y_m], 14); await settle();
    const T = (S(slot).tracked || []).find(x => x.kind === (what === "tag" ? "beacon" : "person"));
    const a = T ? slot._where({ tracked: T.key }) : null, b = slot._where({ eid: "light.near" });
    out[what] = { key: T && T.key, apart: a && b ? Math.hypot(a[0] - b[0], a[1] - b[1]) : null, onIt: a ? hitOf(slot._pick(a[0], a[1])) : null, onLight: b ? hitOf(slot._pick(b[0], b[1])) : null };
    LA.releaseLiveAboardSlot(key);
  }
  check("taps: a tag and a person pressed on answer, a light 22 px away or not; pressed on the light, the light",
    Object.values(out).every(o => o.key && o.apart > 3 && o.apart <= 22 && o.onIt === o.key && o.onLight === "device:light.near"), out);
});
await tryCase("taps: a fan in reach does not beat a chip it never beat", async () => {
  // The kitchen's light swapped for a fan in the same spot; where the chip shows (mapped with no fan there) within the
  // fan's reach, the chip still answers.
  const lbeOf = (st, areas) => Object.fromEntries(LM.gatherLights(Object.fromEntries(Object.entries(st).map(([k, v]) => [k, { entity_id: k, last_changed: v.last_changed || iso(NOW - 600e3), ...v }])),
    areas, {}, "pro", {}, {}, {}, {}, NOW).map(l => [l.entity_id, l]));
  const st = { ...STATES0, "fan.kitchen": { state: "on", attributes: { friendly_name: "Kitchen fan" } } };
  delete st["light.kitchen"];
  const lp = { ...MODEL.light_positions_m, "fan.kitchen": MODEL.light_positions_m["light.kitchen"] };
  delete lp["light.kitchen"];
  const bare = { ...lp }; delete bare["fan.kitchen"];
  const look = async (s) => { s._look(0, 0.05, [3, 1.2, 2], 40); await settle(); };
  const a = await newSlot("ctl-fan-a", { model: { ...MODEL, light_positions_m: bare }, lightsByEid: lbeOf(st, AREAS), mapOnly: true, topFloorIds: ["main"] });
  const b = await newSlot("ctl-fan-b", { model: { ...MODEL, light_positions_m: lp }, lightsByEid: lbeOf(st, { ...AREAS, "fan.kitchen": "Kitchen" }), mapOnly: true, topFloorIds: ["main"] });
  await look(a); await look(b);
  const chip = a._where({ eid: "sensor.kitchen_temp" }), fan = b._where({ eid: "fan.kitchen" });
  const grid = [];
  for (let dx = -60; dx <= 60; dx += 2) for (let dy = -40; dy <= 40; dy += 2) grid.push([chip[0] + dx, chip[1] + dy]);
  const onChip = grid.filter(q => hitOf(a._pick(q[0], q[1])) === "device:sensor.kitchen_temp" && Math.hypot(q[0] - fan[0], q[1] - fan[1]) <= 20);
  const lost = onChip.filter(q => hitOf(b._pick(q[0], q[1])) !== "device:sensor.kitchen_temp");
  LA.releaseLiveAboardSlot("ctl-fan-a"); LA.releaseLiveAboardSlot("ctl-fan-b");
  check("taps: a fan in reach does not beat a chip it never beat", fan && onChip.length > 0 && lost.length === 0,
    { chip, fan, onChip: onChip.length, lost: lost.slice(0, 3).map(q => [q, hitOf(b._pick(q[0], q[1]))]) });
});
// Review 2026-11-11: unticked, a tap is never a light's: what is under it without the lights answers (the chip here);
// a hold still opens the light's controls. Only a switch that worked is counted ok and ringed (nothing sent: neither).
await tryCase("taps: unticked, a tap on a light goes to what is under it; a hold is still the light's; only a real switch counts", async () => {
  const SENT = [], prefs = screenPrefs({ "show_ctl-under": JSON.stringify({ light_taps: false }) });
  const slot = await newSlot("ctl-under", { topFloorIds: ["main"], prefs, mapOnly: true, telemetry: (n) => SENT.push(n) });
  slot._look(0, 0.05, [3, 1.2, 2], 40); await settle();
  const light = slot._where({ eid: "light.kitchen" });
  calls.length = 0; await tapAt(slot, light);
  const tapped = calls.slice();
  const cv = canvasOf(slot), t0 = performance.now();
  calls.length = 0;
  cv.dispatchEvent(ev("pointerdown", light[0], light[1], { timeStamp: t0 }));
  clockOff += 900; await settle(4);
  cv.dispatchEvent(ev("pointerup", light[0], light[1], { timeStamp: t0 + 900 }));
  await settle(4); clockOff -= 900;
  const held = calls.slice();
  prefs.set("show_ctl-under", "{}");
  const quiet = { ...api, toggle: (e) => { calls.push(["toggle", e]); return undefined; } };
  card(slot, { topFloorIds: ["main"], prefs, mapOnly: true, telemetry: (n) => SENT.push(n), useApi: () => quiet }); await settle();
  slot._look(0, 0.05, [3, 1.2, 2], 40); await settle();
  calls.length = 0; await tapAt(slot, slot._where({ eid: "light.kitchen" }));
  const unsent = { calls: calls.slice(), sent: SENT.filter(x => x.includes("light_tap")), rings: slot.element.querySelectorAll(".la3d-tapped").length };
  LA.releaseLiveAboardSlot("ctl-under");
  check("taps: unticked, a tap on a light goes to what is under it; a hold is still the light's; only a real switch counts",
    !tapped.some(c => c[0] === "toggle" && c[1] === "light.kitchen") && JSON.stringify(held) === JSON.stringify([["openControls", "light.kitchen"]])
    && JSON.stringify(unsent.calls) === JSON.stringify([["toggle", "light.kitchen"]]) && unsent.sent.length === 0 && unsent.rings === 0,
    { tapped, held, unsent });
});
await tryCase("taps: two floors' lights in line on screen: the floor in front, or the chosen one", async () => {
  // A light on the landing upstairs (no room under it there) over the hall's below.
  const st = { ...STATES0, "light.hall": { state: "off", attributes: { friendly_name: "Hall light" } }, "light.landing": { state: "off", attributes: { friendly_name: "Landing light" } } };
  const lbe = Object.fromEntries(LM.gatherLights(Object.fromEntries(Object.entries(st).map(([k, v]) => [k, { entity_id: k, last_changed: v.last_changed || iso(NOW - 600e3), ...v }])),
    { ...AREAS, "light.hall": "Hall" }, {}, "pro", {}, {}, {}, {}, NOW).map(l => [l.entity_id, l]));
  const model = { ...MODEL, light_positions_m: { ...MODEL.light_positions_m, "light.hall": { x_m: 8, y_m: 2, floor_id: "main" }, "light.landing": { x_m: 8, y_m: 2, floor_id: "up" } } };
  const over = { model, lightsByEid: lbe, mapOnly: true, topFloorIds: null };
  const slot = await newSlot("ctl-stack", over);
  slot._look(0, 0.02, [8, 2.5, 2], 40); await settle();
  const a = slot._where({ eid: "light.landing" }), b = slot._where({ eid: "light.hall" });
  const apart = Math.hypot(a[0] - b[0], a[1] - b[1]);
  const all = [hitOf(slot._pick(a[0], a[1])), hitOf(slot._pick(b[0], b[1]))];
  card(slot, { ...over, topFloorIds: ["up"] }); await settle();
  slot._look(0, 0.02, [8, 2.5, 2], 40); await settle();
  const chosenUp = hitOf(slot._pick(b[0], b[1]));
  card(slot, { ...over, topFloorIds: ["main"] }); await settle();
  slot._look(0, 0.02, [8, 2.5, 2], 40); await settle();
  const mainOnly = hitOf(slot._pick(a[0], a[1]));
  LA.releaseLiveAboardSlot("ctl-stack");
  check("taps: two floors' lights in line on screen: the floor in front, or the chosen one",
    apart <= 8 && all.every(h => h === "device:light.landing") && chosenUp === "device:light.landing" && mainOnly === "device:light.hall",
    { a, b, apart, all, chosenUp, mainOnly });
});
await tryCase("taps: the light in 3D flips at once through the host's records, and back with the Atlas's message when Home Assistant refuses", async () => {
  const SENT = [], toasts = [], svc = [];
  let refuse = false, reported = {}, slot = null;
  const states = Object.fromEntries(Object.entries(STATES0).map(([k, v]) => [k, { entity_id: k, ...v }]));
  const hass = { states, callService: async (d, sv, data) => { svc.push([d, sv, data.entity_id]); if (refuse) throw new Error("refused"); } };
  // The host's own api: the flat map's toggle (toggleEntity), its render a new card from records gathered again.
  const over = () => ({ topFloorIds: ["main"], telemetry: (n) => SENT.push(n), lightsByEid: records(reported), useApi: () => host, mapOnly: true });
  const host = { ...api, hass, toggle: (eid) => LM.toggleEntity(hass, eid, { render: () => card(slot, over()), toast: (m, e) => toasts.push([m, !!e]) }) };
  slot = await newSlot("ctl-look", over());
  const lit0 = S(slot).look.halos, at = slot._where({ eid: "light.kitchen" });
  await tapAt(slot, at);
  const flipped = S(slot).look.halos;
  reported = { "light.kitchen": { state: "off" } };
  card(slot, over()); await settle();
  const settled = { halos: S(slot).look.halos, claim: LM.effectiveState("light.kitchen", "off").optimistic };
  reported = {};
  card(slot, over()); await settle();
  const back0 = S(slot).look.halos;
  refuse = true;
  await tapAt(slot, at); await settle();
  const refused = { halos: S(slot).look.halos, claim: LM.effectiveState("light.kitchen", "on").optimistic };
  LA.releaseLiveAboardSlot("ctl-look");
  LM.clearOptimistic("light.kitchen");
  check("taps: the light in 3D flips at once through the host's records, and back with the Atlas's message when Home Assistant refuses",
    lit0 > 0 && flipped < lit0 * 0.7 && settled.halos === flipped && !settled.claim && back0 === lit0
    && Math.abs(refused.halos - lit0) < 1e-9 && !refused.claim
    && JSON.stringify(svc) === JSON.stringify([["light", "turn_off", "light.kitchen"], ["light", "turn_off", "light.kitchen"]])
    && JSON.stringify(toasts) === JSON.stringify([["Could not toggle light.kitchen", true]])
    && SENT.includes("house3d_show:light_tap:ok") && SENT.includes("house3d_show:light_tap:failed"),
    { lit0, flipped, settled, back0, refused, svc, toasts });
});

// ── door ────────────────────────────────────────────────────────────────────
await tryCase("door: a door sensor placed as a point draws nothing, as on the Atlas; a linked one stays its opening", async () => {
  const slot = await newSlot("ctl-door");
  const st = S(slot);
  const out = { point: slot._where({ eid: "binary_sensor.side_door" }), marks: st.marks.map(m => m.eid),
                sensors: st.motion.map(m => m.eid), opening: st.openings.map(o => o.eid) };
  LA.releaseLiveAboardSlot("ctl-door");
  check("door: a door sensor placed as a point draws nothing, as on the Atlas; a linked one stays its opening",
    out.point === null && !out.marks.includes("binary_sensor.side_door") && !out.sensors.includes("binary_sensor.side_door")
    && out.opening.includes("binary_sensor.front_door") && !out.opening.includes("binary_sensor.side_door"), out);
});

// ── codes ───────────────────────────────────────────────────────────────────
// Labels by zoom level (2026-11-18): codes show in the room open only; zoomed
// in by hand to room scale, the room in the middle of the view opens.
const wheelIn = (slot) => { const cv = slot.element.querySelector("canvas");
  cv.dispatchEvent({ type: "wheel", clientX: 400, clientY: 300, deltaY: -20, deltaMode: 0, stopPropagation() {}, preventDefault() {} }); };
await tryCase("codes: the Atlas's chips at room scale, in its theme's colours; none at the whole house, none while hidden", async () => {
  const slot = await newSlot("ctl-codes", { codes: { showcase: false }, topFloorIds: ["main"] });
  const whole = S(slot).codes;
  slot._look(Math.PI / 4, 0.9, [3, 1, 2], 7);
  await settle();
  const scaleOnly = S(slot).codes.shown;                   // room scale by itself opens no room: no codes
  wheelIn(slot);                                           // a zoom by hand: the Kitchen, in the middle, opens
  await settle();
  const near = S(slot).codes, room = S(slot).levels.room;
  const byEid = Object.fromEntries(near.chips.map(c => [c.eid, c]));
  card(slot, { codes: null, topFloorIds: ["main"] });
  await settle();
  const hidden = S(slot).codes;
  const span = (r, fit = null) => MK.codesAt(r, 16 / 9, 40, fit);
  LA.releaseLiveAboardSlot("ctl-codes");
  const leak = byEid["binary_sensor.kitchen_leak"], light = byEid["light.kitchen"];
  check("codes: the Atlas's chips at room scale, in its theme's colours; none at the whole house, none while hidden",
    whole.shown === 0 && whole.chips.length >= 6 && scaleOnly === 0 && room && room.name === "Kitchen" && near.shown > 0
    && light && light.on && light.text === LBE["light.kitchen"].code
    && leak && leak.on && leak.text === LBE["binary_sensor.kitchen_leak"].code
    && byEid["binary_sensor.hall_leak"] && !byEid["binary_sensor.hall_leak"].on && byEid["binary_sensor.hall_motion"] && !byEid["binary_sensor.hall_motion"].on
    && light.key.bg === SHOWCASE_THEMES.classic.codeChipBg && light.key.bgOp === SHOWCASE_THEMES.classic.codeChipBgOpacity && light.key.ink === "#e2e8f0"
    && !byEid["sensor.kitchen_temp"] && hidden.chips.length === 0 && hidden.shown === 0 && span(8) && !span(40) && span(8, 20) && !span(8, 9),
    { whole, scaleOnly, room, near: near.chips.map(c => [c.eid, c.text, c.on]), hidden });
});

// ── heights ─────────────────────────────────────────────────────────────────
await tryCase("heights: a leak sensor and a lock at a default by kind, and at the 3D file's height", async () => {
  const slot = await newSlot("ctl-heights");
  const before = { leak: markOf(slot, "binary_sensor.kitchen_leak"), lock: markOf(slot, "lock.back") };
  const s2 = LA.liveAboardSlot("ctl-heights2");
  card(s2, { load: async () => ({ data: { devices: { "lock.back": { z_m: 1.6 }, "binary_sensor.kitchen_leak": { z_m: 0.4 } } } }) });
  await settle(30);
  const after = { leak: markOf(s2, "binary_sensor.kitchen_leak"), lock: markOf(s2, "lock.back"), heights: S(s2).heights.devices };
  LA.releaseLiveAboardSlot("ctl-heights"); LA.releaseLiveAboardSlot("ctl-heights2");
  check("heights: a leak sensor and a lock at a default by kind, and at the 3D file's height",
    before.leak.z === 0.02 && before.leak.zDefault === 0.02 && before.lock.z === 1 && before.lock.zDefault === 1
    && after.lock.z === 1.6 && Math.abs(after.lock.at[1] - 1.6) < 1e-6 && after.leak.z === 0.4 && after.lock.zDefault === 1
    && Math.abs(after.leak.at[1] - (0.4 + 0.0125)) < 1e-3, { before, after });
});

// ── zoom and find, on the view ──────────────────────────────────────────────
await tryCase("zoom: − and + step out and in about the middle (the bars stay), 100% is the whole-house fit, the label follows", async () => {
  const told = [];
  // The sidebar's screen (mapOnly): the buttons are on the bars, so the bars stay.
  const slot = await newSlot("ctl-zoom", { onZoom: (z) => told.push(z), mapOnly: true });
  const fit = { pct: slot.zoomPct(), r: S(slot).cam.radius, target: S(slot).cam.target };
  slot.zoom("in");
  const inn = { pct: slot.zoomPct(), r: S(slot).cam.radius, target: S(slot).cam.target };
  slot.zoom("in");
  const in2 = slot.zoomPct(), bare = S(slot).screen.bare;
  slot.zoom("fit");
  const back = { pct: slot.zoomPct(), r: S(slot).cam.radius };
  slot.zoom("out");
  const out = slot.zoomPct();
  LA.releaseLiveAboardSlot("ctl-zoom");
  check("zoom: − and + step out and in about the middle (the bars stay), 100% is the whole-house fit, the label follows",
    fit.pct === 100 && Math.abs(inn.r - fit.r / 1.25) < 1e-6 && inn.pct === 125 && JSON.stringify(inn.target) === JSON.stringify(fit.target)
    && in2 === 156 && !bare && back.pct === 100 && out === 80 && told.includes(125) && told.includes(156) && told[told.length - 1] === 80,
    { fit, inn, in2, back, out, told });
});
await tryCase("find: flies to the Atlas's pick, showing its floor first when the chips hide it", async () => {
  const tops = [];
  const slot = LA.liveAboardSlot("ctl-find");
  const over = { topFloorIds: ["main"], setTopFloor: (fid) => { tops.push(fid); card(slot, { ...over, topFloorIds: null }); } };
  card(slot, over);
  await settle(30);
  const hiddenBefore = !S(slot).floors || S(slot).topElev;
  const ok = slot.findDevice("binary_sensor.loft_motion");
  const flying = S(slot).screen.flying;
  clockOff += 2000;
  await settle(10);
  const t = S(slot).cam.target;
  const kitchen = slot.findDevice("binary_sensor.kitchen_leak");
  clockOff += 2000;
  await settle(10);
  const t2 = S(slot).cam.target;
  const none = slot.findDevice("light.nowhere");
  LA.releaseLiveAboardSlot("ctl-find");
  check("find: flies to the Atlas's pick, showing its floor first when the chips hide it",
    ok && flying && JSON.stringify(tops) === JSON.stringify(["up"]) && t[0] > 0 && t[0] < 5 && t[2] > 0 && t[2] < 5 && t[1] > 2.5
    && kitchen && tops.length === 1 && t2[0] > 0 && t2[0] < 6 && t2[1] < 2.5 && none === false, { tops, t, t2, hiddenBefore, flying });
});

// ── the card: the drawers' buttons drive Live Aboard while it shows ─────────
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
const H3 = (slot) => ({ slot, settings: { atlas_3d_enabled: true, atlas_3d_quality: "low" }, telemetry: () => {},
  load: () => Promise.resolve({ data: {} }), edit: null, states: DAY, config: {}, useApi: () => api });
const PICK = (slot) => `padspan_lv_3d_${slot}`;
let saves = 0;
function atlasCard(slot, more = {}) {
  const view = more.view || { floorGap: 150, horizGap: 0, focusIdx: 0, zoom: 1 };
  const host = { el, view, floors: FLOORS, model: MODEL, byRoom: {}, hiddenEids: new Set(), lightsByEid: LBE, lightsLoading: false,
    tier: "pro", layoutV2: false, displayMode: false, saveView: async () => { saves++; }, onHexesBuilt() {}, toast() {},
    classFilter: "all", onClassFilter() {}, floodLatches: {}, house3d: H3(slot), ...more };
  const c = LM.buildLightsMapCard(host);
  document.body.appendChild(c);
  return { c, view, host };
}
const all = (c) => c._all();
const btn = (c, text) => all(c).find(n => n.localName === "button" && n.textContent === text) || null;
const lbl = (c, text) => all(c).find(n => n.className === "lv-lbl" && n.textContent === text) || null;
async function waitFor(fn, ms = 3000){ const t0 = Date.now(); while (Date.now() - t0 < ms) { if (fn()) return true; await sleep(20); } return false; }

await tryCase("card: ⚙ Zoom, ◎ Find active and the layout bar drive Live Aboard while it shows; the flat map as today", async () => {
  localStorage.setItem(PICK("ctl-card"), "1");
  const view = { floorGap: 150, horizGap: 0, focusIdx: 0, zoom: 1 };
  let a = atlasCard("ctl-card", { view });
  const shown = await waitFor(() => all(a.c).some(n => n.classList && n.classList.contains("la3d")));
  await settle(20);
  a = atlasCard("ctl-card", { view });                              // the poll's next card, the view in it
  await settle(20);
  const slot = LA.liveAboardSlot("ctl-card");
  const r0 = S(slot).cam.radius, zoomBtns = all(a.c).find(n => n.className === "lv-zoomseg" && !("data-la3d-switch" in n.attributes));
  const mid = zoomBtns.children[1];
  const lbl0 = mid.textContent;
  zoomBtns.children[2].click();
  const plus = { r: S(slot).cam.radius, lbl: mid.textContent, flatZoom: view.zoom };
  mid.click();
  const fit = { pct: slot.zoomPct(), lbl: mid.textContent };
  zoomBtns.children[0].click();
  const minus = { pct: slot.zoomPct(), lbl: mid.textContent, flatZoom: view.zoom };
  const layout = { spacing: lbl(a.c, "Spacing").style.display, lr: lbl(a.c, "L / R").style.display, floor: (lbl(a.c, "Floor") || { style: {} }).style.display };
  const saves0 = saves;
  btn(a.c, "Save view").click();
  await settle();
  const kept = JSON.parse(localStorage.getItem("padspan_la3d_views_ctl-card") || "[]");
  btn(a.c, "Reset view").click();
  await settle();
  const reset = { saves: saves - saves0, gap: view.floorGap, flying: S(slot).screen.flying };
  // Find active: the Atlas's pick is the tripped Loft motion sensor; with Main picked on the chips, Upstairs shows first.
  view.focusIdx = 1;
  a = atlasCard("ctl-card", { view });
  await settle(10);
  const topBefore = S(slot).topElev;
  btn(a.c, "◎ Find active").click();
  await settle(4);
  const find = { focus: view.focusIdx, topBefore, top: S(slot).topElev, flying: S(slot).screen.flying };
  clockOff += 2000;
  await settle(10);
  find.target = S(slot).cam.target;
  // Map picked: the flat map's own controls, exactly as before; its read-out says its own zoom (it said 100 % whatever it was).
  btn(a.c, "Map").click();
  await settle(4);
  const b = atlasCard("ctl-card", { view: { floorGap: 150, horizGap: 0, focusIdx: 0, zoom: 1 } });
  const flat = { spacing: lbl(b.c, "Spacing").style.display, lr: lbl(b.c, "L / R").style.display };
  const zb = all(b.c).find(n => n.className === "lv-zoomseg" && !("data-la3d-switch" in n.attributes));
  zb.children[2].click();
  flat.zoom = b.view.zoom; flat.lbl = zb.children[1].textContent;
  const s1 = saves;
  btn(b.c, "Save view").click();
  await settle();
  flat.saves = saves - s1;
  b.view.floorGap = 200;
  // On the flat map Reset view saves every screen's view: the first tap asks (lights_map.js twoTap), the second does it.
  // (No settle between the taps: it runs every timer, and the question goes back after 10 s.)
  btn(b.c, "Reset view").click();
  flat.asked = { gap: b.view.floorGap, saves: saves - s1, words: !!btn(b.c, "Yes, reset it for every screen") };
  btn(b.c, "Yes, reset it for every screen").click();
  await settle();
  flat.gap = b.view.floorGap; flat.saves2 = saves - s1;
  LA.releaseLiveAboardSlot("ctl-card");
  localStorage.removeItem(PICK("ctl-card"));
  check("card: ⚙ Zoom, ◎ Find active and the layout bar drive Live Aboard while it shows; the flat map as today",
    shown && lbl0 === "100%" && Math.abs(plus.r - r0 / 1.25) < 1e-6 && plus.lbl === "125%" && plus.flatZoom === 1
    && fit.pct === 100 && fit.lbl === "100%" && minus.pct === 80 && minus.lbl === "80%" && minus.flatZoom === 1
    && layout.spacing === "none" && layout.lr === "none" && layout.floor !== "none"
    && kept.length === 1 && reset.saves === 0 && reset.gap === 150 && reset.flying
    && find.focus !== 1 && find.topBefore === 0 && find.top === 2.8 && find.flying && find.target[1] > 2.5
    && flat.spacing !== "none" && flat.lr !== "none" && Math.abs(flat.zoom - 1.1) < 1e-9 && flat.lbl === "110%" && flat.saves === 1
    && flat.asked.gap === 200 && flat.asked.saves === 1 && flat.asked.words && flat.gap === 150 && flat.saves2 === 2,
    { shown, lbl0, plus, fit, minus, layout, kept: kept.length, reset, find, flat });
});

// ── off, below Pro, or Map: the flat card exactly as it was ─────────────────
function ser(n, skip) {
  if (!n) return "";
  if (skip && skip(n)) return "";
  if (n.localName === "#text") return JSON.stringify(n.textContent);
  const attrs = Object.entries(n.attributes || {}).sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(" ");
  return `<${n.localName} .class=${JSON.stringify(n.className)} ${attrs} .style=${JSON.stringify(n.style.cssText)}`
    + ` .html=${JSON.stringify(n._html || "")} .text=${JSON.stringify(n._text || "")} .v=${JSON.stringify([n._value, !!n.checked, !!n.disabled])}>`
    + n.children.map(c => ser(c, skip)).join("") + `</${n.localName}>`;
}
const isSwitch = (n) => !!(n.attributes && "data-la3d-switch" in n.attributes);
await tryCase("off: with a class picked, latches and codes hidden, off and below Pro are the flat card; on but Map adds only the switch", async () => {
  localStorage.setItem(PICK("ctl-off"), "0");
  const more = { classFilter: "motion", floodLatches: { "binary_sensor.hall_leak": { triggered_at: Date.now() / 1000, expires_at: Date.now() / 1000 + 172800 } }, hideDeviceCodes: true };
  const out = {};
  for (const [name, layout] of Object.entries({ classic: {}, v2: { layoutV2: true }, display: { layoutV2: true, display: true } })) {
    const absent = atlasCard("ctl-off", { ...more, ...layout, house3d: undefined });
    const off = atlasCard("ctl-off", { ...more, ...layout, house3d: { ...H3("ctl-off"), settings: { atlas_3d_enabled: false } } });
    const free = atlasCard("ctl-off", { ...more, ...layout, tier: "free" });
    const onMap = atlasCard("ctl-off", { ...more, ...layout });
    const a = ser(absent.c);
    out[name] = { off: a === ser(off.c), free: ser(free.c) === ser(atlasCard("ctl-off", { ...more, ...layout, tier: "free", house3d: undefined }).c),
                  onMap: ser(onMap.c, isSwitch) === a, svg: a.length > 1000 };
  }
  localStorage.removeItem(PICK("ctl-off"));
  check("off: with a class picked, latches and codes hidden, off and below Pro are the flat card; on but Map adds only the switch",
    Object.values(out).every(o => Object.values(o).every(Boolean)), out);
});

// The copies this file keeps of the Atlas's (held equal to the originals by
// tests/test_live_aboard_controls.py, which reads iso_lights.js itself).
process.stdout.write(JSON.stringify({ cases, failures, copies: { FLOOD_RIPPLE: MK.FLOOD_RIPPLE, LOCK_LOOK: MK.LOCK_LOOK, DIM_K: MK.DIM_K } }) + "\n", () => process.exit(failures.length ? 1 : 0));   // exit only once the result is written (a pipe holds 64 KiB)
