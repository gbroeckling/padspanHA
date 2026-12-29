// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// A room scan corrects its floor's plan (views/scan_correct.js) RUN under the DOM shim with panel.js's own el(), through
// the real Mapping view (views/maps.js), against a fake server shaped as scan_correct.py answers: the line on the scan's
// row and on its floor's plan's row, none elsewhere; the card says how far off each direction is and the room's two
// sizes, draws the scan over the traced room, and changes nothing until an outline is chosen and the button pressed;
// apply and Undo send exactly what the server takes; a refusal and a scan with no room are said; the robovac's points
// are said to stay; the "size looks wrong" note is quiet on a consistent plan and speaks on a stretched one or one with
// another floor's exact size, only where its floor has a room scan, and Hide ends it for that plan; a room that could lie
// either way round shows both ways and picks neither, the correction waiting for the owner's pick, sent as he made it; a
// poor match is a warning with the room picker, corrected only "anyway", the warning accepted; every question (a refusal,
// no room, a warning, either way round) offers the line-up by hand, and any other correction a quiet link to it; nothing
// for a non-admin, in Sample or on a wall screen. Several rooms (scan_rooms.js): each room listed with its scan, its size
// and what it says, ticked; a tick unticked asks again with that room left out, and apply sends it; rooms that disagree
// are named with what each says, none left out for the owner; the rooms together confirmed by their number; a later
// scan's check of a correction already made said as it agrees, or as what it says is still off. The usage report: words
// only, each once per check opened (the size note once per plan), none in Sample, for a non-admin or on a wall; a
// correction and an Undo left to the server.
//
// usage: scan_correct.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: ok}, failures: [...] }

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import * as shim from "./dom_shim.mjs";

const WWW = process.argv[2];
shim.install(globalThis);
Object.defineProperty(globalThis.Node.prototype, "options", { get() { return (this.children || []).filter(c => c.tagName === "OPTION"); }, set() {}, configurable: true });

const src = readFileSync(join(WWW, "panel.js"), "utf-8").replace(/\r\n/g, "\n");
const elStart = src.indexOf("function el(tag, attrs={}, children=[]){");
const el = new Function("return " + src.slice(elStart, src.indexOf("\n}\n", elStart) + 2).replace(/^function el/, "function"))();
const MAPS = await import(pathToFileURL(join(WWW, "views", "maps.js")).href);
const SC = await import(pathToFileURL(join(WWW, "views", "scan_correct.js")).href);
const RP = await import(pathToFileURL(join(WWW, "views", "rough_plan.js")).href);

const failures = [], cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const quiet = () => new Proxy(() => document.createElement("span"), {
  get: (_t, k) => (k === "then" ? undefined : k === Symbol.toPrimitive || k === "toString" ? () => "" : quiet()),
  apply: () => document.createElement("span"),
});

// The made-up house of tests/test_scan_correct.py: plan n1 (1000 x 800 px, 10 x 8 m) with its kitchen traced 4 x 3 m;
// the scan s1 of it (3.4 x 2.4 m, a bay on one side); a plan of another floor; a plan of the main floor with no rooms.
const KITCHEN = [[0.1, 0.125], [0.5, 0.125], [0.5, 0.5], [0.1, 0.5]];
const N1 = { id: "n1", name: "Main plan", floor_id: "main", created: "2026-01-01", image: { width: 1000, height: 800 }, receivers: [], room_bounds: { Kitchen: { type: "poly", points: KITCHEN } } };
const S1 = { id: "s1", name: "Kitchen scan", floor_id: "main", kind: "scan", created: "2026-12-18", image: { width: 340, height: 280 }, receivers: [], room_bounds: {},
  scan: { rooms: [{ name: "Kitchen", points: [[0, 0], [1, 0], [1, 0.857], [0, 0.857]] }], corners: [] } };
const UP = { id: "u1", name: "Upper plan", floor_id: "upper", created: "2026-01-02", image: { width: 1000, height: 800 }, receivers: [], room_bounds: { Den: { type: "poly", points: KITCHEN } } };
const BARE = { id: "b1", name: "Bare plan", floor_id: "main", created: "2026-01-03", image: { width: 1000, height: 800 }, receivers: [], room_bounds: {} };
const TFS = { n1: { scale_x_m: 10, scale_y_m: 8 }, s1: { scale_x_m: 3.4, scale_y_m: 2.8 }, u1: { scale_x_m: 10, scale_y_m: 8 }, b1: { scale_x_m: 10, scale_y_m: 8 } };

const PANTRY = { map_id: "n1", plan: "Main plan", room: "Pantry", score: 1.2, suggested: false };
// scan_correct.size_said, as the server says it: the size, the stretch, past 3 % between across and down.
const SIZE = (f, rooms = 1) => ({ overall: Math.sqrt(f[0] * f[1]), stretch: f[0] / f[1], stretched: Math.abs(f[0] / f[1] - 1) > 0.03, rooms });
const FLOOR_MAPS = [{ id: "n1", name: "Main plan", kind: "plan" }];
const SQUARE = [{ turn: false, factor: [0.877, 0.752], size: SIZE([0.877, 0.752]), how: "square", room_m: { scan: [3.4, 3.0], plan: [3.88, 3.99] }, overlay: { crop: [0, 0, 1, 1], drawn: KITCHEN, scanned: KITCHEN } },
  { turn: true, factor: [0.812, 0.812], size: SIZE([0.812, 0.812]), how: "measured", room_m: { scan: [3.0, 3.4], plan: [3.88, 3.99] }, overlay: { crop: [0, 0, 1, 1], drawn: KITCHEN, scanned: KITCHEN } }];
