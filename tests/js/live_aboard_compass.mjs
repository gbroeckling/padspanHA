// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Live Aboard's compass and "Where your house is" (views/live_aboard_where.js),
// run for real inside the real 3D view under the DOM shim with a stub GL:
//
//   gesture   a tap is north up and opens nothing; a press held still for
//             HOLD_MS and let go opens the card and leaves the view where it
//             was; a press dragged round is a spin (the pill), however long
//             it was held first; Shift+Enter on the compass opens the card
//   card      where the top of the plan faces (the reading) and the North
//             setting's number, a field any step takes, Home Assistant's home
//             to 6 places, elevation, time zone, the GPS Bridge, the sun the
//             house is lit by with the next sunrise and sunset; each part
//             drawn again only when what it shows changed
//   save      the stepper only previews; Save goes through the host's
//             saveNorth (the compass's own path), then "North saved · Undo";
//             a step made while it saves stays tried; Cancel puts north back
//             and keeps the card; ✕, Escape, a tap elsewhere and going home
//             by itself close it, an unsaved north put back, and its
//             listeners go
//   rules     no Save from the host: no stepper; Enhanced security off:
//             anyone saves north, card and needle; on: only an
//             administrator, nobody else offered a Save (card or pill); a wall: no
//             links, no coordinates and no Copy (the location is set, its
//             time zone), a stray touch saves nothing and the card's own Save
//             saves; links only for an administrator; a fall back to the flat
//             Atlas leaves no listener, keyboard hold or menu mark
//   missing   no home location (or 0, 0) is said so; the sun worked out or
//             the default is said so
//   report    each count is a word of the closed list
//
// usage: live_aboard_compass.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...], lists }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import * as shim from "./dom_shim.mjs";
import { installStubGL } from "./stub_gl.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: live_aboard_compass.mjs <www/padspan-ha dir>"); process.exit(2); }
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
const fire = (key, type, e) => { for (const fn of [...(lists[key][type] || [])]) fn({ type, preventDefault(){}, stopPropagation(){}, ...e }); };
installStubGL();
// The frames' clock is the harness's own: on the machine's, a busy machine reads as a slow screen and the view falls
// back to the flat Atlas mid-case (tests/test_live_aboard_view.py). It moves only by later(), for the wait to go home.
let clockOff = 0;
const clock0 = performance.now(), date0 = Date.now();
performance.now = () => clock0 + clockOff;
Date.now = () => date0 + clockOff;
const shimRaf = globalThis.requestAnimationFrame;
globalThis.requestAnimationFrame = (fn) => shimRaf(() => fn(performance.now()));
const went = [];                                    // Home Assistant's pages opened (scene_row.js openHaPage)
globalThis.history = { pushState: (_s, _t, path) => went.push(path) };
globalThis.CustomEvent = class { constructor(type, o){ this.type = type; this.detail = o && o.detail; } };
globalThis.dispatchEvent = () => true;

const settle = async (rounds = 14) => { await shim.flush(rounds); await new Promise(r => globalThis._realSetTimeout(r, 0)); };
async function later(ms, rounds = 8){ clockOff += ms; await settle(rounds); }

const url = (p) => pathToFileURL(join(WWW, p)).href;
const LA = await import(url("views/live_aboard.js"));
const HOUSE = await import(url("views/live_aboard_house.js"));
const WHERE = await import(url("views/live_aboard_where.js"));
const LM = await import(url("views/lights_map.js"));
const COMPASS = await import(url("views/fabric_compass.js"));
const KEYS = await import(url("views/dialog_keys.js"));

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => {
  try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; }
};

// ── a small house ───────────────────────────────────────────────────────────
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }],
  floor_elevations: { main: 0 },
  room_geometry_m: { Kitchen: rect("main", 0, 0, 6, 4), Hall: rect("main", 6, 0, 10, 4) },
  light_positions_m: { "light.kitchen_ceiling": { x_m: 3, y_m: 2, floor_id: "main" } },
  rf_barriers_m: [], scanner_positions_m: {}, scanners: {},
};
const SUN = { entity_id: "sun.sun", state: "above_horizon",
  attributes: { azimuth: 214.3, elevation: 18.2, next_rising: "2026-12-23T16:04:00+00:00", next_setting: "2026-12-23T00:17:00+00:00" } };
