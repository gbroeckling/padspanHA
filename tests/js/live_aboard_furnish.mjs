// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Live Aboard's Furnish tool (views/live_aboard_furnish.js), run for real
// inside the real 3D view and editor (views/live_aboard.js) under the DOM
// shim, as Mapping → Furnish mounts it (furnish on). Only the GL is a stub.
//
//   open      Furnish opens the editor at the furniture tool by itself: no
//             Door / Window / Heights, Build listing the builders' kinds, a
//             flow whose module is not there has no button
//   add       on the top floor showing, in the room under the view's
//             centre, its bottom on the floor, picked, facing into the room
//   drag      one finger drags it across its floor at its height; near a
//             wall its back snaps flush, turned to it; one Undo takes the
//             whole drag back
//   turn      ⟲ / ⟳ in 15° steps
//   floor     Floor ▲ moves it to the floor above at the same x/y, under
//             that floor's ceiling, and the host's floor chips follow; ▼
//             brings it back; each is off at the top / bottom floor
//   height    Height in room: 0 up to the ceiling less its own height, in
//             0.01 m steps, drawn as it moves; On the floor puts it back
//   copy      Duplicate (a new id, not linked) and Delete, each one Undo
//   device    "This is a device…": an entity, its registry id from Home
//             Assistant, "linked"; Unlink
//   fit       a piece in another is a warning on its panel, never a block
//   save      one call with the whole draft, every piece whole; the file
//             then is what was saved
//   survive   a card rebuild mid-edit keeps the draft, the pick and the camera
//   typed     X, Y, Height and Angle typed on its panel: there exactly, each
//             one Undo; a blank changes nothing
//   keys      arrows move the picked piece 1 cm (Shift 10 cm) the way the view
//             is seen, [ and ] turn it 15° (Shift 1°); a run of keys is one
//             Undo; keys typed into a box are the box's
//   gaps      while it is dragged, two short lines to the nearest walls with
//             how far they are; let go, they go; a nudge shows them
//   stand     Stand on what's under it: a lamp onto the table it is over
//   house     another device saved the house (views/house_live.js): read again and drawn; unsaved work stays;
//             the same revision again reads nothing
//   hang      Hang on wall: its back on the nearest wall, its middle at the
//             height asked, facing out; saved as the server keeps it
//
// usage: live_aboard_furnish.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...], payloads: [...] }
// payloads: every Save sent; test_live_aboard_furnish.py feeds each through
// the server's own apply_edit.

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { existsSync } from "node:fs";
import * as shim from "./dom_shim.mjs";
import { installStubGL } from "./stub_gl.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: live_aboard_furnish.mjs <www/padspan-ha dir>"); process.exit(2); }
shim.install();
// The page's keys (Furnish's arrows and [ ]), dispatched as the page would.
const docL = {};
document.addEventListener = (t, fn) => { (docL[t] ||= []).push(fn); };
document.removeEventListener = (t, fn) => { docL[t] = (docL[t] || []).filter(f => f !== fn); };
function key(k, o = {}){
  const target = o.target || document.body;
  const ev = { type: "keydown", key: k, code: o.code || "", shiftKey: !!o.shift, ctrlKey: false, metaKey: false, altKey: false,
               defaultPrevented: false, target, composedPath: () => [target], preventDefault(){ this.defaultPrevented = true; }, stopPropagation(){} };
  for (const fn of [...(docL.keydown || [])]) fn(ev);
  return ev;
}
const winL = {};
globalThis.addEventListener = (t, fn) => { (winL[t] ||= []).push(fn); };
globalThis.removeEventListener = (t, fn) => { winL[t] = (winL[t] || []).filter(f => f !== fn); };
installStubGL();

const LA = await import(pathToFileURL(join(WWW, "views", "live_aboard.js")).href);
const P_ = await import(pathToFileURL(join(WWW, "views", "live_aboard_pieces.js")).href);
const FURN = await import(pathToFileURL(join(WWW, "views", "live_aboard_furniture.js")).href).catch(() => null);
const LIB = await import(pathToFileURL(join(WWW, "views", "live_aboard_library.js")).href).catch(() => null);

const failures = [];
const cases = {};
const payloads = [];
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => {
  try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; }
};
const clone = (x) => JSON.parse(JSON.stringify(x));
const settle = async (rounds = 12) => { await shim.flush(rounds); await new Promise(r => globalThis._realSetTimeout(r, 0)); };
const near = (a, b, eps = 1e-6) => Math.abs(a - b) <= eps;

// ── the house, the 3D file, the server ──────────────────────────────────────
// Basement (Rec) under Main (Living and Den, their wall at x = 4.55), Upper
// (Loft) over Living. Ceilings: 2.8 m floor to floor less the slab.
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = {
  floors: [{ id: "basement", name: "Basement" }, { id: "main", name: "Main" }, { id: "upper", name: "Upper" }],
  room_geometry_m: { Rec: rect("basement", 0, 0, 10, 8), Living: rect("main", 0, 0, 4.5, 8), Den: rect("main", 4.6, 0, 10, 8),
                     Loft: rect("upper", 0, 0, 4.5, 8) },
  light_positions_m: {},
};
const CEIL = 2.8 - 0.15;
const server = { file: { schema: 1, pieces: {}, openings: {}, lights: {}, devices: {}, figures: {} }, calls: 0, loads: 0 };
const editFn = async (changes) => {
  server.calls++;
  payloads.push(clone(changes));
  const next = clone(server.file);
  for (const [sec, entries] of Object.entries(changes)) for (const [k, v] of Object.entries(entries)) {
    if (v === null) delete next[sec][k]; else next[sec][k] = clone(v);
  }
  server.file = next;
  return { data: clone(next), counts: {} };
};
const ws = [], tops = [];
// What the flows read through the host: Home Assistant's states, the house,
// the saved 3D file, and an Import preview (one wall cabinet, high on its wall).
const PREVIEW = { levels: [], openings: {},
  pieces: { fur_0000c0de: { id: "fur_0000c0de", recipe: { kind: "other", width_m: 0.8, depth_m: 0.35, height_m: 0.7 }, label: "Wall cabinet",
                            x_m: 7, y_m: 2, z_m: 2.3, rotation: 0 } },
  report: { pieces: { fur_0000c0de: { name: "Wall cabinet", level_id: null } }, openings: {}, skipped: [], warnings: [] } };
const callWS = async (msg) => {
  ws.push(clone(msg));
  if (msg.type === "config/entity_registry/get") return { id: "0123456789abcdef0123456789abcdef" };
  if (msg.type === "get_states") return Object.values(clone(states));
  if (msg.type === "padspan_ha/model_get") return clone(MODEL);
  if (msg.type === "padspan_ha/house3d_get") return { data: clone(server.file), writable: true, counts: {} };
  if (msg.type === "padspan_ha/house3d_import_preview") return clone(PREVIEW);
  return {};
};
const states = { "media_player.lounge_tv": { entity_id: "media_player.lounge_tv", state: "off", attributes: { friendly_name: "Lounge TV" } },
                 "light.den": { entity_id: "light.den", state: "on", attributes: { friendly_name: "Den light" } },
                 "sensor.den_temp": { entity_id: "sensor.den_temp", state: "21", attributes: { friendly_name: "Den temperature" } },
                 "person.alice": { entity_id: "person.alice", state: "home", attributes: { friendly_name: "Alice" } },
                 "sensor.washer_power": { entity_id: "sensor.washer_power", state: "350", attributes: { friendly_name: "Washer power", unit_of_measurement: "W" } },
                 "binary_sensor.washer_running": { entity_id: "binary_sensor.washer_running", state: "on", attributes: { friendly_name: "Washer running" } } };
// A file picked in the page, read as the browser would (Import).
globalThis.FileReader = class {
  readAsDataURL(f){ Promise.resolve().then(() => { this.result = `data:application/octet-stream;base64,${f._b64}`; if (this.onload) this.onload(); }); }
};

// ── the view, as Mapping → Furnish mounts it ────────────────────────────────
const slot = LA.liveAboardSlot("furnish-harness");
let topIds = null;                               // the host's floor chips (null: every floor)
let over = {};                                   // the card's data on another screen (furnish: null is Mapping → Atlas)
let SCAN = null;                                 // a scanned plan's furniture, beside the file (house3d_get's scan_pieces)
let ROBOT = null, ROBOT_MAP = null;              // the robot vacuum map's furniture and picture (house3d_get's robot_pieces, robot_map)
const SENT_F = [];                               // the report words Furnish sent
const P = () => ({ ...P0(), ...over });
const P0 = () => ({ model: MODEL, floors: MODEL.floors, lightsByEid: {}, hidden: new Set(), topFloorIds: topIds, quality: "low",
  telemetry: (n) => { SENT_F.push(n); }, states, config: {}, bearing: 0, saveNorth: null, useApi: () => null, haStartedMs: 0,
  load: async () => { server.loads++; return { data: clone(server.file), ...(SCAN ? { scan_pieces: clone(SCAN) } : {}),
                      ...(ROBOT ? { robot_pieces: clone(ROBOT), robot_map: clone(ROBOT_MAP) } : {}) }; }, edit: editFn,
  furnish: { callWS, toast: () => {}, settings: { atlas_3d_enabled: true }, entities: {} },
  setTopFloor: (fid) => { tops.push(fid); topIds = new Set([fid]); poll(); } });
function poll(){
  const card = document.createElement("div"), stage = document.createElement("div");
  card.appendChild(stage);
  document.body.replaceChildren(card);
  return slot.attach(stage, P());
}
const st = () => slot._state();
const ed = () => st().edit;
const fur = () => ed().furnish;
const root = () => slot.element;
const canvas = () => st().canvas;
const draftPieces = () => (ed().draft || {}).pieces || {};
const buttonsIn = (cls) => (cls ? root().querySelectorAll("." + cls)[0] : root()).querySelectorAll("button");
const button = (label, cls) => buttonsIn(cls).find(b => b.textContent === label) || null;
const click = (label, cls) => { const b = button(label, cls); if (!b || b.disabled) return false; b.click(); return true; };
const shown = (b) => !!b && b.style.display !== "none" && !(b.parentNode && b.parentNode.style && b.parentNode.style.display === "none");
let seq = 0;
function fire(type, x, y, o = {}){
  const ev = { type, pointerId: o.id ?? 1, pointerType: o.kind ?? "mouse", clientX: x, clientY: y, button: 0,
               buttons: type === "pointerup" || type === "pointercancel" ? 0 : 1, isPrimary: true, shiftKey: false, ctrlKey: false,
               metaKey: false, timeStamp: ++seq, target: canvas(), preventDefault(){}, stopPropagation(){} };
  for (const fn of [...(winL[type] || [])]) fn(ev);
  ev.target.dispatchEvent(ev);
  return ev;
}
function drag(a, b, o = {}, steps = 8){
  fire("pointerdown", a[0], a[1], o);
  for (let i = 1; i <= steps; i++) fire("pointermove", a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps, o);
  fire("pointerup", b[0], b[1], o);
}
const slider = (name) => root().querySelectorAll(".la3d-sheet")[0].querySelectorAll("input").find(r => r.getAttribute("aria-label") === name) || null;
function slide(name, v){
  const r = slider(name);
  if (!r) return false;
  r.value = String(v);
  r.dispatchEvent({ type: "input" });
  r.dispatchEvent({ type: "change" });
  return true;
}
const sheetText = () => root().querySelectorAll(".la3d-sheet")[0].textContent;

