// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Overview's and the panel shell's faults from the interface review (2026-12-24), each run on the shipped code:
//
//   pill     the phone's red 🚨 pill opens the menu drawer at the alarm list (its Reset in reach), counted; every
//            button in the phone's top bar has an action (the pill was a copy of the desktop count without one)
//   place    the Flat map stands each device where the one rule puts it (room_spot.js placeDevices, the Tilted map's):
//            the server's position on this floor; else a spot inside its room, inside an L whose corners' mean is
//            outside it; never a device on another floor; counted (by position, by room)
//   zoom     the Flat map zooms with pan_zoom.js: one finger is the page's until it is zoomed in (touch-action pan-x
//            pan-y, the move not prevented), two fingers pinch, the wheel, − and + by tap; the zoom kept across a
//            redraw; each way counted
//   hit      one hit rule for both maps (marker_groups.js hitOf): a device's name is a box that takes a tap between its
//            letters (hitBox), on the Flat map and the Tilted map's pins; a tap on that box opens the device
//   tracker  Live Tracker's map comes from overview.js renderMap: the classic map even with "Show the Atlas as Overview"
//            on, the shared Atlas element never made or moved; purelive.js asks renderMap, never render()
//   wall     on an Overview wall the "▣ Flat map" button is in the wall-hidden list (the wall always draws the
//            Tilted map, so it only changed every other screen)
//   reset    the Tilted map's Reset asks first in the panel's own sheet, saying it is every screen's and the Atlas's;
//            nothing is saved until "Reset for every screen"; Cancel saves nothing; no browser confirm()
//
// usage: overview_faults.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: ok}, failures: [...] }

import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, flush } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: overview_faults.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = cases[name] === false ? false : !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; } };

const OV = await import(pathToFileURL(join(WWW, "views", "overview.js")).href);
const PV = await import(pathToFileURL(join(WWW, "views", "plan_viewer.js")).href);
const RS = await import(pathToFileURL(join(WWW, "views", "room_spot.js")).href);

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
const inPoly = (x, y, P) => { let c = false; for (let i = 0, j = P.length - 1; i < P.length; j = i++) { const a = P[i], b = P[j]; if ((a[1] > y) !== (b[1] > y) && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) c = !c; } return c; };
const reEsc = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const textOf = (n) => (n && (n.textContent || "")) || "";
const all = (n) => (n ? [n, ...n._all()] : []);

/** A context the views render into: what was opened, saved and counted is kept. */
function makeCtx(objects, model, extraState = {}, settings = {}){
  const said = [], saved = [], modals = [], shown = [], scanners = [];
  let closed = 0;
  const state = {
    view: "overview", dataMode: "live", _dataModeKnown: true, complexity: "advanced",
    timing: {}, buildId: "t", appVersion: "0.0.0-t",
    live: { snapshot: { objects: { list: objects, summary: { total: objects.length } }, ble: { radios: [], advertisements: [] }, rooms: [], tags: [], data_mode: "live" } },
    model, maps: { list: [] },
    settings: { data_mode: "live", overview_persistent_pins: true, overview_2d_mode: false, hidden_map_ids: [], followed_addrs: [], ...settings },
    roomTagMap: {}, calibration: { points: [] }, _ctx: {}, ...extraState,
  };
  const helpers = { el, esc: (s) => String(s ?? ""), pill: (t) => el("span", {}, String(t ?? "")), HELP: {}, radioShortId: (s) => String(s || "").slice(-3),
    awayTimeoutS: () => 300, isAway: () => false, radioName: () => "", scannerStatus: () => "ok", roomColor: () => "#52b788",
    helpBtn: () => el("button", {}, "?"), scannerAddrs: () => new Set(), isScanner: () => false };
  const actions = { renderRooms: () => {}, renderNav: () => {}, callWS: async () => ({}), wsCall: async () => ({}),
    calibrationGet: async () => ({ points: [] }), followedHas: () => false,
    settingsSet: async (patch) => { saved.push(patch); return {}; },
    telemetryOnce: (w) => said.push(w), telemetryEvent: (w) => said.push(w),
    openModal: (title, body) => modals.push({ title, body }), closeModal: () => { closed++; },
    showObjectDetail: (o) => shown.push(o.key), showScannerDetail: (r) => scanners.push(r.source) };
  const ctx = new Proxy({
    hass: { states: {}, connection: { sendMessagePromise: async () => ({}) } }, state,
    helpers: new Proxy(helpers, { get: (t, k) => (k in t ? t[k] : recorder()) }),
    actions: new Proxy(actions, { get: (t, k) => (k in t ? t[k] : recorder()) }),
    toast: () => {},
  }, { get: (t, k) => (k in t ? t[k] : recorder()) });
  return { ctx, state, said, saved, modals, shown, scanners, closedCount: () => closed };
}
/** Everything a call made with document.createElement, while it ran. */
async function making(fn){
  const made = [], realCreate = document.createElement;
  document.createElement = (t) => { const n = realCreate(t); made.push(n); return n; };
  let out;
  try { out = fn(); await flush(); } finally { document.createElement = realCreate; }
  return { made, out };
}
const tag = (key, name, more) => ({ key, address: key, kind: "ibeacon", name, user_label: name, identified: true, room: "Ell",
                                    age_s: 1, rssi: -60, sources: [], ...more });