const STATES0 = { "light.kitchen_ceiling": { entity_id: "light.kitchen_ceiling", state: "on", attributes: { friendly_name: "Kitchen ceiling", brightness: 200 } } };
const LBE = Object.fromEntries(LM.gatherLights(STATES0, {}, {}, "pro", {}, {}, {}, {}, Date.now()).map(l => [l.entity_id, l]));
// A fictional place, not anybody's house.
const CONFIG = { latitude: 51.5007292, longitude: -0.1246254, elevation: 12, time_zone: "Europe/London", unit_system: { length: "km" } };

// ── the host ────────────────────────────────────────────────────────────────
const H = { sent: [], saved: [], went: [], fail: false, gate: null, asked: 0, saveNorth: true, admin: true, goTo: true, kiosk: false,
            config: CONFIG, sun: true, settings: { atlas_3d_enabled: true, fabric_origin_lat: null, fabric_origin_lon: null }, bearing: 0 };
const host = document.createElement("padspan-lights-app");
const shadow = document.createElement("#shadow-root");
shadow.host = host;
document.body.appendChild(host);
host.appendChild(shadow);
const P = () => ({ model: MODEL, floors: MODEL.floors, lightsByEid: LBE, hidden: new Set(), topFloorIds: null, quality: "low",
  telemetry: (name) => H.sent.push(name), onTouch: () => {}, states: { ...STATES0, ...(H.sun ? { "sun.sun": SUN } : {}) }, config: H.config,
  bearing: H.bearing,
  saveNorth: H.saveNorth ? async (b) => { H.asked++; if (H.gate) await H.gate; if (H.fail) throw new Error("refused"); H.saved.push(b); H.bearing = b; return true; } : null,
  useApi: () => null, haStartedMs: 0, load: async () => ({ data: { schema: 1, pieces: {}, lights: {}, openings: {}, devices: {}, figures: {} } }),
  edit: null, furnish: null, mapOnly: true, floorSteps: null,
  showcase: { key: "classic", theme: {} }, look3d: "atlas", atlasLook: { on: false, key: "classic", theme: {} }, codes: { showcase: false },
  settings3d: H.settings, admin: H.admin, kiosk: H.kiosk, goTo: H.goTo ? (t) => H.went.push(t) : null });
let slot = null;
function poll(){
  const c = document.createElement("div"), stage = document.createElement("div");
  c.appendChild(stage);
  const content = shadow.children.find(n => n.className === "content") || shadow.appendChild(Object.assign(document.createElement("div"), { className: "content" }));
  content.replaceChildren(c);
  return slot.attach(stage, P());
}
function inTree(n, top){ for (let x = n; x; x = x.parentNode) if (x === top) return true; return false; }
slot = LA.liveAboardSlot("compass-a");
poll();
if (slot.element && !slot.element.getRootNode) slot.element.getRootNode = () => (inTree(slot.element, shadow) ? shadow : slot.element);
poll();
await settle(30);