poll();
await settle(40);

// ── open ────────────────────────────────────────────────────────────────────
const FLOW_FILES = [["photo", "From a photo", "live_aboard_photo.js"], ["library", "Library", "live_aboard_library.js"],
                    ["import", "Import", "live_aboard_import.js"], ["people", "People & devices", "live_aboard_people.js"]];
await tryCase("open: Furnish opens at the furniture tool; Build lists the builders' kinds; a missing flow has no button", async () => {
  await settle(20);
  click("Build ▾", "la3d-tools");
  const menu = root().querySelectorAll(".la3d-furmenu")[0].querySelectorAll("button").map(b => b.textContent);
  // Grouped, furniture then devices, in the builders' order; the Box last on its own.
  const of = (g) => (FURN ? FURN.FURNITURE_KINDS.filter(k => k !== "other" && FURN.FURNITURE[k].group === g).map(k => FURN.FURNITURE[k].name) : []);
  // The starter set first (ready-made pieces), then each builder.
  const starters = FURN && Array.isArray(FURN.STARTER_SET) ? FURN.STARTER_SET.map(st => st.name) : [];
  // Then the room sets (2026-11), each furnishing the room in the view in one step.
  const sets = FURN && Array.isArray(FURN.ROOM_SETS) && P_.layoutSet ? FURN.ROOM_SETS.map(st => st.name) : [];
  // The house itself (stairs) after them, under House; the Box last.
  const want = [...starters, ...sets, ...of("furniture"), ...of("device"), ...(FURN && FURN.FURNITURE.stairs ? ["Stairs"] : []), "Box"];
  check("open: Furnish opens at the furniture tool; Build lists the builders' kinds; a missing flow has no button",
    !st().failed && ed().editing && ed().tool === "furnish" && ed().furnishOn && !shown(button("Door", "la3d-tools"))
    && JSON.stringify(menu) === JSON.stringify(want)
    // A flow shows only when its module is there (each lands from its own phase).
    && FLOW_FILES.every(([id, label, file]) => shown(button(label, "la3d-tools")) === existsSync(join(WWW, "views", file)))
    // (the flows load side by side: in whatever order they arrive)
    && fur().flows && JSON.stringify([...fur().flows].sort()) === JSON.stringify(FLOW_FILES.filter(f => existsSync(join(WWW, "views", f[2]))).map(f => f[0]).sort())
    && st().furnish === true && st().split === "3d",
    { edit: { editing: ed().editing, tool: ed().tool }, menu, want, flows: fur().flows, split: st().split });
});

// ── the starter set ─────────────────────────────────────────────────────────
// 2026-10-04: "try to recreate what I saw in the preview as a starter
// set"; the first two are the preview's sofa and bed. Each places like any
// piece, with its ready-made recipe, and Undo takes it away again.
await tryCase("starters: the preview's sofa and bed lead the starter set, and each places with its recipe", async () => {
  if (!FURN || !Array.isArray(FURN.STARTER_SET)) { check("starters: the preview's sofa and bed lead the starter set, and each places with its recipe", false, "no STARTER_SET"); return; }
  const [sofaS, bedS] = FURN.STARTER_SET;
  const preview = sofaS.recipe.kind === "sofa" && sofaS.recipe.params.arms === "rolled" && sofaS.recipe.params.seats === 3
    && bedS.recipe.kind === "bed" && bedS.recipe.params.headboard === "slatted" && bedS.recipe.params.footboard === true
    && bedS.recipe.params.size === "queen" && bedS.recipe.width_m === 1.7 && bedS.recipe.depth_m === 2.29 && bedS.recipe.height_m === 1.3;
  const placed = [];
  for (const st of FURN.STARTER_SET) {
    click("Build ▾", "la3d-tools");
    click(st.name, "la3d-furmenu");
    await settle();
    const p = draftPieces()[fur().sel] || {};
    placed.push({ name: st.name, same: JSON.stringify(p.recipe) === JSON.stringify(st.recipe), floor: p.floor_id });
    click("Undo", "la3d-tools"); await settle();
  }
  check("starters: the preview's sofa and bed lead the starter set, and each places with its recipe",
    preview && placed.length === FURN.STARTER_SET.length && placed.every(x => x.same && x.floor) && !ed().dirty,
    { preview, placed: placed.filter(x => !x.same || !x.floor), dirty: ed().dirty });
});

// ── add ─────────────────────────────────────────────────────────────────────
let sofa = null;
await tryCase("add: on the top floor showing, in the room under the view's centre, on the floor, picked, facing into the room", async () => {
  topIds = new Set(["main"]); poll(); await settle();
  slot._look(0.8, 0.9, [2.2, 0, 4], 18);             // looking at Living
  click("Build ▾", "la3d-tools");
  click(FURN ? "Sofa" : "Box", "la3d-furmenu");
  await settle();
  sofa = fur().sel;
  const p = draftPieces()[sofa] || {};
  const facing = P_.frontOf(p.rotation);
  check("add: on the top floor showing, in the room under the view's centre, on the floor, picked, facing into the room",
    P_.PIECE_ID.test(String(sofa)) && p.floor_id === "main" && p.z_m === 0 && near(p.x_m, 2.2, 1e-3) && near(p.y_m, 4, 1e-3)
    && Math.abs(facing[0]) + Math.abs(facing[1]) > 0.99 && ed().dirty && st().pieces.some(d => d.id === sofa && d.floor === "main"),
    { sofa, p, drawn: st().pieces });
});

// ── room sets ───────────────────────────────────────────────────────────────
// Item 28 (2026-11): one tap furnishes the room in the view along its
// walls: every piece in that room on its floor, none in another or in the
// sofa already there, the last one picked; one Undo takes the whole set away.
await tryCase("sets: a room set furnishes the room in the view along its walls, in one step that one Undo takes back", async () => {
  const name = "sets: a room set furnishes the room in the view along its walls, in one step that one Undo takes back";
  if (!FURN || !Array.isArray(FURN.ROOM_SETS)) { check(name, false, "no ROOM_SETS"); return; }
  const before = clone(draftPieces()), ids0 = new Set(Object.keys(before));
  const kept = [], sent0 = SENT_F.length;
  for (const set of FURN.ROOM_SETS) {
    click("Build ▾", "la3d-tools");
    click(set.name, "la3d-furmenu");
    await settle();
    const all = draftPieces(), added = Object.values(all).filter(q => !ids0.has(q.id));
    const boxes = added.map(q => P_.boxOf(q));
    const inLiving = boxes.every(b => P_.cornersOf(b).every(([x, y]) => x >= -1e-6 && x <= 4.5 + 1e-6 && y >= -1e-6 && y <= 8 + 1e-6));
    const flat = (b) => b.z1 - b.z0 <= P_.FLAT_M + 1e-9;
    const solid = [...boxes, P_.boxOf(all[sofa])].filter(b => !flat(b));
    const clash = solid.some((b, i) => solid.some((o, j) => j > i && P_.boxesOverlap(b, o) && Math.min(b.z1, o.z1) - Math.max(b.z0, o.z0) > P_.TOL_M));
    const one = added.length >= 3 && added.every(q => q.floor_id === "main" && P_.PIECE_ID.test(q.id)) && added.some(q => q.id === fur().sel);
    kept.push({ set: set.id, n: added.length, inLiving, clash, one });
    click("Undo", "la3d-tools");
    await settle();
    kept[kept.length - 1].undone = JSON.stringify(draftPieces()) === JSON.stringify(before);
  }
  // The opt-in report: one word per set placed, never which set or where.
  const sets = SENT_F.slice(sent0);
  check(name, kept.length === FURN.ROOM_SETS.length && kept.every(k => k.one && k.inLiving && !k.clash && k.undone)
    && sets.length === FURN.ROOM_SETS.length && sets.every(n => n === "house3d_room_set"), { kept, sets });
});

// ── drag ────────────────────────────────────────────────────────────────────
await tryCase("drag: across its floor at its height; its back snaps flush to the wall; one Undo takes the drag back", async () => {
  const before = clone(draftPieces()[sofa]);
  const a = slot._wherePiece(sofa, 0.05), b = slot._whereOf("main", 2.2, 0.62, 0.05);   // near Living's back wall (y = 0)
  drag(a, b);
  await settle();
  const p = draftPieces()[sofa], s = P_.sizeOf(p.recipe), last = fur().lastDrag;
  const backGap = p.y_m - s.d / 2;                                                        // the wall's inner face is near y = 0
  const ok1 = last && last.snapped && p.rotation === 0 && backGap > -0.02 && backGap < 0.12 && p.z_m === 0;
  click("Undo", "la3d-tools");
  await settle();
  const back = draftPieces()[sofa];
  check("drag: across its floor at its height; its back snaps flush to the wall; one Undo takes the drag back",
    ok1 && back.x_m === before.x_m && back.y_m === before.y_m && back.rotation === before.rotation,
    { p, last, backGap, back, before });
  click("Redo", "la3d-tools");
  await settle();
});

// ── turn ────────────────────────────────────────────────────────────────────
await tryCase("turn: ⟲ / ⟳ in 15° steps", async () => {
  const r0 = draftPieces()[sofa].rotation;
  click("⟳ 15°", "la3d-sheet"); await settle();
  const r1 = draftPieces()[sofa].rotation;
  click("⟲ 15°", "la3d-sheet"); click("⟲ 15°", "la3d-sheet"); await settle();
  const r2 = draftPieces()[sofa].rotation;
  check("turn: ⟲ / ⟳ in 15° steps", r1 === P_.turned(r0, 1) && r2 === P_.turned(P_.turned(r1, -1), -1) && r1 % 15 === 0, [r0, r1, r2]);
});

