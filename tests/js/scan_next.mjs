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
//                          since 2026-12-27 it also says how many captures its files come from, the details two scans or
//                          more saw and those one scan was unsure of, a part outside the drawn rooms, and the place over
//                          the rooms it covers: the suggestion's press and the re-place's Undo send the token shown;
//                          a scan whose place offers stairs on another scan's card says which (one flight a place)
//   views/floor_stack.js   one line at the top of the Library: each pair of floors said; Review opens what would move;
//                          Move sends, a warning asks a second press (Move it anyway) that sends accept_warning; Undo;
//                          Move and Undo send the token the card was shown with, a refused one ("changed") shows the
//                          card again as it is now; asked again when the panel fetched the house again, not on a render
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
  const calls = [], renders = { n: 0 }, h = { calls, renders, state: null, stairs: {}, rooms: {}, moved: false, warned: 0, events: [], tok: "fs_before", flipped: false };
  const state = {
    complexity: "advanced", mapsTab: "library", dataMode: o.dataMode || "live", view: "maps", kioskMode: !!o.kiosk,
    settings: { setup_progress: {}, units_feet: false }, _mapsLoaded: true, _modelLoaded: true, calibration: { points: [] },
    maps: { list: JSON.parse(JSON.stringify(o.maps || [N1, S9, S2])) },
    model: { floors: [{ id: "main", floor_id: "main", name: "Main" }, { id: "upper", floor_id: "upper", name: "Upper" }], map_transforms: JSON.parse(JSON.stringify(TFS)), areas: [] },
  };
  h.state = state;
  const pair = () => (h.moved ? { lower: "main", upper: "upper", lower_name: "Main", upper_name: "Upper", verdict: "lined_up", source: "outline", sources: { outline: { verdict: "lined_up", moves_m: 0.02, score: 0.9, before: 0.9 } }, disagree: [], missing: ["scan", "stairs"] }
    : { lower: "main", upper: "upper", lower_name: "Main", upper_name: "Upper", verdict: "offset", source: "outline", disagree: [], missing: ["scan", "stairs"],
      sources: { outline: { verdict: "offset", moves_m: 0.42, score: 0.92, before: 0.4 } }, suggest: { shift_m: [-0.4, 0.1], turn_deg: 0, moves_m: 0.42 }, shown: h.tok });
  const server = {
    "padspan_ha/scan_stairs_preview": () => ({ ok: true, lined_up: true, stairs: [o.same ? { n: 1, state: "open", rise_m: 2.7, same: { map_id: "s2", n: 1, name: "Den scan" } }
      : h.stairs[1] === "kept" ? { n: 1, state: "kept", floor: "Main", to_floor: "Upper" }
      : h.stairs[1] === "not" ? { n: 1, state: "not_stairs" } : { n: 1, state: "open", rise_m: 2.7, floor: "Main", to_floor: "Upper", already: false, ...(o.off ? { why: "off" } : {}) }] }),
    "padspan_ha/scan_stairs_keep": () => { h.stairs[1] = "kept"; return { ok: true, floor: "Main", to_floor: "Upper", backup_id: "bk_1" }; },
    "padspan_ha/scan_stairs_not": () => { h.stairs[1] = "not"; return { ok: true }; },
    "padspan_ha/scan_stairs_undo": () => { delete h.stairs[1]; return { ok: true, put_back: 1, left_as_is: 0 }; },
    "padspan_ha/scan_history": () => ({ ok: true, scans: {
      s9: { map_id: "s9", at: "2026-12-21T10:00:00Z", file: "dxf", app: "OpenPlan3D", corrected: [{ plan: "Main plan", at: "2026-12-21T11:00:00Z", state: "made" }],
        rescan_of: { name: "Kitchen scan (old)", at: "2026-12-18T09:00:00Z", gone: false }, answered: [] },
      s2: { map_id: "s2", at: null, file: "json", app: null, corrected: [], rescan_of: null, answered: [], backfilled: true,
        ...(o.single ? { replace: { state: o.again ? "auto" : "suggest", rooms: ["Den", "Hall"] } } : {}) } } }),
    "padspan_ha/scan_rescan_preview": (p) => (p.map_id === "s2" ? { ok: true, rescan: false, place: "imp_d", counts: { files: 1, captures: 1, twins: 0, seen_by_2: 0, unsure: 0 },
      outside: {}, replace: { state: o.again ? "auto" : "suggest", rooms: ["Den"], fit: { rooms: ["Den", "Hall"] }, shown: "rp_den",
        ...(o.again ? { undo: { shown: "rp_undo_den" }, ledger: [{ at: "2026-12-27T10:00:00Z", how: "upload", rooms_before: [], rooms_after: ["Den"], undone: null }] } : { ledger: [] }) } }
      : { ok: true, rescan: true, place: "imp_a", this: "imp_b",
      scans: [{ id: "imp_a", name: "Kitchen scan (old)", at: "2026-12-18T09:00:00Z", file: "dxf", app: "OpenPlan3D", dropped: !!h.dropped, lined_up: true,
        added: { walls: 14, openings: 8 }, confirmed: {} },
      { id: "imp_b", name: "Kitchen scan", at: "2026-12-21T10:00:00Z", file: "json", app: "RoomPlan", dropped: false, lined_up: true, moved_m: 0.06,
        added: { tops: 3, stairs: 2, furniture: 8 }, confirmed: { walls: 14 } },
      { id: "imp_c", name: "Kitchen scan copy", at: "2026-12-21T10:05:00Z", file: "dxf", dropped: false, same_capture_as: "imp_b", added: {}, confirmed: { walls: 14 } }],
      known: { walls: { n: 14, agreed: 14 }, openings: { n: 11, agreed: 0 }, objects: { n: 10, agreed: 0 }, floors: { n: 1, agreed: 0 }, sections: { n: 1, agreed: 0 } },
      tops: 3, lofts: { n: 1, hints: 0, outlines: [] }, lined_up: { ok: true, moved_m: 0.06, shift_m: 0.06, turn_deg: 12, ask: true, flip: false, door: false },
      changes: h.answered ? [] : [{ key: "wall:imp_a#2:imp_b", kind: "wall_moved", scan: "imp_b", by_m: 0.12, a: [0.9, 0.1], b: [0.9, 0.9], to: [[0.92, 0.1], [0.92, 0.9]] },
        { key: "object:imp_a#3:imp_b", kind: "furniture_moved", scan: "imp_b", what: "sofa", a: [0.3, 0.5], b: [0.6, 0.5] }],
      answered: h.answered ? [{ key: "wall:imp_a#2:imp_b", kind: "wall_moved", scan: "imp_b", by_m: 0.12, answer: "accepted", a: [0.9, 0.1], b: [0.9, 0.9] }] : [],
      drawing: { walls: [[0.1, 0.1, 0.9, 0.1], [0.9, 0.1, 0.9, 0.9]] },
      rooms: [{ room: "Kitchen", area_drawn: 12, area_new: 12.4, gap_m: 0.12, can_take: true, shown: "tk_kitchen", state: h.rooms.Kitchen || "open" }],
      counts: { files: 3, captures: 2, twins: 1, seen_by_2: 14, unsure: 2 }, outside: { walls: 1, openings: 0, objects: 2, labels: ["diningRoom"], at: [8, 2] },
      replace: h.replaced ? { state: "replaced", rooms: ["Kitchen", "Dining"], placed_on: ["Kitchen", "Dining"], undo: { shown: "rp_undo" },
        ledger: [{ at: "2026-12-27T10:00:00Z", how: "pressed", rooms_before: ["Kitchen"], rooms_after: ["Kitchen", "Dining"], undone: null }] }
        : { state: "suggest", rooms: ["Kitchen", "Dining"], placed_on: ["Kitchen"], fit: { rooms: ["Kitchen", "Dining"] }, shown: "rp_tok", ledger: [] } }),
    "padspan_ha/scan_place_replace": (p) => { if (p.shown !== "rp_tok" && p.shown !== "rp_den") return { ok: false, code: "changed", message: "x" };
      h.replaced = true; return { ok: true, rooms: p.shown === "rp_den" ? ["Den", "Hall"] : ["Kitchen", "Dining"], backup_id: "bk_4" }; },
    "padspan_ha/scan_place_replace_undo": (p) => { if (p.shown !== "rp_undo") return { ok: false, code: "changed", message: "x" };
      h.replaced = false; return { ok: true, put_back: 2 }; },
    "padspan_ha/scan_place_drop": (p) => { h.dropped = p.drop; return { ok: true, dropped: p.drop ? [p.scan] : [] }; },
    "padspan_ha/scan_place_change": (p) => { h.answered = p.answer !== "ask"; return { ok: true }; },
    "padspan_ha/scan_rescan_take": (p) => { if (p.shown !== "tk_kitchen") return { ok: false, code: "changed", message: "x" };
      if (!p.accept_turn) return { ok: false, code: "turn", needs: "accept_turn", turn_deg: 12 };
      h.rooms[p.room] = "taken"; return { ok: true, room: p.room, backup_id: "bk_2", laid: true }; },
    "padspan_ha/scan_rescan_keep": (p) => { h.rooms[p.room] = "kept_drawn"; return { ok: true }; },
    "padspan_ha/scan_rescan_undo": (p) => { delete h.rooms[p.room]; return { ok: true, put_back: 2, left_as_is: 0 }; },
    "padspan_ha/floor_stack_check": () => ({ ok: true, pairs: [pair()], moved: h.moved ? { upper: { at: "2026-12-21", lower: "main", shown: "fs_undo" } } : {} }),
    "padspan_ha/floor_stack_preview": () => { if (o.stale && !h.flipped) { h.flipped = true; h.tok = "fs_new"; }      // the evidence changes after the card was shown
      return h.moved ? { ok: false, code: "nothing", message: "x" } : { ok: true, lower: "Main", plans: 2, rooms: 5, receivers: 3, points: 7, devices: 2,
      walls: 1, beacons: 0, zones: 0, furniture: 4, openings: 0, robovac_points: 2, robovac_maps: 1, warning: o.warn ? { code: "weak", message: "w" } : null }; },
    "padspan_ha/floor_stack_move": (p) => {
      if (p.shown !== h.tok) return { ok: false, code: "changed", message: "x" };
      if (o.warn && !p.accept_warning) { h.warned++; return { ok: false, code: "weak", message: "w", needs: "accept_warning" }; }
      if (o.running) return { ok: false, code: "robovac_running", message: "x", robovac: "Dusty" };
      h.moved = true; return { ok: true, moved: { rooms: 5 }, backup_id: "bk_3", lower: "Main" };
    },
    "padspan_ha/floor_stack_undo": (p) => { if (p.shown !== "fs_undo") return { ok: false, code: "changed", message: "x" };
      h.moved = false; return o.left ? { ok: true, put_back: 20, left_as_is: 2, left_robovac: "Dusty" } : { ok: true, put_back: 20, left_as_is: 0 }; },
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
  check("Place: what the scans know together drawn over this scan, the changes marked", !!card && all(card, '[data-rescan-line="known"]').length === 2
    && all(card, '[data-rescan-line="wall_moved"]').length === 1 && all(card, '[data-rescan-line="furniture_moved:was"]').length === 1);
  check("Place: what is known together, and the lofts the scans show together", text(card).includes("Known together: 14 walls, 11 doors and windows, 10 pieces of furniture, 1 floor surface, 1 room label.")
    && text(card).includes("3 walls' tops slope or step.") && text(card).includes("14 details seen by two scans or more: placed where they agree.") && text(card).includes("Together the scans show a loft"));
  check("Place: its files, the captures they come from, the details one scan was unsure of, and a part outside the drawn rooms",
    text(card).includes("3 scan files from 2 captures (scanning sessions): each capture counted once.")
    && text(card).includes("2 details seen by one scan only, which was unsure of them: drawn lighter.")
    && text(card).includes("Part of this place, where the scan says dining room, is outside the rooms drawn on the plan. Its walls and furniture there are drawn lighter."));
  check("Place: the suggestion to place it over every room it covers", text(q(card, '[data-place-replace="suggest"]')).includes("This scan covers Kitchen and Dining. Place it over both?"));
  q(q(card, '[data-place-replace="suggest"]'), '[data-place="replace"]').click(); await settle(); root = await render(h);
  const rp = sent(h, "padspan_ha/scan_place_replace");
  check("Place: its press sends the token it was shown, and is said", rp.length === 1 && rp[0].map_id === "s9" && rp[0].shown === "rp_tok"
    && text(q(root, '[data-rescan="card"]')).includes("Placed over Kitchen and Dining."));
  const done = q(q(root, '[data-rescan="card"]'), '[data-place-replace="replaced"]');
  check("Place: re-placed, said once with its Undo", !!done && text(done).includes("Re-placed over Kitchen and Dining.") && !!q(done, '[data-place="replace-undo"]'));
  q(done, '[data-place="replace-undo"]').click(); await settle(); root = await render(h);
  const un = sent(h, "padspan_ha/scan_place_replace_undo");
  check("Place: its Undo sends the token of the re-place it showed", un.length === 1 && un[0].shown === "rp_undo"
    && text(q(root, '[data-rescan="card"]')).includes("Put back where it stood before.") && !!q(q(root, '[data-rescan="card"]'), '[data-place-replace="suggest"]'));
  check("Place: each scan with what it added, one capture exported twice counted once",
    text(q(card, '[data-place-scan="imp_b"]')).includes("Added: 3 walls' tops, 2 flights of stairs, 8 pieces of furniture. Confirmed: 14 walls.")
    && text(q(card, '[data-place-scan="imp_b"]')).includes("(this scan)") && text(q(card, '[data-place-scan="imp_c"]')).includes("The same capture as Kitchen scan, exported again: counted once."));
  check("Place: how this scan was lined up, and that Take asks before turning its plan", text(q(card, '[data-rescan="lined"]')).includes("moved 6 cm and turned 12°")
    && text(q(card, '[data-rescan="lined"]')).includes("Take asks before it turns it"));
  check("Place: a wall moved needs the owner, furniture is gentle", text(q(card, '[data-place-change="wall:imp_a#2:imp_b"]')).includes("A wall stands 12 cm from where the scans before had it.")
    && text(q(q(card, '[data-place-change="object:imp_a#3:imp_b"]'), '[data-place="accept"]')).includes("Seen: use where it is now"));
  q(q(card, '[data-place-change="wall:imp_a#2:imp_b"]'), '[data-place="accept"]').click(); await settle(); root = await render(h);
  const ch = sent(h, "padspan_ha/scan_place_change");
  check("Place: a change's answer is sent by its key", ch.length === 1 && ch[0].key === "wall:imp_a#2:imp_b" && ch[0].answer === "accept" && !q(q(root, '[data-rescan="card"]'), "[data-place-change]"));
  const ans = q(q(root, '[data-rescan="card"]'), '[data-place-answered="wall:imp_a#2:imp_b"]');
  check("Place: a change answered stays listed, with Ask again", !!ans && text(ans).includes("Answered: the later scan's taken.") && !!q(ans, '[data-place="ask"]'));
  q(ans, '[data-place="ask"]').click(); await settle(); root = await render(h);
  check("Place: Ask again sends ask, and the change is asked again", sent(h, "padspan_ha/scan_place_change")[1].answer === "ask"
    && !!q(q(root, '[data-rescan="card"]'), '[data-place-change="wall:imp_a#2:imp_b"]'));
  q(q(q(root, '[data-rescan="card"]'), '[data-place-scan="imp_a"]'), '[data-place="drop"]').click(); await settle(); root = await render(h);
  const dr = sent(h, "padspan_ha/scan_place_drop");
  check("Place: a scan left out, and said so with its Put it back", dr.length === 1 && dr[0].scan === "imp_a" && dr[0].drop === true
    && text(q(q(root, '[data-rescan="card"]'), '[data-place-scan="imp_a"]')).includes("Left out") && !!q(q(q(root, '[data-rescan="card"]'), '[data-place-scan="imp_a"]'), '[data-place="restore"]'));
  q(q(q(root, '[data-rescan="card"]'), '[data-rescan-room="Kitchen"]'), '[data-rescan="take"]').click(); await settle(); root = await render(h);
  check("Place: the card says Take merges older outlines and what isn't flagged", text(q(root, '[data-rescan="card"]')).includes("where a room really got smaller, Leave out the older scan first.")
    && text(q(root, '[data-rescan="card"]')).includes("with nothing new beside it, isn't listed as a change."));
  check("Place: Take turning the plan asks first, nothing taken", sent(h, "padspan_ha/scan_rescan_take").length === 1
    && text(q(root, '[data-rescan="card"]')).includes("turns its plan by 12°") && !!q(q(root, '[data-rescan="card"]'), '[data-rescan="take-turned"]'));
  q(q(root, '[data-rescan="card"]'), '[data-rescan="take-turned"]').click(); await settle(); root = await render(h);
  const tk = sent(h, "padspan_ha/scan_rescan_take");
  check("Place: Take it, turned sends the turn the owner was shown", tk.length === 2 && tk[1].turn_deg === 12);
  check("Place: Take sends the token the room was shown with, each time", tk.every(x => x.shown === "tk_kitchen"));
  check("Place: Take sends the room, and is said", tk.length === 2 && tk[1].room === "Kitchen" && tk[1].accept_turn === true
    && text(q(root, '[data-rescan="card"]')).includes("Kitchen now has the outline its scans show together."));
  q(q(root, '[data-rescan="card"]'), '[data-rescan="undo"]').click(); await settle(); root = await render(h);
  q(q(root, '[data-rescan="card"]'), '[data-rescan="keep"]').click(); await settle(); root = await render(h);
  check("Place: Undo and Keep as drawn send", sent(h, "padspan_ha/scan_rescan_undo").length === 1 && sent(h, "padspan_ha/scan_rescan_keep").length === 1
    && text(q(root, '[data-rescan="card"]')).includes("Kept as drawn."));
}