const S = () => slot._state();
const q = (sel) => slot.element.querySelector(sel);
const qa = (sel) => slot.element.querySelectorAll(sel);
const compass = () => q(".la3d-compass");
const card = () => q(".la3d-where");
const where = () => S().north.where;
const click = (b) => b && b.dispatchEvent({ type: "click", detail: 1, stopPropagation() {}, preventDefault() {}, composedPath: () => [b] });
const button = (text) => (card() ? card().querySelectorAll("button").find(b => b.textContent === text) || null : null);
let stamp = 1000;
/** A press on the compass, as a browser sends it: down on the compass, then moves and the release on the window. */
function press({ ms = 80, path = [], kind = "mouse" } = {}){
  const c = compass(), e0 = { pointerId: 7, pointerType: kind, button: 0, isPrimary: true };
  c.dispatchEvent({ type: "pointerdown", ...e0, clientX: 400, clientY: 300, timeStamp: stamp, preventDefault(){}, stopPropagation(){} });
  for (const [dx, dy] of path) fire("window", "pointermove", { ...e0, clientX: 400 + dx, clientY: 300 + dy, timeStamp: stamp + 10 });
  const held = c.className;
  fire("window", "pointerup", { ...e0, clientX: 400 + (path.length ? path[path.length - 1][0] : 0), clientY: 300 + (path.length ? path[path.length - 1][1] : 0), timeStamp: stamp + ms });
  stamp += ms + 1000;
  return held;
}
const turnedAway = () => { slot._look(0.9, 0.9, [5, 0, 2], 30); };
const northUp = () => Math.abs(S().cam.theta - HOUSE.northUpTheta(S().north.stored)) < 1e-6;
async function closeCard(){ if (card()) { click(card().querySelector(".la3d-wx")); await settle(); } }

// ── the gestures ────────────────────────────────────────────────────────────
await tryCase("gesture: a tap turns the view north up and opens nothing", async () => {
  turnedAway();
  const was = northUp();
  press({ ms: 90 });
  await settle();
  check("gesture: a tap turns the view north up and opens nothing", !was && northUp() && !card() && !where() && !S().north.pill,
    { was, theta: S().cam.theta, card: !!card() });
});
await tryCase("gesture: a press held still and let go opens Where your house is, and leaves the view where it was", async () => {
  turnedAway();
  const th = S().cam.theta, sent0 = H.sent.length;
  const during = press({ ms: LM.HOLD_MS + 40, path: [[2, 1]] });          // a finger rolls a little: still a hold
  await settle();
  const after = compass().className;
  check("gesture: a press held still and let go opens Where your house is, and leaves the view where it was",
    card() && where() && S().cam.theta === th && !northUp() && !S().north.pill && /la3d-held/.test(during) && !/la3d-held/.test(after)
    && H.sent.slice(sent0).includes("house3d_compass:opened") && LM.HOLD_MS === 500,
    { card: !!card(), th, now: S().cam.theta, during, after, sent: H.sent.slice(sent0) });
  await closeCard();
});
await tryCase("gesture: just short of the hold is still a tap", async () => {
  turnedAway();
  press({ ms: LM.HOLD_MS - 60 });
  await settle();
  check("gesture: just short of the hold is still a tap", northUp() && !card(), { theta: S().cam.theta });
});
await tryCase("gesture: a press dragged round is a spin, however long it was held first: the pill, no card", async () => {
  const before = S().north.stored;
  press({ ms: 1500, path: [[3, -20], [40, -40], [60, 0]] });
  await settle();
  const st = S().north;
  check("gesture: a press dragged round is a spin, however long it was held first: the pill, no card",
    st.pill && !card() && st.preview !== null && st.preview !== before && H.saved.length === 0, st);
  fire("document", "keydown", { key: "Escape" });
  await settle();
  check("gesture: Escape after a spin puts north back", !S().north.pill && S().north.preview === null, S().north);
});
await tryCase("gesture: Shift+Enter on the focused compass opens the card; Enter alone is still north up", async () => {
  turnedAway();
  compass().dispatchEvent({ type: "keydown", key: "Enter", shiftKey: false, preventDefault(){}, stopPropagation(){} });
  const plain = !card();
  compass().dispatchEvent({ type: "click", detail: 0, preventDefault(){}, stopPropagation(){} });          // Enter's own click
  const up = northUp();
  turnedAway();
  compass().dispatchEvent({ type: "keydown", key: "Enter", shiftKey: true, preventDefault(){}, stopPropagation(){} });
  await settle();
  const opened = !!card() && !northUp();
  await closeCard();
  compass().dispatchEvent({ type: "keydown", key: "ContextMenu", preventDefault(){}, stopPropagation(){} });
  await settle();
  const menuKey = !!card();
  await closeCard();
  const words = compass().title + " | " + compass().getAttribute("aria-label");
  check("gesture: Shift+Enter on the focused compass opens the card; Enter alone is still north up",
    plain && up && opened && menuKey && /tap/.test(words) && /drag round/.test(words) && /hold/.test(words) && /Shift\+Enter/.test(words),
    { plain, up, opened, menuKey, words });
});