// ── floor ───────────────────────────────────────────────────────────────────
await tryCase("floor: ▲ to the floor above at the same x/y and the view follows; ▼ back; off at the ends", async () => {
  const p0 = clone(draftPieces()[sofa]);
  slide("Height in room", 1.2); await settle();
  click("Floor ▲", "la3d-sheet"); await settle(20);
  const up = clone(draftPieces()[sofa]), topUp = st().topElev, upLabel = sheetText();
  const offUp = button("Floor ▲", "la3d-sheet").disabled;
  click("Floor ▼", "la3d-sheet"); await settle(20);
  const down = clone(draftPieces()[sofa]);
  click("Floor ▼", "la3d-sheet"); await settle(20);
  const base = clone(draftPieces()[sofa]), offDown = button("Floor ▼", "la3d-sheet").disabled;
  click("Floor ▲", "la3d-sheet"); await settle(20);
  check("floor: ▲ to the floor above at the same x/y and the view follows; ▼ back; off at the ends",
    up.floor_id === "upper" && up.x_m === p0.x_m && up.y_m === p0.y_m && up.z_m === 1.2 && near(topUp, 5.6, 1e-6) && /On Upper/.test(upLabel)
    && offUp && down.floor_id === "main" && base.floor_id === "basement" && offDown
    && JSON.stringify(tops) === JSON.stringify(["upper", "main", "basement", "main"]) && draftPieces()[sofa].floor_id === "main",
    { up, down, base, topUp, tops, offUp, offDown });
});

// ── height ──────────────────────────────────────────────────────────────────
await tryCase("height: 0 up to the ceiling less its height, in 0.01 m steps, drawn as it moves; On the floor puts it back", async () => {
  const h = P_.sizeOf(draftPieces()[sofa].recipe).h, r = slider("Height in room");
  const max = Number(r.max), step = Number(r.step);
  slide("Height in room", 0.73); await settle();
  const z1 = draftPieces()[sofa].z_m, drawn = st().pieces.find(d => d.id === sofa);
  slide("Height in room", 99); await settle();
  const z2 = draftPieces()[sofa].z_m;
  click("On the floor", "la3d-sheet"); await settle();
  const z3 = draftPieces()[sofa].z_m;
  check("height: 0 up to the ceiling less its height, in 0.01 m steps, drawn as it moves; On the floor puts it back",
    near(max, P_.zMax(CEIL, h), 1e-9) && step === 0.01 && z1 === 0.73 && drawn && near(drawn.at[1], 2.8 + 0.73, 1e-3)
    && z2 === P_.zMax(CEIL, h) && z3 === 0 && /\d\.\d\d m/.test(sheetText()), { max, step, z1, z2, z3, drawn });
});

// ── copy ────────────────────────────────────────────────────────────────────
await tryCase("copy: Duplicate makes a new piece beside it, not linked; Delete takes it out; each one Undo", async () => {
  const n0 = Object.keys(draftPieces()).length;
  click("Duplicate", "la3d-sheet"); await settle();
  const twin = fur().sel, t = draftPieces()[twin], o = draftPieces()[sofa];
  const dup = twin !== sofa && t && t.recipe.kind === o.recipe.kind && near(t.x_m, o.x_m + 0.3, 1e-3) && t.entity_id === null;
  click("Delete", "la3d-sheet"); await settle();
  const gone = !draftPieces()[twin] && fur().sel === null && Object.keys(draftPieces()).length === n0;
  click("Undo", "la3d-tools"); await settle();
  const back = !!draftPieces()[twin];
  click("Undo", "la3d-tools"); await settle();
  check("copy: Duplicate makes a new piece beside it, not linked; Delete takes it out; each one Undo",
    dup && gone && back && !draftPieces()[twin] && Object.keys(draftPieces()).length === n0, { dup, gone, back });
  slot._furnish().select(sofa); await settle();
});

// ── device ──────────────────────────────────────────────────────────────────
await tryCase("device: This is a device… links an entity with its registry id, shows linked; Unlink", async () => {
  click("This is a device…", "la3d-sheet"); await settle();
  const list = root().querySelectorAll(".la3d-ents")[0].querySelectorAll("button").map(b => b.textContent);
  const tv = root().querySelectorAll(".la3d-ents")[0].querySelectorAll("button").find(b => /Lounge TV/.test(b.textContent));
  tv.click(); await settle(20);
  const p = draftPieces()[sofa];
  const badge = root().querySelectorAll(".la3d-badge").some(n => n.textContent === "linked");
  const text = root().querySelectorAll(".la3d-sub").map(n => n.textContent).join(" | ") + (badge ? " | linked" : "");
  click("Unlink", "la3d-sheet"); await settle();
  const q = draftPieces()[sofa];
  check("device: This is a device… links an entity with its registry id, shows linked; Unlink",
    list.length === 2 && !list.some(t => /temperature/i.test(t)) && p.entity_id === "media_player.lounge_tv"
    && p.entity_reg_id === "0123456789abcdef0123456789abcdef" && /linked/.test(text) && /This is Lounge TV/.test(text)
    && ws.some(m => m.type === "config/entity_registry/get" && m.entity_id === "media_player.lounge_tv")
    && q.entity_id === null && q.entity_reg_id === null, { text, q: { entity_id: q.entity_id, entity_reg_id: q.entity_reg_id }, list, ws });
  click("This is a device…", "la3d-sheet"); await settle();
  root().querySelectorAll(".la3d-ents")[0].querySelectorAll("button").find(b => /Den light/.test(b.textContent)).click();
  await settle(20);
});

// ── fit ─────────────────────────────────────────────────────────────────────
await tryCase("fit: a piece in another is a warning on its panel and an amber outline, never a block", async () => {
  const id = slot._furnish().build("box");
  await settle();
  const p = draftPieces()[id], s = draftPieces()[sofa];
  const a = slot._wherePiece(id, 0.05), b = slot._whereOf("main", s.x_m + 0.2, s.y_m, 0.05);
  drag(a, b);
  await settle();
  const warn = root().querySelectorAll(".la3d-warn")[0];
  const hintThen = ed().hint;
  // Raised clear of it (onto it, as a lamp onto a table): the warning goes, and the hint says so.
  slide("Height in room", Math.round((P_.sizeOf(s.recipe).h + 0.01) * 100) / 100); await settle();
  const after = { checks: fur().checks, hint: ed().hint, warn: root().querySelectorAll(".la3d-warn").length };
  check("fit: a piece in another is a warning on its panel and an amber outline, never a block; raised clear, it goes",
    !!p && after.checks.length === 0 && /overlaps the/i.test(hintThen) && warn && /overlaps the/i.test(warn.textContent)
    && after.hint === "It fits here now." && after.warn === 0 && draftPieces()[id].x_m !== p.x_m, { hintThen, after, warn: warn && warn.textContent });
  click("Delete", "la3d-sheet"); await settle();
  slot._furnish().select(sofa); await settle();
});

// ── save ────────────────────────────────────────────────────────────────────
await tryCase("save: one call with the whole draft, every piece whole; the file is then the saved one", async () => {
  const n = server.calls, draft = clone(draftPieces());
  click("Save", "la3d-tools");
  await settle(30);
  const sent = payloads[payloads.length - 1] || {};
  check("save: one call with the whole draft, every piece whole; the file is then the saved one",
    server.calls === n + 1 && JSON.stringify(Object.keys(sent)) === '["pieces"]' && Object.keys(sent.pieces).length === Object.keys(draft).length
    && Object.values(sent.pieces).every(v => v && v.recipe && typeof v.floor_id === "string") && !ed().dirty
    && JSON.stringify(server.file.pieces[sofa]) === JSON.stringify(draftPieces()[sofa]) && server.file.pieces[sofa].entity_id === "light.den",
    { calls: server.calls, keys: Object.keys(sent), dirty: ed().dirty });
});

// ── survive ─────────────────────────────────────────────────────────────────
await tryCase("survive: card rebuilds mid-edit keep the draft, the pick and the camera", async () => {
  click("⟳ 15°", "la3d-sheet"); await settle();
  slot._look(1.3, 0.7, [3, 0, 3], 15);
  const before = { draft: clone(ed().draft), sel: fur().sel, cam: clone(st().cam), dirty: ed().dirty };
  for (let i = 0; i < 3; i++) { poll(); await settle(); }
  const after = { draft: clone(ed().draft), sel: fur().sel, cam: clone(st().cam), dirty: ed().dirty };
  check("survive: card rebuilds mid-edit keep the draft, the pick and the camera",
    before.dirty && JSON.stringify(before) === JSON.stringify(after) && ed().editing && ed().tool === "furnish", { before, after });
});

// A washer tells whether it runs through a sensor (its power, a running
// state): "This is a device…" offers those for it, and not for a sofa.
await tryCase("device: a washer can be linked to the sensor that says it runs", async () => {
  if (!FURN) { check("device: a washer can be linked to the sensor that says it runs", true); return; }
  click("Build ▾", "la3d-tools");
  click("Washer", "la3d-furmenu");
  await settle();
  const washer = fur().sel;
  click("This is a device…", "la3d-sheet"); await settle();
  const list = root().querySelectorAll(".la3d-ents")[0].querySelectorAll("button").map(b => b.textContent);
  click("Cancel", "la3d-sheet"); await settle();
  click("Undo", "la3d-tools"); await settle();
  check("device: a washer can be linked to the sensor that says it runs",
    draftPieces()[washer] === undefined && list.some(t => /Washer power/.test(t)) && list.some(t => /Washer running/.test(t)),
    { washer, list });
});

// With every floor showing, the sofa in Living is under the Loft's floor: a
// press there is on the Loft, not on the sofa, and a drag pans.
await tryCase("drag: a piece hidden under the floor above is not picked; a press there pans", async () => {
  const press = (a) => { fire("pointerdown", a[0], a[1]); fire("pointerup", a[0], a[1]); };
  slot._furnish().select(null); await settle();
  topIds = new Set(["main"]); poll(); await settle();
  slot._look(0.8, 0.3, [2.2, 0, 4], 18);              // steeply down: the Loft is between the eye and the sofa
  const a = slot._wherePiece(sofa, 0.05);
  press(a); await settle();
  const seen = fur().sel;
  slot._furnish().select(null); await settle();
  topIds = null; poll(); await settle();
  slot._look(0.8, 0.3, [2.2, 0, 4], 18);
  const before = clone(draftPieces()[sofa]), b = slot._wherePiece(sofa, 0.05);
  press(b); await settle();
  const hidden = fur().sel;
  drag(b, [b[0] + 60, b[1] + 40]); await settle();
  const after = clone(draftPieces()[sofa]);
  topIds = new Set(["main"]); poll(); await settle();
  slot._furnish().select(sofa); await settle();
  check("drag: a piece hidden under the floor above is not picked; a press there pans",
    seen === sofa && hidden !== sofa && after.x_m === before.x_m && after.y_m === before.y_m,
    { seen, hidden, a, b, before: [before.x_m, before.y_m], after: [after.x_m, after.y_m] });
});