// Several rooms (scan_correct.py _joint): the kitchen's scan and the den's, agreeing or not; `leave_out` as sent.
function roomsUsed(p, o) {
  const out = new Set(p.leave_out || []), dis = !!o.disagree && !out.size, den = o.disagree ? [0.85, 0.92] : [0.85, 0.8];
  return [{ room: "Kitchen", scan_id: "s1", scan: "Kitchen scan", primary: true, used: !out.has("Kitchen"), scan_m: [3.4, 2.4], factor: [0.85, 0.8], size: SIZE([0.85, 0.8]),
    stretch: true, open: false, disagrees: dis, apart_pct: dis ? [3.6, 13.9] : [0, 0] },
  { room: "Den", scan_id: "s2", scan: "Den scan", primary: false, used: !out.has("Den"), scan_m: [3.0, o.disagree ? 2.3 : 2.0], factor: den, size: SIZE(den),
    stretch: true, open: false, disagrees: dis, apart_pct: dis ? [3.6, 13.9] : [0, 0] }];
}
function withRooms(pv, p, o) {
  if (!o.rooms) return pv;
  const used = roomsUsed(p, o), n = used.filter(r => r.used).length, dis = used.some(r => r.disagrees);
  return { ...pv, rooms_used: used, joint: { rooms: n, agree: !dis, worst: null, disagree: dis ? ["Kitchen", "Den"] : [] },
    fit: { ...pv.fit, size: { ...SIZE(pv.fit.factor, n), agree: !dis } } };
}
// The den's scan, left by the kitchen's correction, opened by Place it (scan_correct._placed_alone): the plan already has
// its size, the scan not on its room yet; two ways of laying it tie; placed, it is carried and its Undo says where.
function placeAlonePreview(p, h) {
  const placed = !!h.placedAlone;
  const way = (lay, pic) => ({ lay, match: 0.97, overlay: { crop: [0, 0, 1, 1], drawn: KITCHEN, scanned: KITCHEN, picture: pic } });
  return { ok: true, rooms: [{ map_id: "n1", plan: "Main plan", room: "Den", score: null, suggested: true }], maps: FLOOR_MAPS, map_id: "n1", plan: "Main plan",
    room: "Den", floor_id: "main", fit: { factor: [1, 1], size: SIZE([1, 1]), how: "measured", why_one: null, room_m: { scan: [3, 2], plan: [3, 2] }, scan_rect: [3, 2], match: 0.97 },
    outline: { kind: "rectangle", options: ["drawn", "rectangle"], chosen: "rectangle" }, changes: {}, shift_m: 0, already: true, kept: { robovac_points: 0 },
    overlay: { crop: [0, 0, 1, 1], drawn: KITCHEN, rectangle: KITCHEN, scanned: KITCHEN },
    placing: { scan: { why: placed ? "carried" : "laid", moved_m: placed ? 0 : null }, others: [], left: [] },
    ...(placed ? {} : { lays: [way(0, [[0.13, 0.155], [0.47, 0.155], [0.13, 0.505]]), way(2, [[0.47, 0.455], [0.13, 0.455], [0.47, 0.105]])],
      which_lay: p.lay === undefined, lay: p.lay === undefined ? null : p.lay }),
    undo: placed ? { map_id: "s2", plan: "Main plan", room: "Den", at: "2026-12-29T10:00:00Z", placed: "laid", placed_on: "Den" } : null };
}
function preview(p, o, h) {
  if (o.placeAlone && p.scan_id === "s2") return placeAlonePreview(p, h);
  const pv = previewOne(p, o, h);
  if (pv.ok !== false && pv.fit) {
    if (o.check) pv.check = { agrees: true, off_pct: 1.5, size: SIZE([1, 0.985]), from: ["Kitchen scan"], at: "2026-12-20T10:00:00Z" };
    if (o.checkOff) pv.check = { agrees: false, off_pct: 6.2, size: SIZE([1, 0.94]), from: ["Kitchen scan"], at: "2026-12-20T10:00:00Z" };
    if (o.pick) pv.pick = { room: "Kitchen", state: o.pick };
    if (o.unplaced && p.scan_id === "s1") pv.unplaced = [{ scan_id: "s9", scan: "Den closet" }];
    // Where the scans go (scan_correct._placing_said): the lounge's scan carried with the plan, the den's left, not placed.
    if (o.placing && p.scan_id === "s1") {
      pv.placing = { scan: { why: "laid", moved_m: o.placedElsewhere ? 2.4 : null, turned_deg: o.placedElsewhere ? -90 : null }, others: [{ scan_id: "s3", scan: "Lounge scan", moved_m: 0.11 }], left: [{ scan_id: "s2", scan: "Den scan" }] };
    }
    // The scan laid afresh, two ways of laying it tying (scan_correct._lays_said): each drawn, with its own picture.
    if (o.lays && !h.applied) {
      const way = (lay, pic) => ({ lay, match: 0.97, overlay: { crop: [0, 0, 1, 1], drawn: KITCHEN, scanned: KITCHEN, picture: pic } });
      pv.lays = [way(0, [[0.13, 0.155], [0.47, 0.155], [0.13, 0.505]]), way(2, [[0.47, 0.455], [0.13, 0.455], [0.47, 0.105]])];
      pv.which_lay = p.lay === undefined;
      pv.lay = p.lay === undefined ? null : p.lay;
    }
    // A whole floor's scan (scan_correct._floor_said): its plans, each ticked unless left out (`leave_plans`).
    if (o.floor) {
      const out = new Set(p.leave_plans || []);
      pv.floor = { mode: "together", why: o.floorMixed ? "mixed" : "one_outline", plans: [
        { map_id: "n1", plan: "Main plan", rooms: ["Kitchen"], used: !out.has("n1"), now: [10, 8], new: [8.5, 6.4], factor: [0.85, 0.8], match: 0.97 },
        { map_id: "b1", plan: "Bare plan", rooms: ["Dining"], used: !out.has("b1"), now: [10, 8], new: [8.5, 6.4], factor: [0.85, 0.8], match: 0.95,
          ...(o.floorTurned ? { turned: true } : {}) }] };
    }
    // A whole floor corrected "each" whose two plans' own rooms could each lie either way round (review 2026-12-22 B3):
    // each plan's ways on its own row, its answer its own (`turns`).
    if (o.floorEach) {
      const turns = p.turns || {}, ask = { n1: SQUARE, b1: SQUARE };
      // Placed (recheck 2026-12-29 A-1): each plan's way as the scan lays it, picked and shown (turn_placed).
      pv.floor = { mode: "each", why: null, plans: ["n1", "b1"].map(mid => ({ map_id: mid, plan: mid === "n1" ? "Main plan" : "Bare plan", rooms: [mid === "n1" ? "Kitchen" : "Dining"],
        used: true, now: [10, 8], new: [8.5, 6.4], factor: [0.85, 0.8], match: 0.96, ways: ask[mid],
        turn: mid in turns ? turns[mid] : o.floorPlaced ? mid === "b1" : null, ...(o.floorPlaced && !(mid in turns) ? { turn_placed: true } : {}) })) };
      pv.which_way = !o.floorPlaced && !("n1" in turns && "b1" in turns);
      pv.turns = turns;
    }
    // The floor's half turn, the placed scan's own way picked (lay_placed); his other pick asked again as his.
    if (o.floorPlaced && !h.applied) {
      const way = (lay, pic) => ({ lay, match: 0.97, overlay: { crop: [0, 0, 1, 1], drawn: KITCHEN, scanned: KITCHEN, picture: pic } });
      // Re-check B-1: the way it lies marked; where the fit prefers another (o.floorDiffers), that marked too, nothing picked.
      pv.lays = [{ ...way(0, [[0.13, 0.155], [0.47, 0.155], [0.13, 0.505]]), ...(o.floorDiffers ? { best: true } : {}) },
        { ...way(2, [[0.47, 0.455], [0.13, 0.455], [0.47, 0.105]]), placed: true }];
      pv.which_lay = !!o.floorDiffers && p.lay === undefined;
      pv.lay = p.lay === undefined ? (o.floorDiffers ? null : 2) : p.lay;
      if (p.lay === undefined && !o.floorDiffers) pv.lay_placed = true;
    }
    return withRooms(pv, p, o);
  }
  return pv;
}
function previewOne(p, o, h) {
  // A scan with no room outline (2026-12-21): what is wrong said, and the floor's maps to line it up with by hand.
  if (o.noOutline) return { ok: false, code: "no_outline", message: "PadSpan couldn't close this scan's outline: its walls don't run round a room. Line it up by hand instead: lay it over the plan, or tap the same points on both.",
    maps: FLOOR_MAPS, floor_id: "main" };
  if (o.noRoom) return { ok: true, rooms: [], maps: FLOOR_MAPS, map_id: null, room: null, undo: null, message: "No plan of this floor has a room traced that this scan could be.",
    ...(o.pickGone ? { pick: { room: "Cooking", state: "gone" } } : {}) };
  if (o.noFit) {
    return { ok: false, code: "no_fit", message: "The scan and this room are too different to be the same room. Pick the room the scan is of.",
      rooms: [{ map_id: "n1", plan: "Main plan", room: "Kitchen", score: 6.9, suggested: true }, PANTRY], maps: FLOOR_MAPS, map_id: "n1", room: "Kitchen", plan: "Main plan" };
  }
  const warned = o.poorMatch && p.room !== "Pantry";
  const chosen = p.outline || null, done = h.applied;
  return {
    ...(warned ? { warning: { code: "poor_match", message: "This scan and Kitchen as traced share only 59% of their area once fitted (85% is usual for the same room), so the size it gives may be wrong." },
      rooms: [{ map_id: "n1", plan: "Main plan", room: "Kitchen", score: 6.9, suggested: true }, PANTRY] } : {}),
    ...(o.square && !done ? { ways: SQUARE, which_way: p.turn === undefined && !o.placedWay, turn: p.turn === undefined ? (o.placedWay ? true : null) : p.turn,
      ...(o.placedWay && p.turn === undefined ? { turn_placed: true } : {}) } : {}),
    maps: FLOOR_MAPS,
    ok: true, rooms: [{ map_id: "n1", plan: "Main plan", room: "Kitchen", score: 6.9, suggested: true }, ...(warned ? [PANTRY] : [])], map_id: "n1", plan: "Main plan", room: p.room || "Kitchen", floor_id: "main",
    fit: done ? { factor: [1, 1], size: SIZE([1, 1]), how: "measured", why_one: null, room_m: { scan: [3.4, 2.4], plan: [3.4, 2.4] }, scan_rect: [3.4, 2.4] }
      : o.shaped ? { factor: [0.9, 0.9], size: SIZE([0.9, 0.9]), how: "one", why_one: "shaped", room_m: { scan: [4, 4], plan: [4.4, 4.4] }, scan_rect: [4, 4], match: 0.95, both_ways: false, turned: false }
      : o.square ? { factor: SQUARE[p.turn ? 1 : 0].factor, size: SQUARE[p.turn ? 1 : 0].size, how: SQUARE[p.turn ? 1 : 0].how, why_one: null, room_m: SQUARE[p.turn ? 1 : 0].room_m,
        scan_rect: SQUARE[p.turn ? 1 : 0].room_m.scan, match: 0.97, both_ways: true, turned: !!p.turn }
      : { factor: [0.85, 0.8], size: SIZE([0.85, 0.8]), how: "measured", why_one: null, room_m: { scan: [3.4, 2.4], plan: [4, 3] }, scan_rect: [3.4, 2.4], match: 0.94, fits_both_ways: true },
    outline: { kind: "stepped", step_m: 0.4, along_m: 1, side_m: 3.4, options: ["drawn", "rectangle", "scanned"], chosen },
    changes: { rooms: 1, receivers: 1, points: 2, devices: 2, walls: 1, beacons: 1, zones: 2, furniture: 1, openings: 1 }, shift_m: 0.98,
    already: !!done, kept: { robovac_points: 3 },
    overlay: { crop: [0.05, 0.08, 0.55, 0.55], drawn: KITCHEN, rectangle: [[0.13, 0.155], [0.47, 0.155], [0.47, 0.455], [0.13, 0.455]],
      scanned: [[0.13, 0.155], [0.47, 0.155], [0.47, 0.455], [0.35, 0.455], [0.35, 0.505], [0.25, 0.505], [0.25, 0.455], [0.13, 0.455]] },
    undo: done ? { map_id: "n1", plan: "Main plan", room: "Kitchen", at: "2026-12-20T10:00:00Z", ...(o.placing ? { placed: "carried" } : {}) } : null,
  };
}

