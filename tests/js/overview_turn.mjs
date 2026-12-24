// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Overview's tilted map turned a quarter at a time (the owner, 2026-12-24: "Sorry, I meant turning the house in
// overview. And when turned it needs to remember the orientation"), run on the real render. A house of three storeys
// with the upper floor set back at one end, a driveway outdoors, receivers, a signal wall, devices that move.
//
//   found      ⟳ 90° in the map's row beside Fit to screen, titled as the Atlas's own button, hidden on a wall
//   unturned   nothing kept: drawn unturned, every room where the unturned frame puts it
//   press      each press turns the house a quarter (90, 180, 270, then 0 again), kept in this browser at once, and
//              every room is drawn where that turned frame (iso_lights.fabricFrame's turn) puts it
//   cycle      four presses draw exactly what was drawn before the first
//   layers     turned, the receivers, the signal wall, the room names, the devices (at their spot and at a spot in
//              their room), the outdoor areas and each storey's badge (at its left corner) are where the turned
//              frame puts them; the Heat and Signal-distortion overlays are drawn through the map's own turned frame
//   tap        a point on a turned room's drawing turns back (isoInv) to a point in that room, and a tap on it opens
//              that room's floor; a device's turned marker turns back to its metres, and a tap on it opens it
//              (marker_groups.js hitOf, the one tap rule)
//   trails     a device's trail turns with the house: its kept points placed again on the turned frame
//   fit        Fit to screen measures the house as it is turned
//   kept       a fresh draw and a reload (a new page's state) open turned as kept; Save and Reset leave the turn
//   invalid    a kept value that is not a whole number of quarters reads as 0; one that is reads as its quarter
//   wall       a wall draws the house unturned whatever this browser keeps, and leaves what it keeps alone
//   purelive   the map Pure Live takes from the Overview (renderMap) is the turned one; the real Live Tracker draws
//              its kept map again after a turn on the Overview tab, and its search flies to the turned spot
//
// usage: overview_turn.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, flush } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: overview_turn.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);
let NOW = 1766600000000;
Date.now = () => NOW;

const OV = await import(pathToFileURL(join(WWW, "views", "overview.js")).href);
const ISO = await import(pathToFileURL(join(WWW, "views", "iso_lights.js")).href);
const FIT = await import(pathToFileURL(join(WWW, "views", "atlas_fit.js")).href);
const SPOT = await import(pathToFileURL(join(WWW, "views", "room_spot.js")).href);
const RM = await import(pathToFileURL(join(WWW, "views", "radio_map.js")).href);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = cases[name] === false ? false : !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };

