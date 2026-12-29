// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// A room scan lined up by hand (views/scan_lineup.js) RUN under the DOM shim with panel.js's own el(), through the real
// Mapping view (views/maps.js) and its correction card (views/scan_correct.js), against a fake server shaped as
// scan_correct.py answers. The overlay's maths through stack_transform's own placement maths: the scan's corner lands on
// the traced room's corner, a drag moves the spot under it, a stretch keeps that spot, a turn wraps; what the overlay
// sends. The tie points: tapped on both pictures, sent with which are used, no check at two, each pair's miss said, the
// one off the most named and leaving it out suggested but never done, a tick leaving it out, Remove. The dropdown of the
// floor's maps: a measured map takes the overlay away, says no size changes, and places the scan alone. A line-up's
// correction sends exactly the line-up; a correction's own line-up opens again, an overlay's on the plan as corrected (its
// stretch not applied twice); nothing offers Correct again while the house is read after one. The drag at finger speed on
// a stage that isn't square; zoomed tie-point pictures keep their place through a tap. The usage report: the line-up
// opened, by its way and the kind of map it is with, a check-only point and the robovac's map mirrored, each once.
//
// usage: scan_lineup.mjs <www/padspan-ha dir>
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
const LU = await import(pathToFileURL(join(WWW, "views", "scan_lineup.js")).href);
const ST = await import(pathToFileURL(join(WWW, "views", "stack_transform.js")).href);

const failures = [], cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const near = (a, b, tol = 1e-6) => Array.isArray(a) && a.length === b.length && a.every((v, i) => Math.abs(v - b[i]) <= tol);
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const quiet = () => new Proxy(() => document.createElement("span"), {
  get: (_t, k) => (k === "then" ? undefined : k === Symbol.toPrimitive || k === "toString" ? () => "" : quiet()),
  apply: () => document.createElement("span"),
});

// ── The overlay's maths (pure) ──
const place = { toMetres: ST.mapFracToMetres, toFrac: ST.metresToMapFrac };
const N1T = { scale_x_m: 10, scale_y_m: 8, rotation_rad: 0.3, origin_x_m: 4, origin_y_m: -1 };
const OV = { factor: [0.85, 0.8], turn_rad: 0, at: [0.3, 0.3125] };
check("Overlay maths: a spot of the plan in its own corrected metres (its turn and origin play no part)", near(LU.planSpot(place, N1T, OV.factor, [0.3, 0.3125]), [2.55, 2.0]));
check("Overlay maths: and back", near(LU.planFrac(place, N1T, OV.factor, [2.55, 2.0]), [0.3, 0.3125]));
check("Overlay maths: the scan's corner lands on the traced room's corner (the server's own numbers)",
  near(LU.scanSpot(place, N1T, OV, [1.7, 1.2], [0, 0]), LU.planSpot(place, N1T, OV.factor, [0.1, 0.125]))
  && near(LU.scanSpot(place, N1T, OV, [1.7, 1.2], [3.4, 2.4]), LU.planSpot(place, N1T, OV.factor, [0.5, 0.5])));
check("Overlay maths: a drag of 0.85 m across moves the spot under the scan a tenth of the picture", near(LU.dragged(place, N1T, OV, [0.85, 0]).at, [0.4, 0.3125]));
const st = LU.stretched(OV, 0, 10);
check("Overlay maths: the plan stretched 10 % across, about the spot under the scan, which stays", near(st.factor, [0.935, 0.8]) && near(st.at, OV.at));
check("Overlay maths: never stretched past four times its size", LU.stretched({ ...OV, factor: [3.9, 1] }, 0, 10).factor[0] === 4
  && LU.stretched({ ...OV, factor: [0.26, 1] }, 0, -10).factor[0] === 0.25);
check("Overlay maths: a turn about the room's middle, wrapped", Math.abs(LU.turnedBy(OV, 90).turn_rad - Math.PI / 2) < 1e-6
  && Math.abs(LU.turnedBy(LU.turnedBy(OV, 180), 180).turn_rad) < 1e-6);
const lean = { ...N1T, shear_rad: 0.04 };
check("Overlay maths: a leaning plan as the server reads it", near(LU.planSpot(place, lean, [1, 1], [0.5, 0.5]), [5 - 4 * Math.sin(0.04), 4 * Math.cos(0.04)], 1e-9));

// ── The misses (pure) ──
const w = LU.worst([1, 2, 42.5, 3], [true, true, true, true]);
check("Misses: the one off the most, and how closely the others agree", w && w.i === 2 && w.cm === 42.5 && w.within === 3 && w.stands === true, w);
check("Misses: a point left out isn't counted among the others", LU.worst([1, 2, 42.5, 3], [true, true, true, false]).within === 2);
check("Misses: none while fewer than three are used", LU.worst([null, null], [true, true]) === null && LU.worst([1, 2, 3], [true, false, true]) === null);
check("Misses: nothing stands out among points that agree", LU.worst([1, 1.2, 1.4, 0.9], [true, true, true, true]).stands === false);
check("Words: a plan's size is corrected; a measured map's is not", LU.choiceWords({ kind: "plan", name: "Main plan" }).startsWith("Corrects the size of Main plan")
  && LU.choiceWords({ kind: "robovac", name: "Robovac map" }).startsWith("Robovac map is measured too, so no size changes"));