function house(o = {}) {
  const calls = [], renders = { n: 0 }, h = { calls, renders, applied: false, told: [] };
  const state = {
    complexity: o.complexity || "advanced", mapsTab: "library", dataMode: o.dataMode || "live", view: "maps", kioskMode: !!o.kiosk,
    settings: { setup_progress: {} }, _mapsLoaded: true, _modelLoaded: true, calibration: { points: [] },
    maps: { list: JSON.parse(JSON.stringify(o.maps || [N1, S1, UP, BARE])) },
    model: { floors: [{ id: "main", floor_id: "main", name: "Main" }, { id: "upper", floor_id: "upper", name: "Upper" }], map_transforms: JSON.parse(JSON.stringify(o.tfs || TFS)), areas: [] },
  };
  h.state = state;
  const server = {
    "padspan_ha/scan_correct_preview": (p) => preview(p, o, h),
    "padspan_ha/scan_correct_apply": (p) => {
      if (o.applyFails) return { ok: false, code: "backup_failed", message: "The safety backup couldn't be made, so nothing was changed." };
      if (o.placeAlone && p.scan_id === "s2") {
        h.placedAlone = true;
        return { ok: true, moved: {}, backup_id: "bk_3", map_id: "s2", room: "Den", placed: { with: "Main plan", room: "Den", moved_m: null, turned_deg: 0 } };
      }
      h.applied = true;
      return { ok: true, moved: { rooms: 1, receivers: 1, points: 2, devices: 2, walls: 1, beacons: 1, zones: 2, furniture: 1, openings: 1 }, backup_id: "bk_1",
        plan_m: { now: [10, 8], new: [8.5, 6.4] }, map_id: p.map_id, room: p.room };
    },
    "padspan_ha/scan_correct_undo": () => { h.applied = false; return { ok: true, put_back: 14, left_as_is: 0, backup_id: "bk_2" }; },
    "padspan_ha/scan_correct_hide_note": () => ({ ok: true }),
    "padspan_ha/plan_carry_list": () => ({ plans: [] }),
  };
  const actions = {
    callWS: (p) => { calls.push(p); const f = server[p.type]; return f ? Promise.resolve(f(p)) : Promise.resolve({}); },
    renderRooms: () => { renders.n++; }, renderNav: () => {}, setMapsTab: (tab) => { state.mapsTab = tab; }, mapsSetActive: (id) => { state.activeMapId = id; },
    showView: (v) => { state.view = v; }, mapsRefresh: () => {}, modelRefresh: () => { h.refreshed = (h.refreshed || 0) + 1; }, telemetryEvent: (n) => { h.told.push(n); },
    calibrationGet: () => Promise.resolve({ points: [] }),
  };
  h.ctx = {
    state, hass: { user: { is_admin: o.admin !== false }, states: {} }, toast: () => {},
    helpers: new Proxy({ el, esc: (s) => String(s ?? ""), helpBtn: () => el("button", {}, "?"), mapImageUrl: () => "/x.png", pill: (x) => el("span", {}, String(x ?? "")) },
      { get: (tg, k) => (k in tg ? tg[k] : quiet()) }),
    actions: new Proxy(actions, { get: (tg, k) => (k in tg ? tg[k] : quiet()) }),
  };
  return h;
}
const all = (root, sel) => root.querySelectorAll(sel);
const q = (root, sel) => root.querySelector(sel);
const render = async (h) => { const r = MAPS.render(h.ctx); await tick(); return r; };
const settle = async () => { for (let i = 0; i < 6; i++) await tick(); };
const rowOf = (root, name) => all(root, ".maprow").find(r => (r.textContent || "").includes(name));
const sent = (h, type) => h.calls.filter(c => c.type === type);

// ── The line: on the scan's row and its floor's plan's, nowhere else ──
{
  const h = house();
  const root = await render(h);
  const lines = all(root, '[data-scanfix="line"]');
  check("Library: a line on the scan's row and on its floor's plan's row, two in all", lines.length === 2
    && !!q(rowOf(root, "Kitchen scan"), '[data-scanfix="line"]') && !!q(rowOf(root, "Main plan"), '[data-scanfix="line"]'), lines.map(l => l.textContent));
  check("Library: none on another floor's plan, or on a plan with no room traced",
    !q(rowOf(root, "Upper plan"), '[data-scanfix="line"]') && !q(rowOf(root, "Bare plan"), '[data-scanfix="line"]'));
  check("Library: nothing is asked of the server until the line is pressed", sent(h, "padspan_ha/scan_correct_preview").length === 0);
  check("Library: the size note is quiet on every consistent plan", all(root, '[data-scanfix="size-note"]').length === 0);
}
for (const [name, o] of [["a non-administrator", { admin: false }], ["Sample", { dataMode: "sample" }], ["a wall screen", { kiosk: true }]]) {
  const h = house(o);
  const root = await render(h);
  check(`${name}: no line and no note`, !q(root, '[data-scanfix="line"]') && !q(root, '[data-scanfix="size-note"]'));
}