// ── the card ────────────────────────────────────────────────────────────────
await tryCase("card: north in degrees and words, Home Assistant's home, elevation, time zone, the GPS Bridge and the sun", async () => {
  press({ ms: 700 });
  await settle();
  const w = where();
  const tz = new Date(SUN.attributes.next_rising).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit", timeZone: "Europe/London" });
  check("card: north in degrees and words, Home Assistant's home, elevation, time zone, the GPS Bridge and the sun",
    w && w.bearing === "0°" && w.faces === "The top of your plan faces south." && w.field === "0" && !w.tried && w.setting === "North setting: 0°"
    && card().querySelector(".la3d-wbig").textContent === w.faces && card().querySelector("input").getAttribute("aria-label") === "North setting"
    && card().querySelector("input").step === "any"
    && w.gps.includes("51.500729, -0.124625") && w.gps.includes("12 m") && w.gps.includes("Europe/London")
    && /^Off: tracked devices report their room only/.test(w.bridge)
    && w.sun.includes("214° (south-west), 18° above the horizon") && w.sun.includes(tz) && w.sun.includes("From Home Assistant's Sun (sun.sun)")
    && JSON.stringify(w.links) === JSON.stringify(["Set it in Home Assistant ›", "Settings → Tracking → GPS Bridge ›"]),
    { w, tz });
});
await tryCase("save: the stepper only previews on the house; Save goes through the host's saveNorth, then North saved · Undo", async () => {
  const sent0 = H.sent.length;
  click(button("+10")); await settle();
  click(button("+1")); await settle();
  const tried = { ...S().north }, drawn = S().bearing, w = where();
  const nothingYet = H.saved.length === 0;
  click(button("Save north")); await settle(20);
  const st = S().north, toast = qa(".la3d-toast").map(n => n.textContent).join(" | "), w2 = where();
  check("save: the stepper only previews on the house; Save goes through the host's saveNorth, then North saved · Undo",
    tried.preview === 11 && drawn === 11 && w.tried && w.bearing === "11°" && w.faces === "The top of your plan faces south." && nothingYet
    && JSON.stringify(H.saved) === JSON.stringify([11]) && st.preview === null && st.hold === 11 && /North saved/.test(toast) && /Undo/.test(toast)
    && w2 && !w2.tried && w2.bearing === "11°" && H.sent.slice(sent0).includes("house3d_compass:north_saved"),
    { tried, drawn, w, saved: H.saved, st, toast, w2, sent: H.sent.slice(sent0) });
  // The word follows the bearing: 180 is a plan drawn north up.
  const f = card().querySelector("input");
  f.value = "180"; f.dispatchEvent({ type: "focus" }); f.dispatchEvent({ type: "input", stopPropagation(){} }); await settle();
  const faces = where().faces;
  f.dispatchEvent({ type: "blur" });
  click(button("Cancel")); await settle();
  check("save: a bearing typed turns the house and its words; Cancel puts north back and keeps the card",
    faces === "The top of your plan faces north." && card() && S().north.preview === null && S().bearing === 11 && H.saved.length === 1,
    { faces, preview: S().north.preview, bearing: S().bearing });
});
await tryCase("save: ✕, Escape and a tap elsewhere close the card, an unsaved north put back, and its listeners go", async () => {
  await closeCard();
  const hooks = () => [(lists.document.pointerdown || []).length, (lists.document.keydown || []).length].join(",");
  const base = hooks(), outs = [];
  for (const how of ["x", "escape", "away"]) {
    if (!card()) { press({ ms: 700 }); await settle(); }
    click(button("+10")); await settle();
    const tried = S().north.preview;
    let ev = null;
    if (how === "x") click(card().querySelector(".la3d-wx"));
    else if (how === "escape") fire("document", "keydown", { key: "Escape" });
    else { ev = { composedPath: () => [q("canvas"), slot.element] }; fire("document", "pointerdown", ev); }
    await settle();
    outs.push({ how, tried, open: !!card(), preview: S().north.preview, bearing: S().bearing });
  }
  check("save: ✕, Escape and a tap elsewhere close the card, an unsaved north put back, and its listeners go",
    outs.every(o => o.tried === 21 && !o.open && o.preview === null && o.bearing === 11) && H.saved.length === 1
    && hooks() === base, { outs, base, now: hooks() });
});
await tryCase("save: going home by itself closes the card and puts an unsaved north back, saving nothing", async () => {
  H.settings = { ...H.settings, atlas_3d_home_idle_s: 30 }; poll(); await settle();
  slot.element.dispatchEvent({ type: "pointerdown", stopPropagation(){}, preventDefault(){} });      // someone was here
  press({ ms: 700 }); await settle();
  click(button("+10")); await settle();
  const tried = S().north.preview, open = !!card(), saved = H.saved.length;
  await later(31000, 20); await later(1500, 60);                  // nobody there for the wait: back home by itself
  const st = S();
  H.settings = { ...H.settings, atlas_3d_home_idle_s: 0 }; poll(); await settle();
  check("save: going home by itself closes the card and puts an unsaved north back, saving nothing",
    open && tried === 21 && st.panel && st.panel.returns === 1 && !card() && st.north.where === null && st.north.preview === null
    && st.bearing === 11 && H.saved.length === saved,
    { open, tried, returns: st.panel && st.panel.returns, card: !!card(), north: st.north, bearing: st.bearing });
});
await tryCase("save: a Save the host refuses says so and keeps the bearing tried", async () => {
  press({ ms: 700 }); await settle();
  click(button("−1")); await settle();
  H.fail = true;
  click(button("Save north")); await settle(20);
  H.fail = false;
  const toast = qa(".la3d-toast").map(n => n.textContent).join(" | ");
  check("save: a Save the host refuses says so and keeps the bearing tried", /Could not save north/.test(toast) && S().north.preview === 10 && card() && H.saved.length === 1,
    { toast, preview: S().north.preview });
  await closeCard();
});