// ── 1. the phone's alarm pill ───────────────────────────────────────────────
const PANEL = readFileSync(join(WWW, "panel.js"), "utf8");
function method(name){
  const m = new RegExp(`^\\s{2}(?:async\\s+)?${name}\\s*\\(`, "m").exec(PANEL);
  if (!m) return null;
  let depth = 0;
  for (let j = PANEL.indexOf("{", PANEL.indexOf(")", m.index)); j < PANEL.length; j++) {
    if (PANEL[j] === "{") depth++;
    else if (PANEL[j] === "}" && !--depth) return PANEL.slice(m.index, j + 1);
  }
  return null;
}

await tryCase("pill: the phone's alarm pill opens the drawer at the alarm list, its head focused, counted", async () => {
  const body = method("_openAlarmList");
  if (!body) throw new Error("panel.js has no _openAlarmList: the pill opens nothing");
  // eslint-disable-next-line no-new-func
  const Panel = new Function(`return class { ${body} }`)();
  const p = new Panel(), seen = [];
  const els = {};
  for (const id of ["#emergencyBanner", "#emergencyBannerHead"]) { els[id] = document.createElement("div"); }
  els["#emergencyBanner"].scrollIntoView = () => seen.push("scrolled");
  els["#emergencyBannerHead"].focus = () => seen.push("focused");
  p.$ = (q) => els[q] || null;
  p._openDrawer = () => seen.push("drawer");
  p._telemetryEvent = (w) => seen.push(w);
  p._openAlarmList();
  check("pill: the phone's alarm pill opens the drawer at the alarm list, its head focused, counted",
    seen.join() === "drawer,scrolled,focused,overview_ui:alarm_pill", seen);
});

await tryCase("pill: every button in the phone's top bar has an action", async () => {
  const a = PANEL.indexOf('<div class="mobile-topbar"'), b = PANEL.indexOf('<div class="row desktop-topbar"', a);
  const bar = PANEL.slice(a, b);
  const buttons = [...bar.matchAll(/<button\b([^>]*)>/g)].map(m => m[1]);
  const dead = buttons.filter(attrs => {
    const id = (/\bid="([^"]+)"/.exec(attrs) || [])[1];
    if (id) return !new RegExp(`this\\.\\$\\("#${reEsc(id)}"\\)\\.addEventListener\\("click"`).test(PANEL);
    if (/data-status-dot=/.test(attrs)) return !/querySelectorAll\('button\[data-status-dot\]'\)\) \{\s*b\.addEventListener\("click"/.test(PANEL);
    return true;
  });
  // The pill's count stays what a screen reader hears: a label would replace it ("🚨 1"); its title says what a tap does.
  const pill = buttons.find(b => /id="mobileEmergencyPill"/.test(b)) || "";
  check("pill: every button in the phone's top bar has an action", buttons.length >= 5 && !dead.length && !/aria-label=/.test(pill) && /title=/.test(pill),
    { buttons: buttons.length, dead, pill });
});

// ── 2. the Flat map's places ────────────────────────────────────────────────
// One plan, 1000 x 800 pixels, 10 m by 8 m (its scale, the house's gauge), an L-shaped room on it whose corners' mean
// is in its notch. Shown at 1000 x 800 screen pixels, zoom 1: a dot's pixels are its plan fraction times those.
const LF = [[0.1, 0.1], [0.9, 0.1], [0.9, 0.3], [0.3, 0.3], [0.3, 0.9], [0.1, 0.9]];
const FLAT_MAP = { id: "m1", name: "Main", floor_id: "main", image: { width: 1000, height: 800 },
                   room_bounds: { Ell: { type: "poly", points: LF } },
                   receivers: [{ source: "aa:bb:cc:00:00:01", x: 0.2, y: 0.8, label: "Hall receiver" }] };
const FLAT_MODEL = { floors: [{ id: "main", name: "Main", level: 0 }, { id: "upper", name: "Upper", level: 1 }], world_gauge: { m_per_unit: 1 },
                     map_transforms: { m1: { origin_x_m: 0, origin_y_m: 0, scale_x_m: 10, scale_y_m: 8, rotation_rad: 0, shear_rad: 0 } } };
