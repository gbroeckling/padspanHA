// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Overview's stacked floors, run: the Gap and L/R sliders and the Outdoor
// button, on a house shaped like the owner's (Basement, Main, Outside, Upper;
// no floor levels, the storeys from the floor elevations; outdoor areas on
// the fabric's "__outside__"). Every storey has the same square room, so on
// screen one storey stands exactly Gap above and L/R beside the one under it.
//
//   load     three storeys, Gap apart, L/R aside
//   gap      the slider moves the floors: Gap apart at 60, 150, 260 and 340,
//            Outdoor off and on
//   lr       the L/R slider moves them sideways the same way
//   outdoor  Outdoor on and off keeps the storeys where they were; its areas
//            draw only when on
//   same     the map the slider draws in place is the one a fresh render
//            draws at that Gap (no jump when the screen is drawn again)
//   frame    after every rebuild in place the frame holds every room
//            (the top floor was cut off) and starts at the drawing's top,
//            with room above it for the annotations of the top floor
//
// usage: overview_gap.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, flush } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: overview_gap.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);

const OV = await import(pathToFileURL(join(WWW, "views", "overview.js")).href);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };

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
const SQ = [[0, 0], [6, 0], [6, 6], [0, 6]];
const MODEL = {
  floors: [{ id: "basement", name: "Basement", level: null }, { id: "main", name: "Main", level: null },
           { id: "outside", name: "Outside", level: null }, { id: "upper", name: "Upper", level: null }],
  floor_elevations: { basement: 0, main: 3, outside: 3, upper: 5.3 },
  room_geometry_m: {
    Cellar: { type: "poly", floor_id: "basement", points_m: SQ },
    Kitchen: { type: "poly", floor_id: "main", points_m: SQ },
    Bedroom: { type: "poly", floor_id: "upper", points_m: SQ },
    Driveway: { type: "poly", floor_id: "__outside__", points_m: [[20, 0], [30, 0], [30, 4], [20, 4]] },
  },
  room_meta: {}, room_adjacency: {}, rf_barriers_m: [], light_positions_m: {}, beacon_positions_m: {},
  scanner_positions_m: {}, scanners: {}, map_transforms: {},
};
const FLOOR_OF = { Cellar: "basement", Kitchen: "main", Bedroom: "upper", Driveway: "outside" };

const state = {
  view: "overview", dataMode: "live", _dataModeKnown: true, complexity: "advanced",
  timing: {}, buildId: "t", appVersion: "0.0.0-t",
  live: { snapshot: { objects: { list: [], summary: { total: 0 } }, ble: { radios: [], advertisements: [] }, rooms: [], tags: [], data_mode: "live" } },
  model: MODEL, maps: { list: [] },
  settings: { data_mode: "live", overview_2d_mode: false, overview_show_outdoor: false, overview_iso_floor_gap: 260,
              overview_iso_horiz_gap: -60, overview_iso_focus: 0, hidden_map_ids: [], followed_addrs: [] },
  roomTagMap: {}, calibration: { points: [] }, _ctx: {},
};
const helpers = { el, esc, pill: (t) => el("span", {}, String(t ?? "")), HELP: {}, radioShortId: (s) => String(s || "").slice(-5),
  awayTimeoutS: () => 300, isAway: () => false, radioName: () => "", scannerStatus: () => "ok", roomColor: () => "#52b788",
  helpBtn: () => el("button", {}, "?"), scannerAddrs: () => new Set(), isScanner: () => false };
const actions = { renderRooms: () => {}, renderNav: () => {}, callWS: async () => ({}), wsCall: async () => ({}),
  calibrationGet: async () => ({ points: [] }), followedHas: () => false, settingsSet: async () => ({}) };
const ctx = new Proxy({
  hass: { states: {}, connection: { sendMessagePromise: async () => ({}) } }, state,
  helpers: new Proxy(helpers, { get: (t, k) => (k in t ? t[k] : recorder()) }),
  actions: new Proxy(actions, { get: (t, k) => (k in t ? t[k] : recorder()) }),
  toast: () => {},
}, { get: (t, k) => (k in t ? t[k] : recorder()) });

// One mount of the Overview: its elements, and the map it is showing.
async function mount(){
  const made = [];
  const realCreate = document.createElement;
  document.createElement = (t) => { const n = realCreate(t); made.push(n); return n; };
  try { OV.render(ctx); await flush(); } finally { document.createElement = realCreate; }
  const svgHost = () => made.filter(n => (n.innerHTML || "").includes("<svg") && (n.innerHTML || "").includes("data-room=")).pop();
  const range = (min) => made.find(n => n.type === "range" && String(n.min) === String(min));
  const outdoor = made.find(n => n.localName === "button" && /^Outdoor/.test(String(n.textContent || "")));
  return { svgHost, gap: range(60), lr: range(-120), outdoor };
}