function recorder(){
  const fn = () => document.createElement("span");
  return new Proxy(fn, {
    get(_t, k){ if (k === Symbol.toPrimitive || k === "toString") return () => ""; if (k === "then") return undefined; return recorder(); },
    apply(){ return fn(); },
  });
}
function el(tag, attrs = {}, children = []){
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v; else if (k === "id") n.id = v; else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of Array.isArray(children) ? children : [children]) {
    if (c === null || c === undefined) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

// ── the house ───────────────────────────────────────────────────────────────
const R = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
const MODEL = {
  floors: [{ id: "basement", name: "Basement", level: null }, { id: "main", name: "Main", level: null },
           { id: "outside", name: "Outside", level: null }, { id: "upper", name: "Upper", level: null }],
  floor_elevations: { basement: 0, main: 3, outside: 3, upper: 5.6 },
  room_geometry_m: {
    Utility: { type: "poly", floor_id: "basement", points_m: R(0, 0, 5, 4) },
    Rec: { type: "poly", floor_id: "basement", points_m: R(5, 0, 12, 4) },
    Kitchen: { type: "poly", floor_id: "main", points_m: R(0, 0, 6, 4) },
    Living: { type: "poly", floor_id: "main", points_m: R(6, 0, 16, 5) },
    Hall: { type: "poly", floor_id: "main", points_m: [[0, 4], [6, 4], [6, 8], [3, 8], [3, 6], [0, 6]] },
    Bedroom: { type: "poly", floor_id: "upper", points_m: R(10, 0, 16, 4) },
    Ensuite: { type: "poly", floor_id: "upper", points_m: R(13, 4, 16, 6) },
    Driveway: { type: "poly", floor_id: "__outside__", points_m: R(20, 0, 30, 4) },
  },
  scanner_positions_m: {
    "aa:bb:cc:00:00:01": { x_m: 3, y_m: 2, z_m: 2.2, floor_id: "main" },
    "aa:bb:cc:00:00:02": { x_m: 12, y_m: 3, z_m: 1.1, floor_id: "main" },
    "aa:bb:cc:00:00:03": { x_m: 12, y_m: 2, z_m: 2.4, floor_id: "upper" },
  },
  rf_barriers_m: [{ floor_id: "main", points_m: [[6, 0], [6, 5]], attenuation_dbm: 8 }],
  light_positions_m: {}, room_meta: {}, room_adjacency: {}, beacon_positions_m: {}, scanners: {}, map_transforms: {},
};
const FLOOR_OF = { Utility: "basement", Rec: "basement", Kitchen: "main", Living: "main", Hall: "main", Bedroom: "upper", Ensuite: "upper" };
const PHONE = "AA:00:00:00:00:01", WATCH = "AA:00:00:00:00:02", KEYS = "AA:00:00:00:00:03";
const FOLLOWED = new Set([PHONE, WATCH]);
let phoneAt = [2, 2];
const snap = () => ({
  objects: { list: [
    { kind: "ble", key: PHONE, address: PHONE, user_label: "Phone", identified: true, x_m: phoneAt[0], y_m: phoneAt[1], floor_id: "main", room: "Kitchen", rssi: -60, age_s: 2 },
    { kind: "ble", key: WATCH, address: WATCH, user_label: "Watch", identified: true, room: "Bedroom", floor_id: "upper", rssi: -70, age_s: 2 },
    { kind: "ble", key: KEYS, address: KEYS, user_label: "Keys", identified: true, x_m: 9, y_m: 3, floor_id: "main", room: "Living", rssi: -65, age_s: 2 },
  ], summary: { total: 3, unidentified: 0 } },
  ble: { radios: [{ source: "aa:bb:cc:00:00:01", name: "R1", scanning: true, scan_mode: "active" },
                  { source: "aa:bb:cc:00:00:02", name: "R2", scanning: true }], advertisements: [] },
  rooms: [], tags: [], data_mode: "live",
});
const calPts = [];
for (let i = 0; i < 8; i++) calPts.push({ x_m: 1 + i * 1.8, y_m: 1 + (i % 3) * 1.5, floor_id: "main",
  scanner_readings: [{ source: "aa:bb:cc:00:00:01", mean_rssi: -50 - i * 3 }, { source: "aa:bb:cc:00:00:02", mean_rssi: -80 + i * 3 }] });

const FG = 150, HG = 40;
const state = {
  view: "overview", dataMode: "live", _dataModeKnown: true, complexity: "advanced",
  timing: {}, buildId: "t", appVersion: "0.0.0-t",
  live: { snapshot: snap() }, model: MODEL, maps: { list: [] },
  settings: { data_mode: "live", overview_2d_mode: false, overview_show_outdoor: true, overview_iso_floor_gap: FG,
              overview_iso_horiz_gap: HG, overview_iso_focus: 0, overview_persistent_pins: true, overview_show_walls: true,
              overview_show_trails: true, radio_map_enabled: true, distortion_map_enabled: true, hidden_map_ids: [], followed_addrs: [] },
  roomTagMap: {}, calibration: { points: calPts }, _ctx: {},
};
const writes = [];
const helpers = { el, esc, pill: (t) => el("span", {}, String(t ?? "")), HELP: {}, radioShortId: (s) => String(s || "").slice(-5),
  awayTimeoutS: () => 300, isAway: () => false, radioName: () => "", scannerStatus: () => "ok", roomColor: () => "#52b788",
  helpBtn: () => el("button", {}, "?"), scannerAddrs: () => new Set(), isScanner: () => false };
const actions = { renderRooms: () => {}, renderNav: () => {}, callWS: async () => ({}), wsCall: async () => ({}),
  calibrationGet: async () => ({ points: calPts }), followedHas: (a) => FOLLOWED.has(String(a || "").toUpperCase()),
  settingsSet: async (o) => { writes.push(o); return {}; }, showObjectDetail: (o) => { opened.push(o); } };
const opened = [];
const ctx = new Proxy({
  hass: { states: {}, connection: { sendMessagePromise: async () => ({}) } }, state,
  helpers: new Proxy(helpers, { get: (t, k) => (k in t ? t[k] : recorder()) }),
  actions: new Proxy(actions, { get: (t, k) => (k in t ? t[k] : recorder()) }),
  toast: () => {},
}, { get: (t, k) => (k in t ? t[k] : recorder()) });

// One mount of the Overview: its elements, the map it shows and the element Pure Live would take.
async function mount(){
  const made = [];
  const realCreate = document.createElement;
  document.createElement = (t) => { const n = realCreate(t); made.push(n); return n; };
  let section = null;
  try { section = OV.render(ctx); await flush(); } finally { document.createElement = realCreate; }
  const svgHost = () => made.filter(n => (n.innerHTML || "").includes("<svg") && (n.innerHTML || "").includes("data-room=")).pop();
  const btn = (attr) => made.find(n => n.localName === "button" && n.getAttribute && n.getAttribute(attr) !== null);
  const byText = (re) => made.find(n => n.localName === "button" && re.test(String(n.textContent || "")));
  return { svgHost, turn: btn("data-ov-turn"), fit: btn("data-ov-fit"), byText, made, section };
}
const svgOf = (m) => { const h = m.svgHost(); return h ? h.innerHTML : ""; };
const click = async (b) => { b.click(); await flush(); };
const rounded = (p) => [Math.round(p[0]), Math.round(p[1])];
const near = (a, b, tol) => Math.abs(a[0] - b[0]) <= tol && Math.abs(a[1] - b[1]) <= tol;

// What the map drew.
function read(svg){
  const rooms = {};
  for (const m of svg.matchAll(/<g [^>]*data-room="([^"]+)"[^>]*><polygon points="([^"]+)"/g))
    rooms[m[1]] = m[2].trim().split(/\s+/).map(p => p.split(",").map(Number));
  const anns = (re) => Object.fromEntries([...svg.matchAll(re)].map(m => [m[1], [Number(m[2]), Number(m[3])]]));
  const objs = anns(/<g data-obj-key="([^"]+)"[^>]*?data-ann="(-?\d+) (-?\d+)"/g);
  const scanners = anns(/<g data-scanner-src="([^"]+)"[^>]*?data-ann="(-?\d+) (-?\d+)"/g);
  const labels = {};
  for (const m of svg.matchAll(/<text x="(-?\d+)" y="(-?\d+)" text-anchor="middle" dominant-baseline="middle"[^>]*>([^<]+)<\/text>/g)) labels[m[3]] = [Number(m[1]), Number(m[2])];
  const walls = [...svg.matchAll(/<polyline points="([^"]+)" fill="none" stroke="#ffffff"/g)].map(m => m[1].trim().split(/\s+/).map(p => p.split(",").map(Number)));
  const badges = [...svg.matchAll(/<circle cx="(-?\d+)" cy="(-?\d+)" r="15" fill="#[0-9a-f]{6}" opacity="0\.95"\/><text [^>]*>(\d+)<\/text>/g)].map(m => ({ n: Number(m[3]), at: [Number(m[1]), Number(m[2])] }));
  const trails = [...svg.matchAll(/<line x1="([-\d.]+)" y1="([-\d.]+)" x2="([-\d.]+)" y2="([-\d.]+)" stroke="#fbbf24" stroke-width="2"/g)].map(m => m.slice(1, 5).map(Number));
  return { rooms, objs, scanners, labels, walls, badges, trails };
}
const frameAt = (turn, fg = FG, hg = HG) => ISO.fabricFrame(MODEL, MODEL.floors, fg, hg, turn);
const zOf = (f, room) => f.rooms.find(r => r.room === room).z;
const zOfFloor = (f, fid) => f.levelOf(fid);
// Every indoor room drawn where frame f puts its corners.
const roomsAt = (r, f) => f.rooms.every(rm => {
  const got = r.rooms[rm.room];
  return got && got.length === rm.pts.length && rm.pts.every((p, i) => near(got[i], rounded(f.iso(p[0], p[1], rm.z)), 0));
});
const inPoly = (x, y, P) => { let c = false; for (let i = 0, j = P.length - 1; i < P.length; j = i++) { const [xi, yi] = P[i], [xj, yj] = P[j]; if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) c = !c; } return c; };
const centroid = (P) => [P.reduce((a, p) => a + p[0], 0) / P.length, P.reduce((a, p) => a + p[1], 0) / P.length];
const kept = () => globalThis.localStorage.getItem("padspan_ov_turn");
// A reload: a new page's state for the map (this browser's storage stays).
const reload = () => { for (const k of ["_overviewTurn", "_overviewFloorGap", "_overviewHorizGap", "_overviewIsoFocusIdx", "_overviewTrails", "_ovMarkMemo", "_ovOpenGroups"]) delete state[k]; };