const FLAT_OBJS = [
  tag("ibeacon:keys", "Keys"), tag("ibeacon:bag", "Bag"),                                    // known only by their room
  tag("ibeacon:phone", "Phone", { x_m: 2, y_m: 6.5, floor_id: "main", knn_confidence: 0.8 }), // placed by the server
  tag("ibeacon:up", "Upstairs tag", { x_m: 5, y_m: 1, floor_id: "upper", room: "Loft" }),     // on another floor
];
async function flat(extraState = {}, objs = FLAT_OBJS, settings = {}, model = FLAT_MODEL){
  const F = makeCtx(objs, model, { maps: { list: [FLAT_MAP] }, _2dZoom: 1, _2dPanX: 0, _2dPanY: 0, _2dPxBase: { sx: 1000, sy: 800 }, ...extraState },
                    { overview_2d_mode: true, ...settings });
  const { made, out } = await making(() => PV.render2DMap(F.ctx, { renderRoomGrid: () => el("div"), radios: [], sid: (s) => String(s || "").slice(-3) }));
  const svgDiv = made.find(n => (n.innerHTML || "").includes('data-role="flat-objects"'));
  const svg = svgDiv ? svgDiv.innerHTML : "";
  const layer = (/<g data-role="flat-objects"[^>]*>([\s\S]*)<\/g><\/svg>/.exec(svg) || [])[1] || "";
  const dev = (key) => {
    const m = new RegExp(`<g data-obj-key="${reEsc(key)}" style="cursor:pointer"[^>]*>([\\s\\S]*?)</g>`).exec(layer);
    if (!m) return null;
    const c = /<circle cx="(-?[\d.]+)" cy="(-?[\d.]+)" r="8"/.exec(m[1]);
    return { dot: c && [+c[1], +c[2]], body: m[1] };
  };
  return { ...F, made, out, svgDiv, svg, layer, dev, wrap: svgDiv && svgDiv.parentNode };
}

await tryCase("place: the Flat map stands a device at the server's position", async () => {
  const F = await flat();
  const p = F.dev("ibeacon:phone");
  // 2 m of 10 across, 6.5 m of 8 down: 200 and 650 screen pixels.
  check("place: the Flat map stands a device at the server's position",
    p && p.dot && Math.abs(p.dot[0] - 200) < 0.6 && Math.abs(p.dot[1] - 650) < 0.6, p && p.dot);
});

await tryCase("place: a device known only by its room stands inside its L-shaped room, apart from the others", async () => {
  const F = await flat();
  const L = LF.map(([x, y]) => [x * 1000, y * 800]);
  const mean = [L.reduce((a, q) => a + q[0], 0) / L.length, L.reduce((a, q) => a + q[1], 0) / L.length];
  const k = F.dev("ibeacon:keys"), b = F.dev("ibeacon:bag"), p = F.dev("ibeacon:phone");
  const ok = k && b && k.dot && b.dot && inPoly(k.dot[0], k.dot[1], L) && inPoly(b.dot[0], b.dot[1], L)
    && Math.hypot(k.dot[0] - b.dot[0], k.dot[1] - b.dot[1]) >= RS.APART_M * 100 - 0.5
    && Math.hypot(k.dot[0] - p.dot[0], k.dot[1] - p.dot[1]) >= RS.APART_M * 100 - 0.5;
  check("place: a device known only by its room stands inside its L-shaped room, apart from the others",
    ok && !inPoly(mean[0], mean[1], L), { keys: k && k.dot, bag: b && b.dot, mean });
});

await tryCase("place: a device on another floor is not on this floor's map; both ways of placing are counted", async () => {
  const F = await flat();
  check("place: a device on another floor is not on this floor's map; both ways of placing are counted",
    !F.dev("ibeacon:up") && F.said.includes("overview_ui:flat_place_position") && F.said.includes("overview_ui:flat_place_room"),
    { up: !!F.dev("ibeacon:up"), said: F.said });
});

await tryCase("place: a floor drawn from two plans keeps one scale both ways: a metre down is a metre across", async () => {
  // Two plans on one floor are drawn joined (stitched) in the house's frame: 10 m by 20 m in all.
  const A = { ...FLAT_MAP, id: "m1", room_bounds: {}, receivers: [] }, B = { ...FLAT_MAP, id: "m2", name: "Main 2", room_bounds: {}, receivers: [] };
  const model = { ...FLAT_MODEL, map_transforms: { m1: { origin_x_m: 0, origin_y_m: 0, scale_x_m: 10, scale_y_m: 8, rotation_rad: 0, shear_rad: 0 },
                                                   m2: { origin_x_m: 0, origin_y_m: 12, scale_x_m: 10, scale_y_m: 8, rotation_rad: 0, shear_rad: 0 } } };
  const objs = [tag("ibeacon:a", "A", { x_m: 2, y_m: 4, floor_id: "main", room: "" }), tag("ibeacon:b", "B", { x_m: 6, y_m: 4, floor_id: "main", room: "" }),
                tag("ibeacon:c", "C", { x_m: 2, y_m: 16, floor_id: "main", room: "" })];
  const F = makeCtx(objs, model, { maps: { list: [A, B] }, _2dZoom: 1, _2dPanX: 0, _2dPanY: 0, _2dPxBase: { sx: 1000, sy: 1000 } }, { overview_2d_mode: true });
  const { made } = await making(() => PV.render2DMap(F.ctx, { renderRoomGrid: () => el("div"), radios: [], sid: (s) => String(s || "").slice(-3) }));
  const svg = (made.find(n => (n.innerHTML || "").includes('data-role="flat-objects"')) || {}).innerHTML || "";
  const dot = (k) => { const m = new RegExp(`<g data-obj-key="${k}"[^>]*>\\s*<circle cx="(-?[\\d.]+)" cy="(-?[\\d.]+)" r="8"`).exec(svg); return m && [+m[1], +m[2]]; };
  const a = dot("ibeacon:a"), b = dot("ibeacon:b"), c = dot("ibeacon:c");
  const across = a && b && Math.hypot(b[0] - a[0], b[1] - a[1]) / 4, down = a && c && Math.hypot(c[0] - a[0], c[1] - a[1]) / 12;
  check("place: a floor drawn from two plans keeps one scale both ways: a metre down is a metre across",
    across > 0 && Math.abs(across - down) < 0.01 * across, { a, b, c, across, down });
});