// Main and Garage on one storey share a height: Build puts a piece on the
// one under the view's centre, and Floor ▲/▼ reach both.
await tryCase("add: with two floors at the same height, on the one under the view's centre; ▲/▼ reach both", async () => {
  MODEL.floors.splice(2, 0, { id: "garage", name: "Garage", base_elevation_m: 2.8 });
  MODEL.room_geometry_m.Garage = rect("garage", 10.2, 0, 15, 8);
  topIds = new Set(["main"]); poll(); await settle(20);
  slot._look(0.8, 0.9, [12.6, 0, 4], 18);             // looking at the garage
  click("Build ▾", "la3d-tools");
  click(FURN ? "Sofa" : "Box", "la3d-furmenu");
  await settle();
  const id = fur().sel, p = clone(draftPieces()[id] || {});
  const steps = [];
  for (const b of ["Floor ▲", "Floor ▼", "Floor ▲"]) { click(b, "la3d-sheet"); await settle(20); steps.push(draftPieces()[id].floor_id); }
  const text = sheetText(), hint = ed().hint;
  for (let i = 0; i < 4; i++) { click("Undo", "la3d-tools"); await settle(); }
  const gone = !draftPieces()[id];
  MODEL.floors.splice(2, 1);
  delete MODEL.room_geometry_m.Garage;
  topIds = new Set(["main"]); poll(); await settle(20);
  slot._furnish().select(sofa); await settle();
  check("add: with two floors at the same height, on the one under the view's centre; ▲/▼ reach both",
    p.floor_id === "garage" && near(p.x_m, 12.6, 1e-3) && near(p.y_m, 4, 1e-3) && JSON.stringify(steps) === '["upper","main","garage"]'
    && /On Garage/.test(text) && hint === "Moved to Garage." && gone, { p: { floor_id: p.floor_id, x_m: p.x_m, y_m: p.y_m }, steps, text, hint, gone });
});


// ── share ───────────────────────────────────────────────────────────────────
const LIVE = !!(LIB && LIB.LIBRARY_SERVER_LIVE);
await tryCase("share: a piece's panel offers Share only while the shared library's server is live", async () => {
  slot._furnish().select(sofa); await settle();
  check("share: a piece's panel offers Share only while the shared library's server is live",
    !!button("Duplicate", "la3d-sheet") && !!button("Share…", "la3d-sheet") === LIVE, { LIVE, buttons: buttonsIn("la3d-sheet").map(b => b.textContent) });
});

// ── the flows, in Furnish's own box ─────────────────────────────────────────
const flowBox = () => root().querySelectorAll(".la3d-flow")[0] || null;
const flowBody = () => { const b = flowBox(); return b ? b.children[0].children[1] : null; };
const inFlow = (label) => { const b = flowBox(); return b ? b._all().find(n => n.localName === "button" && n.textContent.startsWith(label)) || null : null; };
async function openFlowNamed(label){ click(label, "la3d-tools"); await settle(30); return flowBody(); }
async function closeX(){
  const b = flowBox(), x = b ? b.children[0].children[0].querySelectorAll("button").find(n => n.textContent === "✕") : null;
  if (x) x.click();
  await settle(20);
}
await tryCase("flowcss: From a photo and People & devices draw with their own styles in Furnish's box, none in the page's head, and their boxes are not Furnish's", async () => {
  const head0 = document.head.children.length, seen = {};
  for (const label of ["From a photo", "People & devices"]) {
    const body = await openFlowNamed(label);
    const top = body ? body.children.find(c => c.localName !== "style") : null;
    seen[label] = { open: !!top, styles: flowBox() ? flowBox()._all().filter(n => n.localName === "style").length : 0,
                    cls: top ? top.className : null, head: document.head.children.length - head0 };
    await closeX();
  }
  check("flowcss: From a photo and People & devices draw with their own styles in Furnish's box, none in the page's head, and their boxes are not Furnish's",
    Object.values(seen).every(v => v.open && v.styles >= 1 && v.head === 0 && !String(v.cls).split(/\s+/).includes("la3d-flow")), seen);
});
await tryCase("flowclose: × and leaving Furnish end a flow, so it lets go of what it holds", async () => {
  const res = {};
  for (const label of ["Library", "People & devices"]) {
    const body = await openFlowNamed(label);
    const had = !!body && body.children.length > 0;
    await closeX();
    res[label] = { had, left: body ? body.children.length : -1, box: !!flowBox() };
  }
  // Mapping → Atlas with the Library open: it ends too.
  const body = await openFlowNamed("Library");
  over = { furnish: null }; poll(); await settle(20);
  res.leave = { had: !!body, left: body ? body.children.length : -1, box: !!flowBox() };
  over = {}; poll(); await settle(20);
  check("flowclose: × and leaving Furnish end a flow, so it lets go of what it holds",
    ["Library", "People & devices"].every(k => res[k].had && res[k].left === 0 && !res[k].box) && res.leave.had && res.leave.left === 0 && !res.leave.box, res);
});

// ── the flows start from the draft ─────────────────────────────────────────
await tryCase("draft: People & devices starts from Furnish's draft: a figure made and not yet saved is there, with Remove", async () => {
  const aliceRow = () => (flowBox() ? flowBox()._all().find(n => n.className === "item" && /Alice/.test(n.textContent)) : null) || null;
  await openFlowNamed("People & devices");
  const r0 = aliceRow();
  const byHand = r0 ? r0.querySelectorAll("button").find(b => b.textContent === "By hand") : null;
  if (byHand) byHand.click();
  await settle(30);
  if (inFlow("Keep")) inFlow("Keep").click();
  await settle(20);
  if (inFlow("Done")) inFlow("Done").click();
  await settle(20);
  const inDraft = !!((ed().draft || {}).figures || {})["person.alice"];
  await openFlowNamed("People & devices");
  const row = aliceRow(), said = row ? row.textContent : "";
  const remove = !!row && row.querySelectorAll("button").some(b => b.textContent === "Remove");
  if (inFlow("Cancel")) inFlow("Cancel").click();
  await settle(20);
  check("draft: People & devices starts from Furnish's draft: a figure made and not yet saved is there, with Remove",
    inDraft && /Figure made by hand/.test(said) && remove && !(server.file.figures || {})["person.alice"], { inDraft, said, remove });
});
await tryCase("import: Import fits to Furnish's draft (it never reads the saved file), and what comes in sits under its floor's ceiling", async () => {
  const n0 = ws.length;
  await openFlowNamed("Import");
  const input = flowBox() ? flowBox()._all().find(n => n.localName === "input" && n.getAttribute("accept") === ".sh3d") : null;
  if (input) { input.files = [{ name: "cabinet.sh3d", size: 8, _b64: "UEsDBA==" }]; input.dispatchEvent({ type: "change", target: input }); }
  await settle(30);
  if (inFlow("Add 1")) inFlow("Add 1").click();
  await settle(30);
  const id = fur().sel, p = draftPieces()[id] || {}, h = P_.sizeOf(p.recipe || {}).h, top = P_.zMax(CEIL, h);
  const reads = ws.slice(n0).map(m => m.type);
  check("import: Import fits to Furnish's draft (it never reads the saved file)",
    reads.includes("padspan_ha/house3d_import_preview") && !reads.includes("padspan_ha/house3d_get"), reads);
  check("import: what comes in sits under its floor's ceiling",
    p.origin === "import" && p.floor_id === "main" && near(p.z_m, top, 1e-6) && p.z_m < 2.3, { z: p.z_m, floor: p.floor_id, h, top });
  if (p.origin === "import") { click("Delete", "la3d-sheet"); await settle(); }
});

// ── Build with the plan alone ───────────────────────────────────────────────
await tryCase("planbuild: Build with only the plan showing puts the piece in the middle of the plan, where it was moved to", async () => {
  slot._look(0.8, 0.9, [2.2, 0, 4], 18);              // the 3D view (hidden next) looks at Living
  click("Plan"); await settle(20);
  const split = st().split;
  const a = slot._whereOf("main", 7.5, 4, 0.05, true), b = slot._whereOf("main", 5, 4, 0.05, true);
  drag(a, b); await settle(20);
  const plan = st().plan;
  click("Build ▾", "la3d-tools");
  click("Box", "la3d-furmenu");
  await settle();
  const p = draftPieces()[fur().sel] || {};
  check("planbuild: Build with only the plan showing puts the piece in the middle of the plan, where it was moved to",
    split === "plan" && plan.cx > 4.7 && near(p.x_m, plan.cx, 0.02) && near(p.y_m, plan.cy, 0.02), { split, plan, at: [p.x_m, p.y_m] });
  if (p.id) { click("Delete", "la3d-sheet"); await settle(); }
  click("3D"); await settle(20);
});

// ── leaving Furnish ─────────────────────────────────────────────────────────
await tryCase("leave: Furnish left with nothing unsaved ends Edit; back in Furnish the Build bar is there again; unsaved work stays", async () => {
  click("Save", "la3d-tools"); await settle(30);
  const clean = ed().editing && !ed().dirty;
  // Mapping → Atlas with Live Aboard picked: Edit does not come along.
  over = { furnish: null }; poll(); await settle(20);
  const atlas = { editing: ed().editing, tool: ed().tool };
  over = {}; poll(); await settle(20);
  const back1 = { editing: ed().editing, tool: ed().tool, build: shown(button("Build ▾", "la3d-tools")) };
  // Mapping → Atlas with Map picked, then Furnish again.
  slot.detach(); await settle(10);
  poll(); await settle(20);
  const back2 = { editing: ed().editing, tool: ed().tool, build: shown(button("Build ▾", "la3d-tools")) };
  // With unsaved work, Edit and the work stay for Save, as before.
  slot._furnish().select(sofa); click("⟳ 15°", "la3d-sheet"); await settle();
  over = { furnish: null }; poll(); await settle(20);
  const dirtyAtlas = { editing: ed().editing, dirty: ed().dirty };
  over = {}; poll(); await settle(20);
  const back3 = { editing: ed().editing, tool: ed().tool, dirty: ed().dirty };
  click("Save", "la3d-tools"); await settle(30);
  check("leave: Furnish left with nothing unsaved ends Edit; back in Furnish the Build bar is there again; unsaved work stays",
    clean && !atlas.editing && back1.editing && back1.tool === "furnish" && back1.build && back2.editing && back2.tool === "furnish" && back2.build
    && dirtyAtlas.editing && dirtyAtlas.dirty && back3.editing && back3.tool === "furnish" && back3.dirty && !ed().dirty,
    { clean, atlas, back1, back2, dirtyAtlas, back3 });
});