try {
  globalThis.localStorage.clear();
  // ── found / unturned ──
  let m = await mount();
  const svg0 = svgOf(m);
  const r0 = read(svg0);
  check("found: ⟳ 90° in the map's row beside Fit to screen, titled as the Atlas's button, hidden on a wall",
    !!m.turn && m.turn.textContent === "⟳ 90°" && m.turn.title === "Turn the house a quarter"
    && m.turn.classList.contains("ov-wall-hide") && !!m.fit && m.fit.parentNode === m.turn.parentNode
    && m.turn.parentNode.children.indexOf(m.turn) === m.turn.parentNode.children.indexOf(m.fit) + 1,
    m.turn && { text: m.turn.textContent, title: m.turn.title, cls: m.turn.className });
  check("unturned: nothing kept, the house is drawn unturned and nothing is written",
    state._overviewTurn === 0 && kept() === null && roomsAt(r0, frameAt(0)), { turn: state._overviewTurn, kept: kept() });

  // ── press ──
  const drawn = { 0: svg0 };
  for (const want of [90, 180, 270, 0]) {
    // Where each name stood last time (ctx.state._ovMarkMemo) is kept from draw to draw; the last draw starts as the
    // first did, with none.
    if (want === 0) state._ovMarkMemo = {};
    await click(m.turn);
    const svg = svgOf(m), r = read(svg);
    drawn[`after${want}`] = svg;
    check(`press: a press turns the house to ${want}°, kept in this browser at once`, state._overviewTurn === want && kept() === String(want),
      { turn: state._overviewTurn, kept: kept() });
    check(`press: at ${want}° every room is drawn where the turned frame puts it`, roomsAt(r, frameAt(want)), r.rooms.Bedroom);
    if (want) check(`press: at ${want}° the drawing is not the unturned one`, svg !== svg0 && !roomsAt(r, frameAt(0)));
    drawn[want] = svg;
  }
  check("cycle: four presses draw exactly what was drawn before the first", drawn.after0 === svg0,
    { len0: svg0.length, len4: drawn.after0.length });

  // ── layers, at 90° ──
  await click(m.turn);                                      // 90
  const svg90 = svgOf(m), r90 = read(svg90), f90 = frameAt(90), f0 = frameAt(0);
  check("layers: each receiver where the turned frame puts it", Object.entries(MODEL.scanner_positions_m).every(([src, p]) =>
    r90.scanners[src] && near(r90.scanners[src], rounded(f90.iso(p.x_m, p.y_m, zOfFloor(f90, p.floor_id))), 0)), r90.scanners);
  const wall = MODEL.rf_barriers_m[0].points_m.map(p => rounded(f90.iso(p[0], p[1], zOfFloor(f90, "main"))));
  check("layers: the signal wall where the turned frame puts it", r90.walls.some(w => w.length === wall.length && w.every((p, i) => near(p, wall[i], 0))),
    { drawn: r90.walls, want: wall });
  const levels = f90.levels;
  check("layers: each room's name at its middle on the turned frame", f90.rooms.every(rm => {
    const mid = SPOT.middleOf(rm.pts), p = rounded(f90.iso(mid[0], mid[1], rm.z)), got = r90.labels[rm.room];
    return got && near(got, [p[0], p[1] + levels.indexOf(rm.z) * 2], 0);
  }), r90.labels);
  check("layers: a device at its spot where the turned frame puts it (the phone and the keys)",
    near(r90.objs[PHONE], rounded(f90.iso(phoneAt[0], phoneAt[1], zOfFloor(f90, "main"))), 0)
    && near(r90.objs[KEYS], rounded(f90.iso(9, 3, zOfFloor(f90, "main"))), 0), { phone: r90.objs[PHONE], keys: r90.objs[KEYS] });
  // A device known only by its room stands at a spot in it (room_spot.js), in metres: turned with the rest.
  const watchM = f0.isoInv(r0.objs[WATCH][0], r0.objs[WATCH][1], zOf(f0, "Bedroom"));
  check("layers: a device known only by its room at its spot there, turned with the house",
    !!r90.objs[WATCH] && near(r90.objs[WATCH], f90.iso(watchM[0], watchM[1], zOf(f90, "Bedroom")), 1.5)
    && inPoly(watchM[0], watchM[1], MODEL.room_geometry_m.Bedroom.points_m), { at0: r0.objs[WATCH], at90: r90.objs[WATCH], watchM });
  // The driveway is fitted into the building's footprint in metres, then drawn through the frame like everything else.
  const zLow = levels[0];
  check("layers: the outdoor areas turn with the house", !!r0.rooms.Driveway && !!r90.rooms.Driveway
    && r0.rooms.Driveway.every((p, i) => { const q = f0.isoInv(p[0], p[1], zLow); return near(r90.rooms.Driveway[i], f90.iso(q[0], q[1], zLow), 1.5); }),
    { at0: r0.rooms.Driveway, at90: r90.rooms.Driveway });
  // Each storey's badge at the storey's left corner, as unturned (the box's corner drawn furthest left).
  const badgeAt = (f, z) => {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const rm of f.rooms) if (rm.z === z) for (const p of rm.pts) { x0 = Math.min(x0, p[0]); y0 = Math.min(y0, p[1]); x1 = Math.max(x1, p[0]); y1 = Math.max(y1, p[1]); }
    const c = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map(p => f.iso(p[0], p[1], z));
    return rounded(c.reduce((a, p) => (p[0] < a[0] ? p : a)));
  };
  check("layers: each storey's badge at the storey's left corner, unturned and turned",
    [[r0, f0], [r90, f90]].every(([r, f]) => r.badges.length === f.levels.length
      && f.levels.every((z, i) => near(r.badges.find(b => b.n === i + 1).at, badgeAt(f, z), 0))), { at0: r0.badges, at90: r90.badges });

  // The overlays draw ON the building through the iso the map hands them: spy on it.
  for (let i = 0; i < 20 && !state._2dRadioMapMod; i++) { await new Promise(res => globalThis._realSetTimeout(res, 20)); await flush(); }
  const given = { heat: [], warp: [] };
  state._2dRadioMapMod = { ...RM,
    isoStoreyHeatmapSVG: (st, iso, ...a) => { given.heat.push([st.z, iso]); return RM.isoStoreyHeatmapSVG(st, iso, ...a); },
    isoStoreyDistortionSVG: (st, iso, ...a) => { given.warp.push([st.z, iso]); return RM.isoStoreyDistortionSVG(st, iso, ...a); } };
  const turnedIso = (list) => list.length > 0 && list.every(([z, iso]) => [[0, 0], [7, 3], [15, 5]].every(p => near(iso(p[0], p[1], z), f90.iso(p[0], p[1], z), 1e-9)));
  state._overviewShowHeatmap = true;
  let mh = await mount();
  const heatSvg = svgOf(mh);
  check("layers: the Heat overlay is drawn through the map's own turned frame", turnedIso(given.heat) && /rmiso|<image /.test(heatSvg), given.heat.length);
  state._overviewShowHeatmap = false; state._overviewShowDistortion = true;
  mh = await mount();
  check("layers: the Signal-distortion overlay is drawn through the map's own turned frame", turnedIso(given.warp) && svgOf(mh).length > svg90.length, given.warp.length);
  state._overviewShowDistortion = false;
  delete state._2dRadioMapMod;

  // ── tap ──
  m = await mount();
  const rt = read(svgOf(m));
  check("tap: a point on each turned room's drawing turns back into that room (isoInv)", f90.rooms.every(rm => {
    const c = centroid(rt.rooms[rm.room]), q = f90.isoInv(c[0], c[1], rm.z);
    return inPoly(q[0], q[1], rm.pts);
  }), Object.fromEntries(f90.rooms.map(rm => [rm.room, f90.isoInv(...centroid(rt.rooms[rm.room]), rm.z)])));
  check("tap: read with the unturned frame the same points miss (the turn is in the frame, not the reading)", !f90.rooms.every(rm => {
    const c = centroid(rt.rooms[rm.room]), q = f0.isoInv(c[0], c[1], rm.z);
    return inPoly(q[0], q[1], rm.pts);
  }));
  // The shim does not parse the drawing, so the tap lands on an element like the drawing's own Bedroom group.
  const isoDiv = m.svgHost();
  const roomEl = document.createElement("g");
  roomEl.setAttribute("data-room", "Bedroom");
  isoDiv.appendChild(roomEl);
  state._overviewIsoFocusIdx = 0;
  for (const fn of isoDiv._listeners.click || []) fn({ type: "click", target: roomEl, stopPropagation() {}, preventDefault() {} });
  await flush();
  check("tap: a tap on the turned Bedroom opens the Bedroom's floor", state._overviewIsoFocusIdx === 2 * f90.levels.indexOf(zOf(f90, "Bedroom")) + 1,
    state._overviewIsoFocusIdx);
  state._overviewIsoFocusIdx = 0;
  // A device: its marker, where the one placing rule put it, turns back to its own metres, and a tap on it opens it.
  const phoneBack = f90.isoInv(rt.objs[PHONE][0], rt.objs[PHONE][1], zOfFloor(f90, "main"));
  check("tap: the turned phone's marker turns back (isoInv) to the phone's metres", near(phoneBack, phoneAt, 0.05), { phoneBack, phoneAt });
  const devEl = document.createElement("g");
  devEl.setAttribute("data-obj-key", PHONE);
  isoDiv.appendChild(devEl);
  opened.length = 0;
  for (const fn of isoDiv._listeners.click || []) fn({ type: "click", target: devEl, stopPropagation() {}, preventDefault() {} });
  await flush();
  check("tap: a tap on the turned phone's marker opens the phone", opened.length === 1 && opened[0].key === PHONE, opened.map(o => o.key));

  // ── trails ──
  m = await mount();
  while (state._overviewTurn !== 0) await click(m.turn);    // back to 0
  state._overviewTrails = new Map();
  const walk = [[1, 1], [2.5, 1.5], [4, 2], [5, 3]];
  for (const p of walk) { NOW += 5000; phoneAt = p; state.live.snapshot = snap(); m = await mount(); }
  // A draw shows the trail kept up to the draw before (trailSvg runs before this draw's points are pushed).
  const before = read(svgOf(m)).trails.length;
  await click(m.turn);                                      // 90
  const rTr = read(svgOf(m));
  const want = walk.map(p => f90.iso(p[0], p[1], zOfFloor(f90, "main")).map(v => Number(v.toFixed(1))));
  check("trails: a device's trail turns with the house, every kept point on the turned frame, none left unturned",
    before === walk.length - 2 && rTr.trails.length === walk.length - 1
    && rTr.trails.every((s, i) => near([s[0], s[1]], want[i], 0.11) && near([s[2], s[3]], want[i + 1], 0.11))
    && near(rTr.objs[PHONE], rounded(f90.iso(5, 3, zOfFloor(f90, "main"))), 0), { before, trails: rTr.trails, want });
  // A pin is drawn at a whole unit, and its point kept as drawn: placed again within a unit of where the turned map
  // puts the pin (the half unit it was rounded by at 0°, turned).
  const keysTrail = JSON.parse(JSON.stringify(state._overviewTrails.get(KEYS) || []));
  check("trails: a point kept from a pin's drawing is placed again where the turned map draws the pin",
    keysTrail.length === 1 && keysTrail.every(p => near([p.x, p.y], f90.iso(9, 3, zOfFloor(f90, "main")), 1)), keysTrail);

  // ── fit ──
  const host = m.svgHost();
  host.clientWidth = 1200;
  host.getBoundingClientRect = () => ({ left: 0, top: 300, width: 1200, height: 600, right: 1200, bottom: 900 });
  const innerWas = globalThis.innerHeight;
  globalThis.innerHeight = 1000;
  const bestAt = (turn) => FIT.bestLayout(FIT.floorShapes(ISO.fabricFrame(MODEL, MODEL.floors, 0, 0, turn), 0, 0), 1200, 1000 - 300 - 20);
  const b90 = bestAt(90), b0 = bestAt(0);
  await click(m.fit);
  for (let i = 0; i < 4; i++) await flush();
  globalThis.innerHeight = innerWas;
  check("fit: Fit to screen measures the house as it is turned (here another Gap and L/R than unturned)",
    state._overviewFloorGap === b90.floorGap && state._overviewHorizGap === b90.horizGap
    && (b90.floorGap !== b0.floorGap || b90.horizGap !== b0.horizGap)
    && roomsAt(read(svgOf(m)), frameAt(90, b90.floorGap, b90.horizGap)), { b90, b0, gap: state._overviewFloorGap, lr: state._overviewHorizGap });
  state._overviewFloorGap = FG; state._overviewHorizGap = HG;

  // ── kept ──
  m = await mount();
  const fresh = svgOf(m);
  check("kept: a fresh draw opens turned as kept", state._overviewTurn === 90 && roomsAt(read(fresh), frameAt(90)));
  reload();
  m = await mount();
  check("kept: after a reload (a new page's state) it opens turned as this browser keeps it",
    state._overviewTurn === 90 && kept() === "90" && roomsAt(read(svgOf(m)), frameAt(90)), state._overviewTurn);
  writes.length = 0;
  await click(m.byText(/^Save$/));
  await click(m.byText(/^Reset$/));
  check("kept: Save and Reset leave the turn as it is, and write nothing about it",
    state._overviewTurn === 90 && kept() === "90" && writes.length >= 1 && writes.every(w => !Object.keys(w).some(k => /turn/i.test(k))),
    { turn: state._overviewTurn, kept: kept(), writes });
  state._overviewFloorGap = FG; state._overviewHorizGap = HG; state._overviewIsoFocusIdx = 0;

  // ── invalid ──
  globalThis.localStorage.clear();
  reload();
  m = await mount();
  const unturned = svgOf(m);
  for (const [v, turn] of [["45", 0], ["abc", 0], ["90.5", 0], ["", 0], ["1e400", 0], ["-90", 270], ["450", 90], ["180", 180]]) {
    globalThis.localStorage.setItem("padspan_ov_turn", v);
    reload();
    m = await mount();
    check(`invalid: kept "${v}" reads as ${turn}°`, state._overviewTurn === turn && roomsAt(read(svgOf(m)), frameAt(turn))
      && (turn !== 0 || svgOf(m) === unturned), state._overviewTurn);
  }

  // ── wall ──
  globalThis.localStorage.clear();
  reload();
  state.kioskMode = true; state._ovWall = true; state._wallUi = 2;
  m = await mount();
  const wall0 = svgOf(m);
  globalThis.localStorage.setItem("padspan_ov_turn", "90");
  reload();
  m = await mount();
  check("wall: a wall draws the house unturned whatever this browser keeps, its ⟳ 90° hidden",
    svgOf(m) === wall0 && !!m.turn && m.turn.classList.contains("ov-wall-hide"), { same: svgOf(m) === wall0 });
  check("wall: what this browser keeps is left alone", kept() === "90" && state._overviewTurn === 90, { kept: kept(), turn: state._overviewTurn });
  state.kioskMode = false; state._ovWall = false; state._wallUi = 1;

  // ── purelive ──
  // Pure Live mounts the classic map alone (overview.js renderMap, purelive.js IsoMap).
  const map = OV.renderMap(ctx);
  await flush();
  const inMap = map && map.querySelectorAll("div").filter(n => (n.innerHTML || "").includes("<svg")).pop();
  check("purelive: the map Pure Live takes from the Overview (renderMap) is drawn turned as this browser keeps it",
    !!inMap && map.hasAttribute("data-padspan-map") && roomsAt(read(inMap.innerHTML), frameAt(90)), !!map);
  // Pure Live itself (views/purelive.js, the real view): its map, kept from draw to draw, follows a turn made on the
  // Overview tab since (the shim's elements are never connected, so each draw is a visit back to Live Tracker).
  globalThis.__PADSPAN_VIEWS = { overview: OV };
  const PL = await import(pathToFileURL(join(WWW, "views", "purelive.js")).href);
  const svgIn = (node) => { const mp = node && node.querySelector("[data-padspan-map]"); const d = mp && mp.querySelectorAll("div").filter(n => (n.innerHTML || "").includes("<svg")).pop(); return { mp, svg: d ? d.innerHTML : "" }; };
  let pl = PL.render(ctx);
  await flush();
  const first = svgIn(pl);
  check("purelive: Live Tracker shows the house turned as kept", !!first.mp && roomsAt(read(first.svg), frameAt(90)), !!first.mp);
  await click((await mount()).turn);                        // on the Overview tab: 180
  pl = PL.render(ctx);
  await flush();
  const again = svgIn(pl);
  check("purelive: turned on the Overview since, Live Tracker draws its map again turned the same way",
    !!again.mp && again.mp !== first.mp && roomsAt(read(again.svg), frameAt(180)), { turn: state._overviewTurn, same: again.mp === first.mp });
  // Its search flies the camera to where a device is drawn on the turned map (purelive.js flyToResult): a camera that
  // records where it is sent, over a map drawn one pixel a unit.
  const flown = [];
  const vb = { x: -100, y: -50, width: 1000, height: 800 };
  const svgBox = { viewBox: { baseVal: vb }, getBoundingClientRect: () => ({ left: 0, top: 0, width: vb.width, height: vb.height }) };
  const vpBox = { getRootNode: () => ({ querySelector: (s) => (s === "[data-padspan-map]" ? { querySelector: (q) => (q === "svg" ? svgBox : null) } : null) }),
                  getBoundingClientRect: () => ({ left: 0, top: 0 }) };
  ctx.state._pureLiveCamera = { flyTo: (x, y) => flown.push([x, y]), getViewportEl: () => vpBox };
  // Preact listens under "Input" and "Click" on the shim's elements (they have no oninput or onclick to find).
  const fire = (n, type, e) => { for (const [k, fns] of Object.entries((n && n._listeners) || {})) if (k.toLowerCase() === type) for (const fn of fns) fn.call(n, { type: k, ...e }); };
  const box = pl.querySelectorAll("input").find(n => n.parentNode && n.parentNode.className === "pl-search");
  fire(box, "input", { target: { value: "Keys" } });
  await flush();
  const hit = pl.querySelectorAll("div").find(n => n.className === "pl-search-result");
  fire(hit, "click", {});
  await flush();
  const f180 = frameAt(180), at = f180.iso(9, 3, zOfFloor(f180, "main"));
  check("purelive: its search flies to where the device is drawn on the turned map", flown.length === 1
    && near(flown[0], [at[0] - vb.x, at[1] - vb.y], 1e-6), { flown, want: [at[0] - vb.x, at[1] - vb.y], hit: !!hit });
} catch (e) {
  failures.push({ name: "run", detail: String(e && e.stack || e).slice(0, 1500) });
}

console.log(JSON.stringify({ cases, failures }));