// Radio Map and Signal distortion drawn by a stand-in radio_map.js that marks where the map's transform puts a point:
// the same transform as the rooms and devices, on one plan and on joined plans.
const probeRadio = () => ({
  setUserGainContrast() {}, setFabricWorld() {}, setHatchRange() {}, getMapScanners: () => [],
  modelFloorHeatmapSVG: (_rm, _mp, w2v) => { const [x, y] = w2v(5, 7.5); return `<circle data-probe="heat" cx="${x}" cy="${y}" r="0"/>`; },
  floorHeatmapSVG: () => "",
  floorDistortionSVG: (_c, _rm, _mp, w2v) => { const [x, y] = w2v(5, 7.5); return `<circle data-probe="warp" cx="${x}" cy="${y}" r="0"/>`; },
});
const probeAt = (svg, which) => { const m = new RegExp(`data-probe="${which}" cx="(-?[\\d.e-]+)" cy="(-?[\\d.e-]+)"`).exec(svg); return m && [+m[1], +m[2]]; };

await tryCase("place: Radio Map and Signal distortion stand where the map does: one plan and joined plans", async () => {
  const here = tag("ibeacon:here", "Here", { x_m: 5, y_m: 7.5, floor_id: "main" });
  const radioOn = { radio_map_enabled: true, distortion_map_enabled: true };
  const st = (f) => ({ _2dRadioMapMod: probeRadio(), _2dCalPoints: [{ x_m: 1, y_m: 1 }],
                       _2dFilters: { scanners: true, tagged: true, unknown: false, rooms: true, ...f } });
  // One plan, 10 m by 8 m: 5 m across, 7.5 m down is 0.5 and 0.9375 of it, where the device's dot is (500, 750 px).
  const H = await flat(st({ radioMap: true, distortion: false }), [here], radioOn);
  const W = await flat(st({ radioMap: false, distortion: true }), [here], radioOn);
  const heat = probeAt(H.svg, "heat"), warp = probeAt(W.svg, "warp"), dot = H.dev("ibeacon:here") && H.dev("ibeacon:here").dot;
  const one = heat && warp && dot && Math.abs(heat[0] * 1000 - dot[0]) < 0.6 && Math.abs(heat[1] * 800 - dot[1]) < 0.6
    && Math.abs(warp[0] - heat[0]) < 1e-9 && Math.abs(warp[1] - heat[1]) < 1e-9 && Math.abs(heat[1] - 0.9375) < 1e-6;
  // Two plans joined (10 m by 20 m): one scale both ways, the probe where a device at the same metres is drawn.
  const A = { ...FLAT_MAP, id: "m1", room_bounds: {}, receivers: [] }, B = { ...FLAT_MAP, id: "m2", name: "Main 2", room_bounds: {}, receivers: [] };
  const two = { ...FLAT_MODEL, map_transforms: { m1: { origin_x_m: 0, origin_y_m: 0, scale_x_m: 10, scale_y_m: 8, rotation_rad: 0, shear_rad: 0 },
                                                 m2: { origin_x_m: 0, origin_y_m: 12, scale_x_m: 10, scale_y_m: 8, rotation_rad: 0, shear_rad: 0 } } };
  const J = await flat({ ...st({ radioMap: true, distortion: false }), maps: { list: [A, B] }, _2dPxBase: { sx: 1000, sy: 1000 } }, [here], radioOn, two);
  const jh = probeAt(J.svg, "heat"), jd = J.dev("ibeacon:here") && J.dev("ibeacon:here").dot;
  const joined = jh && jd && Math.abs(jh[0] * 1000 - jd[0]) < 0.6 && Math.abs(jh[1] * 1000 - jd[1]) < 0.6;
  check("place: Radio Map and Signal distortion stand where the map does: one plan and joined plans",
    one && joined, { heat, warp, dot, jh, jd });
});