// ── The house: the kitchen scan, its plan, a robovac's map and another scan of the floor ──
const KITCHEN = [[0.1, 0.125], [0.5, 0.125], [0.5, 0.5], [0.1, 0.5]];
const N1 = { id: "n1", name: "Main plan", floor_id: "main", created: "2026-01-01", image: { width: 1000, height: 800 }, receivers: [], room_bounds: { Kitchen: { type: "poly", points: KITCHEN } } };
const S1 = { id: "s1", name: "Kitchen scan", floor_id: "main", kind: "scan", created: "2026-12-18", image: { width: 340, height: 280 }, receivers: [], room_bounds: {},
  scan: { rooms: [{ name: "Kitchen", points: [[0, 0], [1, 0], [1, 0.857], [0, 0.857]] }], corners: [] } };
const RV = { id: "rv1", name: "Robovac map", floor_id: "main", created: "2026-11-01", image: { width: 500, height: 400 }, receivers: [], room_bounds: {} };
const S2 = { id: "s2", name: "Kitchen again", floor_id: "main", kind: "scan", created: "2026-12-10", image: { width: 500, height: 400 }, receivers: [], room_bounds: {},
  scan: { rooms: [{ name: "Kitchen", points: [[0, 0], [1, 0], [1, 1], [0, 1]] }], corners: [] } };
const TFS = { n1: { scale_x_m: 10, scale_y_m: 8 }, s1: { scale_x_m: 3.4, scale_y_m: 2.8 }, rv1: { scale_x_m: 12, scale_y_m: 9.6, rotation_rad: 0.2 },
  s2: { scale_x_m: 5, scale_y_m: 4 } };
const FLOOR = [{ id: "n1", name: "Main plan", kind: "plan" }, { id: "rv1", name: "Robovac map", kind: "robovac" }, { id: "s2", name: "Kitchen again", kind: "scan" }];
const START = { factor: [0.85, 0.8], turn_rad: 0, at: [0.3, 0.3125] };
const SCAN_CORNERS = [[0, 0], [1, 0], [1, 0.857], [0, 0.857]];
const HAND = { outline_m: [[0, 0], [3.4, 0], [3.4, 2.4], [0, 2.4]], centre_m: [1.7, 1.2], drawn: KITCHEN };
const SIZE = (f) => ({ overall: Math.sqrt(f[0] * f[1]), stretch: f[0] / f[1], stretched: Math.abs(f[0] / f[1] - 1) > 0.03, rooms: 1 });

function fit(p) {
  const factor = p.hand.overlay ? p.hand.overlay.factor : [0.85, 0.8];
  return { factor, size: SIZE(factor), how: "hand", hand: { scales: "two", via: p.hand.overlay ? "overlay" : "points" },
    room_m: { scan: [3.4, 2.4], plan: [4, 3] }, scan_rect: [3.4, 2.4], lopsided: 0 };
}
function preview(p, h) {
  const base = { ok: true, rooms: [{ map_id: "n1", plan: "Main plan", room: "Kitchen", score: 6.9, suggested: true }], maps: FLOOR, floor_id: "main",
    undo: h.saved ? { map_id: "n1", plan: "Main plan", room: "Kitchen", at: "2026-12-20T10:00:00Z", hand: h.saved } : null };
  const corners = (id) => (id === "n1" ? KITCHEN : id === "s2" ? SCAN_CORNERS : []);
  if (!p.hand) {
    return { ...base, map_id: "n1", plan: "Main plan", room: "Kitchen", fit: { factor: [0.85, 0.8], how: "measured", room_m: { scan: [3.4, 2.4], plan: [4, 3] }, scan_rect: [3.4, 2.4] },
      outline: { kind: "rectangle", options: ["drawn", "rectangle"], chosen: "rectangle" }, changes: { rooms: 1, receivers: 1 }, shift_m: 0.98, already: false,
      kept: { robovac_points: 2 }, overlay: { crop: [0, 0, 1, 1], drawn: KITCHEN, rectangle: KITCHEN, scanned: KITCHEN } };
  }
  const other = FLOOR.find(m => m.id === p.hand.with), mode = other.kind === "plan" ? "plan" : "place";
  const used = (p.hand.pairs || []).filter(x => x[2] === true).length;
  const hand = { with: other, mode, ...HAND, corners: { scan: SCAN_CORNERS, other: corners(other.id) }, ...(mode === "plan" ? { overlay: p.hand.overlay || START } : {}),
    ...(h.box ? { box: true } : {}) };
  if (!p.hand.overlay && used < 2) return { ...base, map_id: other.id, room: p.room || null, plan: other.name, hand };
  if (p.hand.pairs) {
    const all = h.misses || [1, 2, 42.5, 3, 1.5, 2.5];
    hand.misses_cm = used < 3 ? p.hand.pairs.map((x) => (x[2] === "check" ? 4 : null)) : p.hand.pairs.map((x, i) => (x[2] === false ? 42 : x[2] === "check" ? 4 : all[i]));
    if (mode === "place") hand.size_off_pct = 6;
    Object.assign(hand, { scales: used >= 3 ? "two" : "one", why_one: used >= 3 ? null : "two_points", guess: null, used });
  }
  if (mode === "place") {
    return { ...base, map_id: other.id, room: null, plan: other.name, fit: { how: "placed", moved_m: 0.4, turned_deg: 5.7, factor: [1, 1], scan_placement: {} },
      changes: {}, shift_m: 0.4, already: false, kept: { robovac_points: 0 }, hand };
  }
  if (h.already) {      // the plan has the size his line-up says already: only the scan may still go there (scan_correct._placed_alone)
    return { ...base, map_id: other.id, room: p.room || null, plan: other.name, fit: { ...fit(p), factor: [1, 1], size: SIZE([1, 1]) },
      outline: { kind: "rectangle", options: p.room ? ["drawn", "rectangle"] : [], chosen: p.outline || null }, changes: {}, shift_m: 0, already: true,
      kept: { robovac_points: 0 }, overlay: { crop: [0, 0, 1, 1], drawn: KITCHEN, scanned: KITCHEN, rectangle: KITCHEN }, hand,
      placing: { scan: { why: "lined up", moved_m: null }, others: [], left: [] } };
  }
  return { ...base, map_id: other.id, room: p.room || null, plan: other.name, fit: fit(p), outline: { kind: "rectangle", options: p.room ? ["drawn", "rectangle"] : [], chosen: p.outline || null },
    changes: { rooms: 1, receivers: 1, points: 2 }, shift_m: 0.98, already: false, kept: { robovac_points: 2 }, overlay: { crop: [0, 0, 1, 1], drawn: KITCHEN, scanned: KITCHEN, rectangle: KITCHEN }, hand };
}