// ── Settings → Remove all furniture ─────────────────────────────────────────
// What settings.js sends once house3d_clear has removed every piece.
const FILE_CHANGED = "padspan-ha-house3d-changed";
function removeAll(){
  server.file = { ...clone(server.file), pieces: {} };
  for (const fn of [...(winL[FILE_CHANGED] || [])]) fn({ type: FILE_CHANGED });
}
await tryCase("cleared: Remove all furniture reaches an open view: its pieces go, and a removed one is never saved back", async () => {
  const had = Object.keys(server.file.pieces).length;
  removeAll(); await settle(30);
  const a = { drawn: st().pieces.length, draft: Object.keys(draftPieces()).length, dirty: ed().dirty, editing: ed().editing };
  // With unsaved work: the removed pieces leave the draft, Undo too; what was added since stays.
  const kept = slot._furnish().build("box"); await settle();
  click("Save", "la3d-tools"); await settle(30);
  const fresh = slot._furnish().build("box"); await settle();
  slot._furnish().select(kept); click("⟳ 15°", "la3d-sheet"); await settle();
  removeAll(); await settle(30);
  const b = { draft: Object.keys(draftPieces()).sort(), dirty: ed().dirty };
  const seen = [];
  for (let i = 0; i < 6 && ed().canUndo; i++) { click("Undo", "la3d-tools"); await settle(); seen.push(...Object.keys(draftPieces())); }
  for (let i = 0; i < 6 && ed().canRedo; i++) { click("Redo", "la3d-tools"); await settle(); seen.push(...Object.keys(draftPieces())); }
  const n = payloads.length;
  click("Save", "la3d-tools"); await settle(30);
  const sent = payloads.slice(n).map(c => Object.keys(c.pieces || {})).flat();
  check("cleared: Remove all furniture reaches an open view: its pieces go, and a removed one is never saved back",
    had > 0 && a.drawn === 0 && a.draft === 0 && !a.dirty && a.editing
    && JSON.stringify(b.draft) === JSON.stringify([fresh]) && b.dirty && !seen.includes(kept)
    && !sent.includes(kept) && !server.file.pieces[kept] && !!server.file.pieces[fresh],
    { had, a, b, kept, fresh, seen, sent });
});

// ── another device saved the house (house_rev.py, views/house_live.js) ──────
// The page's watch, fed as the page's subscription feeds it; its window events reach the view as the page's do.
const HL = await import(pathToFileURL(join(WWW, "views", "house_live.js")).href);
globalThis.dispatchEvent = (ev) => { for (const fn of [...(winL[ev.type] || [])]) fn(ev); return true; };
const chairFrom = (id, x) => ({ id, recipe: { kind: "other", width_m: 0.5, depth_m: 0.5, height_m: 0.9 }, origin: "import", label: "Scanned chair",
                                floor_id: "main", x_m: x, y_m: 6, z_m: 0, rotation: 0 });
const savedElsewhere = (piece) => { server.file = { ...clone(server.file), pieces: { ...clone(server.file.pieces), [piece.id]: piece } }; };
await tryCase("house: another device's save reaches the open view: read again and drawn; unsaved work stays; the same revision reads nothing", async () => {
  HL.sawPush({ rev: "f00d0001-0" });                                  // what the page opened with
  const l0 = server.loads;
  HL.sawPush({ rev: "f00d0001-0" }); await settle(30);
  const same = server.loads - l0;
  // Nothing unsaved: the iPhone app's scan furniture, saved into the 3D house, is read and drawn.
  const a = chairFrom("fur_0000bee1", 7.5);
  savedElsewhere(a);
  HL.sawPush({ rev: "f00d0001-1" }); await settle(30);
  const clean = { loads: server.loads - l0, draft: !!draftPieces()[a.id], drawn: st().pieces.length, dirty: ed().dirty };
  // Unsaved work open: it stays, and Save keeps both.
  const mine = slot._furnish().build("box"); await settle();
  const b = chairFrom("fur_0000bee2", 8.5);
  savedElsewhere(b);
  HL.sawPush({ rev: "f00d0001-2" }); await settle(30);
  const dirty = { loads: server.loads - l0, mine: !!draftPieces()[mine], dirty: ed().dirty, editing: ed().editing };
  click("Save", "la3d-tools"); await settle(30);
  const kept = { mine: !!server.file.pieces[mine], a: !!server.file.pieces[a.id], b: !!server.file.pieces[b.id] };
  check("house: another device's save reaches the open view: read again and drawn; unsaved work stays; the same revision reads nothing",
    same === 0 && clean.loads === 1 && clean.draft && !clean.dirty && dirty.loads === 2 && dirty.mine && dirty.dirty && dirty.editing
    && kept.mine && kept.a && kept.b, { same, clean, dirty, kept });
  for (const id of [mine, a.id, b.id]) { if (draftPieces()[id]) { slot._furnish().select(id); click("Delete", "la3d-sheet"); await settle(); } }
  click("Save", "la3d-tools"); await settle(30);
});

// ── placing exactly ─────────────────────────────────────────────────────────
const typeIn = (name, v) => { const r = slider(name); if (!r) return false; r.value = String(v); r.dispatchEvent({ type: "change" }); return true; };
// A press on the bare floor of Living (the view the keys then follow), then the piece picked.
const pressOn = async (id) => { const a = slot._whereOf("main", 0.6, 7.4, 0); fire("pointerdown", a[0], a[1]); fire("pointerup", a[0], a[1]); await settle(); slot._furnish().select(id); await settle(); };
let table = null;
await tryCase("typed: X, Y, Height and Angle typed on the panel put it there exactly, each one Undo; a blank changes nothing", async () => {
  slot._look(0, 0.9, [2.2, 0, 4], 18);
  for (const id of Object.keys(draftPieces())) { slot._furnish().select(id); click("Delete", "la3d-sheet"); await settle(); }   // a clear room
  table = slot._furnish().build("table"); await settle();
  const boxes = ["X on the plan", "Y on the plan", "Height above the floor", "Angle"].map(n => !!slider(n));
  typeIn("X on the plan", 2.345); await settle();
  typeIn("Y on the plan", 4.5); await settle();
  typeIn("Angle", 37.5); await settle();
  typeIn("Height above the floor", 9); await settle();               // kept under the ceiling
  const p = clone(draftPieces()[table]);
  typeIn("X on the plan", ""); await settle();
  const blank = { x: draftPieces()[table].x_m, box: slider("X on the plan").value };
  click("Undo", "la3d-tools"); await settle();
  const undone = clone(draftPieces()[table]);
  click("Redo", "la3d-tools"); await settle();
  typeIn("Height above the floor", 0); await settle();
  check("typed: X, Y, Height and Angle typed on the panel put it there exactly, each one Undo; a blank changes nothing",
    boxes.every(Boolean) && p.x_m === 2.345 && p.y_m === 4.5 && p.rotation === 37.5 && near(p.z_m, CEIL - 0.75, 1e-9)
    && blank.x === 2.345 && blank.box === "2.345" && near(undone.z_m, 0) && undone.rotation === 37.5 && undone.x_m === 2.345
    && draftPieces()[table].z_m === 0 && sheetText().includes("Arrow keys move it 1 cm"), { boxes, p, blank, undone });
});
await tryCase("keys: arrows move it 1 cm (Shift 10 cm) the way the view is seen, [ and ] turn it 15° (Shift 1°); a run is one Undo; never while typing", async () => {
  await pressOn(table);                                               // the 3D view pressed: the keys go its way
  const r0 = fur().right, p0 = clone(draftPieces()[table]);
  const evs = [key("ArrowRight"), key("ArrowRight"), key("ArrowRight", { shift: true })];
  await settle();
  const p1 = clone(draftPieces()[table]), want = P_.arrowStep("ArrowRight", r0, 0.12);
  click("Undo", "la3d-tools"); await settle();
  const undone = clone(draftPieces()[table]);
  click("Redo", "la3d-tools"); await settle();
  key("["); await settle();
  const t1 = draftPieces()[table].rotation;
  key("]", { shift: true }); await settle();
  const t2 = draftPieces()[table].rotation;
  key("}", { shift: true, code: "BracketRight" }); await settle();
  const t3 = draftPieces()[table].rotation;
  const box = slider("X on the plan"), x0 = draftPieces()[table].x_m;
  const typing = key("ArrowLeft", { target: box }); await settle();
  const typed = { moved: draftPieces()[table].x_m !== x0, prevented: typing.defaultPrevented };
  // The view turned a quarter: Right moves it another way on the plan.
  slot._look(Math.PI / 2, 0.9, [2.2, 0, 4], 18);
  await pressOn(table);
  const r1 = fur().right, q0 = clone(draftPieces()[table]);
  key("ArrowRight"); await settle();
  const q1 = clone(draftPieces()[table]), want1 = P_.arrowStep("ArrowRight", r1, 0.01);
  check("keys: arrows move it 1 cm (Shift 10 cm) the way the view is seen, [ and ] turn it 15° (Shift 1°); a run is one Undo; never while typing",
    evs.every(e => e.defaultPrevented) && near(p1.x_m - p0.x_m, want[0], 1e-6) && near(p1.y_m - p0.y_m, want[1], 1e-6) && near(Math.hypot(...want), 0.12, 1e-9)
    && undone.x_m === p0.x_m && undone.y_m === p0.y_m && t1 === 30 && t2 === 31 && t3 === 32 && !typed.moved && !typed.prevented
    && Math.abs(r0[0] * r1[0] + r0[1] * r1[1]) < 0.1 * Math.hypot(...r0) * Math.hypot(...r1)
    && near(q1.x_m - q0.x_m, want1[0], 1e-6) && near(q1.y_m - q0.y_m, want1[1], 1e-6) && fur().keys === true,
    { r0, r1, p0, p1, want, undone, t: [t1, t2, t3], typed, q0, q1, want1 });
});
await tryCase("gaps: while it is dragged, two short lines say how far the nearest walls are; let go, they go; a nudge shows them", async () => {
  click("Plan"); await settle(20);                                   // on the plan, nothing stands in front of it
  const a = slot._wherePiece(table, 0.3, true);
  fire("pointerdown", a[0], a[1]);
  for (let i = 1; i <= 6; i++) fire("pointermove", a[0] + i * 4, a[1] + i * 3);
  await settle();
  const during = clone(fur().gaps);
  fire("pointerup", a[0] + 24, a[1] + 18); await settle();
  const after = clone(fur().gaps);
  key("ArrowDown"); await settle();
  const nudged = clone(fur().gaps);
  click("3D"); await settle(20);
  const axis = (g) => (g.side === "back" || g.side === "front" ? "depth" : "width");
  check("gaps: while it is dragged, two short lines say how far the nearest walls are; let go, they go; a nudge shows them",
    during.length === 2 && during.every(g => g.shown && g.d >= 0 && g.d < 8 && g.label === `${g.d.toFixed(2)} m`) && new Set(during.map(axis)).size === 2
    && after.length === 0 && nudged.length === 2 && nudged.every(g => g.shown), { during, after, nudged });
});
await tryCase("stand: Stand on what's under it puts a lamp onto the table it is over, one Undo; nothing under it, the floor", async () => {
  const t = clone(draftPieces()[table]);
  const lamp = slot._furnish().build("lamp"); await settle();
  typeIn("X on the plan", t.x_m + 0.1); await settle();
  typeIn("Y on the plan", t.y_m); await settle();
  click("Stand on what's under it", "la3d-sheet"); await settle();
  const on = clone(draftPieces()[lamp]), hint1 = ed().hint;
  click("Undo", "la3d-tools"); await settle();
  const undone = draftPieces()[lamp].z_m;
  click("Redo", "la3d-tools"); await settle();
  typeIn("X on the plan", t.x_m + 3); await settle();
  click("Stand on what's under it", "la3d-sheet"); await settle();
  const off = clone(draftPieces()[lamp]), hint2 = ed().hint;
  check("stand: Stand on what's under it puts a lamp onto the table it is over, one Undo; nothing under it, the floor",
    near(on.z_m, 0.75, 1e-9) && hint1 === "On the table." && undone === 0 && off.z_m === 0 && hint2 === "On the floor: nothing is under it.",
    { on, hint1, undone, off, hint2 });
  click("Delete", "la3d-sheet"); await settle();
});
await tryCase("hang: Hang on wall puts its back flat on the nearest wall with its middle at the height asked, facing out, one Undo", async () => {
  const tv = slot._furnish().build("tv"); await settle();
  typeIn("X on the plan", 2.2); await settle();
  typeIn("Y on the plan", 0.9); await settle();
  typeIn("Angle", 120); await settle();
  typeIn("Hang height", 1.5); await settle();
  click("Hang on wall", "la3d-sheet"); await settle();
  const p = clone(draftPieces()[tv]), s = P_.sizeOf(p.recipe), hint = ed().hint;
  const backGap = p.y_m - s.d / 2;                                   // Living's back wall: its face near y = 0
  click("Undo", "la3d-tools"); await settle();
  const undone = clone(draftPieces()[tv]);
  click("Redo", "la3d-tools"); await settle();
  click("Save", "la3d-tools"); await settle(30);                     // what was placed exactly, as the server takes it
  check("hang: Hang on wall puts its back flat on the nearest wall with its middle at the height asked, facing out, one Undo",
    p.rotation === 0 && backGap > -0.02 && backGap < 0.12 && near(p.z_m + s.h / 2, 1.5, 1e-3) && near(p.x_m, 2.2, 1e-3) && /^On the wall, its middle 1\.50 m up\.$/.test(hint)
    && undone.y_m === 0.9 && undone.rotation === 120 && undone.z_m === 0 && !!server.file.pieces[tv] && server.file.pieces[tv].rotation === 0,
    { p, backGap, hint, undone });
});