await tryCase("place: a device the server puts outside the plans stands at the map's edge, ringed, as on the Tilted map", async () => {
  const far = tag("ibeacon:far", "Far tag", { x_m: 5, y_m: 38, floor_id: "main" });
  const stray = { ...tag("ble:stray", ""), user_label: "", name: "", identified: false, x_m: -20, y_m: 4, floor_id: "main" };
  const F = await flat({ _2dFilters: { scanners: true, tagged: true, unknown: true, rooms: true, radioMap: false, distortion: false } }, [far, stray]);
  const d = F.dev("ibeacon:far");
  const ring = d && /<circle cx="[^"]+" cy="[^"]+" r="\d+" fill="none" stroke="#38bdf8"[^>]*><title>Outside the building/.test(d.body);
  const strayM = /<g data-obj-key="ble:stray"[^>]*>([\s\S]*?)<\/g>/.exec(F.svg);
  const strayRing = !!strayM && /stroke="#38bdf8"/.test(strayM[1]);
  const strayX = strayM && +(/<circle cx="([\d.]+)" cy="[\d.]+" r="0.0056"/.exec(strayM[1]) || [])[1];
  // A room of the house reaching past this floor's plan: a device known only by it stands at the edge, not ringed
  // "outside the building" (it is in the house).
  const annexModel = { ...FLAT_MODEL, room_geometry_m: { Annex: { type: "poly", floor_id: "main", points_m: [[2, 9], [4, 9], [4, 11], [2, 11]] } } };
  const A = await flat({}, [tag("ibeacon:annex", "Annex tag", { room: "Annex" })], {}, annexModel);
  const an = A.dev("ibeacon:annex");
  const annexOk = an && an.dot && an.dot[1] > 780 && an.dot[1] < 800 && !/#38bdf8/.test(an.body);
  const ov = readFileSync(join(WWW, "views", "overview.js"), "utf8");
  check("place: a device the server puts outside the plans stands at the map's edge, ringed, as on the Tilted map",
    annexOk && d && d.dot && Math.abs(d.dot[0] - 500) < 0.6 && d.dot[1] > 780 && d.dot[1] < 800 && ring && strayRing && strayX > 0 && strayX < 0.05
    && /return atEdge\(px, py, \[_bldgBB\.minX-OUTSIDE_RING_PX/.test(ov),
    { dot: d && d.dot, ring, strayRing, strayX, annex: an && an.dot });
});

// ── 3. the Flat map's zoom ──────────────────────────────────────────────────
const btnBy = (root, pred) => all(root).find(n => n.localName === "button" && pred(n));

await tryCase("zoom: one finger on the Flat map is the page's until it is zoomed in", async () => {
  const F = await flat();
  const ta = F.wrap && F.wrap.style.touchAction;
  const start = { type: "touchstart", target: F.wrap, touches: [{ clientX: 100, clientY: 100 }], defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
  const move = { type: "touchmove", target: F.wrap, touches: [{ clientX: 100, clientY: 180 }], defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
  F.wrap.dispatchEvent(start); F.wrap.dispatchEvent(move);
  check("zoom: one finger on the Flat map is the page's until it is zoomed in",
    ta === "pan-x pan-y" && !start.defaultPrevented && !move.defaultPrevented && F.state._2dPanY === 0 && F.state._2dZoom === 1,
    { touchAction: ta, prevented: [start.defaultPrevented, move.defaultPrevented], pan: F.state._2dPanY });
});

await tryCase("zoom: two fingers pinch the Flat map, then one finger moves it; counted", async () => {
  const F = await flat();
  const ev = (type, touches) => ({ type, target: F.wrap, touches: touches.map(([x, y]) => ({ clientX: x, clientY: y })), preventDefault() {} });
  F.wrap.dispatchEvent(ev("touchstart", [[100, 100], [200, 100]]));
  F.wrap.dispatchEvent(ev("touchmove", [[50, 100], [250, 100]]));
  F.wrap.dispatchEvent(ev("touchend", []));
  const z = F.state._2dZoom, ta = F.wrap.style.touchAction, x0 = F.state._2dPanX;
  F.wrap.dispatchEvent(ev("touchstart", [[100, 100]]));
  F.wrap.dispatchEvent(ev("touchmove", [[140, 100]]));
  check("zoom: two fingers pinch the Flat map, then one finger moves it; counted",
    z === 2 && ta === "none" && F.state._2dPanX - x0 === 40 && F.said.includes("overview_ui:flat_zoom_pinch"),
    { z, ta, pan: [x0, F.state._2dPanX], said: F.said });
});

await tryCase("zoom: the minus and plus buttons zoom by tap, finger-sized on a touch screen; Reset zoom goes back; the wheel too; counted", async () => {
  const F = await flat();
  const made = { _all: () => F.made };
  const plus = btnBy(made, n => n.getAttribute("aria-label") === "Zoom in" && textOf(n) === "+");
  const minus = btnBy(made, n => n.getAttribute("aria-label") === "Zoom out" && textOf(n) === "−");
  const reset = btnBy(made, n => textOf(n) === "Reset zoom");
  plus.click(); plus.click();
  const zIn = F.state._2dZoom;
  minus.click();
  const zOut = F.state._2dZoom;
  reset.click();
  const zReset = F.state._2dZoom;
  F.wrap.dispatchEvent({ type: "wheel", deltaY: -1, clientX: 50, clientY: 50, preventDefault() {} });
  const css = readFileSync(join(WWW, "styles.css"), "utf8");
  const bar = plus.parentNode;
  // Outside the drawing, in a row of their own right above it: over the drawing they covered names, and at the end of
  // the layer buttons' row they were out of sight above a map that fills a phone's screen.
  const outside = !F.wrap.contains(bar) && bar.nextSibling === F.wrap;
  check("zoom: the minus and plus buttons zoom by tap, finger-sized on a touch screen; Reset zoom goes back; the wheel too; counted",
    outside && Math.abs(zIn - 1.5625) < 1e-9 && Math.abs(zOut - 1.25) < 1e-9 && zReset === 1 && F.state._2dZoom > 1
    && bar.classList.contains("flat-zoom") && /@media \(any-pointer:coarse\)\{\.flat-zoom \.btn\{min-height:44px;min-width:44px/.test(css)
    && F.said.includes("overview_ui:flat_zoom_button") && F.said.includes("overview_ui:flat_zoom_wheel"),
    { outside, zIn, zOut, zReset, wheel: F.state._2dZoom, said: F.said });
});

await tryCase("zoom: the Flat map drawn again keeps its zoom", async () => {
  const F = await flat({ _2dZoom: 2, _2dPanX: -300, _2dPanY: -100 });
  check("zoom: the Flat map drawn again keeps its zoom",
    F.svgDiv.style.transform === "translate(-300px, -100px) scale(2)" && F.wrap.style.touchAction === "none", F.svgDiv && F.svgDiv.style.transform);
});

// ── 4. one hit rule ─────────────────────────────────────────────────────────
await tryCase("hit: a device's name on the Flat map is a box that takes a tap; a tap on it opens the device", async () => {
  const F = await flat();
  const k = F.dev("ibeacon:keys");
  const t = /<text x="(-?[\d.]+)" y="(-?[\d.]+)"[^>]*>Keys<\/text>/.exec(k ? k.body : "");
  const r = /<rect data-hit-box="" x="(-?[\d.]+)" y="(-?[\d.]+)" width="([\d.]+)" height="([\d.]+)" fill="#000" fill-opacity="0"\/>/.exec(k ? k.body : "");
  // The name's box as the map sizes it (13 px type): 4 letters, hw 4*13*0.3+2, hh 13*0.6; its text 13*0.35 below its middle.
  const hw = 4 * 13 * 0.3 + 2, hh = 13 * 0.6;
  const boxed = t && r && Math.abs(+r[1] + +r[3] / 2 - +t[1]) < 0.2 && Math.abs(+r[2] + +r[4] / 2 - (+t[2] - 13 * 0.35)) < 0.2
    && Math.abs(+r[3] - 2 * hw) < 0.2 && Math.abs(+r[4] - 2 * hh) < 0.2 && k.body.indexOf("data-hit-box") < k.body.indexOf("<text");
  // A tap on that box: the name's group's device opens (the thing drawn on top takes it).
  const g = document.createElementNS("http://www.w3.org/2000/svg", "g"); g.setAttribute("data-obj-key", "ibeacon:keys");
  const box = document.createElementNS("http://www.w3.org/2000/svg", "rect"); box.setAttribute("data-hit-box", ""); g.appendChild(box);
  F.svgDiv.dispatchEvent({ type: "click", target: box, preventDefault() {}, stopPropagation() {} });
  check("hit: a device's name on the Flat map is a box that takes a tap; a tap on it opens the device",
    boxed && F.shown.join() === "ibeacon:keys", { text: t && t.slice(1), rect: r && r.slice(1), shown: F.shown });
});

// The Tilted map: the L in metres, the house's own rooms.
const L_M = [[0, 0], [8, 0], [8, 3], [3, 3], [3, 8], [0, 8]];
const TILT_MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }],
  room_geometry_m: { Ell: { type: "poly", floor_id: "main", points_m: L_M } },
  room_meta: { Ell: {} }, room_adjacency: {}, rf_barriers_m: [], light_positions_m: {}, beacon_positions_m: {},
  scanner_positions_m: {}, scanners: {}, map_transforms: {}, floor_elevations: { main: 0 },
};
async function tilted(extraState = {}, settings = {}){
  const T = makeCtx([tag("ibeacon:keys", "Keys"), tag("ibeacon:bag", "Bag", { x_m: 1.5, y_m: 6, floor_id: "main" })], TILT_MODEL, extraState, settings);
  const { made, out } = await making(() => OV.render(T.ctx));
  const host = made.filter(n => (n.innerHTML || "").includes("<svg") && (n.innerHTML || "").includes("data-obj-key")).pop();
  return { ...T, made, out, host, svg: host ? host.innerHTML : "" };
}

await tryCase("hit: a pin's name on the Tilted map is a box that takes a tap; a tap on it opens the device", async () => {
  const T = await tilted();
  const m = /<g data-obj-key="ibeacon:keys" data-tip=[^>]*>([\s\S]*?)<\/g>/.exec(T.svg);
  const boxed = !!m && /<rect data-hit-box=""[^>]*fill-opacity="0"\/><text[^>]*>Keys<\/text>/.test(m[1]);
  const g = document.createElementNS("http://www.w3.org/2000/svg", "g"); g.setAttribute("data-obj-key", "ibeacon:keys");
  const box = document.createElementNS("http://www.w3.org/2000/svg", "rect"); box.setAttribute("data-hit-box", ""); g.appendChild(box);
  if (T.host) T.host.dispatchEvent({ type: "click", target: box, preventDefault() {}, stopPropagation() {} });
  check("hit: a pin's name on the Tilted map is a box that takes a tap; a tap on it opens the device",
    boxed && T.shown.join() === "ibeacon:keys", { body: m && m[1].slice(0, 400), shown: T.shown });
});

await tryCase("hit: a drag on the Flat map that ends on a device opens nothing; a press without a move still does", async () => {
  const winL = {}, realAdd = globalThis.addEventListener;
  globalThis.addEventListener = (type, f) => { (winL[type] = winL[type] || []).push(f); };
  let F;
  try { F = await flat(); } finally { globalThis.addEventListener = realAdd; }
  const g = document.createElementNS("http://www.w3.org/2000/svg", "g"); g.setAttribute("data-obj-key", "ibeacon:keys");
  const dot = document.createElementNS("http://www.w3.org/2000/svg", "circle"); g.appendChild(dot);
  const press = (x, y) => F.wrap.dispatchEvent({ type: "mousedown", button: 0, target: F.wrap, clientX: x, clientY: y, preventDefault() {} });
  const winEv = (type, x, y) => (winL[type] || []).forEach(f => f({ clientX: x, clientY: y }));
  press(100, 100); winEv("mousemove", 160, 130); winEv("mouseup", 160, 130);
  F.svgDiv.dispatchEvent({ type: "click", target: dot, preventDefault() {}, stopPropagation() {} });
  const afterDrag = F.shown.length;
  press(300, 300); winEv("mouseup", 300, 300);
  F.svgDiv.dispatchEvent({ type: "click", target: dot, preventDefault() {}, stopPropagation() {} });
  check("hit: a drag on the Flat map that ends on a device opens nothing; a press without a move still does",
    afterDrag === 0 && F.shown.join() === "ibeacon:keys" && F.state._2dPanX === 60, { afterDrag, shown: F.shown, pan: F.state._2dPanX });
});

await tryCase("hit: on the Tilted map a tap on a receiver with no live record goes on to its room", async () => {
  const T = await tilted();
  const room = document.createElementNS("http://www.w3.org/2000/svg", "g"); room.setAttribute("data-room", "Ell");
  const rx = document.createElementNS("http://www.w3.org/2000/svg", "g"); rx.setAttribute("data-scanner-src", "aa:bb:cc:dd:ee:ff");
  const ring = document.createElementNS("http://www.w3.org/2000/svg", "circle");
  room.appendChild(rx); rx.appendChild(ring);
  const before = T.state._overviewIsoFocusIdx;
  T.host.dispatchEvent({ type: "click", target: ring, preventDefault() {}, stopPropagation() {} });
  check("hit: on the Tilted map a tap on a receiver with no live record goes on to its room",
    before === 0 && T.state._overviewIsoFocusIdx === 1 && !T.scanners.length, { before, after: T.state._overviewIsoFocusIdx });
});

// ── 5. Live Tracker's own map ───────────────────────────────────────────────
await tryCase("tracker: Live Tracker's map is the classic map even with the Atlas as Overview, the Atlas element untouched", async () => {
  if (typeof OV.renderMap !== "function") throw new Error("overview.js has no renderMap: Live Tracker asks render(), the Atlas page");
  const T = makeCtx([tag("ibeacon:keys", "Keys")], TILT_MODEL, { view: "purelive" }, { tier: "pro", overview_atlas: true });
  const atlasHome = OV.atlasHomeOn(T.ctx);
  const { out: map } = await making(() => OV.renderMap(T.ctx));
  const pl = readFileSync(join(WWW, "views", "purelive.js"), "utf8");
  check("tracker: Live Tracker's map is the classic map even with the Atlas as Overview, the Atlas element untouched",
    atlasHome && map && map.getAttribute("data-padspan-map") === "true" && map.localName !== "padspan-lights-app"
    && T.state._overviewAtlas === undefined && typeof map._padspanPoll === "function"
    && /const map = ov\.renderMap \? ov\.renderMap\(ctx, \{ hostZooms: true \}\) : null;/.test(pl) && !/\bov\.render\(ctx\)/.test(pl),
    { atlasHome, tag: map && map.localName, attr: map && map.getAttribute("data-padspan-map"), atlas: !!T.state._overviewAtlas });
});

await tryCase("tracker: in Live Tracker the Flat map adds no zoom of its own: the host's is the one, so its reset returns to the start", async () => {
  const T = makeCtx(FLAT_OBJS, FLAT_MODEL, { view: "purelive", maps: { list: [FLAT_MAP] }, _2dZoom: 1.7, _2dPanX: -40, _2dPanY: -20,
                                             _2dPxBase: { sx: 1000, sy: 800 } }, { overview_2d_mode: true });
  const { made, out: map } = await making(() => OV.renderMap(T.ctx, { hostZooms: true }));
  const svgDiv = made.find(n => (n.innerHTML || "").includes('data-role="flat-objects"'));
  const wrap = svgDiv && svgDiv.parentNode;
  const before = svgDiv && svgDiv.style.transform;
  if (wrap) wrap.dispatchEvent({ type: "wheel", deltaY: -1, clientX: 50, clientY: 50, preventDefault() {} });
  const reset = made.filter(n => n.localName === "button" && /Reset zoom|^[−+]$/.test(textOf(n)));
  // The Overview tab's own Flat map keeps its zoom and its buttons.
  const O = await flat();
  const own = O.made.some(n => n.localName === "button" && textOf(n) === "Reset zoom");
  check("tracker: in Live Tracker the Flat map adds no zoom of its own: the host's is the one, so its reset returns to the start",
    map && map.getAttribute("data-padspan-map") === "true" && !!svgDiv && !before && !svgDiv.style.transform
    && !(wrap.style.touchAction) && !reset.length && T.state._2dZoom === 1.7 && own,
    { before, after: svgDiv && svgDiv.style.transform, buttons: reset.map(textOf), zoom: T.state._2dZoom, own });
});

// ── 6. the wall ─────────────────────────────────────────────────────────────
await tryCase("wall: on an Overview wall the Flat map button is not shown (the wall always draws the Tilted map)", async () => {
  const W = await tilted({ kioskMode: true, _ovWall: true });
  const b = btnBy({ _all: () => W.made }, n => textOf(n) === "▣ Flat map");
  const D = await tilted();
  const d = btnBy({ _all: () => D.made }, n => textOf(n) === "▣ Flat map");
  const css = readFileSync(join(WWW, "styles.css"), "utf8");
  check("wall: on an Overview wall the Flat map button is not shown (the wall always draws the Tilted map)",
    b && b.classList.contains("ov-wall-hide") && d && /:host\(\[data-wall\]\) \.ov-wall-hide\{display:none!important\}/.test(css),
    { wall: b && b.className, desk: !!d });
});

// ── 7. Reset asks first ─────────────────────────────────────────────────────
await tryCase("reset: the Tilted map's Reset asks first in the panel's sheet; only its yes saves, for every screen", async () => {
  const realConfirm = globalThis.confirm;
  let asked = 0;
  globalThis.confirm = () => { asked++; return true; };
  try {
    const T = await tilted();
    const reset = btnBy({ _all: () => T.made }, n => textOf(n) === "Reset");
    reset.click();
    await flush();
    const before = T.saved.length, m = T.modals[0];
    const body = m ? textOf(m.body) : "";
    const yes = m && all(m.body).find(n => n.localName === "button" && n.hasAttribute("data-ov-reset-yes"));
    const no = m && all(m.body).find(n => n.localName === "button" && n.hasAttribute("data-ov-reset-no"));
    no.click();
    await flush();
    const afterNo = T.saved.length;
    reset.click();
    all(T.modals[1].body).find(n => n.localName === "button" && n.hasAttribute("data-ov-reset-yes")).click();
    await flush();
    check("reset: the Tilted map's Reset asks first in the panel's sheet; only its yes saves, for every screen",
      before === 0 && afterNo === 0 && asked === 0 && m && m.title === "Reset the saved view?" && /every screen/.test(body) && /Atlas/.test(body)
      && textOf(yes) === "Reset for every screen" && T.closedCount() === 2
      && JSON.stringify(T.saved) === JSON.stringify([{ overview_iso_floor_gap: 150, overview_iso_horiz_gap: 0, overview_iso_focus: 0 }]),
      { before, afterNo, asked, title: m && m.title, body, saved: T.saved, closed: T.closedCount() });
  } finally { globalThis.confirm = realConfirm; }
});

console.log(JSON.stringify({ cases, failures }));