// ── the rules ───────────────────────────────────────────────────────────────
await tryCase("rules: no Save from the host: no stepper, and the card says north can't be saved here", async () => {
  H.saveNorth = false; poll(); await settle();
  press({ ms: 700 }); await settle();
  const w = where(), input = card() && card().querySelector("input");
  check("rules: no Save from the host: no stepper, and the card says north can't be saved here",
    w && !input && !button("Save north") && card().textContent.includes("North can't be saved from here"), { w, input: !!input });
  await closeCard();
  H.saveNorth = true; poll(); await settle();
});
// Anyone passing can read a wall (decided 2026-12-22): it says the location is set, never where.
await tryCase("rules: on a wall the card has no links, no coordinates and no Copy: the location is set, and its time zone", async () => {
  H.kiosk = true; H.settings = { ...H.settings, fabric_origin_lat: 51.5, fabric_origin_lon: -0.12 }; poll(); await settle();
  press({ ms: 700 }); await settle();
  const w = where(), text = card().textContent, copy = !!button("Copy");
  await closeCard();
  H.kiosk = false; H.settings = { ...H.settings, fabric_origin_lat: null, fabric_origin_lon: null }; poll(); await settle();
  check("rules: on a wall the card has no links, no coordinates and no Copy: the location is set, and its time zone",
    w.links.length === 0 && !copy && w.gps.startsWith("Location set") && w.gps.includes("Europe/London") && !w.gps.includes("Elevation")
    && w.bridge === "On: tracked devices report a latitude and longitude too." && !/51\.5|0\.12|12 m/.test(text),
    { w, copy });
});
await tryCase("rules: on a wall a stray touch puts north back and saves nothing; the card's own Save still saves it", async () => {
  H.kiosk = true; poll(); await settle();
  press({ ms: 700 }); await settle();
  click(button("+10")); await settle();
  fire("document", "pointerdown", { composedPath: () => [q("canvas"), slot.element] }); await settle();
  const stray = { open: !!card(), preview: S().north.preview, saved: H.saved.length };
  press({ ms: 700 }); await settle();
  click(button("+10")); await settle();
  click(button("Save north")); await settle(20);
  const toast = qa(".la3d-toast").map(n => n.textContent).join(" | "), st = S().north;
  check("rules: on a wall a stray touch puts north back and saves nothing; the card's own Save still saves it",
    !stray.open && stray.preview === null && stray.saved === 1 && JSON.stringify(H.saved) === JSON.stringify([11, 21])
    && st.preview === null && st.hold === 21 && /North saved/.test(toast),
    { stray, saved: H.saved, toast, st });
  await closeCard();
  H.kiosk = false; poll(); await settle();
});
// Who saves north is the server's own rule (ws_common.py require_admin_if_enhanced): anyone while Enhanced security is
// off, as in Settings and in 0.38.360; with it on, an administrator, and nobody else is offered a Save that would fail.
const pillButton = (text) => q(".la3d-north").querySelectorAll("button").find(b => b.textContent === text) || null;
/** The card's Save (a step, then Save north) and the needle's (a spin, then the pill's Save, or Cancel where none shows). */
async function whoSaves(admin, enhanced){
  H.admin = admin; H.settings = { ...H.settings, enhanced_security: enhanced }; poll(); await settle();
  const asked = H.asked, saved = H.saved.length;
  press({ ms: 700 }); await settle();
  const input = !!card().querySelector("input"), cardSave = !!button("Save north"), says = card().textContent;
  if (cardSave) { click(button("+10")); await settle(); click(button("Save north")); await settle(20); }
  const byCard = H.saved.length - saved;
  await closeCard();
  press({ ms: 1500, path: [[3, -20], [40, -40], [60, 0]] }); await settle();       // a spin: the pill
  const pill = S().north.pill, save = pillButton("Save north"), cancel = pillButton("Cancel");
  const pillSave = !!save && !save.hidden, pillCancel = !!cancel && !cancel.hidden;
  click(pillSave ? save : cancel); await settle(20);
  const out = { input, cardSave, says, byCard, pill, pillSave, pillCancel, asked: H.asked - asked, saved: H.saved.length - saved, st: S().north };
  H.admin = true; H.settings = { ...H.settings, enhanced_security: false }; poll(); await settle();
  return out;
}
await tryCase("rules: Enhanced security off: anyone, administrator or not, saves north from the card and the needle", async () => {
  const o = await whoSaves(false, false);
  check("rules: Enhanced security off: anyone, administrator or not, saves north from the card and the needle",
    o.input && o.cardSave && o.byCard === 1 && o.pill && o.pillSave && o.pillCancel && o.asked === 2 && o.saved === 2
    && o.st.preview === null && !o.st.pill, o);
});
await tryCase("rules: Enhanced security on: no stepper or Save for anyone else, card or needle, and the host is never asked", async () => {
  const o = await whoSaves(false, true), admin = await whoSaves(true, true);
  check("rules: Enhanced security on: no stepper or Save for anyone else, card or needle, and the host is never asked",
    !o.input && !o.cardSave && o.says.includes("North can't be saved from here") && o.pill && !o.pillSave && o.pillCancel
    && o.asked === 0 && o.saved === 0 && o.st.preview === null && !o.st.pill
    && admin.input && admin.cardSave && admin.byCard === 1 && admin.pillSave && admin.asked === 2 && admin.saved === 2,
    { o, admin });
});
await tryCase("rules: the links are an administrator's; each goes where it says and is counted", async () => {
  H.admin = false; poll(); await settle();
  press({ ms: 700 }); await settle();
  const none = where().links, says = card().textContent;
  await closeCard();
  H.admin = true; poll(); await settle();
  press({ ms: 700 }); await settle();
  const sent0 = H.sent.length;
  card().querySelectorAll("a").find(a => a.textContent.startsWith("Settings → Tracking")).dispatchEvent({ type: "click", preventDefault(){}, stopPropagation(){} });
  await settle();
  const bridge = H.went.slice(-1)[0], closed = !card();
  press({ ms: 700 }); await settle();
  card().querySelectorAll("a").find(a => a.textContent.startsWith("Set it in Home Assistant")).dispatchEvent({ type: "click", preventDefault(){}, stopPropagation(){} });
  await settle();
  check("rules: the links are an administrator's; each goes where it says and is counted",
    none.length === 0 && says.includes("It is set in Home Assistant → Settings → System → General.") && says.includes("It is set in Settings → Tracking → GPS Bridge.")
    && bridge && bridge.view === "settings" && bridge.tab === "presence" && bridge.part === "gps_bridge" && closed
    && went.slice(-1)[0] === "/config/general" && !card()
    && H.sent.slice(sent0).includes("house3d_compass:go_bridge") && H.sent.slice(sent0).includes("house3d_compass:go_ha"),
    { none, bridge, went, sent: H.sent.slice(sent0) });
});

