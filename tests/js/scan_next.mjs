// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The next LiDAR-scan cards RUN under the DOM shim with panel.js's own el(), through the real Mapping view
// (views/maps.js), against a fake server shaped as their Python answers:
//   views/scan_stairs.js   a line on a scan with stairs only; the card draws each flight, says where Keep puts it, Keep
//                          and Not stairs send, a kept flight's Undo sends, why Keep waits is said (Live Aboard off)
//   views/scan_history.js  a quiet history line on every scan (added when, from what, the plans corrected); a new scan of
//                          a room scanned before says so, its card draws the older walls over it, says what changed and
//                          how it lined up, and Take the new outline / Keep as drawn / Undo send for the room
//   views/floor_stack.js   one line at the top of the Library: each pair of floors said; Review opens what would move;
//                          Move sends, a warning asks a second press (Move it anyway) that sends accept_warning; Undo
//   views/rough_plan.js    a storey's name (the app's, else "Storey 2", its height), the other storeys and a new scan
//                          said after an upload, a scanned outline offered by its own label
// and nothing for a non-admin, in Sample or on a wall screen.
//
// usage: scan_next.mjs <www/padspan-ha dir>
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
const ROUGH = await import(pathToFileURL(join(WWW, "views", "rough_plan.js")).href);

const failures = [], cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const quiet = () => new Proxy(() => document.createElement("span"), {
  get: (_t, k) => (k === "then" ? undefined : k === Symbol.toPrimitive || k === "toString" ? () => "" : quiet()),
  apply: () => document.createElement("span"),
});

// A made-up house: the plan n1 of the main floor, the scan s9 (stairs, and a new scan of the Kitchen), the scan s2 (no stairs).
const N1 = { id: "n1", name: "Main plan", floor_id: "main", created: "2026-01-01", image: { width: 1000, height: 800 }, receivers: [], room_bounds: {} };
const S9 = { id: "s9", name: "Kitchen scan", floor_id: "main", kind: "scan", created: "2026-12-21", image: { width: 1100, height: 700 }, receivers: [], room_bounds: {},
  scan: { rooms: [{ name: "Kitchen", points: [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]], suggest: ["Cook room"] }], corners: [], placed: { fit: true },
    stairs: [{ n: 1, outline: [[0.3, 0.6], [0.4, 0.6], [0.4, 0.9], [0.3, 0.9]], rise_m: 2.7, base_m: 0, state: "open" }] } };
const S2 = { id: "s2", name: "Den scan", floor_id: "main", kind: "scan", created: "2026-12-20", image: { width: 400, height: 300 }, receivers: [], room_bounds: {},
  scan: { rooms: [{ name: "Den", points: [[0, 0], [1, 0], [1, 1], [0, 1]] }], corners: [] } };
const TFS = { n1: { scale_x_m: 10, scale_y_m: 8 }, s9: { scale_x_m: 11, scale_y_m: 7 }, s2: { scale_x_m: 4, scale_y_m: 3 } };