// ── The card: how far off, the drawing, the outline, what moves; nothing until pressed ──
{
  const h = house();
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const card = q(root, '[data-scanfix="card"]');
  const text = card ? card.textContent : "";
  check("Card: opened under the row it was opened from, asking only for the scan", !!card && !!q(rowOf(root, "Main plan"), '[data-scanfix="card"]')
    && JSON.stringify(sent(h, "padspan_ha/scan_correct_preview")) === JSON.stringify([{ type: "padspan_ha/scan_correct_preview", scan_id: "s1" }]), h.calls);
  check("Card: the plan's size and its stretch said apart, the stretch from one room not yet confirmed", text.includes("Overall the plan is 21% too big.")
    && text.includes("Drawn 6% too tall for its width: from one room, not yet confirmed.") && !text.includes("Across:"), text);
  check("Card: the room by the scan against by the plan", text.includes("The room by the scan: 3.4 m by 2.4 m. As the plan has it now: 4.0 m by 3.0 m."), text);
  const svg = q(card, '[data-scanfix="drawing"]');
  check("Card: the scan drawn over the traced room, on the plan's picture", !!svg && all(svg, "polygon").length === 2 && all(svg, "image").length === 1
    && svg.getAttribute("viewBox") === "50.0 64.0 500.0 376.0", svg && svg.getAttribute("viewBox"));
  check("Card: the three outlines offered, none chosen for the owner", ["rectangle", "scanned", "drawn"].every(k => !!q(card, `[data-scanfix="outline-${k}"]`))
    && !all(card, 'input[type="radio"]').some(r => r.checked) && text.includes("With its step: 0.4 m out, along 1.0 m."), text);
  check("Card: what moves, counted by kind", (q(card, '[data-scanfix="moves"]') || {}).textContent ===
    "1 room outline1 receiver2 calibration points (their places; their readings stay)2 lights and sensors1 signal wall1 fixed beacon2 sub-zones1 piece of furniture1 door or window",
    (q(card, '[data-scanfix="moves"]') || {}).textContent);
  check("Card: the robovac's points said to stay", text.includes("3 points the robovac recorded stay where its own map put them"), text);
  const go = q(card, '[data-scanfix="apply"]');
  check("Card: the button waits for an outline", !!go && go.disabled === true && text.includes("Choose the room's outline first."));
  go.click();
  await settle();
  check("Card: pressed without an outline, nothing is sent", sent(h, "padspan_ha/scan_correct_apply").length === 0);

  const rect = q(card, '[data-scanfix="outline-rectangle"]');
  rect.checked = true;
  rect.dispatchEvent(new Event("change"));
  await settle();
  root = await render(h);
  const pv = sent(h, "padspan_ha/scan_correct_preview");
  check("Card: choosing an outline asks again with it", pv.length === 2 && JSON.stringify(pv[1]) === JSON.stringify(
    { type: "padspan_ha/scan_correct_preview", scan_id: "s1", map_id: "n1", room: "Kitchen", outline: "rectangle" }), pv);
  const go2 = q(root, '[data-scanfix="apply"]');
  check("Card: the button is ready once an outline is chosen", !!go2 && !go2.disabled);
  go2.click();
  await settle();
  root = await render(h);
  check("Apply: exactly what the server takes", JSON.stringify(sent(h, "padspan_ha/scan_correct_apply")) === JSON.stringify(
    [{ type: "padspan_ha/scan_correct_apply", scan_id: "s1", map_id: "n1", room: "Kitchen", outline: "rectangle" }]), h.calls);
  const after = (q(root, '[data-scanfix="card"]') || {}).textContent || "";
  check("Apply: says the plan's new size and what moved, and where the backup is", after.includes("Corrected: the plan is now 8.5 m by 6.4 m.")
    && after.includes("12 things on it moved with it.") && after.includes("Manage → Data → Backup & Restore") && h.refreshed === 1, after);
  check("Apply: read again, the plan has the size the scan says, and Undo is offered", after.includes("This plan already has the size this scan says.")
    && !q(root, '[data-scanfix="apply"]') && !!q(root, '[data-scanfix="undo"]'), after);
  q(root, '[data-scanfix="undo"]').click();
  await settle();
  root = await render(h);
  check("Undo: the plan's own, once", JSON.stringify(sent(h, "padspan_ha/scan_correct_undo")) === JSON.stringify([{ type: "padspan_ha/scan_correct_undo", map_id: "n1" }]));
  const undone = (q(root, '[data-scanfix="card"]') || {}).textContent || "";
  check("Undo: said, and the correction offered again", undone.includes("Put back as it was.") && !!q(root, '[data-scanfix="apply"]') && !q(root, '[data-scanfix="undo"]'), undone);
}
{
  const h = house({ applyFails: true });
  let root = await render(h);
  q(rowOf(root, "Kitchen scan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const r = q(root, '[data-scanfix="outline-scanned"]');
  r.checked = true; r.dispatchEvent(new Event("change"));
  await settle();
  root = await render(h);
  q(root, '[data-scanfix="apply"]').click();
  await settle();
  root = await render(h);
  const text = (q(root, '[data-scanfix="card"]') || {}).textContent || "";
  check("Refused: the server's words said, the button still there", text.includes("The safety backup couldn't be made, so nothing was changed.") && !!q(root, '[data-scanfix="apply"]'), text);
}
{
  const h = house({ noRoom: true });
  let root = await render(h);
  q(rowOf(root, "Kitchen scan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const text = (q(root, '[data-scanfix="card"]') || {}).textContent || "";
  check("No room: said plainly, no button to press", text.includes("No plan of this floor has a room traced that this scan could be.") && !q(root, '[data-scanfix="apply"]'), text);
}

// ── The scan placed on its room already says which way round it lies (scan_correct.py turn_placed, review 2026-12-29 B4):
// that way shown picked and said so, nothing waits; his other pick is sent as his answer, and the scan turns with it ──
{
  const h = house({ square: true, placedWay: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  let card = q(root, '[data-scanfix="card"]');
  check("Placed way: the way the scan lies shown picked, and said", q(card, '[data-scanfix="way-1"]').checked && !q(card, '[data-scanfix="way-0"]').checked
    && card.textContent.includes("Picked as the scan lies on the room now. If it lies the other way, pick that: the scan turns with it."), card.textContent);
  const r0 = q(card, '[data-scanfix="outline-rectangle"]');
  r0.checked = true; r0.dispatchEvent(new Event("change"));
  await settle(); root = await render(h); card = q(root, '[data-scanfix="card"]');
  check("Placed way: nothing waits for a pick", !q(card, '[data-scanfix="apply"]').disabled && !card.textContent.includes("Pick which way the room lies first."));
  const w0 = q(card, '[data-scanfix="way-0"]');
  w0.checked = true; w0.dispatchEvent(new Event("change"));
  await settle(); root = await render(h); card = q(root, '[data-scanfix="card"]');
  const pv = sent(h, "padspan_ha/scan_correct_preview");
  check("Placed way: his other pick asked as his answer", pv[pv.length - 1].turn === false && q(card, '[data-scanfix="way-0"]').checked
    && !card.textContent.includes("Picked as the scan lies on the room now."), pv[pv.length - 1]);
  q(card, '[data-scanfix="apply"]').click();
  await settle();
  const ap = sent(h, "padspan_ha/scan_correct_apply");
  check("Placed way: apply sends his answer", ap.length === 1 && ap[0].turn === false, ap);
}

// ── A room that could lie either way round: both said and drawn, neither picked; the correction waits for the pick ──
{
  const h = house({ square: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  let card = q(root, '[data-scanfix="card"]');
  const ways = q(card, '[data-scanfix="ways"]'), says = all(card, '[data-scanfix="way-says"]').map(w => w.textContent);
  check("Ways: both said side by side, each drawn, neither picked", !!ways && says.length === 2
    && says[0] === "Overall the plan is 23% too big.Drawn 17% too tall for its width: from one room, not yet confirmed." && says[1] === "Overall the plan is 23% too big."
    && all(ways, '[data-scanfix="drawing"]').length === 2 && !q(card, '[data-scanfix="way-0"]').checked && !q(card, '[data-scanfix="way-1"]').checked
    && ways.textContent.includes("As laid") && ways.textContent.includes("Turned a quarter"), says);
  const r0 = q(card, '[data-scanfix="outline-rectangle"]');
  r0.checked = true; r0.dispatchEvent(new Event("change"));
  await settle();
  root = await render(h);
  card = q(root, '[data-scanfix="card"]');
  check("Ways: with the outline chosen, the correction still waits for the way round", q(card, '[data-scanfix="apply"]').disabled === true
    && card.textContent.includes("Pick which way the room lies first."));
  q(card, '[data-scanfix="apply"]').click();
  await settle();
  check("Ways: pressed before the pick, nothing is sent", sent(h, "padspan_ha/scan_correct_apply").length === 0);
  check("Ways: a question, so the line-up by hand is offered beside it", !!q(card, '[data-scanfix="hand-open"]')
    && card.textContent.includes("Or line the scan up yourself"));
  const w1 = q(card, '[data-scanfix="way-1"]');
  w1.checked = true; w1.dispatchEvent(new Event("change"));
  await settle();
  root = await render(h);
  card = q(root, '[data-scanfix="card"]');
  const pv = sent(h, "padspan_ha/scan_correct_preview");
  check("Ways: picked, it asks again with that way said", JSON.stringify(pv[pv.length - 1]) === JSON.stringify(
    { type: "padspan_ha/scan_correct_preview", scan_id: "s1", map_id: "n1", room: "Kitchen", outline: "rectangle", turn: true })
    && q(card, '[data-scanfix="way-1"]').checked && !q(card, '[data-scanfix="apply"]').disabled, pv);
  q(card, '[data-scanfix="apply"]').click();
  await settle();
  check("Ways: apply sends the way said", JSON.stringify(sent(h, "padspan_ha/scan_correct_apply")) === JSON.stringify(
    [{ type: "padspan_ha/scan_correct_apply", scan_id: "s1", map_id: "n1", room: "Kitchen", outline: "rectangle", turn: true }]), h.calls);
  const h2 = house({ square: true });
  root = await render(h2);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h2);
  const w0 = q(root, '[data-scanfix="way-0"]');
  w0.checked = true; w0.dispatchEvent(new Event("change"));
  await settle();
  const pv2 = sent(h2, "padspan_ha/scan_correct_preview");
  check("Ways: the way as laid is said too (turn false), never left to a default", pv2[pv2.length - 1].turn === false, pv2);
  const h3 = house();
  root = await render(h3);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h3);
  check("Ways: not asked on a room that can lie only one way", !q(root, '[data-scanfix="ways"]') && !q(root, '[data-scanfix="way-0"]'));
  const quiet = q(root, '[data-scanfix="hand-open"]');
  check("By hand: on a correction with no question, a quiet link to line it up by hand", !!quiet && !(q(root, '[data-scanfix="card"]').textContent || "").includes("Or line the scan up yourself"));
}
{
  const h = house({ shaped: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const text = (q(root, '[data-scanfix="card"]') || {}).textContent || "";
  check("Shaped: one scale both ways, from its area, said", text.includes("Overall the plan is 11% too big.") && !text.includes("Drawn ")
    && text.includes("The room isn't a rectangle, so its walls can't give each direction its own scale: one scale is used both ways, from its area."), text);
}
{
  const h = house({ poorMatch: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  let card = q(root, '[data-scanfix="card"]');
  const text = card ? card.textContent : "";
  const sel = card && q(card, '[data-scanfix="room"]');
  check("Warning: a poor match said with its reason, the whole correction shown, the room picker kept", text.includes("share only 59% of their area once fitted")
    && !!q(card, '[data-scanfix="moves"]') && !!sel && sel.options.length === 2, text);
  check("Warning: the line-up by hand offered beside it", !!q(card, '[data-scanfix="hand-open"]') && text.includes("Or line the scan up yourself"));
  const r = q(card, '[data-scanfix="outline-rectangle"]');
  r.checked = true; r.dispatchEvent(new Event("change"));
  await settle();
  root = await render(h);
  const go = q(root, '[data-scanfix="apply"]');
  check("Warning: the button says it corrects anyway", !!go && go.textContent === "Correct it anyway" && !go.disabled);
  go.click();
  await settle();
  check("Warning: corrected anyway, the warning accepted in what is sent", JSON.stringify(sent(h, "padspan_ha/scan_correct_apply")) === JSON.stringify(
    [{ type: "padspan_ha/scan_correct_apply", scan_id: "s1", map_id: "n1", room: "Kitchen", outline: "rectangle", accept_warning: true }]), h.calls);
  const h2 = house({ poorMatch: true });
  root = await render(h2);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h2);
  const sel2 = q(root, '[data-scanfix="room"]');
  sel2.value = JSON.stringify(["n1", "Pantry"]);
  sel2.dispatchEvent(new Event("change"));
  await settle();
  root = await render(h2);
  const pv = sent(h2, "padspan_ha/scan_correct_preview");
  card = q(root, '[data-scanfix="card"]');
  check("Warning: another room picked is asked for, and with no warning the button is the usual one", JSON.stringify(pv[pv.length - 1]) === JSON.stringify(
    { type: "padspan_ha/scan_correct_preview", scan_id: "s1", map_id: "n1", room: "Pantry" })
    && !card.textContent.includes("share only") && q(card, '[data-scanfix="apply"]').textContent === "Correct the plan from this scan", pv);
}
// A scan whose walls PadSpan couldn't close into an outline (rooms: [], its walls' ends kept): its row still offers the
// check, which says what is wrong and offers the line-up by hand (it needs no outline).
const OPEN = { ...S1, scan: { rooms: [], corners: [[0, 0], [1, 0], [1, 1], [0, 1]] } };
const NOWALLS = { ...S1, scan: { rooms: [], corners: [] } };
check("No outline: a scan with walls but no room outline is a scan to check; one with neither is not", SC.scansOn([N1, OPEN], "main").length === 1
  && SC.scansOn([N1, NOWALLS], "main").length === 0 && SC.scansOn([OPEN, { ...S1, id: "s9", created: "2026-12-01" }], "main")[0].id === "s9", "an outlined scan first");
for (const [name, o] of [["Refused (no fit)", { noFit: true }], ["No room to match", { noRoom: true }], ["No outline", { noOutline: true, maps: [N1, OPEN, UP, BARE] }]]) {
  const h = house(o);
  let root = await render(h);
  q(rowOf(root, "Kitchen scan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const card = q(root, '[data-scanfix="card"]');
  check(`${name}: the line-up by hand offered`, !!q(card, '[data-scanfix="hand-open"]') && card.textContent.includes("Or line the scan up yourself")
    && !q(card, '[data-scanfix="apply"]'), card && card.textContent);
}

// ── Several rooms: each listed and ticked, the rooms together confirmed, a disagreement named, a later scan's check ──
{
  const h = house({ rooms: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  let card = q(root, '[data-scanfix="card"]');
  const list = q(card, '[data-scanfix="rooms"]'), rows = all(card, '[data-scanfix="room-row"]').map(r => r.textContent);
  check("Rooms: each room listed with its scan, its size and what it says of the plan", !!list && rows.length === 2
    && rows[0] === "Kitchen (Kitchen scan), 3.4 m by 2.4 m: 21% too big, 6% too tall" && rows[1] === "Den (Den scan), 3.0 m by 2.0 m: 21% too big, 6% too tall", rows);
  check("Rooms: each ticked, none left out", all(card, '[data-scanfix="room-use"]').every(c => c.checked && !c.disabled));
  check("Rooms: the rooms together, confirmed by their number", card.textContent.includes("Drawn 6% too tall for its width: confirmed by 2 rooms.")
    && !card.textContent.includes("not yet confirmed") && !q(card, '[data-scanfix="rooms-disagree"]'), card.textContent);
  const den = all(card, '[data-scanfix="room-use"]')[1];
  den.checked = false; den.dispatchEvent(new Event("change"));
  await settle();
  root = await render(h);
  card = q(root, '[data-scanfix="card"]');
  const pv = sent(h, "padspan_ha/scan_correct_preview");
  check("Rooms: unticking a room asks again with it left out", JSON.stringify(pv[pv.length - 1]) === JSON.stringify(
    { type: "padspan_ha/scan_correct_preview", scan_id: "s1", map_id: "n1", room: "Kitchen", leave_out: ["Den"] }), pv);
  const ticks = all(card, '[data-scanfix="room-use"]');
  check("Rooms: left out it is still said, and the last room ticked can't be unticked", ticks.length === 2 && ticks[0].checked && ticks[0].disabled && !ticks[1].checked
    && card.textContent.includes("Drawn 6% too tall for its width: from one room, not yet confirmed."), card.textContent);
  const r = q(card, '[data-scanfix="outline-rectangle"]');
  r.checked = true; r.dispatchEvent(new Event("change"));
  await settle();
  root = await render(h);
  q(root, '[data-scanfix="apply"]').click();
  await settle();
  check("Rooms: apply sends the room left out", JSON.stringify(sent(h, "padspan_ha/scan_correct_apply")) === JSON.stringify(
    [{ type: "padspan_ha/scan_correct_apply", scan_id: "s1", map_id: "n1", room: "Kitchen", outline: "rectangle", leave_out: ["Den"] }]), h.calls);
}
{
  const h = house({ rooms: true, disagree: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const card = q(root, '[data-scanfix="card"]'), said = q(card, '[data-scanfix="rooms-disagree"]');
  check("Rooms disagree: named, each with what it says, the tick to leave one out", !!said
    && said.textContent === "The rooms disagree: Kitchen says 6% too tall, Den says 8% too wide.One of them is off: untick the one scanned or traced wrong to leave it out, or check both.",
    said && said.textContent);
  check("Rooms disagree: none left out for the owner", all(card, '[data-scanfix="room-use"]').every(c => c.checked)
    && !sent(h, "padspan_ha/scan_correct_preview").some(c => c.leave_out), h.calls);
  check("Rooms disagree: the stretch said plainly, not confirmed", card.textContent.includes("Drawn 6% too tall for its width.") && !card.textContent.includes("confirmed by"));
}
// A scan nothing ties to a room (review 2026-12-22 B6): never joined by its name; named, with a way to pick its room,
// which opens that scan's own check.
{
  const h = house({ unplaced: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const rowU = q(root, '[data-scanfix="unplaced-row"]');
  check("Unplaced: the scan named, said not used, with a way to pick its room", !!rowU
    && rowU.textContent === "Den closet isn't used here: nothing says which room it is of, and its name alone can't.Pick its room", rowU && rowU.textContent);
  q(rowU, '[data-scanfix="unplaced-open"]').click();
  await settle();
  const pv = sent(h, "padspan_ha/scan_correct_preview");
  check("Unplaced: Pick its room opens that scan's own check", JSON.stringify(pv[pv.length - 1]) === JSON.stringify(
    { type: "padspan_ha/scan_correct_preview", scan_id: "s9" }), pv);
}
// Where the scans go (scan_correct.py "Where a scan lies", 2026-12-29): a placed scan carried with the plan, said with how
// far it moves, its turn kept; a scan used but not placed left as it is, named with a way to place it (its own check);
// beside the Undo, what the correction did with this scan.
{
  const h = house({ placing: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const card = q(root, '[data-scanfix="card"]');
  const moved = q(card, '[data-scanfix="placing-carried"]'), left = q(card, '[data-scanfix="placing-left"]');
  check("Placing: a placed scan said carried with the plan, how far, its turn kept", !!moved && moved.textContent === "Lounge scan moves 11 cm with the plan, its turn kept.",
    moved && moved.textContent);
  check("Placing: a scan not placed said left as it is, with a way to place it", !!left
    && left.textContent === "Den scan isn't placed in the house yet, so this correction leaves it where it is.Place it", left && left.textContent);
  check("Placing: nothing said of the scan pressed, laid on its room", !q(card, '[data-scanfix="placing-own"]'));
  q(left, '[data-scanfix="placing-open"]').click();
  await settle();
  const pv = sent(h, "padspan_ha/scan_correct_preview");
  check("Placing: Place it opens that scan's own check", JSON.stringify(pv[pv.length - 1]) === JSON.stringify({ type: "padspan_ha/scan_correct_preview", scan_id: "s2" }), pv);
}
{
  const h = house({ placing: true });
  h.applied = true;
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const said = q(root, '[data-scanfix="undo-placed"]');
  check("Placing: beside the Undo, what the correction did with this scan", !!said && said.textContent === "It moved with the plan, its turn kept.", said && said.textContent);
}
{
  const h = house({ placing: true, placedElsewhere: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const own = q(root, '[data-scanfix="placing-own"]');
  check("Placing: a placed scan laid on this room said, with how far it moves", !!own
    && own.textContent === "This scan is laid afresh: turned 90°, moved 2.4 m.", own && own.textContent);
}
// Place it, the whole way (review 2026-12-29 B5): the left scan's own check, the plan right already, offers to place it
// alone; the way it lies asked first; pressed, only the scan is placed, said, and its Undo says where.
{
  const S2 = { ...S1, id: "s2", name: "Den scan", created: "2026-12-19" };
  const h = house({ placing: true, placeAlone: true, maps: [N1, S1, S2, UP, BARE], tfs: { ...TFS, s2: { scale_x_m: 3.0, scale_y_m: 2.0 } } });
  let root = await render(h);
  q(rowOf(root, "Kitchen scan"), '[data-scanfix="open"]').click();
  await settle(); root = await render(h);
  q(q(root, '[data-scanfix="placing-left"]'), '[data-scanfix="placing-open"]').click();
  await settle(); root = await render(h);
  let card = q(rowOf(root, "Den scan"), '[data-scanfix="card"]');
  check("Place it: the left scan's check opens on its own row", !!card && all(root, '[data-scanfix="card"]').length === 1);
  let alone = card && q(card, '[data-scanfix="place-alone"]'), go = alone && q(alone, '[data-scanfix="place-alone-go"]');
  if (!card) card = q(root, '[data-scanfix="card"]') || el("div", {});           // said above; the rest still run
  check("Place it: the left scan's check offers to place it, the plan being right already", !!alone && card.textContent.includes("This plan already has the size this scan says.")
    && alone.textContent.startsWith("This scan isn't on Den yet. Place it there: only the scan moves, the plan stays as it is.") && !!go && go.textContent === "Place the scan on Den",
    card.textContent);
  check("Place it: the way it lies asked first, the button waiting", !!q(card, '[data-scanfix="lays"]') && !!go && go.disabled === true && alone.textContent.includes("Pick which way the scan lies first."));
  const r2 = q(card, '[data-scanfix="lay-1"]') || el("input", {});
  r2.checked = true; r2.dispatchEvent(new Event("change")); await settle(); root = await render(h); card = q(rowOf(root, "Den scan"), '[data-scanfix="card"]') || el("div", {});
  go = q(card, '[data-scanfix="place-alone-go"]');
  check("Place it: picked, the button is ready", !!go && !go.disabled);
  if (go) go.click();
  await settle(); root = await render(h); card = q(rowOf(root, "Den scan"), '[data-scanfix="card"]') || el("div", {});
  const ap = sent(h, "padspan_ha/scan_correct_apply");
  check("Place it: the press sends the scan, its room and his pick", ap.length === 1 && ap[0].scan_id === "s2" && ap[0].map_id === "n1" && ap[0].room === "Den" && ap[0].lay === 2, ap);
  check("Place it: placed, said, and its Undo says where", card.textContent.includes("The scan now lies on Den.") && card.textContent.includes("This scan was placed on Den.")
    && !q(card, '[data-scanfix="place-alone"]'), card.textContent);
}
// The scan laid afresh where two ways of laying it tie: both drawn, each with the scan's own picture where it would lie,
// neither picked; the correction waits for his pick, which is sent as he made it.
{
  const h = house({ lays: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  let card = q(root, '[data-scanfix="card"]');
  const box = q(card, '[data-scanfix="lays"]');
  const pics = box ? all(box, '[data-scanfix="scan-picture"]') : [];
  check("Lays: both ways drawn, each with the scan's own picture laid where it would lie", !!box && all(box, '[data-scanfix="drawing"]').length === 2 && pics.length === 2
    && pics[0].getAttribute("transform") === "matrix(340.00 0.00 0.00 280.00 130.00 124.00)", pics.map(x => x.getAttribute("transform")));
  check("Lays: neither picked, asked plainly", !all(box, 'input[type="radio"]').some(r => r.checked)
    && box.textContent.startsWith("This scan covers the room about as well more than one way round, so PadSpan can't tell which way it lies."), box && box.textContent);
  const o = q(card, '[data-scanfix="outline-rectangle"]');
  o.checked = true; o.dispatchEvent(new Event("change")); await settle(); root = await render(h); card = q(root, '[data-scanfix="card"]');
  check("Lays: the button waits for his pick", q(card, '[data-scanfix="apply"]').disabled === true && card.textContent.includes("Pick which way the scan lies first."), card.textContent);
  check("Report: the way round asked", h.told.includes("scan_correct:way_asked"), h.told);
  const r2 = q(card, '[data-scanfix="lay-1"]');
  r2.checked = true; r2.dispatchEvent(new Event("change")); await settle(); root = await render(h); card = q(root, '[data-scanfix="card"]');
  const pv = sent(h, "padspan_ha/scan_correct_preview");
  check("Lays: his pick asked again as he made it", pv[pv.length - 1].lay === 2, pv[pv.length - 1]);
  const go = q(card, '[data-scanfix="apply"]');
  check("Lays: picked, the button is ready", !!go && !go.disabled);
  go.click(); await settle();
  const ap = sent(h, "padspan_ha/scan_correct_apply");
  check("Lays: apply sends his pick", ap.length === 1 && ap[0].lay === 2, ap);
}
for (const [name, o, said] of [["agrees", { check: true }, "Checked against the plan's correction: this scan agrees within 2%."],
  ["still off", { checkOff: true }, "Checked against the plan's correction: this scan says the plan is still 6% too tall."]]) {
  const h = house(o);
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const c = q(root, '[data-scanfix="check"]');
  check(`Check (${name}): a later scan said against the plan's correction`, !!c && c.textContent === said, c && c.textContent);
}
{
  const h = house();
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  check("One room: no list of rooms and no check, as before", !q(root, '[data-scanfix="rooms"]') && !q(root, '[data-scanfix="check"]'));
}

// ── The room picked at upload: a line where the plan doesn't trace it, or it is gone ──
for (const [name, o, said] of [["not on this plan", { pick: "not_here" }, "Kitchen isn't traced on this plan; its shape from the house is used."],
  ["on no plan", { pick: "nowhere" }, "No plan of this floor has Kitchen traced; its shape from the house is used."],
  ["gone", { noRoom: true, pickGone: true }, "Cooking was picked for this scan when it was added, but the house has no room of that name any more (renamed or removed), so the room is found as before."]]) {
  const h = house(o);
  let root = await render(h);
  q(rowOf(root, "Kitchen scan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const k = q(root, '[data-scanfix="pick"]');
  check(`Pick (${name}): said in one plain line`, !!k && k.textContent === said, k && k.textContent);
}
{
  const h = house({ pick: "traced" });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  check("Pick (traced): nothing more to say", !q(root, '[data-scanfix="pick"]') && !!q(root, '[data-scanfix="card"]'));
}

// ── The size note ──
{
  const tf = (sx, sy) => ({ scale_x_m: sx, scale_y_m: sy });
  const A = { id: "a", name: "Main", floor_id: "main", image: { width: 1131, height: 1600 } };
  const B = { id: "b", name: "Upper", floor_id: "upper", image: { width: 840, height: 1015 } };
  const both = { a: tf(10.0364, 14.1983), b: tf(10.0364, 14.1983) };
  check("Size note: quiet on a plan whose metre is the same share of its picture both ways", SC.sizeLooksWrong(A, [A], { a: tf(10.0364, 14.1983) }) === null);
  check("Size note: quiet on a plan 10 % off (inside the margin)", SC.sizeLooksWrong(A, [A], { a: tf(10.0364, 14.1983 * 1.1) }) === null);
  const w = SC.sizeLooksWrong(B, [A, B], both);
  check("Size note: a plan given another floor's size, its picture another shape, is said (17 % across)", w && w.why === "pixels" && Math.round(w.off * 100) === 17 && w.across === true, w);
  check("Size note: the plan whose size was copied is not", SC.sizeLooksWrong(A, [A, B], both) === null);
  const B2 = { ...B, image: { width: 761, height: 1015 } };
  const same = SC.sizeLooksWrong(B2, [A, B2], { a: both.a, b: tf(10.0364, 14.1983) });
  check("Size note: exactly another floor's size, a little off square: said, naming that plan", same && same.why === "same" && same.other === "Main", same);
  check("Size note: never on a scan, a sketch or a blank floor", ["scan", "sketch", "blank"].every(k => SC.sizeLooksWrong({ ...B, kind: k }, [A, B], both) === null));
  check("Size note: never on a plan with no scale", SC.sizeLooksWrong(B, [A, B], { a: both.a }) === null);

  // Only where the plan's floor has a room scan: a house that never scanned a room sees no change.
  const h0 = house({ maps: [A, B], tfs: both });
  let root = await render(h0);
  check("Size note: quiet on a floor without a room scan, however lopsided the plan", all(root, '[data-scanfix="size-note"]').length === 0
    && !!SC.sizeLooksWrong(B, [A, B], both));
  const h0b = house({ maps: [A, B, { ...S1, floor_id: "main" }], tfs: { ...both, s1: TFS.s1 } });
  root = await render(h0b);
  check("Size note: quiet where only another floor has a room scan", all(root, '[data-scanfix="size-note"]').length === 0);
  const SU = { ...S1, floor_id: "upper" }, withScan = { ...both, s1: TFS.s1 };
  const h = house({ maps: [A, B, SU], tfs: withScan });
  root = await render(h);
  const notes = all(root, '[data-scanfix="size-note"]');
  check("Size note: on the Library, on that plan's row only", notes.length === 1 && !!q(rowOf(root, "Upper"), '[data-scanfix="size-note"]')
    && notes[0].textContent.includes("a metre takes 17% more of its picture across than down."), notes.map(n => n.textContent));
  q(notes[0], '[data-scanfix="note-scan"]').click();
  check("Size note: Scan a room opens the room scan's walk-through", RP.walking(h.ctx));
  const hh = house({ maps: [A, B, SU], tfs: withScan });
  root = await render(hh);
  q(q(root, '[data-scanfix="size-note"]'), '[data-scanfix="note-hide"]').click();
  await settle();
  root = await render(hh);
  check("Size note: Hide ends it for that plan, kept on the plan's own record", !q(root, '[data-scanfix="size-note"]')
    && JSON.stringify(sent(hh, "padspan_ha/scan_correct_hide_note")) === JSON.stringify([{ type: "padspan_ha/scan_correct_hide_note", map_id: "b" }]), hh.calls);
  const hk = house({ maps: [A, { ...B, size_note_hidden: true }, SU], tfs: withScan });
  root = await render(hk);
  check("Size note: a plan whose note was hidden stays quiet", !q(root, '[data-scanfix="size-note"]'));
  const h2 = house({ maps: [A, B, SU], tfs: withScan });
  root = await render(h2);
  q(q(root, '[data-scanfix="size-note"]'), '[data-scanfix="note-measure"]').click();
  await settle();
  check("Size note: Measure opens the plan in Edit", h2.state.mapsTab === "edit" && h2.state.activeMapId === "b", [h2.state.mapsTab, h2.state.activeMapId]);
  const h3 = house({ maps: [A, B, SU], tfs: withScan });
  root = await render(h3);
  check("Size note: with a scan of its floor in but no room traced to match it to, it still offers to scan",
    !!q(q(root, '[data-scanfix="size-note"]'), '[data-scanfix="note-scan"]') && !q(root, '[data-scanfix="note-check"]'));
  const h4 = house({ maps: [A, { ...B, room_bounds: { Den: { type: "poly", points: KITCHEN } } }, SU], tfs: withScan });
  root = await render(h4);
  q(q(root, '[data-scanfix="size-note"]'), '[data-scanfix="note-check"]').click();
  await settle();
  root = await render(h4);
  check("Size note: with a room traced and a scan in, it checks the plan against it, the card under that plan",
    !!q(rowOf(root, "Upper"), '[data-scanfix="card"]') && sent(h4, "padspan_ha/scan_correct_preview").length === 1);
}
{
  const w = (f, rooms, size) => SC.sizeWords({ factor: f, size: size || SIZE(f, rooms) }).join(" | ");
  check("Words: size and stretch apart, as the owner's example", w([1 / 1.14, 1 / 1.33]) === "Overall the plan is 23% too big. | Drawn 17% too tall for its width: from one room, not yet confirmed.", w([1 / 1.14, 1 / 1.33]));
  check("Words: drawn too wide, too small overall", w([1.1, 1.3]) === "Overall the plan is 16% too small. | Drawn 18% too wide for its height: from one room, not yet confirmed.", w([1.1, 1.3]));
  check("Words: under 3 % between across and down, the size alone", w([0.85, 0.84]) === "Overall the plan is 18% too big." && w([0.996, 1.004]) === "Overall the plan's size is right, within 1%.");
  check("Words: a stretch several rooms agree on is confirmed by them", w([1 / 1.14, 1 / 1.33], 3) === "Overall the plan is 23% too big. | Drawn 17% too tall for its width: confirmed by 3 rooms.",
    w([1 / 1.14, 1 / 1.33], 3));
  const f2 = [1 / 1.14, 1 / 1.33], dis = SC.sizeWords({ factor: f2, size: { ...SIZE(f2, 2), agree: false } }).join(" | ");
  check("Words: rooms that disagree: the stretch said plainly, neither unconfirmed nor confirmed", dis === "Overall the plan is 23% too big. | Drawn 17% too tall for its width.", dis);
  check("Words: several rooms that agree on no stretch say so", w([0.85, 0.84], 2) === "Overall the plan is 18% too big. | No stretch: confirmed by 2 rooms.", w([0.85, 0.84], 2));
  check("Words: the stretch the server says, not one worked out here", w([0.85, 0.8], 1, { overall: 0.8246, stretch: 1.0625, stretched: false, rooms: 1 }) === "Overall the plan is 21% too big.");
}

// ── A whole floor's scan: each plan with its tick and its sizes, said how they are corrected; unticked, asked again ──
{
  const h = house({ floor: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click(); await settle(); root = await render(h);
  const fl = q(root, '[data-scanfix="floor"]'), ticks = () => all(root, '[data-scanfix="plan-use"]');
  check("Whole floor: said corrected together, each plan ticked with its sizes and the scan's cover", !!fl && fl.textContent.includes("the plans are corrected together, as one floor.")
    && !fl.textContent.includes("by the same amount") && !fl.textContent.includes("It lies turned on the floor")
    && ticks().length === 2 && ticks().every(c => c.checked) && fl.textContent.includes("Bare plan") && fl.textContent.includes("The scan covers 95% of its rooms"), fl && fl.textContent);
  const b1 = ticks()[1]; b1.checked = false; b1.dispatchEvent(new Event("change")); await settle(); root = await render(h);
  const sentQ = h.calls.filter(c => c.type === "padspan_ha/scan_correct_preview").pop();
  check("Whole floor: a plan unticked is asked again without it, said left as it is, the last one ticked can't be unticked", JSON.stringify(sentQ.leave_plans) === JSON.stringify(["b1"])
    && q(root, '[data-scanfix="floor"]').textContent.includes("Left as it is.") && ticks()[0].disabled === true, [sentQ, q(root, '[data-scanfix="floor"]').textContent]);
  const r = q(root, '[data-scanfix="outline-rectangle"]'); r.checked = true; r.dispatchEvent(new Event("change")); await settle(); root = await render(h);
  q(root, '[data-scanfix="apply"]').click(); await settle();
  check("Whole floor: the correction sent without the plan unticked", JSON.stringify(h.calls.filter(c => c.type === "padspan_ha/scan_correct_apply").pop().leave_plans) === JSON.stringify(["b1"]));
  check("Whole floor: a plan unticked is counted", h.told.includes("scan_correct:plan_unticked"), h.told);
}

// ── A whole floor after review (2026-12-21): a plan turned on the floor said on its row (C4); the rooms together that
//    could lie either way round asked as one room is, in the floor's words (B3) ──
{
  const h = house({ floor: true, floorTurned: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click(); await settle(); root = await render(h);
  const rows = all(root, '[data-scanfix="plan-row"]').map(r => r.textContent);
  const turned = "It lies turned on the floor, so it takes the floor's size with one scale both ways, not its stretch.";
  check("Whole floor: a plan turned on the floor says it takes one scale, the others nothing", rows.length === 2 && !rows[0].includes(turned) && rows[1].includes(turned), rows);
  const h2 = house({ floor: true, square: true });
  root = await render(h2);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click(); await settle(); root = await render(h2);
  const ways = q(root, '[data-scanfix="ways"]');
  check("Whole floor: rooms together that could lie either way round asked in the floor's words, both drawn, neither picked", !!ways
    && ways.textContent.includes("These rooms together are nearly square, so the scan could lie either way round on them") && !ways.textContent.includes("This room is nearly square")
    && all(ways, '[data-scanfix="drawing"]').length === 2 && !q(root, '[data-scanfix="way-0"]').checked && !q(root, '[data-scanfix="way-1"]').checked
    && !!q(root, '[data-scanfix="floor"]') && q(root, '[data-scanfix="apply"]').disabled === true, ways && ways.textContent);
  const w1 = q(root, '[data-scanfix="way-1"]'); w1.checked = true; w1.dispatchEvent(new Event("change")); await settle(); root = await render(h2);
  const r = q(root, '[data-scanfix="outline-rectangle"]'); r.checked = true; r.dispatchEvent(new Event("change")); await settle(); root = await render(h2);
  q(root, '[data-scanfix="apply"]').click(); await settle();
  check("Whole floor: the way picked is sent with the correction", sent(h2, "padspan_ha/scan_correct_apply").pop().turn === true, h2.calls);
}

// ── A whole floor corrected "each" (review 2026-12-22 B3): each plan that could lie either way asked on its own row,
//    drawn on its own picture, its answer sent as its own; the correction waits until every one is said ──
{
  const h = house({ floorEach: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click(); await settle(); root = await render(h);
  const a = q(root, '[data-scanfix="ways-n1"]'), b = q(root, '[data-scanfix="ways-b1"]');
  check("Each plan's way: both plans asked on their own rows, each drawn both ways, none picked, apply waits", !!a && !!b && !q(root, '[data-scanfix="ways"]')
    && a.textContent.startsWith("Main plan: its rooms are nearly square") && b.textContent.startsWith("Bare plan: its rooms are nearly square")
    && all(a, '[data-scanfix="drawing"]').length === 2 && all(b, '[data-scanfix="drawing"]').length === 2
    && all(root, '[data-scanfix^="way-"]').every(r => r.tagName !== "INPUT" || !r.checked) && q(root, '[data-scanfix="apply"]').disabled === true, [a && a.textContent, b && b.textContent]);
  const n0 = q(root, '[data-scanfix="way-n1-0"]'); n0.checked = true; n0.dispatchEvent(new Event("change")); await settle(); root = await render(h);
  let last = sent(h, "padspan_ha/scan_correct_preview").pop();
  check("Each plan's way: one plan's answer is its own, the other still asked", JSON.stringify(last.turns) === JSON.stringify({ n1: false }) && last.turn === undefined
    && q(root, '[data-scanfix="way-n1-0"]').checked && !q(root, '[data-scanfix="way-b1-0"]').checked && !q(root, '[data-scanfix="way-b1-1"]').checked
    && q(root, '[data-scanfix="apply"]').disabled === true, last);
  const b1 = q(root, '[data-scanfix="way-b1-1"]'); b1.checked = true; b1.dispatchEvent(new Event("change")); await settle(); root = await render(h);
  last = sent(h, "padspan_ha/scan_correct_preview").pop();
  check("Each plan's way: the other plan answered the other way, both kept", JSON.stringify(last.turns) === JSON.stringify({ n1: false, b1: true }), last);
  const r = q(root, '[data-scanfix="outline-rectangle"]'); if (r) { r.checked = true; r.dispatchEvent(new Event("change")); await settle(); root = await render(h); }
  q(root, '[data-scanfix="apply"]').click(); await settle();
  check("Each plan's way: the correction sends each plan's own answer", JSON.stringify(sent(h, "padspan_ha/scan_correct_apply").pop().turns) === JSON.stringify({ n1: false, b1: true }), h.calls);
}

// ── A whole floor "each" whose scan is placed (recheck 2026-12-29 A-1): each plan's way and the scan's half turn shown,
//    the scan's own picked and said; nothing waits; applying sends nothing he didn't pick; his other pick is sent ──
{
  const h = house({ floorEach: true, floorPlaced: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click(); await settle(); root = await render(h);
  const b = q(root, '[data-scanfix="ways-b1"]'), lays = q(root, '[data-scanfix="lays"]');
  check("Floor placed: each plan's way drawn as the scan lays it, picked, not a pick of its own (C-f)", !!b && q(root, '[data-scanfix="way-b1-1"]').checked && q(root, '[data-scanfix="way-n1-0"]').checked
    && q(root, '[data-scanfix="way-b1-0"]').disabled === true && b.textContent.startsWith("Bare plan: its way round follows the scan, the one it lies in drawn picked."), b && b.textContent);
  check("Floor placed: the scan's half turn shown, its own way picked, marked and said", !!lays && q(lays, '[data-scanfix="lay-1"]').checked && !q(lays, '[data-scanfix="lay-0"]').checked
    && lays.textContent.startsWith("The scan could lie on these rooms more than one way round. Where it lies now is marked and picked first.") && lays.textContent.includes("Way 2: where it lies now"),
    lays && lays.textContent);
  const r = q(root, '[data-scanfix="outline-rectangle"]'); if (r) { r.checked = true; r.dispatchEvent(new Event("change")); await settle(); root = await render(h); }
  const go = q(root, '[data-scanfix="apply"]');
  check("Floor placed: nothing waits", !!go && !go.disabled);
  const l0 = q(root, '[data-scanfix="lay-0"]'); l0.checked = true; l0.dispatchEvent(new Event("change")); await settle(); root = await render(h);
  check("Floor placed: his other pick asked again as his", sent(h, "padspan_ha/scan_correct_preview").pop().lay === 0 && q(root, '[data-scanfix="lay-0"]').checked);
  q(root, '[data-scanfix="apply"]').click(); await settle();
  const ap = sent(h, "padspan_ha/scan_correct_apply").pop() || {};
  check("Floor placed: apply sends his pick, and no plan's way he didn't pick", ap.lay === 0 && ap.turns === undefined, ap);
}
{
  const h = house({ floorEach: true, floorPlaced: true, floorDiffers: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click(); await settle(); root = await render(h);
  const lays = q(root, '[data-scanfix="lays"]');
  check("Floor placed, the fit preferring another way (B-1): both marked, none picked, asked", !!lays && !all(lays, 'input[type="radio"]').some(r => r.checked)
    && lays.textContent.startsWith("Where the scan lies now is not the way it fits these rooms best") && lays.textContent.includes("Way 1: fits the rooms best")
    && lays.textContent.includes("Way 2: where it lies now") && q(root, '[data-scanfix="apply"]').disabled === true, lays && lays.textContent);
}
{
  const h = house({ floor: true, floorMixed: true });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click(); await settle(); root = await render(h);
  const said = (q(root, '[data-scanfix="floor"]') || {}).textContent || "";
  check("Floor: the plans together said as the scan lies, never as fact", said.startsWith("As the scan lies here, some of its rooms reach over two plans, so the plans are corrected together, as one floor."), said);
}

// ── The usage report (telemetry.SCAN_CORRECT_JS): words only, once per check opened; a correction and an Undo the server's ──
const told = (h) => h.told.map(n => (n.startsWith("scan_correct:") ? n.slice(13) : "!" + n));
const opens = async (h, row, o = {}) => {
  let root = await render(h);
  q(rowOf(root, row), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  return o.twice ? render(h) : root;
};
const pickOutline = async (h, root) => { const r = q(root, '[data-scanfix="outline-rectangle"]'); r.checked = true; r.dispatchEvent(new Event("change")); await settle(); return render(h); };
{
  const h = house();
  let root = await opens(h, "Main plan", { twice: true });
  check("Report: the check shown, said once however often it is drawn", JSON.stringify(told(h)) === JSON.stringify(["previewed"]), h.told);
  root = await pickOutline(h, root);
  q(root, '[data-scanfix="apply"]').click(); await settle(); root = await render(h);
  q(root, '[data-scanfix="undo"]').click(); await settle(); root = await render(h);
  check("Report: a correction and its Undo are the server's to count, not the panel's", JSON.stringify(told(h)) === JSON.stringify(["previewed"]), h.told);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click(); await settle();       // closed
  root = await opens(h, "Main plan");                                                   // and opened again: a new check
  check("Report: a check opened again is said again", JSON.stringify(told(h)) === JSON.stringify(["previewed", "previewed"]), h.told);
}
{
  const h = house({ square: true });
  let root = await opens(h, "Main plan");
  const w1 = q(root, '[data-scanfix="way-1"]'); w1.checked = true; w1.dispatchEvent(new Event("change")); await settle(); root = await render(h);
  const h2 = house({ square: true });
  root = await opens(h2, "Main plan");
  const w0 = q(root, '[data-scanfix="way-0"]'); w0.checked = true; w0.dispatchEvent(new Event("change")); await settle(); await render(h2);
  check("Report: \"which way round\" asked, then picked turned or as laid", JSON.stringify(told(h)) === JSON.stringify(["previewed", "way_asked", "way_turned"])
    && JSON.stringify(told(h2)) === JSON.stringify(["previewed", "way_asked", "way_as_is"]), [h.told, h2.told]);
}
{
  const h = house({ poorMatch: true });
  let root = await opens(h, "Main plan");
  root = await pickOutline(h, root);
  q(root, '[data-scanfix="apply"]').click(); await settle(); await render(h);
  check("Report: a warning shown by its code; correcting anyway is the server's", JSON.stringify(told(h)) === JSON.stringify(["previewed", "warning_poor_match"]), h.told);
}
for (const [name, o, row, want] of [["no fit", { noFit: true }, "Kitchen scan", ["refused_no_fit"]], ["no room", { noRoom: true }, "Kitchen scan", ["refused_no_room"]],
  ["no outline", { noOutline: true, maps: [N1, OPEN, UP, BARE] }, "Kitchen scan", ["refused_no_outline"]]]) {
  const h = house(o);
  await opens(h, row, { twice: true });
  check(`Report: refused (${name}), by its code, once`, JSON.stringify(told(h)) === JSON.stringify(want), h.told);
}
{
  const h = house({ applyFails: true });
  let root = await opens(h, "Kitchen scan");
  root = await pickOutline(h, root);
  q(root, '[data-scanfix="apply"]').click(); await settle(); await render(h);
  check("Report: a correction refused by the server, by its code", JSON.stringify(told(h)) === JSON.stringify(["previewed", "refused_backup_failed"]), h.told);
}
{
  const h = house({ rooms: true });
  const root = await opens(h, "Main plan");
  const den = all(root, '[data-scanfix="room-use"]')[1];
  den.checked = false; den.dispatchEvent(new Event("change")); await settle(); await render(h);
  check("Report: a room unticked where several say the plan's size", JSON.stringify(told(h)) === JSON.stringify(["previewed", "room_unticked"]), h.told);
}
for (const [o, word] of [[{ check: true }, "check_agrees"], [{ checkOff: true }, "check_differs"]]) {
  const h = house(o);
  await opens(h, "Main plan");
  check(`Report: a later scan's check said (${word})`, JSON.stringify(told(h)) === JSON.stringify(["previewed", word]), h.told);
}
{
  const tf = (sx, sy) => ({ scale_x_m: sx, scale_y_m: sy });
  const A = { id: "a", name: "Main", floor_id: "main", image: { width: 1131, height: 1600 } };
  const B = { id: "b", name: "Upper", floor_id: "upper", image: { width: 840, height: 1015 } };
  const SU = { ...S1, floor_id: "upper" }, tfs = { a: tf(10.0364, 14.1983), b: tf(10.0364, 14.1983), s1: TFS.s1 };
  const h = house({ maps: [A, B, SU], tfs });
  await render(h);
  let root = await render(h);
  check("Report: the size note shown, once a plan however often the Library is drawn", JSON.stringify(told(h)) === JSON.stringify(["note_shown"]), h.told);
  q(q(root, '[data-scanfix="size-note"]'), '[data-scanfix="note-hide"]').click();
  await settle(); root = await render(h);
  check("Report: its Hide pressed", JSON.stringify(told(h)) === JSON.stringify(["note_shown", "note_hidden"]), h.told);
}
for (const [name, o] of [["a non-administrator", { admin: false }], ["Sample", { dataMode: "sample" }], ["a wall screen", { kiosk: true }]]) {
  const h = house(o);
  await render(h);
  check(`Report: nothing from ${name}`, h.told.length === 0, h.told);
}
check("Report: the words are a closed list: warnings and refusals by their codes", SC.TELL.length === new Set(SC.TELL).size
  && SC.WARNINGS.every(c => SC.TELL.includes("warning_" + c)) && SC.REFUSALS.every(c => SC.TELL.includes("refused_" + c)) && SC.TELL.every(w => /^[a-z0-9_]+$/.test(w)));

console.log(JSON.stringify({ cases, failures, lists: { tell: SC.TELL, warnings: SC.WARNINGS, refusals: SC.REFUSALS } }));