await tryCase("save: a step made while a Save is on its way stays tried on the house after it", async () => {
  press({ ms: 700 }); await settle();
  click(button("+10")); await settle();
  const b = S().north.preview;
  let release = null;
  H.gate = new Promise((r) => { release = r; });
  click(button("Save north")); await settle();
  click(button("+1")); await settle();                                            // a step while it saves
  const during = S().north.preview;
  release(); H.gate = null; await settle(20);
  const st = S().north, w = where();
  check("save: a step made while a Save is on its way stays tried on the house after it",
    H.saved[H.saved.length - 1] === b && during === b + 1 && st.preview === b + 1 && st.hold === b && S().bearing === b + 1 && !!card() && w.tried,
    { b, during, saved: H.saved, st, w });
  await closeCard();
});
await tryCase("card: the sun just below the horizon is said so, never left above it", async () => {
  SUN.attributes.elevation = 0.4; poll(); await settle();
  press({ ms: 700 }); await settle();
  const above = where().sun;
  SUN.attributes.elevation = -0.4; poll(); await settle();                      // rounds to 0° as 0.4° does
  const below = where().sun;
  await closeCard();
  SUN.attributes.elevation = 18.2; poll(); await settle();
  check("card: the sun just below the horizon is said so, never left above it",
    above.includes("0° above the horizon") && below.includes("0° below the horizon"), { above, below });
});
await tryCase("card: drawn again only where something changed, not on each frame or poll", async () => {
  press({ ms: 700 }); await settle();
  const part = (k) => card().querySelectorAll("section").find(n => n.getAttribute("data-where") === k).querySelector("p");
  const sunP = () => part("sun"), gpsP = () => part("gps");
  const s0 = sunP(), g0 = gpsP();
  for (let i = 0; i < 4; i++) { poll(); await settle(4); }                         // each poll draws the sun again
  click(button("+1")); await settle(); click(button("−1")); await settle();         // so does each step
  const same = sunP() === s0 && gpsP() === g0;
  SUN.attributes.azimuth = 230.6; poll(); await settle();                          // the sun moved
  const moved = sunP() !== s0 && where().sun.includes("231° (south-west)");
  SUN.attributes.azimuth = 214.3; poll(); await settle();
  await closeCard();
  check("card: drawn again only where something changed, not on each frame or poll", !!s0 && !!g0 && same && moved, { s0: !!s0, g0: !!g0, same, moved });
});