await tryCase("hang: Enter in the height box hangs it at the height just typed (no change event first)", async () => {
  const tv = slot._furnish().build("tv"); await settle();
  typeIn("X on the plan", 2.2); await settle();
  typeIn("Y on the plan", 0.9); await settle();
  const box = slider("Hang height");
  box.value = "1.8";
  box.dispatchEvent({ type: "keydown", key: "Enter", stopPropagation(){}, preventDefault(){} });
  await settle();
  const p = clone(draftPieces()[tv]), s = P_.sizeOf(p.recipe), hint = ed().hint;
  check("hang: Enter in the height box hangs it at the height just typed (no change event first)",
    near(p.z_m + s.h / 2, 1.8, 1e-3) && /^On the wall, its middle 1\.80 m up\.$/.test(hint), { p, hint });
  click("Delete", "la3d-sheet"); await settle();
});

// ── from a phone's room scan (2026-11-16): Size to the scan, and Place the scan's guess ─────────────────────────────
// The scan's furniture comes beside the file (scan_pieces) and is never in the draft: a piece standing on one of the
// scan's can take its measured size, and the rest of the room's can be placed as pieces of their own, one Undo.
await tryCase("scan: no button without a scan; Size to the scan sets the measured size, a quarter turn swapped; the guess fills the room, one Undo", async () => {
  const name = "scan: no button without a scan; Size to the scan sets the measured size, a quarter turn swapped; the guess fills the room, one Undo";
  const inSheet = (starts) => buttonsIn("la3d-sheet").find(b => b.textContent.startsWith(starts)) || null;
  removeAll(); await settle();                            // an empty house: nothing of an earlier case stands in the way
  click("Build ▾", "la3d-tools"); click("Box", "la3d-furmenu"); await settle();
  const id = fur().sel, p0 = clone(draftPieces()[id]);
  const none = !inSheet("Size to the scan") && !inSheet("Place the scan's guess");
  const mk = (pid, kind, x, y, w, dd, h, rot, floor = p0.floor_id) => ({ id: pid, recipe: { kind, params: {}, colors: [], width_m: w, depth_m: dd, height_m: h }, origin: "scan",
    label: kind === "table" ? "Table" : "Sofa", library_id: null, submission_id: null, floor_id: floor, x_m: x, y_m: y, z_m: 0, rotation: rot, entity_id: null, entity_reg_id: null });
  // Under the box: a table a quarter turn from it. In its room: a sofa a metre off. Elsewhere: one on another floor.
  const other = MODEL.floors.map(f => f.id).find(f => f !== p0.floor_id);
  SCAN = { scan_m_0: mk("scan_m_0", "table", p0.x_m, p0.y_m, 1.6, 0.9, 0.75, (p0.rotation + 90) % 360),
           scan_m_1: mk("scan_m_1", "sofa", p0.x_m + (p0.x_m > 5 ? 1.5 : -1.5 > -p0.x_m + 1.2 ? -1.5 : 1.5), p0.y_m + 2.0, 2.0, 0.9, 0.8, 0),
           scan_m_2: mk("scan_m_2", "sofa", p0.x_m, p0.y_m, 2.0, 0.9, 0.8, 0, other) };
  slot.reload(); await settle(30);
  slide("Width", p0.recipe.width_m); await settle();          // the sheet drawn again, its width as it was
  const sizeB = inSheet("Size to the scan"), fillB = inSheet("Place the scan's guess (1)");
  const before = Object.keys(draftPieces()).length;
  const said = sheetText().includes("The scan found table here: 1.60 m × 0.90 m") && sheetText().includes("The scan saw 1 more in");
  if (sizeB) sizeB.click();
  await settle();
  const p1 = clone(draftPieces()[id] || {});
  const sized = p1.recipe && near(p1.recipe.width_m, 0.9, 1e-3) && near(p1.recipe.depth_m, 1.6, 1e-3) && near(p1.recipe.height_m, 0.75, 1e-3)
    && near(p1.x_m, p0.x_m) && near(p1.y_m, p0.y_m) && p1.rotation === p0.rotation;
  const fill2 = inSheet("Place the scan's guess (1)");
  if (fill2) fill2.click();
  await settle();
  const after = draftPieces(), added = Object.values(after).filter(q => q.id !== id && q.origin === "import" && q.recipe.kind === "sofa" && near(q.y_m, p0.y_m + 2.0, 1e-3));
  const filled = Object.keys(after).length === before + 1 && added.length === 1 && !/^scan_/.test(added[0].id) && added[0].floor_id === p0.floor_id;
  click("Undo", "la3d-tools"); await settle();
  const undone = Object.keys(draftPieces()).length === before;
  check(name, none && !!sizeB && !!fillB && said && sized && filled && undone && SENT_F.includes("house3d_scan_size") && SENT_F.includes("house3d_scan_fill")
    && !Object.keys(draftPieces()).some(k => /^scan_/.test(k)),
    { none, sizeB: !!sizeB, fillB: !!fillB, said, sized, p1: p1.recipe, filled, undone, sent: SENT_F.filter(n => /scan/.test(n)), sheet: sheetText().slice(0, 400) });
  // With nothing picked: the Build menu offers the scan's guess for the floor showing, and takes it.
  // (The box of this case still stands on the scan's table, so the floor's guess is the sofa alone.)
  const had = Object.keys(draftPieces()).length;
  click("Build ▾", "la3d-tools");
  const mb = root().querySelectorAll(".la3d-furmenu")[0].querySelectorAll("button").find(b => b.textContent.startsWith("Place the scan's guess"));
  const offered = !!mb && mb.textContent === "Place the scan's guess (1)";
  if (mb) mb.click();
  await settle();
  const got = Object.values(draftPieces()), added2 = got.filter(q => q.origin === "import" && q.recipe.kind === "sofa");
  check("scan: the Build menu places the floor's guess with nothing picked", offered && got.length === had + 1 && added2.length === 1 && !/^scan_/.test(added2[0].id) && added2[0].floor_id === p0.floor_id,
    { offered, menu: mb && mb.textContent, got: got.map(q => [q.id, q.floor_id, q.recipe.kind]) });
  click("Undo", "la3d-tools"); await settle();
  SCAN = null; slot.reload(); await settle(20);
});

// A DXF scan's furniture (2026-12-20): its kind and height guessed on the server (height_guessed). Size to the scan
// takes its footprint and says the height is guessed, the piece keeping its own; placed, the guess keeps no such mark,
// but its guess as placed (scan_guess, 2026-12-22: the usage report's "changed or removed later"). What the scans said of
// a piece (scan_seen, 2026-12-27: seen by one capture that was unsure of it, drawn lighter) stays with the guide too.
await tryCase("scan: a guessed height is said, never taken, and not carried into a placed piece", async () => {
  const name = "scan: a guessed height is said, never taken, and not carried into a placed piece";
  const inSheet = (starts) => buttonsIn("la3d-sheet").find(b => b.textContent.startsWith(starts)) || null;
  removeAll(); await settle();
  click("Build ▾", "la3d-tools"); click("Box", "la3d-furmenu"); await settle();
  const id = fur().sel, p0 = clone(draftPieces()[id]);
  const mk = (pid, kind, label, x, y, w, dd, h) => ({ id: pid, recipe: { kind, params: {}, colors: [], width_m: w, depth_m: dd, height_m: h }, origin: "scan",
    label, library_id: null, submission_id: null, floor_id: p0.floor_id, x_m: x, y_m: y, z_m: 0, rotation: p0.rotation, entity_id: null, entity_reg_id: null, height_guessed: true });
  SCAN = { scan_g_0: mk("scan_g_0", "table", "Table", p0.x_m, p0.y_m, 1.2, 0.8, 0.75),
           scan_g_1: { ...mk("scan_g_1", "chair", "Chair", p0.x_m + (p0.x_m > 5 ? -1.5 : 1.5), p0.y_m + 1.5, 0.5, 0.5, 0.85), scan_seen: { captures: 1, unsure: true } } };
  slot.reload(); await settle(30);
  slide("Width", p0.recipe.width_m); await settle();
  const said = sheetText().includes("The scan found table here: 1.20 m × 0.80 m, its height guessed");
  const sizeB = inSheet("Size to the scan");
  const title = sizeB && sizeB.title;
  if (sizeB) sizeB.click();
  await settle();
  const p1 = clone(draftPieces()[id] || {});
  const sized = p1.recipe && near(p1.recipe.width_m, 1.2, 1e-3) && near(p1.recipe.depth_m, 0.8, 1e-3) && near(p1.recipe.height_m, p0.recipe.height_m, 1e-3);
  const fill = inSheet("Place the scan's guess (1)");
  if (fill) fill.click();
  await settle();
  const added = Object.values(draftPieces()).filter(q => q.origin === "import" && q.recipe.kind === "chair");
  const clean = added.length === 1 && !("height_guessed" in added[0]) && !("scan_seen" in added[0]) && near(added[0].recipe.height_m, 0.85, 1e-3)
    && JSON.stringify(added[0].scan_guess) === JSON.stringify({ kind: "chair", width_m: 0.5, depth_m: 0.5, height_m: 0.85 });
  check(name, said && !!sizeB && /keeps its own/.test(title || "") && sized && clean,
    { said, title, sized, p1: p1.recipe, added: added.map(q => [Object.keys(q), q.scan_guess]), sheet: sheetText().slice(0, 400) });
  click("Undo", "la3d-tools"); await settle();
  click("Undo", "la3d-tools"); await settle();
  SCAN = null; slot.reload(); await settle(20);
});