// Where the map drew each floor (the mean of its rooms' corners) and its frame.
function read(host){
  const svg = host ? host.innerHTML : "";
  const vb = (/viewBox="([^"]+)"/.exec(svg) || [, ""])[1].split(/\s+/).map(Number);
  const floors = {};
  let minY = Infinity, maxY = -Infinity, minX = Infinity, maxX = -Infinity;
  for (const m of svg.matchAll(/<g [^>]*data-room="([^"]+)"[^>]*><polygon points="([^"]+)"/g)) {
    const P = m[2].trim().split(/\s+/).map(p => p.split(",").map(Number));
    for (const p of P) { minX = Math.min(minX, p[0]); maxX = Math.max(maxX, p[0]); minY = Math.min(minY, p[1]); maxY = Math.max(maxY, p[1]); }
    floors[FLOOR_OF[m[1]] || m[1]] = [P.reduce((a, p) => a + p[0], 0) / P.length, P.reduce((a, p) => a + p[1], 0) / P.length];
  }
  const k = Number((/data-ann-k="([^"]+)"/.exec(svg) || [, "1"])[1]);
  return { vb, floors, box: [minX, minY, maxX, maxY], k };
}
const near = (a, b, tol = 1.5) => Math.abs(a - b) <= tol;
// One storey above the next: Gap higher, L/R aside (coordinates are rounded to whole units).
const stacked = (r, gap, lr) => ["basement", "main", "upper"].every(f => r.floors[f])
  && near(r.floors.basement[1] - r.floors.main[1], gap) && near(r.floors.main[1] - r.floors.upper[1], gap)
  && near(r.floors.main[0] - r.floors.basement[0], lr) && near(r.floors.upper[0] - r.floors.main[0], lr);
// The frame holds every room and starts at the drawing's top (within its padding), with room above it for
// what an annotation draws over its anchor (overview.js ANN_ABOVE, 28 units at the annotation scale).
const framed = (r) => r.vb.length === 4 && r.vb[1] <= r.box[1] && r.vb[1] + r.vb[3] >= r.box[3]
  && r.vb[0] <= r.box[0] && r.vb[0] + r.vb[2] >= r.box[2] && r.box[1] - r.vb[1] <= 61
  && r.box[1] - r.vb[1] >= Math.ceil(28 * r.k);
const input = async (slider, v) => { slider.value = String(v); slider.dispatchEvent({ type: "input" }); await flush(); };
const click = async (b) => { b.click(); await flush(); };

try {
  const m = await mount();
  check("found: the Gap and L/R sliders and the Outdoor button", !!(m.gap && m.lr && m.outdoor && m.svgHost()));
  let r = read(m.svgHost());
  check("load: three storeys, Gap 260 apart and L/R -60 aside, no outdoor areas", stacked(r, 260, -60) && !r.floors.outside, r);
  check("frame: the first build holds every room", framed(r), r);

  for (const on of [false, true]) {
    if (on) await click(m.outdoor);
    for (const g of [60, 150, 260, 340]) {
      await input(m.gap, g);
      r = read(m.svgHost());
      const tag = `Outdoor ${on ? "on" : "off"}, Gap ${g}`;
      check(`gap: ${tag}: the storeys stand Gap apart`, stacked(r, g, -60), r);
      check(`frame: ${tag}: the frame holds every room`, framed(r), r);
      check(`outdoor: ${tag}: outdoor areas drawn only when on`, !!r.floors.outside === on, r);
    }
  }
  for (const h of [-120, 0, 120]) {
    await input(m.lr, h);
    r = read(m.svgHost());
    check(`lr: L/R ${h}: the storeys stand L/R aside, Gap apart`, stacked(r, 340, h), r);
    check(`frame: L/R ${h}: the frame holds every room`, framed(r), r);
  }
  await input(m.lr, -60);
  await input(m.gap, 150);
  const before = read(m.svgHost());
  await click(m.outdoor);
  const off = read(m.svgHost());
  check("outdoor: Outdoor off keeps every storey where it was", stacked(off, 150, -60)
    && ["basement", "main", "upper"].every(f => near(off.floors[f][0], before.floors[f][0]) && near(off.floors[f][1], before.floors[f][1])),
    { before, off });

  // What the screen draws when it is drawn again (Outdoor's settings write, Save).
  const again = read((await mount()).svgHost());
  check("same: a fresh render at that Gap draws the storeys where the slider put them",
    ["basement", "main", "upper"].every(f => near(again.floors[f][0], off.floors[f][0]) && near(again.floors[f][1], off.floors[f][1])),
    { again, off });
} catch (e) {
  failures.push({ name: "run", detail: String(e && e.stack || e).slice(0, 900) });
}

console.log(JSON.stringify({ cases, failures }));