// ── what Home Assistant doesn't have ────────────────────────────────────────
await tryCase("missing: no home location (or 0, 0) is said so plainly; the sun's source is said", async () => {
  const out = {};
  for (const [key, config, sun] of [["zero", { latitude: 0, longitude: 0 }, true], ["none", null, false], ["computed", CONFIG, false]]) {
    H.config = config; H.sun = sun; poll(); await settle();
    press({ ms: 700 }); await settle();
    out[key] = where();
    await closeCard();
  }
  H.config = CONFIG; H.sun = true; H.settings = { ...H.settings, fabric_origin_lat: 51.5, fabric_origin_lon: -0.12 }; poll(); await settle();
  press({ ms: 700 }); await settle();
  out.bridge = where().bridge;
  await closeCard();
  H.settings = { ...H.settings, fabric_origin_lat: 0, fabric_origin_lon: 0 }; poll(); await settle();
  press({ ms: 700 }); await settle();
  out.zeroBridge = where().bridge;
  await closeCard();
  H.settings = { ...H.settings, fabric_origin_lat: null, fabric_origin_lon: null }; poll(); await settle();
  check("missing: no home location (or 0, 0) is said so plainly; the sun's source is said",
    out.zero.gps === "Home Assistant has no home location set.Time zonenot set" && !out.zero.gps.includes("0.000000")
    && out.none.gps === "Home Assistant has no home location set.Time zonenot set" && out.none.sun.includes("lit from due south, 45° up") && !/above the horizon/.test(out.none.sun)
    && out.computed.sun.includes("Worked out from Home Assistant's location") && /the horizon/.test(out.computed.sun) && !out.computed.sun.includes("Next sunrise")
    && out.bridge.startsWith("On: the plan's origin is at 51.500000, -0.120000") && out.zeroBridge.startsWith("On, but its origin is 0, 0"),
    out);
});

