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
//              every room is drawn where that turned frame (iso_lights.fabricFrame's turn) puts it, at the turned
//              view's own Gap
//   cycle      four presses draw exactly what was drawn before the first (where names stood is laid out afresh)
//   readable   turned, the saved L/R kept and the Gap moved only as far as needed, up or down: no more of the rooms
//              below hidden than Fit to screen allows (atlas_fit's limits), on a house with a set-back upper floor;
//              never saved, the Gap's figure the one drawn; worked out again from a new saved Gap
//   spacing    floors that do not overlap in metres, turned, hide nothing past those limits; a scattered house where no
//              Gap clears never hides more than its saved Gap would; on random houses, the nearest clear Gap, or the
//              least hiding one, never more than the saved Gap
//   lock       turned, Gap, L/R, Save, Reset and Fit to screen greyed and dimmed in the row, their tooltips saying why,
//              ⟳ 90° lit, nothing added to the row; a Save or Reset still saving stays greyed when the house is turned
//              meanwhile; unturned, as ever; a turn never writes the layout or the sliders
//   slab       the floors' slabs keep their depth at the Gap drawn
//   scale      a turned house is drawn no larger a metre than unturned, and still fits the width
//   layers     turned, the receivers, the signal wall, the room names, the devices (at their spot and at a spot in
//              their room), the outdoor areas and each storey's badge (at its left corner) are where the turned
//              frame puts them; the Heat and Signal-distortion overlays are drawn through the map's own turned frame
//   empty      a storey with no rooms of its own keeps its near sides in front and its badge at its left, turned
//   tap        a point on a turned room's drawing turns back (isoInv) to a point in that room, and a tap on it opens
//              that room's floor; a device's turned marker turns back to its metres, and a tap on it opens it
//              (marker_groups.js hitOf, the one tap rule)
//   trails     a device's trail turns with the house, and follows a new Gap: its kept points placed again
//   fit        Fit to screen measures the house unturned, at any turn; Save writes nothing about the turn
//   kept       a fresh draw and a reload (a new page's state) open turned as kept, the layout greyed
//   invalid    a kept value that is not a whole number of quarters reads as 0; one that is reads as its quarter
//   wall       a wall draws the house unturned whatever this browser keeps, and leaves what it keeps alone
//   purelive   the map Pure Live takes from the Overview (renderMap) is the turned one; the real Live Tracker keeps its
//              map from draw to draw, draws it again after a turn on the Overview tab, greys its own Gap, L/R and
//              Save while turned, and its search flies to the spot on the map it shows (its raised Gap too)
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
  settingsSet: async (o) => { writes.push(o); if (hold) await hold.wait; return {}; }, showObjectDetail: (o) => { opened.push(o); },
  openModal: (title, body) => { sheet = body; }, closeModal: () => {} };
const opened = [];
// A write held until released (a Save or Reset still saving), and the last sheet opened (Reset asks in one).
let hold = null, sheet = null;
const holdWrites = () => { let release; hold = { wait: new Promise((r) => { release = r; }) }; return () => { const h = hold; hold = null; release(); return h; }; };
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
  const range = (min) => made.find(n => n.type === "range" && String(n.min) === String(min));
  const gap = range(60), gapLbl = gap && gap.parentNode.children[gap.parentNode.children.indexOf(gap) + 1];
  return { svgHost, turn: btn("data-ov-turn"), fit: btn("data-ov-fit"), byText, made, section, gap, gapLbl, lr: range(-520),
           save: byText(/^Save$/), reset: byText(/^Reset$/) };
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
// The house turned, at spacing 0 (atlas_fit's measure); the Gap a turned map is drawn at: the saved one, or the least
// at which no room below hides past Fit's limits at the saved L/R; unturned, the saved one.
const shapesAt = (turn) => FIT.floorShapes(ISO.fabricFrame(MODEL, MODEL.floors, 0, 0, turn), 0, 0);
const drawnGap = (turn, fg = FG, hg = HG) => (turn ? FIT.nearestClearSpacing(shapesAt(turn), hg, { from: fg }) : fg);
const frameAt = (turn, fg = drawnGap(turn), hg = HG) => ISO.fabricFrame(MODEL, MODEL.floors, fg, hg, turn);
const within = (h) => h.share <= FIT.HIDDEN_MAX && h.worst <= FIT.ROOM_HIDDEN_MAX;
const worse = (a, b) => a.share > b.share || (a.share === b.share && a.worst > b.worst);
// No clear Gap nearer the saved one than g (of two as near, the larger is taken).
const nearest = (sh, g, from = FG, hg = HG) => { for (let v = FIT.SPACING.min; v <= FIT.SPACING.max; v += FIT.SPACING.step) {
  const d = Math.abs(v - from), dg = Math.abs(g - from);
  if ((d < dg || (d === dg && v > g)) && within(FIT.hiddenAt(sh, v, hg))) return false; } return true; };