// ── a sink under a window (2026-11-18) ──────────────────────────────────────
// A window drawn in 3D in the Rec's back wall (y = 0, x 2.3 to 3.5), its sill
// 1.0 m. Kitchen, one wall in the Rec puts its sink under the window, and the
// sink's panel has no warning there (its tap stands before the glass); a
// 1.2 m tall cabinet in the same spot has the window's.
await tryCase("sets: Kitchen, one wall puts its sink under the room's window; there it is no warning, a 1.2 m tall cabinet is", async () => {
  const name = "sets: Kitchen, one wall puts its sink under the room's window; there it is no warning, a 1.2 m tall cabinet is";
  click("Save", "la3d-tools"); await settle(30);                      // nothing unsaved: the draft follows the file
  removeAll(); await settle(30);
  server.file = { ...clone(server.file), openings: { win_0000a1b2: { kind: "window", floor_id: "basement", a_m: [2.3, 0], b_m: [3.5, 0], sill_m: 1.0, head_m: 2.1 } } };
  slot.reload(); await settle(30);
  topIds = new Set(["basement"]); poll(); await settle(20);
  slot._look(0, 0.9, [5, 0, 4], 18);                                   // looking at the Rec
  const set = FURN && (FURN.ROOM_SETS || []).find(s => s.id === "kitchen_row");
  if (set) { click("Build ▾", "la3d-tools"); click(set.name, "la3d-furmenu"); await settle(); }
  const sink = Object.values(draftPieces()).find(q => q.recipe.kind === "sink");
  // As near the window's middle as 0.6 m units allow from a run flush in the corner (2.8; it stays 2.2 unmoved).
  const under = !!sink && sink.floor_id === "basement" && Math.abs(sink.x_m - 2.9) <= 0.1 + 1e-6 && sink.y_m < 0.4 && sink.rotation === 0;
  if (sink) { slot._furnish().select(sink.id); await settle(); }
  const sinkSays = { checks: clone(fur().checks), warn: root().querySelectorAll(".la3d-warn").length };
  click("Undo", "la3d-tools"); await settle();                         // the set goes; a tall cabinet where its sink stood
  const tall = slot._furnish().build("tall_cabinet"); await settle();
  slide("Height", 1.2); await settle();
  if (sink) { typeIn("X on the plan", sink.x_m); typeIn("Y on the plan", sink.y_m); typeIn("Angle", 0); await settle(); }
  const t = clone(draftPieces()[tall] || {}), warn = root().querySelectorAll(".la3d-warn")[0];
  const tallSays = { checks: clone(fur().checks), text: warn ? warn.textContent : "", h: t.recipe && t.recipe.height_m, at: [t.x_m, t.y_m] };
  check(name, under && !sinkSays.checks.includes("window") && sinkSays.warn === 0 && t.recipe && t.recipe.height_m === 1.2
    && tallSays.checks.includes("window") && tallSays.text.includes("It is taller than the sill of the window behind it."),
    { sink: sink && [sink.x_m, sink.y_m, sink.rotation], sinkSays, tallSays });
  click("Delete", "la3d-sheet"); await settle();
  server.file = { ...clone(server.file), openings: {} };
  slot.reload(); await settle(20);
});

// Hang on wall (2026-11-19) measures a sink by its worktop too: before the
// same window (sill 1.0 m), a 1.2 m sink hung with its middle at 0.6 m goes
// on the window's wall, its tap before the glass, with no warning; it used
// to go to another wall, its tap measured against the sill.
await tryCase("hang: a sink hung before a window whose sill is over its worktop goes on that wall, with no warning", async () => {
  const name = "hang: a sink hung before a window whose sill is over its worktop goes on that wall, with no warning";
  click("Save", "la3d-tools"); await settle(30);
  removeAll(); await settle(30);
  server.file = { ...clone(server.file), openings: { win_0000a1b3: { kind: "window", floor_id: "basement", a_m: [2.3, 0], b_m: [3.5, 0], sill_m: 1.0, head_m: 2.1 } } };
  slot.reload(); await settle(30);
  topIds = new Set(["basement"]); poll(); await settle(20);
  slot._look(0, 0.9, [5, 0, 4], 18);                                   // looking at the Rec
  const sink = slot._furnish().build("sink"); await settle();
  typeIn("X on the plan", 2.9); await settle();
  typeIn("Y on the plan", 0.8); await settle();
  typeIn("Angle", 90); await settle();
  typeIn("Hang height", 0.6); await settle();
  click("Hang on wall", "la3d-sheet"); await settle();
  const p = clone(draftPieces()[sink] || {}), says = { checks: clone(fur().checks), warn: root().querySelectorAll(".la3d-warn").length };
  check(name, p.recipe && p.recipe.kind === "sink" && p.floor_id === "basement" && p.rotation === 0 && p.y_m < 0.45 && near(p.x_m, 2.9, 1e-3)
    && p.z_m === 0 && !says.checks.includes("window") && says.warn === 0, { p: [p.x_m, p.y_m, p.z_m, p.rotation], says });
  click("Delete", "la3d-sheet"); await settle();
  server.file = { ...clone(server.file), openings: {} };
  slot.reload(); await settle(20);
});

// ── from the robot vacuum's map (2026-11-30, robot_furnish.py) ──────────────────────────────────────────────────
// Its shapes come beside the file (house3d_get's robot_pieces) and are never in the draft. No robot: no Robot map
// button and nothing in Build. With one: Place all plain ones places the clear-cut ones as pieces of their own
// (origin import, source robot), one Undo; a tap on a dashed outline opens its kinds, a kind places it; Not furniture
// forgets it on this browser; a piece over a shape takes its size (never its height); a Save that keeps one is counted.
await tryCase("robot: no Robovac map without a robovac; Place all plain ones is one Undo; a tapped shape placed as its kind; Not furniture forgets it; Size to the robovac map; counted at Save", async () => {
  const name = "robot: no Robovac map without a robovac; Place all plain ones is one Undo; a tapped shape placed as its kind; Not furniture forgets it; Size to the robovac map; counted at Save";
  click("Save", "la3d-tools"); await settle(30);
  removeAll(); await settle(30);
  topIds = new Set(["main"]); poll(); await settle(20);
  slot._look(0, 0.9, [5, 0, 4], 18);                                 // looking down at Main
  const menuButtons = () => root().querySelectorAll(".la3d-furmenu")[0].querySelectorAll("button");
  const noRobot = { bar: fur().robot.bar };
  click("Build ▾", "la3d-tools");
  noRobot.menu = menuButtons().some(b => b.getAttribute("data-la3d-robot"));
  click("Build ▾", "la3d-tools");
  const mk = (id, kind, x, y, long, short, plain, extra = {}) => ({ id, recipe: { kind, params: extra.params || {}, colors: [], width_m: extra.w ?? long, depth_m: extra.d ?? short, height_m: 0.7 },
    origin: "robot", label: extra.label || "", library_id: null, submission_id: null, floor_id: "main", x_m: x, y_m: y, z_m: 0, rotation: extra.rot ?? 0,
    entity_id: null, entity_reg_id: null,
    robot: { kinds: extra.kinds || [{ kind }, { kind: "other" }], confidence: plain ? "likely" : "maybe", plain, src: "hole", room: "Den", seen: 3,
             long, short, rot_long: 0, rot_short: 0, ...(extra.l ? { l: extra.l } : {}) } });
  const L = { width_m: 3.0, depth_m: 2.2, rotation: 180, params: { sectional: "l_right", run_d_m: 0.9, return_w_m: 0.9 } };
  ROBOT = { rb_00000001: mk("rb_00000001", "bed", 7.5, 2.0, 2.1, 1.6, true, { w: 1.6, d: 2.1 }),
            rb_00000002: mk("rb_00000002", "sofa", 2.2, 5.0, 3.0, 2.2, true, { params: L.params, l: L, rot: 180, kinds: [{ kind: "sofa", params: L.params }, { kind: "other" }] }),
            rb_00000003: mk("rb_00000003", "nightstand", 5.3, 0.5, 0.45, 0.45, false, { kinds: [{ kind: "nightstand" }, { kind: "plant" }] }),
            rb_00000004: mk("rb_00000004", "table", 8.0, 6.0, 1.6, 0.9, false, { kinds: [{ kind: "table" }, { kind: "desk" }] }) };
  ROBOT_MAP = { floor_id: "main", png_base64: "iVBORw0KGgo=", w: 4, h: 4, to_m: [2.5, 0, 0, 0, 2, 0] };
  slot.reload(); await settle(30);
  slot._look(0, 0.9, [5, 0, 4], 18); await settle();                   // a frame drawn: the bar follows what was read
  const bar = fur().robot.bar;
  click("Build ▾", "la3d-tools");
  const showB = menuButtons().find(b => b.getAttribute("data-la3d-robot") === "show"), plainB = menuButtons().find(b => b.getAttribute("data-la3d-robot") === "plain");
  const offered = { show: showB && showB.textContent, plain: plainB && plainB.textContent };
  const before = Object.keys(draftPieces()).length;
  if (plainB) plainB.click();
  await settle();
  const placed = Object.values(draftPieces()).filter(q => q.source === "robot");
  const bed = placed.find(q => q.recipe.kind === "bed"), sofa = placed.find(q => q.recipe.kind === "sofa");
  const plainOk = placed.length === 2 && placed.every(q => q.origin === "import" && /^fur_/.test(q.id) && q.floor_id === "main")
    && !!bed && near(bed.recipe.width_m, 1.6, 1e-3) && near(bed.recipe.depth_m, 2.1, 1e-3) && near(bed.recipe.height_m, (FURN ? FURN.defaultRecipe("bed").height_m : 0.6), 1e-3)
    && !!sofa && sofa.recipe.params.sectional === "l_right" && near(sofa.recipe.width_m, 3.0, 1e-3) && sofa.rotation === 180;
  click("Undo", "la3d-tools"); await settle();
  const undone = Object.keys(draftPieces()).length === before;
  // The Robot map: its shapes drawn on Main; a tap on the small one opens its kinds.
  fur();
  slot._furnish().robotShow(true); await settle();
  const drawn = clone(fur().robot.drawn).sort();
  const a = slot._whereOf("main", 5.3, 0.5, 0);
  fire("pointerdown", a[0], a[1]); fire("pointerup", a[0], a[1]); await settle();
  const picked = fur().robot.pick, kindB = buttonsIn("la3d-sheet").find(b => b.getAttribute("data-la3d-robot-kind") === "nightstand");
  const said = sheetText().includes("From the robovac's map") && sheetText().includes("seen in 3 cleans");
  if (kindB) kindB.click();
  await settle();
  const ns = Object.values(draftPieces()).find(q => q.source === "robot" && q.recipe.kind === "nightstand");
  const nsOk = !!ns && near(ns.x_m, 5.3, 0.05) && near(ns.y_m, 0.5, 0.05) && !clone(fur().robot.drawn).includes("rb_00000003");
  // Not furniture: the table shape forgotten on this browser.
  slot._furnish().robotTapAt("main", 8.0, 6.0); await settle();
  const pickedT = fur().robot.pick;
  click("Not furniture", "la3d-sheet"); await settle();
  const forgotten = !clone(fur().robot.drawn).includes("rb_00000004") && fur().robot.pick === null;
  // Size to the robot map: a box over the bed's shape takes its size across and deep, never its height.
  const box = slot._furnish().build("box"); await settle();
  typeIn("X on the plan", 7.5); typeIn("Y on the plan", 2.0); await settle();
  const h0 = draftPieces()[box].recipe.height_m;
  const sizeB = buttonsIn("la3d-sheet").find(b => b.getAttribute("data-la3d-robot-size"));
  if (sizeB) sizeB.click();
  await settle();
  const bx = clone(draftPieces()[box] || {});
  // Across and deep the way the shape lies: a box a quarter turn from it takes the two swapped.
  const quarter = Math.round(((bx.rotation || 0) % 180 + 180) % 180) === 90;
  const sized = !!sizeB && bx.recipe && near(bx.recipe.width_m, quarter ? 2.1 : 1.6, 1e-3) && near(bx.recipe.depth_m, quarter ? 1.6 : 2.1, 1e-3) && bx.recipe.height_m === h0;
  const n = payloads.length;
  click("Save", "la3d-tools"); await settle(30);
  const sent = payloads.slice(n).flatMap(c => Object.values(c.pieces || {})).filter(q => q && q.source === "robot");
  const words = ["house3d_robot:plain", "house3d_robot:shown", "house3d_robot:picked:nightstand", "house3d_robot:dismissed", "house3d_robot:sized", "house3d_robot:saved"];
  check(name, !noRobot.bar && !noRobot.menu && bar && offered.show === "Show the robovac's map (4 shapes)" && offered.plain === "Place all plain ones (2)"
    && plainOk && undone && JSON.stringify(drawn) === JSON.stringify(["rb_00000001", "rb_00000002", "rb_00000003", "rb_00000004"])
    && picked === "rb_00000003" && !!kindB && said && nsOk && pickedT === "rb_00000004" && forgotten && sized && sent.length === 1
    && words.every(w => SENT_F.includes(w)) && !Object.keys(server.file.pieces).some(k => /^rb_/.test(k)),
    { noRobot, bar, offered, plainOk, placed: placed.map(q => [q.recipe.kind, q.recipe.width_m, q.recipe.depth_m, q.rotation, q.recipe.params]), undone, drawn, picked,
      kindB: !!kindB, said, ns: ns && [ns.x_m, ns.y_m], pickedT, forgotten, sized, bx: bx.recipe, sent: sent.length,
      words: words.filter(w => !SENT_F.includes(w)), sheet: sheetText().slice(0, 300) });
  slot._furnish().robotShow(false);
  ROBOT = null; ROBOT_MAP = null; slot.reload(); await settle(20);
});