function house(o = {}) {
  const calls = [], h = { calls, saved: o.saved || null, misses: o.misses, told: [], box: !!o.box, already: !!o.already };
  const state = {
    complexity: "advanced", mapsTab: "library", dataMode: "live", view: "maps", kioskMode: false, settings: { setup_progress: {} }, _mapsLoaded: true, _modelLoaded: true,
    calibration: { points: [] }, maps: { list: JSON.parse(JSON.stringify([N1, S1, RV, S2])) },
    model: { floors: [{ id: "main", floor_id: "main", name: "Main" }], map_transforms: JSON.parse(JSON.stringify(TFS)), areas: [] },
  };
  h.state = state;
  const server = {
    "padspan_ha/scan_correct_preview": (p) => preview(p, h),
    "padspan_ha/scan_correct_apply": (p) => (h.already ? { ok: true, moved: {}, backup_id: "bk_1", map_id: "s1", room: "Kitchen", placed: { with: "Main plan", room: "Kitchen", moved_m: 0.3, turned_deg: 90 } }
      : p.hand && p.hand.with === "rv1"
      ? { ok: true, moved: {}, backup_id: "bk_1", map_id: "s1", room: null, placed: { with: "Robovac map", moved_m: 0.4, turned_deg: 5.7 } }
      : { ok: true, moved: { rooms: 1, receivers: 1 }, backup_id: "bk_1", plan_m: { now: [10, 8], new: [8.5, 6.4] }, map_id: p.map_id, room: p.room || null }),
    "padspan_ha/plan_carry_list": () => ({ plans: [] }),
  };
  const actions = {
    callWS: (p) => { calls.push(JSON.parse(JSON.stringify(p))); const f = server[p.type]; return f ? Promise.resolve(f(p)) : Promise.resolve({}); },
    renderRooms: () => {}, renderNav: () => {}, setMapsTab: (tab) => { state.mapsTab = tab; }, mapsSetActive: (id) => { state.activeMapId = id; },
    showView: (v) => { state.view = v; }, mapsRefresh: () => {}, modelRefresh: () => {}, telemetryEvent: (n) => { h.told.push(n); }, calibrationGet: () => Promise.resolve({ points: [] }),
  };
  h.ctx = {
    state, hass: { user: { is_admin: true }, states: {} }, toast: () => {},
    helpers: new Proxy({ el, esc: (s) => String(s ?? ""), helpBtn: () => el("button", {}, "?"), mapImageUrl: (m) => "/" + m.id + ".png", pill: (x) => el("span", {}, String(x ?? "")) },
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
const last = (h, type) => { const s = sent(h, type); return s[s.length - 1]; };
const press = async (h, sel) => { let root = await render(h); const b = q(root, sel); if (!b) return null; b.click(); await settle(); return render(h); };
const tap = async (h, side, x, y) => {          // the shim draws every box 800 x 600 at 0, 0
  const root = await render(h), layer = q(root, `[data-lineup="tap-${side}"]`);
  if (!layer) return null;
  layer.dispatchEvent({ type: "click", clientX: x * 800, clientY: y * 600 });
  await settle();
  return render(h);
};
async function opened(h) {
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  q(root, '[data-scanfix="hand-open"]').click();
  await settle();
  return render(h);
}

// ── A scan with no room outline (2026-12-21): the box round its walls, a frame over its own picture, not a filled room ──
{
  const h = house({ box: true });
  const root = await opened(h);
  const poly = q(q(root, '[data-lineup="scan"]'), "polygon"), style = (poly && poly.getAttribute("style")) || "";
  check("Overlay: a scan with no outline is drawn by its walls' box, a dashed frame", style.includes("fill:none") && style.includes("stroke-dasharray"), style);
  const plain = q(q(await opened(house()), '[data-lineup="scan"]'), "polygon").getAttribute("style");
  check("Overlay: a scan with its outline is drawn filled, as before", plain.includes("fill:rgba(82,183,136,0.22)"), plain);
}

// ── Laid over the plan ──
{
  const h = house();
  let root = await opened(h);
  check("Overlay: opened from the quiet link, it asks where to start, with the plan and the room traced on it", JSON.stringify(last(h, "padspan_ha/scan_correct_preview")) === JSON.stringify(
    { type: "padspan_ha/scan_correct_preview", scan_id: "s1", map_id: "n1", room: "Kitchen", hand: { with: "n1" } }), last(h, "padspan_ha/scan_correct_preview"));
  const scanG = q(root, '[data-lineup="scan"]'), planG = q(root, '[data-lineup="plan"]'), svg = q(root, '[data-lineup="overlay"]');
  check("Overlay: the scan drawn over the stretched plan, its room's middle on the spot it starts at", !!scanG && !!planG
    && scanG.getAttribute("transform") === "translate(2.5500 2.0000) rotate(0.000) translate(-1.7 -1.2)" && planG.getAttribute("transform") === "matrix(8.5 0 0 6.4 0 0)"
    && all(scanG, "image").length === 1 && all(scanG, "polygon").length === 1 && !!q(root, '[data-lineup="drawn"]'), [scanG && scanG.getAttribute("transform"), planG && planG.getAttribute("transform")]);
  check("Overlay: the drawing is centred on the scan, big enough to hold it", svg.getAttribute("viewBox") === "-0.670 -1.220 6.440 6.440", svg.getAttribute("viewBox"));
  root = await press(h, '[data-lineup="across10"]');
  check("Overlay: the plan wider by 10 %, sent as the overlay, the spot under the scan kept", JSON.stringify(last(h, "padspan_ha/scan_correct_preview").hand) === JSON.stringify(
    { with: "n1", overlay: { factor: [0.935, 0.8], turn_rad: 0, at: [0.3, 0.3125] } }), last(h, "padspan_ha/scan_correct_preview").hand);
  root = await press(h, '[data-lineup="turn90"]');
  check("Overlay: turned a quarter", Math.abs(last(h, "padspan_ha/scan_correct_preview").hand.overlay.turn_rad - Math.PI / 2) < 1e-5);
  check("Overlay: the readout says the plan's two sizes and the turn", (q(root, '[data-lineup="readout"]') || {}).textContent
    === "The plan at 93.5% across and 80% down of its size now; the scan turned 90°.", (q(root, '[data-lineup="readout"]') || {}).textContent);
  // A drag: 80 px of the 600 the drawing is high (the shim's 800 x 600; "meet" draws it by its smaller side), of its
  // 6.44 m: 0.8587 m across, the spot under the scan with it.
  const svg2 = q(root, '[data-lineup="overlay"]'), n0 = sent(h, "padspan_ha/scan_correct_preview").length;
  svg2.dispatchEvent({ type: "pointerdown", clientX: 400, clientY: 300, pointerId: 1, preventDefault() {} });
  svg2.dispatchEvent({ type: "pointermove", clientX: 480, clientY: 300, pointerId: 1 });
  const moving = q(root, '[data-lineup="scan"]').getAttribute("transform");
  check("Overlay: while dragged the scan moves with the pointer, nothing asked yet", sent(h, "padspan_ha/scan_correct_preview").length === n0 && moving.startsWith("translate(3.6637 2.0000)"), moving);
  svg2.dispatchEvent({ type: "pointerup", clientX: 480, clientY: 300, pointerId: 1 });
  await settle();
  root = await render(h);
  const dragAt = last(h, "padspan_ha/scan_correct_preview").hand.overlay.at;
  check("Overlay: let go, the spot under the scan is sent", near(dragAt, [0.3 + 80 * 6.44 / 600 / 9.35, 0.3125], 1e-4), dragAt);
  const text = (q(root, '[data-lineup="section"]') || {}).textContent || "";
  check("Overlay: what it would do, said as the check says it", text.includes("Overall the plan is 16% too big.") && text.includes("Drawn 17% too tall for its width: from one room, not yet confirmed.")
    && !!q(root, '[data-lineup="section"] [data-scanfix="moves"]') === false && !!q(root, '[data-scanfix="moves"]') && text.includes("2 points the robovac recorded stay"), text);
  const go = q(root, '[data-lineup="apply"]');
  check("Overlay: the room traced on the plan: its outline chosen first", !!go && go.disabled === true && text.includes("Choose the room's outline first."));
  const r = q(root, '[data-scanfix="lineup-outline-rectangle"]');
  r.checked = true; r.dispatchEvent(new Event("change"));
  await settle();
  const turnNow = last(h, "padspan_ha/scan_correct_preview").hand.overlay.turn_rad;
  root = await press(h, '[data-lineup="apply"]');
  const ap = sent(h, "padspan_ha/scan_correct_apply");
  check("Overlay: Correct the plan sends the line-up, its room and outline, to the one correction", ap.length === 1 && JSON.stringify(ap[0]) === JSON.stringify(
    { type: "padspan_ha/scan_correct_apply", scan_id: "s1", map_id: "n1", room: "Kitchen", outline: "rectangle",
      hand: { with: "n1", overlay: { factor: [0.935, 0.8], turn_rad: turnNow, at: dragAt } } }), ap);
  const card = (q(root, '[data-scanfix="card"]') || {}).textContent || "";
  check("Overlay: corrected, said, the line-up closed and the check read again", card.includes("Corrected: the plan is now 8.5 m by 6.4 m.") && !q(root, '[data-lineup="section"]')
    && last(h, "padspan_ha/scan_correct_preview").hand === undefined, card);
}

// ── A line-up on a plan that already has its size (review 2026-12-29 B5): said, and the scan alone placed there ──
{
  const h = house({ already: true });
  let root = await opened(h);
  root = await press(h, '[data-lineup="turn90"]');
  const text = (q(root, '[data-lineup="section"]') || {}).textContent || "", go = q(root, '[data-lineup="apply"]');
  check("Already: said, and the scan offered to go where he lined it up", text.includes("Lined up like this, the plan already has this size.") && !!go && !go.disabled
    && go.textContent === "Place the scan there", text);
  root = await press(h, '[data-lineup="apply"]');
  const ap = sent(h, "padspan_ha/scan_correct_apply");
  check("Already: the press sends his line-up", ap.length === 1 && !!ap[0].hand && !!ap[0].hand.overlay, ap);
  const card = (q(root, '[data-scanfix="card"]') || {}).textContent || "";
  check("Already: placed, said", card.includes("The scan now lies on Kitchen."), card);
}

// ── The drag on a stage wider than tall: drawn by its height, the scan moves at finger speed both ways ──
{
  const h = house();
  const root = await opened(h), svg = q(root, '[data-lineup="overlay"]');
  svg.getBoundingClientRect = () => ({ x: 0, y: 0, left: 0, top: 0, right: 600, bottom: 300, width: 600, height: 300 });
  svg.dispatchEvent({ type: "pointerdown", clientX: 300, clientY: 150, pointerId: 2, preventDefault() {} });
  svg.dispatchEvent({ type: "pointermove", clientX: 330, clientY: 180, pointerId: 2 });
  const tr = q(root, '[data-lineup="scan"]').getAttribute("transform");
  check("Overlay: a 600 x 300 stage: 30 px across and 30 px down both move the scan 0.644 m", tr.startsWith("translate(3.1940 2.6440)"), tr);
}

// ── Corrected by a line-up: while the house is read again, nothing offers Correct again ──
{
  const h = house();
  await opened(h);
  let root = await press(h, '[data-lineup="across1"]');
  const r = q(root, '[data-scanfix="lineup-outline-rectangle"]');
  r.checked = true; r.dispatchEvent(new Event("change"));
  await settle();
  root = await render(h);
  let release = null;
  h.ctx.actions.modelRefresh = () => new Promise(res => { release = res; });
  q(root, '[data-lineup="apply"]').click();
  await settle();
  root = await render(h);
  const open = [...all(root, '[data-lineup="apply"]'), ...all(root, '[data-scanfix="apply"]')].filter(b => !b.disabled);
  check("Applied: while the house is read again, the line-up is closed and no Correct is offered", sent(h, "padspan_ha/scan_correct_apply").length === 1 && !!release
    && open.length === 0 && !q(root, '[data-lineup="section"]'), open.map(b => b.textContent));
  if (release) release();
  await settle();
  root = await render(h);
  check("Applied: then the check read again, and what was done said", ((q(root, '[data-scanfix="card"]') || {}).textContent || "").includes("Corrected: the plan is now 8.5 m by 6.4 m.")
    && last(h, "padspan_ha/scan_correct_preview").hand === undefined);
}

// ── Tie points ──
{
  const h = house();
  await opened(h);
  let root = await press(h, '[data-lineup="mode-points"]');
  check("Points: two pictures to tap, the scan's and the plan's", !!q(root, '[data-lineup="tap-scan"]') && !!q(root, '[data-lineup="tap-other"]')
    && (q(root, '[data-lineup="next"]') || {}).textContent === "Tap point 1 on the scan, then the same point on Main plan.");
  root = await tap(h, "scan", 0, 0);
  check("Points: the scan's tap waits for its pair", (q(root, '[data-lineup="next"]') || {}).textContent === "Now tap point 1 on Main plan." && !q(root, '[data-lineup="pairs"]'));
  root = await tap(h, "other", 0.1, 0.125);
  const spots = [[[1, 0], [0.5, 0.125]], [[1, 0.857], [0.5, 0.5]], [[0, 0.857], [0.1, 0.5]]];
  root = await tap(h, "other", ...spots[0][1]);               // the plan first this time: either order
  root = await tap(h, "scan", ...spots[0][0]);
  let pv = last(h, "padspan_ha/scan_correct_preview");
  check("Points: two pairs sent, each with whether it is used", JSON.stringify(pv.hand) === JSON.stringify({ with: "n1", pairs: [[[0, 0], [0.1, 0.125], true], [[1, 0], [0.5, 0.125], true]] }), pv.hand);
  check("Points: at two, no check yet", ((q(root, '[data-lineup="check"]') || {}).textContent || "").includes("No check yet: add a third point.")
    && all(root, '[data-lineup="pair"]').length === 2);
  for (const [a, b] of spots.slice(1)) { root = await tap(h, "scan", ...a); root = await tap(h, "other", ...b); }
  const items = all(root, '[data-lineup="pair"]').map(li => li.textContent);
  const says = (q(root, '[data-lineup="check"]') || {}).textContent || "";
  check("Points: each pair's miss said, the one off the most named and marked", items[0].includes("Point 1: 1 cm off") && items[2].includes("Point 3: 42.5 cm off")
    && says.includes("Point 3 is 42.5 cm off; the others agree within 3 cm.") && says.includes("If point 3 was tapped wrong, untick it to leave it out, or remove it."), [items, says]);
  check("Points: nothing left out for the owner", JSON.stringify(last(h, "padspan_ha/scan_correct_preview").hand.pairs.map(x => x[2])) === "[true,true,true,true]");
  const ticks = all(root, '[data-lineup="use"]');
  ticks[2].checked = false; ticks[2].dispatchEvent(new Event("change"));
  await settle();
  root = await render(h);
  pv = last(h, "padspan_ha/scan_correct_preview");
  check("Points: unticked, it is sent left out, still listed and still checked against the rest", JSON.stringify(pv.hand.pairs.map(x => x[2])) === "[true,true,false,true]"
    && all(root, '[data-lineup="pair"]')[2].textContent.includes("Point 3, left out: 42 cm from where the others put it"), pv.hand);
  check("Points: three used of two scales, the check said to be thin", ((q(root, '[data-lineup="check"]') || {}).textContent || "").includes("Three points are a thin check"));
  all(root, '[data-lineup="remove"]')[2].click();
  await settle();
  root = await render(h);
  check("Points: Remove takes the pair away", last(h, "padspan_ha/scan_correct_preview").hand.pairs.length === 3 && all(root, '[data-lineup="pair"]').length === 3);
  const keep = q(root, '[data-scanfix="lineup-outline-drawn"]');
  keep.checked = true; keep.dispatchEvent(new Event("change"));
  await settle();
  root = await press(h, '[data-lineup="apply"]');
  const ap = last(h, "padspan_ha/scan_correct_apply");
  check("Points: Correct the plan sends the points as they stand, with the outline chosen", !!ap && JSON.stringify(ap.hand.pairs.map(x => x[2])) === "[true,true,true]"
    && ap.map_id === "n1" && ap.outline === "drawn", ap);
  const h2 = house({ misses: [1, 1.2, 1.4, 0.9] });
  await opened(h2);
  await press(h2, '[data-lineup="mode-points"]');
  for (const [a, b] of [[[0, 0], [0.1, 0.125]], ...spots]) { await tap(h2, "scan", ...a); root = await tap(h2, "other", ...b); }
  const says2 = (q(root, '[data-lineup="check"]') || {}).textContent || "";
  check("Points: points that agree: the worst named, nothing suggested", says2.includes("Point 3 is 1.4 cm off; the others agree within 1.2 cm.") && !says2.includes("untick"), says2);
  root = await press(h2, '[data-lineup="mode-overlay"]');
  check("Points: on to the overlay, it starts where the points put the scan", JSON.stringify(last(h2, "padspan_ha/scan_correct_preview").hand) === JSON.stringify(
    { with: "n1", overlay: START }) && !!q(root, '[data-lineup="overlay"]'), last(h2, "padspan_ha/scan_correct_preview").hand);
}

// ── The dropdown: another map of the floor; a measured one places the scan alone ──
{
  const h = house();
  let root = await opened(h);
  const sel = q(root, '[data-lineup="with"]');
  check("Maps: every map of the floor, the room's plan first and picked, the measured ones said as such", sel.options.map(o => o.textContent).join(" | ")
    === "Main plan, where Kitchen is traced | Robovac map (the robovac's map) | Kitchen again (a room scan)" && sel.value === "n1", sel.options.map(o => o.textContent));
  sel.value = "rv1";
  sel.dispatchEvent(new Event("change"));
  await settle();
  root = await render(h);
  const text = (q(root, '[data-lineup="section"]') || {}).textContent || "";
  check("Maps: a measured map: no overlay, tie points only, and no size changes said", !q(root, '[data-lineup="mode-overlay"]') && !!q(root, '[data-lineup="tap-other"]')
    && text.includes("Robovac map is measured too, so no size changes: the points only turn and move the scan to where Robovac map has it."), text);
  check("Maps: asked with that map, no room", JSON.stringify(last(h, "padspan_ha/scan_correct_preview")) === JSON.stringify(
    { type: "padspan_ha/scan_correct_preview", scan_id: "s1", map_id: "rv1", hand: { with: "rv1" } }), last(h, "padspan_ha/scan_correct_preview"));
  for (const [a, b] of [[[0, 0], [0.2, 0.3]], [[1, 0], [0.5, 0.3]], [[1, 0.857], [0.5, 0.6]]]) { await tap(h, "scan", ...a); root = await tap(h, "other", ...b); }
  const said = (q(root, '[data-lineup="section"]') || {}).textContent || "";
  check("Maps: the scan's new place said, nothing else moving", said.includes("No size changes: the scan turns 5.7° and moves 0.4 m to lie where Robovac map has it.")
    && !q(root, '[data-lineup="section"] [data-scanfix="moves"]') && (q(root, '[data-lineup="apply"]') || {}).textContent === "Place the scan there", said);
  root = await press(h, '[data-lineup="apply"]');
  const ap = last(h, "padspan_ha/scan_correct_apply");
  check("Maps: placed through the one correction, the map and its points sent", !!ap && ap.map_id === "rv1" && ap.hand.with === "rv1" && ap.hand.pairs.length === 3 && !("room" in ap && ap.room), ap);
  check("Maps: placed, said", ((q(root, '[data-scanfix="card"]') || {}).textContent || "").includes("The scan now lies where Robovac map has it: turned 5.7°, moved 0.4 m."));
}

// ── A correction's own line-up opens again ──
{
  const saved = { with: "n1", via: "points", pairs: [[[0, 0], [0.1, 0.125], true], [[1, 0], [0.5, 0.125], true], [[1, 0.857], [0.5, 0.5], false]] };
  const h = house({ saved });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await press(h, '[data-scanfix="hand-reopen"]');
  check("Again: the line-up a correction was made with opens as it was, its points and which were used", JSON.stringify(last(h, "padspan_ha/scan_correct_preview").hand) === JSON.stringify(
    { with: "n1", pairs: saved.pairs }) && all(root, '[data-lineup="pair"]').length === 3 && all(root, '[data-lineup="use"]')[2].checked === false, last(h, "padspan_ha/scan_correct_preview"));
  root = await press(h, '[data-lineup="close"]');
  check("Again: Back to the check closes the line-up", !q(root, '[data-lineup="section"]') && !!q(root, '[data-scanfix="card"]'));
}

// ── An overlay's line-up opens again on the plan as corrected: its stretch is in the plan already ──
{
  const saved = { with: "n1", via: "overlay", overlay: { factor: [0.85, 0.8], turn_rad: 0.1, at: [0.3, 0.3125] } };
  const h = house({ saved });
  const root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  await press(h, '[data-scanfix="hand-reopen"]');
  check("Again: an overlay opens again at the plan's size now, its spot and turn kept (its stretch not applied twice)", JSON.stringify(last(h, "padspan_ha/scan_correct_preview").hand)
    === JSON.stringify({ with: "n1", overlay: { factor: [1, 1], turn_rad: 0.1, at: [0.3, 0.3125] } }), last(h, "padspan_ha/scan_correct_preview").hand);
}

// ── Zoomed in, the tie-point pictures keep their place through a tap ──
{
  const h = house();
  await opened(h);
  await press(h, '[data-lineup="mode-points"]');
  const viewOf = (root, side) => { const l = q(root, `[data-lineup="tap-${side}"]`); return l && l.parentNode && l.parentNode.parentNode; };
  let root = await press(h, '[data-lineup="zoom-in-scan"]');
  let v = viewOf(root, "scan");
  check("Zoom: + keeps the middle of the window where it was", !!v && v.scrollLeft === 400 && v.scrollTop === 300, v && [v.scrollLeft, v.scrollTop]);
  v.scrollLeft = 250; v.scrollTop = 120; v.dispatchEvent({ type: "scroll" });
  root = await tap(h, "scan", 0.5, 0.5);
  v = viewOf(root, "scan");
  check("Zoom: at twice the size, a tap keeps the window's place", !!v && v.scrollLeft === 250 && v.scrollTop === 120 && !!h.state._scanCorrect.hand.pending.scan, v && [v.scrollLeft, v.scrollTop]);
}

// ── Taps land on corners; a press that moves pans; a check point; the robovac's side ──
check("Snap: a tap within a fingertip of a corner lands on it; further, where it was tapped", JSON.stringify(LU.snapTo([0.01, 0.01], [[0, 0], [1, 1]], 800, 600)) === JSON.stringify({ p: [0, 0], snap: true })
  && LU.snapTo([0.05, 0.05], [[0, 0]], 800, 600).snap === false && JSON.stringify(LU.snapTo([0.05, 0.05], [[0, 0]], 800, 600).p) === "[0.05,0.05]");
check("Snap: a fingertip on the screen: zoomed in, the same fraction is further", LU.snapTo([0.02, 0], [[0, 0]], 800, 600).snap === true && LU.snapTo([0.02, 0], [[0, 0]], 1600, 1200).snap === false);
{
  const h = house();
  await opened(h);
  let root = await press(h, '[data-lineup="mode-points"]');
  check("Snap: the coaching line, and each picture's corners shown to tap on", ((q(root, '[data-lineup="coach"]') || {}).textContent || "")
    === "Pick corners far apart; door frames and bare wall corners, not kitchen runs or furniture." && all(q(root, '[data-lineup="tap-scan"]'), "circle").length === 4
    && all(q(root, '[data-lineup="tap-other"]'), "circle").length === 4);
  // A press that moves 40 px pans the picture: the click it ends in places nothing.
  let layer = q(root, '[data-lineup="tap-scan"]');
  layer.dispatchEvent({ type: "pointerdown", clientX: 100, clientY: 100, pointerId: 3 });
  layer.dispatchEvent({ type: "pointermove", clientX: 140, clientY: 100, pointerId: 3 });
  layer.dispatchEvent({ type: "click", clientX: 140, clientY: 100 });
  await settle();
  root = await render(h);
  check("Drag: a press that moves is a pan, not a tap", (q(root, '[data-lineup="next"]') || {}).textContent === "Tap point 1 on the scan, then the same point on Main plan.");
  layer = q(root, '[data-lineup="tap-scan"]');
  layer.dispatchEvent({ type: "pointerdown", clientX: 8, clientY: 6, pointerId: 4 });
  layer.dispatchEvent({ type: "pointermove", clientX: 11, clientY: 8, pointerId: 4 });
  layer.dispatchEvent({ type: "click", clientX: 11, clientY: 8 });
  await settle();
  root = await tap(h, "other", 0.105, 0.13);
  root = await tap(h, "scan", 0.5, 0.5);
  root = await tap(h, "other", 0.3, 0.3);
  const pv = last(h, "padspan_ha/scan_correct_preview");
  check("Snap: a tap that barely moves is a tap; near a corner it lands on it, on both pictures; away from one, where tapped", JSON.stringify(pv.hand.pairs) === JSON.stringify(
    [[[0, 0], [0.1, 0.125], true], [[0.5, 0.5], [0.3, 0.3], true]]), pv.hand.pairs);
  check("Snap: the corner it landed on is marked on both sides of the pair, and only there", !!q(root, '[data-lineup-snapped="scan1"]') && !!q(root, '[data-lineup-snapped="other1"]')
    && !q(root, '[data-lineup-snapped="scan2"]') && !q(root, '[data-lineup-snapped="other2"]'));
  for (const [a, b] of [[[1, 0.857], [0.5, 0.5]], [[0, 0.857], [0.1, 0.5]], [[0.5, 0], [0.3, 0.125]]]) { await tap(h, "scan", ...a); root = await tap(h, "other", ...b); }
  all(root, '[data-lineup="check-only"]')[4].click();
  await settle();
  root = await render(h);
  let sentPairs = last(h, "padspan_ha/scan_correct_preview").hand.pairs.map(x => x[2]);
  const li = all(root, '[data-lineup="pair"]');
  check("Check point: one pair marked, sent as a check, said by its miss", JSON.stringify(sentPairs) === JSON.stringify([true, true, true, true, "check"])
    && li[4].textContent.includes("Check point: 4 cm off") && ((q(root, '[data-lineup="check-said"]') || {}).textContent || "") === "Check point: 4 cm off"
    && all(root, '[data-lineup="use"]')[4].disabled === true, [sentPairs, li[4] && li[4].textContent]);
  all(root, '[data-lineup="check-only"]')[3].click();
  await settle();
  root = await render(h);
  sentPairs = last(h, "padspan_ha/scan_correct_preview").hand.pairs.map(x => x[2]);
  check("Check point: only one at a time", JSON.stringify(sentPairs) === JSON.stringify([true, true, true, "check", true]), sentPairs);
  check("Check point: no mirror on a plan's side", !q(root, '[data-lineup="mirror"]'));
}
{
  const h = house();
  let root = await opened(h);
  const sel = q(root, '[data-lineup="with"]');
  sel.value = "rv1"; sel.dispatchEvent(new Event("change"));
  await settle();
  root = await render(h);
  check("Robovac: a Mirror button on its side", !!q(root, '[data-lineup="mirror"]') && !q(q(root, '[data-lineup="tap-other"]'), "circle"), "no corners of its own: free taps");
  root = await press(h, '[data-lineup="mirror"]');
  const img = q(root, "img") && all(root, "img").find(i => (i.getAttribute("src") || "").includes("rv1"));
  check("Robovac: mirrored, its picture shown the other way round", !!img && img.style.transform === "scaleX(-1)" && (q(root, '[data-lineup="mirror"]').textContent === "Show the robovac's map as it is"));
  for (const [a, b] of [[[0, 0], [0.2, 0.3]], [[1, 0], [0.5, 0.3]], [[1, 0.857], [0.5, 0.6]]]) { await tap(h, "scan", ...a); root = await tap(h, "other", ...b); }
  const pairs = last(h, "padspan_ha/scan_correct_preview").hand.pairs;
  check("Robovac: a tap on the mirrored picture is kept as the map's own spot", near(pairs[0][1], [0.8, 0.3]) && near(pairs[1][1], [0.5, 0.3]), pairs);
  check("Robovac: a scan and the robovac's map that disagree on size say so", ((q(root, '[data-lineup="size-off"]') || {}).textContent || "")
    === "The scan and Robovac map disagree on size by 6%; one of them is off.");
}
{
  const saved = { with: "rv1", via: "points", pairs: [[[0, 0], [0.2, 0.3], true], [[1, 0], [0.5, 0.3], true]], changed: true };
  const h = house({ saved });
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  check("Changed: the card says the map a line-up was made with has changed since", ((q(root, '[data-scanfix="hand-changed"]') || {}).textContent || "")
    === "The map it was lined up with has changed since, so its points may not match it now.");
  root = await press(h, '[data-scanfix="hand-reopen"]');
  check("Changed: and says it again in the line-up opened again", ((q(root, '[data-lineup="section"]') || {}).textContent || "").includes("has changed since"));
}

// ── The usage report: words only, each once per check opened (views/scan_correct.js TELL) ──
const SC = await import(pathToFileURL(join(WWW, "views", "scan_correct.js")).href);
const told = (h) => h.told.map(n => (n.startsWith("scan_correct:") ? n.slice(13) : "!" + n));
{
  const h = house();
  await opened(h);
  await render(h);
  check("Report: the line-up opened, laid over a plan, said once", JSON.stringify(told(h)) === JSON.stringify(["previewed", "hand_opened", "hand_overlay", "hand_with_plan"]), h.told);
  let root = await press(h, '[data-lineup="mode-points"]');
  for (const [a, b] of [[[0, 0], [0.1, 0.125]], [[1, 0], [0.5, 0.125]], [[1, 0.857], [0.5, 0.5]]]) { await tap(h, "scan", ...a); root = await tap(h, "other", ...b); }
  all(root, '[data-lineup="check-only"]')[2].click();
  await settle();
  root = await render(h);
  all(root, '[data-lineup="check-only"]')[1].click();                  // another made the check: said once
  await settle();
  await render(h);
  check("Report: tie points, and a check-only point, each once", JSON.stringify(told(h)) === JSON.stringify(["previewed", "hand_opened", "hand_overlay", "hand_with_plan", "hand_points", "check_point"]), h.told);
}
{
  const h = house();
  let root = await opened(h);
  const sel = q(root, '[data-lineup="with"]');
  sel.value = "rv1"; sel.dispatchEvent(new Event("change"));
  await settle();
  await press(h, '[data-lineup="mirror"]');
  await press(h, '[data-lineup="mirror"]');                           // back as it is: nothing more
  check("Report: lined up with the robovac's map, by tie points, mirrored", JSON.stringify(told(h)) === JSON.stringify(["previewed", "hand_opened", "hand_overlay", "hand_with_plan", "hand_points", "hand_with_robovac", "mirror"]), h.told);
  const s2 = q(await render(h), '[data-lineup="with"]');
  s2.value = "s2"; s2.dispatchEvent(new Event("change"));
  await settle();
  await render(h);
  check("Report: and with another room scan", told(h).includes("hand_with_scan") && told(h).every(w => SC.TELL.includes(w)), h.told);
}

console.log(JSON.stringify({ cases, failures }));