{
  // A place of one scan, lined up by hand: its row says it covers more rooms, and its card suggests the re-place.
  const h = house({ single: true });
  let root = await render(h);
  const line = q(rowOf(root, "Den scan"), '[data-rescan-replace="suggest"]');
  check("Row: a scan of one place that covers more rooms says so, with See the place", !!line && text(line).includes("It covers Den and Hall: see the place.")
    && !!q(line, '[data-rescan="open"]'));
  q(line, '[data-rescan="open"]').click(); await settle(); root = await render(h);
  const card = q(root, '[data-rescan="card"]');
  check("Row: its card is the suggestion alone, no comparison", !!q(card, '[data-place-replace="suggest"]') && text(card).includes("This scan covers Den and Hall. Place it over both?")
    && !text(card).includes("This scan isn't a new scan"));
  q(q(card, '[data-place-replace="suggest"]'), '[data-place="replace"]').click(); await settle(); root = await render(h);
  check("Row: pressed, it sends that place's token", sent(h, "padspan_ha/scan_place_replace").length === 1 && sent(h, "padspan_ha/scan_place_replace")[0].shown === "rp_den");
}
{
  // A place re-placed before that a later scan makes cover more: offered again, the earlier re-place's Undo beside it.
  const h = house({ single: true, again: true });
  let root = await render(h);
  q(q(rowOf(root, "Den scan"), '[data-rescan-replace="auto"]'), '[data-rescan="open"]').click(); await settle(); root = await render(h);
  const card = q(root, '[data-rescan="card"]'), was = q(card, '[data-place-replace="replaced"]'), again = q(card, '[data-place-replace="auto"]');
  check("Row: re-placed before and covering more, its card offers it again and keeps the earlier Undo", !!was && text(was).includes("Re-placed over Den.")
    && !!q(was, '[data-place="replace-undo"]') && !!again && text(again).includes("This scan covers Den and Hall. Place it over both?") && !!q(again, '[data-place="replace"]'));
  q(was, '[data-place="replace-undo"]').click(); await settle();
  check("Row: that Undo sends the earlier re-place's token", sent(h, "padspan_ha/scan_place_replace_undo")[0].shown === "rp_undo_den");
}
{
  // One flight a place: another scan of it offers these stairs, so this card says which, and offers no Keep.
  const h = house({ same: true });
  let root = await render(h);
  q(rowOf(root, "Kitchen scan"), '[data-stairs="open"]').click(); await settle(); root = await render(h);
  const card = q(root, '[data-stairs="card"]');
  check("Stairs: a flight another scan of the place offers says which, no Keep here", text(card).includes("The same stairs as in Den scan: Keep or set them aside on that scan's row.")
    && !q(card, '[data-stairs="keep"]'));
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
  check("Stack: Review says what moves and what stays", text(card).includes("2 plans, 5 rooms, 3 receivers, 7 calibration points") && text(card).includes("The robovac's map, its link and the 2 points it recorded move with it"));
  q(card, '[data-stack="move"]').click(); await settle(); root = await render(h);
  check("Stack: Move sends the floor and the token the card was shown with, and is said", sent(h, "padspan_ha/floor_stack_move").length === 1
    && sent(h, "padspan_ha/floor_stack_move")[0].floor_id === "upper" && sent(h, "padspan_ha/floor_stack_move")[0].shown === "fs_before"
    && text(q(root, '[data-stack="line"]')).includes("Moved: the floor now sits over Main."));
  check("Stack: afterwards lined up, its Undo there", text(q(root, '[data-stack="line"]')).includes("Upper sits over Main, going by the outside walls.") && !!q(root, '[data-stack="open"]'));
  q(root, '[data-stack="open"]').click(); await settle(); root = await render(h);
  q(q(root, '[data-stack="card"]'), '[data-stack="undo"]').click(); await settle(); root = await render(h);
  check("Stack: Undo sends the token of the move it listed", sent(h, "padspan_ha/floor_stack_undo").length === 1 && sent(h, "padspan_ha/floor_stack_undo")[0].shown === "fs_undo"
    && text(q(root, '[data-stack="line"]')).includes("Put back as it was."));
}
{
  // The house's evidence changes after the card was shown: the press is refused, said, and the card shown again as it is
  // now; pressed again, it sends what it shows now.
  const h = house({ stale: true });
  let root = await render(h);
  q(q(root, '[data-stack="line"]'), '[data-stack="open"]').click(); await settle(); root = await render(h);
  q(q(root, '[data-stack="card"]'), '[data-stack="move"]').click(); await settle(); root = await render(h);
  const m = sent(h, "padspan_ha/floor_stack_move");
  check("Stack: a move the evidence changed since is refused and said, nothing moved, the card shown again", m.length === 1 && m[0].shown === "fs_before" && !h.moved
    && text(q(root, '[data-stack="line"]')).includes("What the card showed has changed since.") && !!q(root, '[data-stack="card"]'));
  q(q(root, '[data-stack="card"]'), '[data-stack="move"]').click(); await settle();
  check("Stack: pressed again it sends what the card shows now", sent(h, "padspan_ha/floor_stack_move").length === 2 && sent(h, "padspan_ha/floor_stack_move")[1].shown === "fs_new" && h.moved);
}
{
  // Asked again when the panel fetched the house again (a line-up saved, a plan deleted: a fresh model or plan list),
  // never on a plain render; and never by reading a plan's placement (tests/test_photo_divorce.py).
  const h = house();
  await render(h);
  const n = sent(h, "padspan_ha/floor_stack_check").length;
  await render(h); await render(h);
  check("Stack: a render alone asks nothing again", sent(h, "padspan_ha/floor_stack_check").length === n);
  h.ctx.state.model = { ...h.ctx.state.model };
  await render(h);
  check("Stack: a model fetched again is asked again", sent(h, "padspan_ha/floor_stack_check").length === n + 1);
  h.ctx.state.maps.list = h.ctx.state.maps.list.slice();
  await render(h);
  check("Stack: a plan list fetched again is asked again", sent(h, "padspan_ha/floor_stack_check").length === n + 2);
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
{
  const h = house({ running: true, left: true });
  let root = await render(h);
  q(q(root, '[data-stack="line"]'), '[data-stack="open"]').click(); await settle(); root = await render(h);
  q(q(root, '[data-stack="card"]'), '[data-stack="move"]').click(); await settle(); root = await render(h);
  check("Stack: a robovac on a run: the move refused plainly, naming it", text(q(root, '[data-stack="line"]')).includes("The robovac Dusty is cleaning or on a room location run.") && !h.moved);
}
{
  const h = house({ left: true });
  let root = await render(h);
  q(q(root, '[data-stack="line"]'), '[data-stack="open"]').click(); await settle(); root = await render(h);
  q(q(root, '[data-stack="card"]'), '[data-stack="move"]').click(); await settle(); root = await render(h);
  q(root, '[data-stack="open"]').click(); await settle(); root = await render(h);
  q(q(root, '[data-stack="card"]'), '[data-stack="undo"]').click(); await settle(); root = await render(h);
  check("Stack: Undo with the robovac's records changed since names it", text(q(root, '[data-stack="line"]')).includes("but for 2 things changed since, left as they are. Among them: some of the robovac Dusty's records."));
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
  // Two storeys that landed on one floor (scan_history.storey_floors): the nearer kept it, the other is asked about.
  const clash = ROUGH.storeyWords(ctx, { storeys: { others: [{ id: "story_1", n: 2, named: false, elevation_m: 2.2, floor_id: null, floor: null, clash: "Upper" },
    { id: "story_2", n: 3, named: false, elevation_m: 3.2, floor_id: "upper", floor: "Upper", clash: null }] } });
  check("Storeys: one that landed on a floor another storey kept is asked about, not said to have no floor",
    clash.includes("The scan also holds Storey 3 (3.2 m up): choose Upper") && clash.includes("It also holds Storey 2 (2.2 m up), at the height of Upper like another of its storeys")
    && !clash.includes("with no floor of the house to go on"), clash);
  check("Rescan: said after the upload", ROUGH.rescanWords({ rescan_of: { name: "Kitchen scan" } }).includes("It is a new scan of Kitchen scan"));
  const got = ROUGH.scanRoomLabelled(S9, "Cook room");
  check("Label: the outline the scan's own label names is offered for that room only", !!got && got.label === "Kitchen" && got.points.length === 4
    && ROUGH.scanRoomLabelled(S9, "Den") === null && ROUGH.scanRoomLabelled(S9, "Kitchen") === null);
}

console.log(JSON.stringify({ cases, failures }));