// The robot's card's Build furniture from its map (2026-12-13): Mapping → Furnish with the card's stamp shows the
// robot's map on its floor and places its plain pieces once, as one Undo, kept only by Save; the same stamp again
// places nothing more; without the robot's map read yet, it waits for it.
await tryCase("robot-build: the card's Build furniture shows its map and places the plain ones once, one Undo", async () => {
  const name = "robot-build: the card's Build furniture shows its map and places the plain ones once, one Undo";
  removeAll(); await settle(30);
  const mk = (id, kind, x, y, w, d, plain) => ({ id, recipe: { kind, params: {}, colors: [], width_m: w, depth_m: d, height_m: 0.7 },
    origin: "robot", label: "", library_id: null, submission_id: null, floor_id: "main", x_m: x, y_m: y, z_m: 0, rotation: 0,
    entity_id: null, entity_reg_id: null,
    robot: { kinds: [{ kind }, { kind: "other" }], confidence: plain ? "named" : "maybe", plain, src: plain ? "robot" : "hole", room: "Den", seen: 1,
             long: Math.max(w, d), short: Math.min(w, d), rot_long: 0, rot_short: 0 } });
  ROBOT = { rb_000000b1: mk("rb_000000b1", "bed", 7.5, 2.0, 1.6, 2.1, true), rb_000000b2: mk("rb_000000b2", "rug", 3.0, 3.0, 2.4, 1.7, true),
            rb_000000b3: mk("rb_000000b3", "nightstand", 5.3, 0.5, 0.45, 0.45, false) };
  ROBOT_MAP = { floor_id: "main", png_base64: "iVBORw0KGgo=", w: 4, h: 4, to_m: [2.5, 0, 0, 0, 2, 0] };
  slot.reload(); await settle(30);
  const before = Object.keys(draftPieces()).length, words0 = SENT_F.length;
  over = { furnish: { ...P0().furnish, robotBuild: { at: 1111, what: "build" } } };
  poll(); await settle(20);
  const placed = Object.values(draftPieces()).filter(q => q.source === "robot");
  const shownMap = fur().robot.bar === true || !!fur().robot.on || (fur().robot.drawn || []).length > 0;
  poll(); await settle(20);                                         // the same stamp again: nothing more
  const again = Object.values(draftPieces()).filter(q => q.source === "robot").length;
  click("Undo", "la3d-tools"); await settle();
  const undone = Object.keys(draftPieces()).length === before;
  check(name, placed.length === 2 && placed.some(q => q.recipe.kind === "bed") && placed.some(q => q.recipe.kind === "rug") && again === 2
    && undone && SENT_F.slice(words0).includes("house3d_robot:built") && !Object.keys(server.file.pieces).some(k => /^rb_/.test(k)),
    { placed: placed.map(q => q.recipe.kind), shownMap, robot: clone(fur().robot), again, undone, words: SENT_F.slice(words0) });
  over = {};
  slot._furnish().robotShow(false);
  ROBOT = null; ROBOT_MAP = null; slot.reload(); await settle(20);
});

// Review fixes (2026-11-30): a piece standing in an L's empty corner leaves the L shape offered; a sectional's size is
// kept when its seats change and when its L turns the other way; a straight sofa's seats still set its width.
await tryCase("robot+sectional: a piece in an L's empty corner hides no shape; seats never reset a sectional; an L turned keeps its size", async () => {
  const name = "robot+sectional: a piece in an L's empty corner hides no shape; seats never reset a sectional; an L turned keeps its size";
  click("Save", "la3d-tools"); await settle(30);
  removeAll(); await settle(30);
  topIds = new Set(["main"]); poll(); await settle(20);
  slot._look(0, 0.9, [5, 0, 4], 18);
  const params = { sectional: "l_right", run_d_m: 0.9, return_w_m: 0.9 };
  ROBOT = { rb_000000a1: { id: "rb_000000a1", recipe: { kind: "sofa", params, colors: [], width_m: 3.0, depth_m: 2.2, height_m: 0.8 }, origin: "robot", label: "",
    library_id: null, submission_id: null, floor_id: "main", x_m: 2.2, y_m: 5.0, z_m: 0, rotation: 180, entity_id: null, entity_reg_id: null,
    robot: { kinds: [{ kind: "sofa", params }], confidence: "likely", plain: true, src: "hole", room: "Living", seen: 2, long: 3.0, short: 2.2,
             rot_long: 180, rot_short: 90, l: { width_m: 3.0, depth_m: 2.2, rotation: 180, params } } } };
  ROBOT_MAP = null;
  slot.reload(); await settle(30);
  // A box in the L's empty corner (its run along y 5.2-6.1, its return along x 0.7-1.6): the L stays offered.
  const box = slot._furnish().build("box"); await settle();
  typeIn("X on the plan", 2.7); typeIn("Y on the plan", 4.5); await settle();
  slot._furnish().robotShow(true); await settle();
  const stillOffered = clone(fur().robot.drawn).includes("rb_000000a1");
  // On the run itself it is under a piece: no longer offered.
  slot._furnish().select(box); typeIn("Y on the plan", 5.6); await settle();
  const hidden = !clone(fur().robot.drawn).includes("rb_000000a1");
  slot._furnish().robotShow(false);
  click("Delete", "la3d-sheet"); await settle();
  // Seats on a straight sofa set its width; on a sectional they don't; an L turned keeps its size.
  const sofa = slot._furnish().build("sofa"); await settle();
  const pick = (val) => { const s = root().querySelectorAll(".la3d-sheet")[0].querySelectorAll("select").find(x => x.querySelectorAll("option").some(o => o.value === val));
    if (!s) return false; s.value = val; s.dispatchEvent({ type: "change" }); return true; };
  slide("Seats", 2); await settle();
  const straightW = clone(draftPieces()[sofa].recipe).width_m;
  const toL = pick("l_left"); await settle();
  slide("Width", 3.4); slide("Depth", 2.2); await settle();
  const before = clone(draftPieces()[sofa].recipe);
  slide("Seats", 4); await settle();
  const afterSeats = clone(draftPieces()[sofa].recipe);
  pick("l_right"); await settle();
  const turned = clone(draftPieces()[sofa].recipe);
  check(name, stillOffered && hidden && near(straightW, 1.55, 1e-3) && toL && before.params.sectional === "l_left"
    && near(afterSeats.width_m, before.width_m, 1e-3) && near(afterSeats.depth_m, before.depth_m, 1e-3) && afterSeats.params.sectional === "l_left"
    && turned.params.sectional === "l_right" && near(turned.width_m, before.width_m, 1e-3) && near(turned.depth_m, before.depth_m, 1e-3),
    { stillOffered, hidden, straightW, toL, before: [before.width_m, before.depth_m, before.params.sectional],
      afterSeats: [afterSeats.width_m, afterSeats.depth_m, afterSeats.params.sectional], turned: [turned.width_m, turned.depth_m, turned.params.sectional] });
  click("Delete", "la3d-sheet"); await settle();
  ROBOT = null; slot.reload(); await settle(20);
});

console.log(JSON.stringify({ cases, failures, payloads, live: LIVE }));