// ── the words, and the report ───────────────────────────────────────────────
await tryCase("words: where the top of the plan points, for each bearing", async () => {
  const got = [0, 45, 90, 135, 180, 225, 270, 315, 359.6].map(b => WHERE.facesWords(b).replace("The top of your plan faces ", ""));
  const az = [[[0, -1], 0, 180], [[0, -1], 180, 0], [[0, -1], 90, 270], [[1, 0], 180, 90], [[0, 1], 0, 0]].map(([d, b, want]) => Math.abs(COMPASS.azimuthOf(d, b) - want) < 1e-9);
  check("words: where the top of the plan points, for each bearing",
    JSON.stringify(got) === JSON.stringify(["south.", "south-west.", "west.", "north-west.", "north.", "north-east.", "east.", "south-east.", "south."]) && az.every(Boolean),
    { got, az });
});
await tryCase("rules: falling back to the flat Atlas with the card open leaves no listener, keyboard hold or menu mark behind", async () => {
  const main = slot, hooks = () => [(lists.document.pointerdown || []).length, (lists.document.keydown || []).length, KEYS.held()].join(",");
  const base = hooks();
  slot = LA.liveAboardSlot("compass-f");
  poll();
  if (slot.element && !slot.element.getRootNode) slot.element.getRootNode = () => (inTree(slot.element, shadow) ? shadow : slot.element);
  poll(); await settle(30);
  compass().dispatchEvent({ type: "keydown", key: "Enter", shiftKey: true, preventDefault(){}, stopPropagation(){} });   // the keyboard goes in
  await settle();
  const open = { card: !!card(), hooks: hooks(), mark: host.hasAttribute("data-la3d-menu") };
  q("canvas").dispatchEvent({ type: "webglcontextlost", preventDefault(){}, stopPropagation(){} });                    // the GPU took it back
  await settle();
  await later(16000); poll(); await settle();          // not given back by a poll 15 s on (live_aboard.js RESTORE_MS): the flat Atlas
  const after = { failed: S().failed, hooks: hooks(), mark: host.hasAttribute("data-la3d-menu") };
  LA.releaseLiveAboardSlot("compass-f");
  slot = main; poll(); await settle();
  check("rules: falling back to the flat Atlas with the card open leaves no listener, keyboard hold or menu mark behind",
    open.card && open.hooks !== base && open.mark && after.failed === "context_lost" && after.hooks === base && !after.mark, { base, open, after });
});
await tryCase("report: every count is a word of the closed list", async () => {
  const words = H.sent.filter(n => n.startsWith("house3d_compass:"));
  const allowed = new Set(HOUSE.HOUSE3D_EVENTS);
  check("report: every count is a word of the closed list", words.length > 0 && words.every(n => allowed.has(n)), { words });
});

LA.releaseLiveAboardSlot("compass-a");
console.log(JSON.stringify({ cases, failures, lists: { words: HOUSE.COMPASS_WORDS } }));