// The row's layout controls greyed and dimmed (turned), their tooltips saying why, ⟳ 90° lit; or as ever. No note.
const LOCK_TIP = "The layout is set at 0°: turn the house back to change it";
const lit = (m) => /border-color:\s*#4ade80/.test(m.turn.style.cssText);
const locked = (m) => [m.gap, m.lr, m.save, m.reset, m.fit].every(n => n && n.disabled === true && n.title === LOCK_TIP && String(n.style.opacity) === "0.45")
  && lit(m) && m.turn.title.includes(LOCK_TIP) && !m.made.some(n => n.getAttribute && n.getAttribute("data-ov-turn-note") !== null);
const unlocked = (m) => [m.gap, m.lr, m.save, m.reset, m.fit].every(n => n && n.disabled !== true && n.title !== LOCK_TIP && !n.style.opacity)
  && !lit(m) && m.turn.title === "Turn the house a quarter" && m.gapLbl.textContent === String(state._overviewFloorGap);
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
  check("lock: unturned, Gap, L/R, Save, Reset and Fit to screen as ever, ⟳ 90° not lit", unlocked(m));
  const drawn = { 0: svg0 };
  for (const want of [90, 180, 270, 0]) {
    await click(m.turn);
    const svg = svgOf(m), r = read(svg);
    drawn[`after${want}`] = svg;
    check(`press: a press turns the house to ${want}°, kept in this browser at once`, state._overviewTurn === want && kept() === String(want),
      { turn: state._overviewTurn, kept: kept() });
    check(`press: at ${want}° every room is drawn where the turned frame puts it`, roomsAt(r, frameAt(want)), r.rooms.Bedroom);
    if (want) {
      check(`press: at ${want}° the drawing is not the unturned one`, svg !== svg0 && !roomsAt(r, frameAt(0)));
      // Readable: drawn at the saved L/R and a Gap at which no more is hidden than Fit allows, the least such Gap.
      const g = drawnGap(want), sh = shapesAt(want), h = FIT.hiddenAt(sh, g, HG);
      check(`readable: at ${want}° no more of the rooms below hidden than Fit to screen allows, at the saved L/R`,
        within(h) && !within(FIT.hiddenAt(sh, FG, HG)) && roomsAt(r, ISO.fabricFrame(MODEL, MODEL.floors, g, HG, want)),
        { g, share: h.share, worst: h.worst, savedShare: FIT.hiddenAt(sh, FG, HG).share });
      check(`readable: at ${want}° the Gap moved only as far as needed (no clear Gap nearer the saved one)`, nearest(sh, g), g);
      check(`readable: at ${want}° the Gap's figure is the one drawn, said to be the turned view's`,
        m.gapLbl.textContent === (g === FG ? String(FG) : `${g} ⟳`)
        && (g === FG || m.gapLbl.title === `Drawn at ${g} while the house is turned (saved: ${FG})`), m.gapLbl.textContent);
      check(`lock: at ${want}° Gap, L/R, Save, Reset and Fit to screen greyed and dimmed with their reason, ⟳ 90° lit`, locked(m));
      // Each room's slab hangs 18 units down at any Gap (overview.js slabWZ, from the Gap drawn), set back L/R's share.
      const faces = [...svg.matchAll(/<polygon points="([^"]+)" fill="#0d2318" fill-opacity="0.35" stroke="none"\/>/g)]
        .map(x => x[1].trim().split(/\s+/).map(q => q.split(",").map(Number)));
      check(`slab: at ${want}° every room's slab is 18 units deep at the Gap drawn (${g})`, faces.length > 0
        && faces.every(f => near([f[2][0] - f[1][0], f[2][1] - f[1][1]], [-18 * HG / g, 18], 1)), faces.slice(0, 2));
    } else check("lock: back at 0°, the layout's controls as ever", unlocked(m));
    check(`readable: at ${want}° the turned view's Gap is never saved: the layout and the sliders untouched`,
      state._overviewFloorGap === FG && state._overviewHorizGap === HG && m.gap.value === String(FG) && m.lr.value === String(HG)
      && writes.length === 0, { gap: state._overviewFloorGap, lr: state._overviewHorizGap, sliders: [m.gap.value, m.lr.value], writes });
    drawn[want] = svg;
  }
  check("cycle: four presses draw exactly what was drawn before the first", drawn.after0 === svg0,
    { len0: svg0.length, len4: drawn.after0.length });
  // Scale: two L-shaped houses, one narrower turned (it would be drawn larger a metre, its Gap shrinking beside it),
  // one wider turned (drawn smaller, to fit the width).
  const L = (rooms) => ({ floors: [{ id: "main", name: "Main", level: 0 }], room_geometry_m: Object.fromEntries(rooms.map((pts, i) => [`R${i}`, { type: "poly", floor_id: "main", points_m: pts }])) });
  const narrower = L([R(0, 0, 10, 2), R(0, 2, 2, 10)]), wider = L([R(0, 0, 10, 2), R(8, 2, 10, 10)]);
  const widthOf = (f) => { const xs = f.rooms.flatMap(rm => rm.pts.map(p => f.iso(p[0], p[1], rm.z)[0])); return Math.max(...xs) - Math.min(...xs); };
  const sc = (h, t) => ISO.fabricFrame(h, h.floors, 150, 0, t);
  check("scale: a house narrower turned is drawn no larger a metre than unturned; one wider turned, smaller, to fit the width",
    Math.abs(sc(narrower, 90).scale - sc(narrower, 0).scale) < 1e-9 && Math.abs(sc(narrower, 270).scale - sc(narrower, 0).scale) < 1e-9
    && sc(wider, 90).scale < sc(wider, 0).scale && widthOf(sc(wider, 90)) <= 670 + 1e-6 && widthOf(sc(narrower, 90)) <= 670 + 1e-6,
    { n0: sc(narrower, 0).scale, n90: sc(narrower, 90).scale, w0: sc(wider, 0).scale, w90: sc(wider, 90).scale, w90width: widthOf(sc(wider, 90)) });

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
  // A new Gap re-places them the same way (one rule for every frame change): unturned, the Gap slider at 260.
  while (state._overviewTurn !== 0) await click(m.turn);
  m.gap.value = "260"; m.gap.dispatchEvent({ type: "input" }); await flush();
  const f260 = frameAt(0, 260), want260 = walk.map(p => f260.iso(p[0], p[1], zOfFloor(f260, "main")).map(v => Number(v.toFixed(1))));
  const rG = read(svgOf(m));
  check("trails: a new Gap places the kept points again, none left where the old Gap drew them",
    rG.trails.length === walk.length - 1 && rG.trails.every((s, i) => near([s[0], s[1]], want260[i], 0.11) && near([s[2], s[3]], want260[i + 1], 0.11)),
    { trails: rG.trails, want: want260 });
  m.gap.value = String(FG); m.gap.dispatchEvent({ type: "input" }); await flush();
  state._overviewTrails = new Map();
  // The turned Gap is worked out per turn, saved Gap and L/R: a new saved Gap at 0°, turned again, is drawn from it,
  // not from the Gap the last turn was worked out for.
  m.gap.value = "380"; m.gap.dispatchEvent({ type: "input" }); await flush();
  await click(m.turn);                                      // 90, the saved Gap 380
  const g380 = drawnGap(90, 380);
  check("readable: a new saved Gap, turned again, draws the turned view from the new one",
    g380 !== drawnGap(90) && roomsAt(read(svgOf(m)), frameAt(90, g380))
    && m.gapLbl.textContent === (g380 === 380 ? "380" : `${g380} ⟳`), { g380, was: drawnGap(90), lbl: m.gapLbl.textContent });
  while (state._overviewTurn !== 0) await click(m.turn);
  m.gap.value = String(FG); m.gap.dispatchEvent({ type: "input" }); await flush();

  // ── fit ──
  const host = m.svgHost();
  host.clientWidth = 1200;
  host.getBoundingClientRect = () => ({ left: 0, top: 300, width: 1200, height: 600, right: 1200, bottom: 900 });
  const innerWas = globalThis.innerHeight;
  globalThis.innerHeight = 1000;
  const bestAt = (turn) => FIT.bestLayout(shapesAt(turn), 1200, 1000 - 300 - 20);
  const b90 = bestAt(90), b0 = bestAt(0);
  await click(m.fit);
  for (let i = 0; i < 4; i++) await flush();
  check("fit: at 0°, Fit to screen sets Gap and L/R for the house unturned, and the storeys stand there",
    state._overviewFloorGap === b0.floorGap && state._overviewHorizGap === b0.horizGap && m.gap.value === String(b0.floorGap)
    && roomsAt(read(svgOf(m)), frameAt(0, b0.floorGap, b0.horizGap)), { b0, gap: state._overviewFloorGap, lr: state._overviewHorizGap });
  writes.length = 0;
  await click(m.save);
  check("fit: Save writes the layout and nothing about the turn", writes.length === 1 && !Object.keys(writes[0]).some(k => /turn/i.test(k))
    && writes[0].overview_iso_floor_gap === b0.floorGap, writes);
  // A Save or a Reset still saving when the house is turned: greyed when it is done, as the rest.
  let release = holdWrites();
  m.save.click(); await flush(1);
  await click(m.turn);                                      // 90, the Save still saving
  release(); await new Promise(res => globalThis._realSetTimeout(res, 0)); await flush();   // its write lands, then the rest of its press
  check("lock: a Save still saving when the house is turned stays greyed once it is done", m.save.disabled === true, m.save.disabled);
  while (state._overviewTurn !== 0) await click(m.turn);
  sheet = null; m.reset.click(); await flush();
  const resetYes = sheet && sheet.querySelectorAll("button").find(n => n.getAttribute("data-ov-reset-yes") !== null);
  release = holdWrites();
  if (resetYes) resetYes.click(); await flush(1);
  await click(m.turn);                                      // 90, the Reset still saving
  release(); await new Promise(res => globalThis._realSetTimeout(res, 0)); await flush();   // its write lands, then the rest of its press
  check("lock: a Reset still saving when the house is turned stays greyed once it is done", !!resetYes && m.reset.disabled === true, { yes: !!resetYes, disabled: m.reset.disabled });
  while (state._overviewTurn !== 0) await click(m.turn);
  state._overviewFloorGap = b0.floorGap; state._overviewHorizGap = b0.horizGap; m.gap.value = String(b0.floorGap); m.lr.value = String(b0.horizGap);
  writes.length = 0;
  // Turned it is greyed (a browser gives a greyed button no press); its measure is the house unturned at any turn: a
  // press that came anyway sets the unturned layout, never one for the turned house (here another).
  state._overviewFloorGap = FG; state._overviewHorizGap = HG; m.gap.value = String(FG); m.lr.value = String(HG);
  await click(m.turn);                                      // 90
  m.fit.click(); for (let i = 0; i < 4; i++) await flush();
  check("fit: turned, Fit to screen is greyed, and its measure is still the house unturned",
    m.fit.disabled === true && state._overviewFloorGap === b0.floorGap && state._overviewHorizGap === b0.horizGap
    && (b90.floorGap !== b0.floorGap || b90.horizGap !== b0.horizGap), { b90, b0, gap: state._overviewFloorGap, lr: state._overviewHorizGap });
  globalThis.innerHeight = innerWas;
  state._overviewFloorGap = FG; state._overviewHorizGap = HG; writes.length = 0;

  // ── kept ──
  m = await mount();
  const fresh = svgOf(m);
  check("kept: a fresh draw opens turned as kept", state._overviewTurn === 90 && roomsAt(read(fresh), frameAt(90)));
  reload();
  m = await mount();
  check("kept: after a reload (a new page's state) it opens turned as this browser keeps it",
    state._overviewTurn === 90 && kept() === "90" && roomsAt(read(svgOf(m)), frameAt(90)), state._overviewTurn);
  check("kept: opened turned, the layout's controls greyed with their reason, ⟳ 90° lit", locked(m));
  check("kept: opened turned, the Gap's figure is the one drawn, marked as the turn's", drawnGap(90) !== FG
    && m.gapLbl.textContent === `${drawnGap(90)} ⟳` && m.gap.value === String(FG), { lbl: m.gapLbl.textContent, slider: m.gap.value });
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
  check("wall: what this browser keeps is left alone, and nothing is greyed for it", kept() === "90" && state._overviewTurn === 90 && unlocked(m),
    { kept: kept(), turn: state._overviewTurn });
  state.kioskMode = false; state._ovWall = false; state._wallUi = 1;

  // ── empty ──
  // A storey with no rooms of its own (only a light on it) is drawn as a slab from the house's rooms: named by where
  // its corners land on the screen, its near sides stay in front and its badge at its left, whichever way it is turned.
  const modelWas = state.model;
  state.model = { ...MODEL, floors: [...MODEL.floors, { id: "attic", name: "Attic", level: null }], floor_elevations: { ...MODEL.floor_elevations, attic: 8.2 },
                  light_positions_m: { "light.attic": { x_m: 12, y_m: 2, floor_id: "attic" } } };
  const slab = (svg) => {
    const pick = (re) => { const x = re.exec(svg); return x ? x[1].trim().split(/\s+/).map(q => q.split(",").map(Number)) : null; };
    return { outline: pick(/<polygon points="([^"]+)" fill="#0f2017" fill-opacity="0.06" stroke="#[0-9a-f]{6}" stroke-width="1.5" stroke-dasharray="10,5" opacity="0.5"/),
             right: pick(/<polygon points="([^"]+)" fill="#0d2318" fill-opacity="0.35" stroke="#253e2e"/),
             left: pick(/<polygon points="([^"]+)" fill="#0a1a12" fill-opacity="0.3" stroke="#253e2e"/) };
  };
  for (const turn of [0, 90, 270]) {
    globalThis.localStorage.setItem("padspan_ov_turn", String(turn));
    reload();
    const e = slab(svgOf(await mount()));
    const [T, Rt, B, L] = e.outline || [];
    check(`empty: at ${turn}° the empty storey's corners are named by the screen (top, right, bottom, left), its near sides in front`,
      !!e.outline && !!e.right && !!e.left && T[1] === Math.min(...e.outline.map(q => q[1])) && Rt[0] === Math.max(...e.outline.map(q => q[0]))
      && B[1] === Math.max(...e.outline.map(q => q[1])) && L[0] === Math.min(...e.outline.map(q => q[0]))
      && near(e.right[0], Rt, 0) && near(e.right[1], B, 0) && near(e.left[0], L, 0) && near(e.left[1], B, 0), e);
    // Its lower face: each of its corners straight under the top corner it belongs to (one shift for all, 18 down).
    const dRB = [e.right[2][0] - B[0], e.right[2][1] - B[1]], dRT = [e.right[3][0] - Rt[0], e.right[3][1] - Rt[1]];
    const dLB = [e.left[2][0] - B[0], e.left[2][1] - B[1]], dLL = [e.left[3][0] - L[0], e.left[3][1] - L[1]];
    check(`empty: at ${turn}° the empty storey's lower corners sit under its own top corners`,
      [dRT, dLB, dLL].every(d => near(d, dRB, 1)) && Math.abs(dRB[1] - 18) <= 1, { dRB, dRT, dLB, dLL });
  }
  state.model = modelWas;

  // ── spacing ──
  // Two storeys as the reviewer found them (atlas_fit.nearestClearSpacing, from the saved 260 / -60): floors that do
  // not overlap in metres, the upper beside the main one, turned 270°; and scattered wings where no Gap from 60 to 420
  // clears, turned 180°. The first clear Gap from 60, kept no lower than the saved one, drew 260 (13.5% hidden) and 420
  // (more hidden than 260) on them.
  const two = (main, upper) => ({ floors: [{ id: "main", name: "Main", level: 0 }, { id: "upper", name: "Upper", level: 1 }],
    room_geometry_m: Object.fromEntries([...main.map((pts, i) => [`M${i}`, { type: "poly", floor_id: "main", points_m: pts }]),
                                         ...upper.map((pts, i) => [`U${i}`, { type: "poly", floor_id: "upper", points_m: pts }])]) });
  const beside = two([R(0, 0, 8, 6)], [R(0, 9, 8, 15)]);
  const wings = two([R(11, 1, 14, 6), R(19, 16, 24, 18), R(15, 19, 21, 26), R(5, 16, 11, 19)], [R(3, 14, 5, 18), R(3, 5, 6, 12)]);
  const firstClearUp = (sh, fg, hg) => { for (let v = 60; v <= 420; v += 10) if (within(FIT.hiddenAt(sh, v, hg))) return Math.max(fg, v); return 420; };
  const drawnOn = async (house, turn, fg = 260) => {
    state.model = house; globalThis.localStorage.setItem("padspan_ov_turn", String(turn)); reload();
    state._overviewFloorGap = fg; state._overviewHorizGap = -60;
    const r = read(svgOf(await mount())), sh = FIT.floorShapes(ISO.fabricFrame(house, house.floors, 0, 0, turn), 0, 0);
    const g = FIT.nearestClearSpacing(sh, -60, { from: fg });
    const drawnAtG = ISO.fabricFrame(house, house.floors, g, -60, turn).rooms.every(rm => r.rooms[rm.room]
      && rm.pts.every((pt, i) => near(r.rooms[rm.room][i], rounded(ISO.fabricFrame(house, house.floors, g, -60, turn).iso(pt[0], pt[1], rm.z)), 0)));
    return { g, sh, drawnAtG, h: FIT.hiddenAt(sh, g, -60), saved: FIT.hiddenAt(sh, fg, -60), old: FIT.hiddenAt(sh, firstClearUp(sh, fg, -60), -60) };
  };
  const bes = await drawnOn(beside, 270);
  check("spacing: two storeys that don't overlap in metres, turned 270° at 260 / -60, hide nothing past Fit's limits",
    bes.drawnAtG && within(bes.h) && !within(bes.saved) && !within(bes.old) && within(FIT.hiddenAt(FIT.floorShapes(ISO.fabricFrame(beside, beside.floors, 0, 0, 0), 0, 0), 260, -60)),
    { g: bes.g, h: bes.h, saved: bes.saved, old: bes.old });
  // Of two clear Gaps as near the saved one, the larger (floors further apart): saved at 190, the same house turned 270°
  // is clear at 60 and at 320, both 130 away, and at no Gap nearer.
  const tie = await drawnOn(beside, 270, 190);
  check("spacing: of two clear Gaps as near the saved one, the larger is drawn",
    tie.drawnAtG && tie.g === 320 && within(FIT.hiddenAt(tie.sh, 60, -60)) && !within(tie.saved) && nearest(tie.sh, 320, 190, -60),
    { g: tie.g });
  const wng = await drawnOn(wings, 180);
  check("spacing: scattered wings where no Gap clears never hide more than the saved Gap would (here less)",
    wng.drawnAtG && !worse(wng.h, wng.saved) && worse(wng.saved, wng.h) && worse(wng.old, wng.saved)
    && (() => { for (let v = 60; v <= 420; v += 10) if (within(FIT.hiddenAt(wng.sh, v, -60))) return false; return true; })(), { g: wng.g, h: wng.h, saved: wng.saved, old: wng.old });
  state.model = modelWas;
  // On seeded random two-storey houses turned a quarter, a half and three quarters: the saved Gap when it is clear,
  // else the nearest clear one, else the one hiding least (nearest the saved one of those); never one that hides more
  // than the saved Gap. Each of the three answers comes up.
  // None clear: no Gap hides less than g, and none that hides as little is nearer the saved one (of two as near, the larger).
  const least = (sh, g, from, hg) => { const hg_ = FIT.hiddenAt(sh, g, hg); for (let v = FIT.SPACING.min; v <= FIT.SPACING.max; v += FIT.SPACING.step) {
    const x = FIT.hiddenAt(sh, v, hg), d = Math.abs(v - from), dg = Math.abs(g - from);
    if (worse(hg_, x) || (!worse(x, hg_) && (d < dg || (d === dg && v > g)))) return false; } return true; };
  let seed = 20261224, odd = [];
  const kinds = { saved: 0, nearest: 0, least: 0 };
  const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
  const corner = (k) => R(Math.round(rnd() * k), Math.round(rnd() * k), 0, 0);
  for (let i = 0; i < 80; i++) {
    const k = 4 + rnd() * 26, rooms = (n) => Array.from({ length: n }, () => { const [[x, y]] = corner(k); return R(x, y, x + 2 + Math.round(rnd() * 8), y + 2 + Math.round(rnd() * 8)); });
    const house = two(rooms(1 + Math.floor(rnd() * 4)), rooms(1 + Math.floor(rnd() * 3)));
    for (const turn of [90, 180, 270]) {
      const sh = FIT.floorShapes(ISO.fabricFrame(house, house.floors, 0, 0, turn), 0, 0), g = FIT.nearestClearSpacing(sh, -60, { from: 260 });
      const h = FIT.hiddenAt(sh, g, -60), saved = FIT.hiddenAt(sh, 260, -60);
      let anyClear = false; for (let v = 60; v <= 420; v += 10) if (within(FIT.hiddenAt(sh, v, -60))) anyClear = true;
      const kind = within(saved) ? "saved" : anyClear ? "nearest" : "least";
      kinds[kind]++;
      const ok = kind === "saved" ? g === 260 : kind === "nearest" ? within(h) && nearest(sh, g, 260, -60)
        : !worse(h, saved) && least(sh, g, 260, -60);
      if (!ok) odd.push({ i, turn, kind, g, h, saved });
    }
  }
  check("spacing: on 240 random turned houses the Gap drawn is the saved one when clear, else the nearest clear, else the least hiding, never hiding more than the saved",
    odd.length === 0 && Object.values(kinds).every(n => n > 0), { kinds, odd: odd.slice(0, 3) });
  globalThis.localStorage.setItem("padspan_ov_turn", "90");
  reload();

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
  // Preact listens under "Input" and "Click" on the shim's elements (they have no oninput or onclick to find).
  const fire = (n, type, e) => { for (const [k, fns] of Object.entries((n && n._listeners) || {})) if (k.toLowerCase() === type) for (const fn of fns) fn.call(n, { type: k, ...e }); };
  const svgIn = (node) => { const mp = node && node.querySelector("[data-padspan-map]"); const d = mp && mp.querySelectorAll("div").filter(n => (n.innerHTML || "").includes("<svg")).pop(); return { mp, svg: d ? d.innerHTML : "" }; };
  let pl = PL.render(ctx);
  await flush();
  const first = svgIn(pl);
  check("purelive: Live Tracker shows the house turned as kept", !!first.mp && roomsAt(read(first.svg), frameAt(90)), !!first.mp);
  pl = PL.render(ctx);
  await flush();
  check("purelive: drawn again with nothing turned since, Live Tracker keeps the map it has (no rebuild a poll)",
    svgIn(pl).mp === first.mp, { same: svgIn(pl).mp === first.mp });
  // Its own Gap, L/R and Save (its Controls bar, opened) greyed while turned, with the note.
  fire(pl.querySelectorAll("div").find(n => n.className === "pl-controls"), "click", {});
  await flush();
  // Its own bar only (the Overview's row is inside the map it shows, hidden there, and greyed too).
  const bar = pl.querySelectorAll("div").find(n => n.className === "pl-controls");
  const plRange = (min) => bar && bar.querySelectorAll("input").find(n => String(n.getAttribute("min") ?? n.min) === String(min));
  const plSave = bar && bar.querySelectorAll("button").find(n => /^\s*Save\s*$/.test(n.textContent || ""));
  check("purelive: turned, Live Tracker's own Gap, L/R and Save are greyed, with the note",
    [plRange(60), plRange(-520), plSave].every(n => n && n.disabled === true) && /Layout is set at 0°/.test(bar.textContent || ""),
    [plRange(60), plRange(-520), plSave].map(n => n && n.disabled));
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
  const box = pl.querySelectorAll("input").find(n => n.parentNode && n.parentNode.className === "pl-search");
  fire(box, "input", { target: { value: "Keys" } });
  await flush();
  const hit = pl.querySelectorAll("div").find(n => n.className === "pl-search-result");
  fire(hit, "click", {});
  await flush();
  const f180 = frameAt(180), at = f180.iso(9, 3, zOfFloor(f180, "main"));
  const atSaved = frameAt(180, FG).iso(9, 3, zOfFloor(f180, "main"));
  check("purelive: its search flies to where the device is drawn on the map it shows (its raised Gap, not the saved one)",
    flown.length === 1 && near(flown[0], [at[0] - vb.x, at[1] - vb.y], 1e-6) && drawnGap(180) !== FG && !near(at, atSaved, 1),
    { flown, want: [at[0] - vb.x, at[1] - vb.y], hit: !!hit });
} catch (e) {
  failures.push({ name: "run", detail: String(e && e.stack || e).slice(0, 1500) });
}

console.log(JSON.stringify({ cases, failures }));