function house(o = {}) {
  const calls = [], renders = { n: 0 }, h = { calls, renders, state: null, stairs: {}, rooms: {}, moved: false, warned: 0, events: [] };
  const state = {
    complexity: "advanced", mapsTab: "library", dataMode: o.dataMode || "live", view: "maps", kioskMode: !!o.kiosk,
    settings: { setup_progress: {}, units_feet: false }, _mapsLoaded: true, _modelLoaded: true, calibration: { points: [] },
    maps: { list: JSON.parse(JSON.stringify(o.maps || [N1, S9, S2])) },
    model: { floors: [{ id: "main", floor_id: "main", name: "Main" }, { id: "upper", floor_id: "upper", name: "Upper" }], map_transforms: JSON.parse(JSON.stringify(TFS)), areas: [] },
  };
  h.state = state;
  const pair = () => (h.moved ? { lower: "main", upper: "upper", lower_name: "Main", upper_name: "Upper", verdict: "lined_up", source: "outline", sources: { outline: { verdict: "lined_up", moves_m: 0.02, score: 0.9, before: 0.9 } }, disagree: [], missing: ["scan", "stairs"] }
    : { lower: "main", upper: "upper", lower_name: "Main", upper_name: "Upper", verdict: "offset", source: "outline", disagree: [], missing: ["scan", "stairs"],
      sources: { outline: { verdict: "offset", moves_m: 0.42, score: 0.92, before: 0.4 } }, suggest: { shift_m: [-0.4, 0.1], turn_deg: 0, moves_m: 0.42 } });
  const server = {
    "padspan_ha/scan_stairs_preview": () => ({ ok: true, lined_up: true, stairs: [h.stairs[1] === "kept" ? { n: 1, state: "kept", floor: "Main", to_floor: "Upper" }
      : h.stairs[1] === "not" ? { n: 1, state: "not_stairs" } : { n: 1, state: "open", rise_m: 2.7, floor: "Main", to_floor: "Upper", already: false, ...(o.off ? { why: "off" } : {}) }] }),
    "padspan_ha/scan_stairs_keep": () => { h.stairs[1] = "kept"; return { ok: true, floor: "Main", to_floor: "Upper", backup_id: "bk_1" }; },
    "padspan_ha/scan_stairs_not": () => { h.stairs[1] = "not"; return { ok: true }; },
    "padspan_ha/scan_stairs_undo": () => { delete h.stairs[1]; return { ok: true, put_back: 1, left_as_is: 0 }; },
    "padspan_ha/scan_history": () => ({ ok: true, scans: {
      s9: { map_id: "s9", at: "2026-12-21T10:00:00Z", file: "dxf", app: "OpenPlan3D", corrected: [{ plan: "Main plan", at: "2026-12-21T11:00:00Z", state: "made" }],
        rescan_of: { name: "Kitchen scan (old)", at: "2026-12-18T09:00:00Z", gone: false }, answered: [] },
      s2: { map_id: "s2", at: null, file: "json", app: null, corrected: [], rescan_of: null, answered: [], backfilled: true } } }),
    "padspan_ha/scan_rescan_preview": () => ({ ok: true, rescan: true, old: { name: "Kitchen scan (old)", at: "2026-12-18T09:00:00Z", gone: false },
      lined_up: { ok: true, moved_m: 0.06, turn_deg: 0.4, score: 0.9, before: 0.7 }, counts: { wall_moved: 1, door_new: 1 },
      drawing: { old: [[0.1, 0.1, 0.9, 0.1], [0.9, 0.1, 0.9, 0.9]], changes: [{ kind: "wall_moved", a: [0.9, 0.1], b: [0.9, 0.9], by_m: 0.12, len_m: 3 }, { kind: "door_new", a: [0.2, 0.9], b: [0.3, 0.9] }] },
      rooms: [{ room: "Kitchen", area_drawn: 12, area_new: 12.4, gap_m: 0.12, can_take: true, state: h.rooms.Kitchen || "open" }] }),
    "padspan_ha/scan_rescan_take": (p) => { h.rooms[p.room] = "taken"; return { ok: true, room: p.room, backup_id: "bk_2", laid: true }; },
    "padspan_ha/scan_rescan_keep": (p) => { h.rooms[p.room] = "kept_drawn"; return { ok: true }; },
    "padspan_ha/scan_rescan_undo": (p) => { delete h.rooms[p.room]; return { ok: true, put_back: 2, left_as_is: 0 }; },
    "padspan_ha/floor_stack_check": () => ({ ok: true, pairs: [pair()], moved: h.moved ? { upper: { at: "2026-12-21", lower: "main" } } : {} }),
    "padspan_ha/floor_stack_preview": () => (h.moved ? { ok: false, code: "nothing", message: "x" } : { ok: true, lower: "Main", plans: 2, rooms: 5, receivers: 3, points: 7, devices: 2,
      walls: 1, beacons: 0, zones: 0, furniture: 4, openings: 0, robovac_points: 2, robovac_maps: 1, warning: o.warn ? { code: "weak", message: "w" } : null }),
    "padspan_ha/floor_stack_move": (p) => {
      if (o.warn && !p.accept_warning) { h.warned++; return { ok: false, code: "weak", message: "w", needs: "accept_warning" }; }
      h.moved = true; return { ok: true, moved: { rooms: 5 }, backup_id: "bk_3", lower: "Main" };
    },
    "padspan_ha/floor_stack_undo": () => { h.moved = false; return { ok: true, put_back: 20, left_as_is: 0 }; },
    "padspan_ha/plan_carry_list": () => ({ plans: [] }),
  };
  const actions = {
    callWS: (p) => { calls.push(p); const f = server[p.type]; return f ? Promise.resolve(f(p)) : Promise.resolve({}); },
    renderRooms: () => { renders.n++; }, renderNav: () => {}, setMapsTab: (tab) => { state.mapsTab = tab; }, mapsSetActive: (id) => { state.activeMapId = id; },
    showView: (v) => { state.view = v; }, mapsRefresh: () => {}, modelRefresh: () => {}, telemetryEvent: (e) => { h.events.push(e); },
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
const all = (root, sel) => (root ? root.querySelectorAll(sel) : []);
const q = (root, sel) => (root ? root.querySelector(sel) : null);
const settle = async () => { for (let i = 0; i < 8; i++) await tick(); };
const render = async (h) => { MAPS.render(h.ctx); await settle(); const r = MAPS.render(h.ctx); await tick(); return r; };
const rowOf = (root, name) => all(root, ".maprow").find(r => (r.textContent || "").includes(name));
const sent = (h, type) => h.calls.filter(c => c.type === type);
const text = (n) => (n && n.textContent) || "";

// ── Stairs ──
{
  const h = house();
  let root = await render(h);
  check("Stairs: a line on the scan with stairs, and on no other row", all(root, '[data-stairs="line"]').length === 1 && !!q(rowOf(root, "Kitchen scan"), '[data-stairs="line"]'));
  check("Stairs: nothing asked until pressed", sent(h, "padspan_ha/scan_stairs_preview").length === 0);
  q(rowOf(root, "Kitchen scan"), '[data-stairs="open"]').click(); await settle(); root = await render(h);
  const card = q(root, '[data-stairs="card"]');
  check("Stairs: the card draws the flight and says where Keep puts it", !!card && all(card, "polygon").length === 1
    && text(card).includes("Keep puts them on Main, leading up to Upper.") && text(card).includes("They rise about 2.70 m."));
  q(card, '[data-stairs="keep"]').click(); await settle(); root = await render(h);
  check("Stairs: Keep sends the scan and the flight, and is said", sent(h, "padspan_ha/scan_stairs_keep").length === 1 && sent(h, "padspan_ha/scan_stairs_keep")[0].stairs === 1
    && text(q(root, '[data-stairs="card"]')).includes("Kept: stairs on Main, up to Upper."));
  q(q(root, '[data-stairs="card"]'), '[data-stairs="undo"]').click(); await settle(); root = await render(h);
  check("Stairs: Undo sends", sent(h, "padspan_ha/scan_stairs_undo").length === 1);
  q(q(root, '[data-stairs="card"]'), '[data-stairs="not"]').click(); await settle(); root = await render(h);
  check("Stairs: Not stairs sends, and is set aside", sent(h, "padspan_ha/scan_stairs_not").length === 1 && text(q(root, '[data-stairs="card"]')).includes("Set aside: not stairs."));
}
{
  const h = house({ off: true });
  let root = await render(h);
  q(rowOf(root, "Kitchen scan"), '[data-stairs="open"]').click(); await settle(); root = await render(h);
  const card = q(root, '[data-stairs="card"]');
  check("Stairs: why Keep waits is said and Keep is off", text(card).includes("Live Aboard is off") && q(card, '[data-stairs="keep"]').disabled);
}

// ── Scan history and a new scan's comparison ──
{
  const h = house();
  let root = await render(h);
  check("History: asked once for every scan", sent(h, "padspan_ha/scan_history").length === 1);
  check("History: when, from what, the plans corrected", text(q(rowOf(root, "Kitchen scan"), '[data-rescan="history"]')).includes("Added 2026-12-21 · DXF · OpenPlan3D")
    && text(q(rowOf(root, "Kitchen scan"), '[data-rescan="history"]')).includes("corrected Main plan (2026-12-21)"));
  check("History: a new scan says so, an old one doesn't", text(q(rowOf(root, "Kitchen scan"), '[data-rescan="line"]')).includes("A new scan of Kitchen scan (old) (2026-12-18).")
    && !q(rowOf(root, "Den scan"), '[data-rescan="open"]'));
  q(rowOf(root, "Kitchen scan"), '[data-rescan="open"]').click(); await settle(); root = await render(h);
  const card = q(root, '[data-rescan="card"]');
  check("Compare: the older walls drawn over the new scan, the changes marked", !!card && all(card, '[data-rescan-line="old"]').length === 2
    && all(card, '[data-rescan-line="wall_moved"]').length === 1 && all(card, '[data-rescan-line="door_new"]').length === 1);
  check("Compare: how it lined up and what changed, in words", text(card).includes("moves 6 cm and turns 0.4°") && text(card).includes("1 wall moved (12 cm), 1 new door or doorway")
    && text(card).includes("Drawn 12 m², the new scan 12.4 m²"));
  q(q(card, '[data-rescan-room="Kitchen"]'), '[data-rescan="take"]').click(); await settle(); root = await render(h);
  check("Compare: Take sends the room, and is said", sent(h, "padspan_ha/scan_rescan_take").length === 1 && sent(h, "padspan_ha/scan_rescan_take")[0].room === "Kitchen"
    && text(q(root, '[data-rescan="card"]')).includes("Kitchen now has the new scan's outline."));
  q(q(root, '[data-rescan="card"]'), '[data-rescan="undo"]').click(); await settle(); root = await render(h);
  q(q(root, '[data-rescan="card"]'), '[data-rescan="keep"]').click(); await settle(); root = await render(h);
  check("Compare: Undo and Keep as drawn send", sent(h, "padspan_ha/scan_rescan_undo").length === 1 && sent(h, "padspan_ha/scan_rescan_keep").length === 1
    && text(q(root, '[data-rescan="card"]')).includes("Kept as drawn."));
}

// ── Floor stacking ──
{
  const h = house();
  let root = await render(h);
  const line = q(root, '[data-stack="line"]');
  check("Stack: one line, the pair said with which way to move", !!line && text(line).includes("Upper sits off Main by up to 42 cm, going by the outside walls. Moved 40 cm to the left and 10 cm down, it would line up."));
  check("Stack: what it said counted once", h.events.filter(e => e.startsWith("floor_stack:")).join() === "floor_stack:seen_offset");
  q(line, '[data-stack="open"]').click(); await settle(); root = await render(h);
  const card = q(root, '[data-stack="card"]');
  check("Stack: Review says what moves and what stays", text(card).includes("2 plans, 5 rooms, 3 receivers, 7 calibration points") && text(card).includes("The robovac's map and the points it recorded stay where they are"));
  q(card, '[data-stack="move"]').click(); await settle(); root = await render(h);
  check("Stack: Move sends the floor, and is said", sent(h, "padspan_ha/floor_stack_move").length === 1 && sent(h, "padspan_ha/floor_stack_move")[0].floor_id === "upper"
    && text(q(root, '[data-stack="line"]')).includes("Moved: the floor now sits over Main."));
  check("Stack: afterwards lined up, its Undo there", text(q(root, '[data-stack="line"]')).includes("Upper sits over Main, going by the outside walls.") && !!q(root, '[data-stack="open"]'));
  q(root, '[data-stack="open"]').click(); await settle(); root = await render(h);
  q(q(root, '[data-stack="card"]'), '[data-stack="undo"]').click(); await settle(); root = await render(h);
  check("Stack: Undo sends", sent(h, "padspan_ha/floor_stack_undo").length === 1 && text(q(root, '[data-stack="line"]')).includes("Put back as it was."));
}
{
  const h = house({ warn: true });
  let root = await render(h);
  q(q(root, '[data-stack="line"]'), '[data-stack="open"]').click(); await settle(); root = await render(h);
  check("Stack: a doubtful suggestion is said before the press", text(q(root, '[data-stack="card"]')).includes("Only the outside walls say so"));
  q(q(root, '[data-stack="card"]'), '[data-stack="move"]').click(); await settle(); root = await render(h);
  const again = q(q(root, '[data-stack="card"]'), '[data-stack="move"]');
  check("Stack: the warning asks a second press", h.warned === 1 && text(again).includes("Move it anyway"));
  again.click(); await settle();
  const m = sent(h, "padspan_ha/floor_stack_move");
  check("Stack: the second press sends accept_warning", m.length === 2 && m[1].accept_warning === true && h.moved === true);
}
for (const [name, o] of [["a non-administrator", { admin: false }], ["Sample", { dataMode: "sample" }], ["a wall screen", { kiosk: true }]]) {
  const h = house(o);
  const root = await render(h);
  check(`${name}: no stairs, history or stacking line, nothing asked`, !q(root, '[data-stairs="line"]') && !q(root, '[data-rescan="line"]') && !q(root, '[data-stack="line"]')
    && !sent(h, "padspan_ha/scan_history").length && !sent(h, "padspan_ha/floor_stack_check").length);
}

// ── The upload's words: storeys, a new scan, an outline by its label ──
{
  const ctx = house().ctx;
  check("Storeys: the app's own name, else Storey n, with its height", ROUGH.storeyName(ctx, { id: "story_2", name: "Loft", n: 2, named: true, elevation_m: null }) === "Loft"
    && ROUGH.storeyName(ctx, { id: "story_1", name: "Storey 2", n: 2, named: false, elevation_m: 2.7 }) === "Storey 2 (2.7 m up)"
    && ROUGH.storeyName(ctx, { id: "ground", name: "Ground" }) === "Ground");
  const said = ROUGH.storeyWords(ctx, { storeys: { others: [{ id: "story_1", n: 2, named: false, elevation_m: 2.7, floor_id: "upper", floor: "Upper", height_differs: true },
    { id: "story_2", n: 3, named: false, elevation_m: 5.4, floor_id: null, floor: null }] } });
  check("Storeys: the others and their floors said, a height mismatch and a storey with no floor too", said.includes("The scan also holds Storey 2 (2.7 m up): choose Upper and pick the same file again")
    && said.includes("don't match the floors' heights") && said.includes("It also holds Storey 3 (5.4 m up), with no floor of the house to go on."));
  check("Rescan: said after the upload", ROUGH.rescanWords({ rescan_of: { name: "Kitchen scan" } }).includes("It is a new scan of Kitchen scan"));
  const got = ROUGH.scanRoomLabelled(S9, "Cook room");
  check("Label: the outline the scan's own label names is offered for that room only", !!got && got.label === "Kitchen" && got.points.length === 4
    && ROUGH.scanRoomLabelled(S9, "Den") === null && ROUGH.scanRoomLabelled(S9, "Kitchen") === null);
}

console.log(JSON.stringify({ cases, failures }));
